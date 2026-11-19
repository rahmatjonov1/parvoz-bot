"""
Parvoz IELTS — Telegram Mini App backend (aiohttp).

Bot bilan bitta jarayonda ishlaydi: bot.py dagi main() `start()` ni chaqiradi.

Xavfsizlik: har bir /api so'rovi `Authorization: tma <initData>` sarlavhasi bilan keladi.
initData Telegram tomonidan BOT_TOKEN asosida imzolangan — biz imzoni tekshirib,
foydalanuvchi id'sini faqat o'shandan olamiz (frontend yuborgan id'ga ishonmaymiz).
AI so'rovlari har bir foydalanuvchi uchun cheklangan (limiter).

API:
  GET    /api/me                      profil, umumiy ko'rsatkichlar, ball tarixi
  PUT    /api/me/target               {"target": 7.0 | null}
  GET    /api/words                   saqlangan so'zlar
  POST   /api/words                   {"word","uz","pos"?,"example"?}
  POST   /api/words/bulk              {"words":[...]}  (AI bergan so'zlarni saqlash)
  POST   /api/words/{id}/review       {"known": true|false}
  DELETE /api/words/{id}
  -- AI --
  POST   /api/tutor                   {"messages":[{"role","content"}]}
  POST   /api/speaking/question       {"part":1|2|3}
  POST   /api/speaking/evaluate       {"part","topic","items":[...],"answer"}
  POST   /api/writing/task            {"task":1|2}
  POST   /api/writing/evaluate        {"task","prompt","essay"}
  POST   /api/reading/test            {"level":"5.5"|"6.5"|"7.5"}
  POST   /api/reading/result          {"title","correct","total"}
  POST   /api/vocab                   {"topic"}
  POST   /api/plan                    {"current","target","date","hours","weak"}
  POST   /api/transcribe              (audio/wav tanasi) → {"text"}
  POST   /api/tts                     {"text"} → audio/mpeg
  -- Gemini Live (jonli Speaking) --
  POST   /api/live/token              {"mode":0..4, "session_id"?, "resume"?} → ephemeral token
  POST   /api/live/end                {"session_id", "usage"?}
  POST   /api/speaking/live-eval      multipart: meta={"mode","turns":[...]}, audio=WAV (ixtiyoriy)
  -- Listening (Gemini TTS) --
  POST   /api/listening/test          {"section":1..4}
  GET    /api/listening/{id}/audio    audio/wav
  POST   /api/listening/result        {"id","correct","total"}
  -- AI Teacher --
  POST   /api/grammar                 {"topic"}
  POST   /api/progress/advice         natijalar tahlili
  -- Admin --
  GET    /api/admin/usage             AI ishlatilishi va xarajat (faqat ADMIN_IDS)
"""
import asyncio
import hashlib
import hmac
import json
import logging
import mimetypes
import os
import time
from collections import defaultdict, deque
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent   # loyiha ildizi (parvoz-bot/)
from urllib.parse import parse_qsl

from aiohttp import web

import ai
import db

log = logging.getLogger("parvoz.web")

# Windows reestrida .js ba'zan text/plain — ES modullar uchun to'g'ri MIME shart
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")

STATIC_DIR = ROOT / "webapp"
INIT_DATA_TTL = 24 * 3600          # initData eskirish muddati (soniya)
MAX_JSON = 256 * 1024              # oddiy so'rovlar uchun
MAX_AUDIO = 8 * 1024 * 1024        # ~2 daqiqa 16 kHz WAV

USER_KEY = web.AppKey("user", dict)
TOKEN_KEY = web.AppKey("token", str)
DEV_UID_KEY = web.AppKey("dev_uid", int)
LIMITER_KEY = web.AppKey("limiter", object)


# ---------------- autentifikatsiya ----------------
def check_init_data(init_data: str, bot_token: str, ttl: int = INIT_DATA_TTL) -> dict | None:
    """Telegram WebApp initData imzosini tekshiradi. To'g'ri bo'lsa user dict, aks holda None.
    https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app"""
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True, strict_parsing=True))
    except ValueError:
        return None
    received = pairs.pop("hash", None)
    if not received:
        return None
    check_string = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    calc = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calc, received):
        return None
    try:
        if time.time() - int(pairs.get("auth_date", 0)) > ttl:
            return None
        user = json.loads(pairs["user"])
        int(user["id"])
    except (KeyError, ValueError, TypeError):
        return None
    return user


def _is_local(request: web.Request) -> bool:
    return request.remote in ("127.0.0.1", "::1") and "X-Forwarded-For" not in request.headers \
        and "Cf-Connecting-Ip" not in request.headers


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def json_error(status: int, message: str) -> web.Response:
    return web.json_response({"error": message}, status=status)


# ---------------- AI cheklovi ----------------
class Limiter:
    """Har bir foydalanuvchiga: bir vaqtda 2 tagacha AI so'rov, 10 daqiqada 40 tagacha."""

    def __init__(self, concurrent: int = 2, per_window: int = 40, window: int = 600):
        self.concurrent, self.per_window, self.window = concurrent, per_window, window
        self.active: dict[int, int] = defaultdict(int)
        self.hits: dict[int, deque] = defaultdict(deque)

    def acquire(self, uid: int):
        now = time.monotonic()
        q = self.hits[uid]
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.per_window:
            raise ApiError(429, "Juda ko'p so'rov. Bir necha daqiqadan keyin urinib ko'ring.")
        if self.active[uid] >= self.concurrent:
            raise ApiError(429, "Oldingi so'rov hali tugamadi, biroz kuting.")
        q.append(now)
        self.active[uid] += 1

    def release(self, uid: int):
        self.active[uid] = max(0, self.active[uid] - 1)


def ai_route(handler):
    """AI chaqiradigan endpointlar uchun: cheklov + AI xatolarini tushunarli qilish."""
    async def wrapped(request: web.Request):
        uid = uid_of(request)
        ai.set_user(uid)                 # AI ishlatilishi shu foydalanuvchiga yoziladi
        lim: Limiter = request.app[LIMITER_KEY]
        lim.acquire(uid)
        try:
            return await handler(request)
        except ai.LimitError as ex:
            raise ApiError(429, str(ex))
        except ai.AIError as ex:
            raise ApiError(503, str(ex))
        finally:
            lim.release(uid)
    return wrapped


# ---------------- middleware ----------------
@web.middleware
async def errors_mw(request: web.Request, handler):
    try:
        return await handler(request)
    except ApiError as ex:
        return json_error(ex.status, ex.message)
    except web.HTTPException as ex:
        if request.path.startswith("/api/"):
            return json_error(ex.status, ex.reason)
        raise
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("API xatosi: %s %s", request.method, request.path)
        return json_error(500, "Server xatosi, qayta urinib ko'ring.")


@web.middleware
async def auth_mw(request: web.Request, handler):
    if not request.path.startswith("/api/"):
        return await handler(request)
    auth = request.headers.get("Authorization", "")
    user = None
    if auth.startswith("tma "):
        user = check_init_data(auth[4:], request.app[TOKEN_KEY])
    elif request.app[DEV_UID_KEY] and _is_local(request):
        # Brauzerda (Telegram'siz) sinash uchun: faqat `python webapp.py` rejimida va localhost'dan
        user = {"id": request.app[DEV_UID_KEY]}   # ism yo'q — bazadagi haqiqiy ism o'zgarmaydi
    if not user:
        return json_error(401, "Telegram orqali oching")
    request[USER_KEY] = user
    return await handler(request)


@web.middleware
async def headers_mw(request: web.Request, handler):
    resp = await handler(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    # Telegram WebView keshni qattiq ushlaydi — har safar tekshirsin
    resp.headers["Cache-Control"] = "no-store" if request.path.startswith("/api/") else "no-cache"
    return resp


# ---------------- yordamchilar ----------------
def uid_of(request: web.Request) -> int:
    return int(request[USER_KEY]["id"])


async def read_json(request: web.Request) -> dict:
    if (request.content_length or 0) > MAX_JSON:
        raise ApiError(413, "So'rov juda katta")
    try:
        data = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ApiError(400, "JSON noto'g'ri")
    if not isinstance(data, dict):
        raise ApiError(400, "JSON obyekt kutilgan")
    return data


def text_field(data: dict, key: str, max_len: int, required: bool = False, squash: bool = True) -> str:
    v = data.get(key, "")
    if v is None:
        v = ""
    if not isinstance(v, str):
        raise ApiError(400, f"'{key}' matn bo'lishi kerak")
    v = " ".join(v.split()) if squash else v.strip()
    if required and not v:
        raise ApiError(400, f"'{key}' bo'sh")
    if len(v) > max_len:
        raise ApiError(400, f"'{key}' juda uzun (max {max_len})")
    return v


def choice(data: dict, key: str, options: tuple):
    v = data.get(key)
    if v not in options:
        raise ApiError(400, f"'{key}' noto'g'ri")
    return v


def word_id(request: web.Request) -> int:
    try:
        return int(request.match_info["id"])
    except ValueError:
        raise ApiError(400, "id noto'g'ri")


async def user_level(uid: int) -> tuple[float | None, str]:
    """Oxirgi 5 ta baho o'rtachasi → (band, CEFR). Baho bo'lmasa (None, "B1")."""
    scores = [h["score"] for h in await db.score_history(uid, 20) if h["score"] is not None][-5:]
    band = round(sum(scores) / len(scores) * 2) / 2 if scores else None
    return band, ai.cefr_from_band(band)


def is_admin(request: web.Request) -> bool:
    return uid_of(request) in ai.S.admin_ids


# ---------------- API: profil va so'zlar ----------------
routes = web.RouteTableDef()


@routes.get("/api/me")
async def api_me(request: web.Request):
    u = request[USER_KEY]
    uid = int(u["id"])
    await db.touch_user(uid, u.get("username"), u.get("first_name"))
    p = await db.get_profile(uid)
    band, cefr = await user_level(uid)
    return web.json_response({
        "user": {"id": uid, "first_name": p["first_name"] or "", "username": p["username"],
                 "photo_url": u.get("photo_url")},
        "target": p["target"],
        "level": {"band": band, "cefr": cefr},
        "is_admin": uid in ai.S.admin_ids,
        "live_seconds_left": ai.live.seconds_left_today(uid),
        "summary": await db.summary(uid),
        "history": await db.score_history(uid),
    })


@routes.put("/api/me/target")
async def api_target(request: web.Request):
    data = await read_json(request)
    t = data.get("target")
    if t is not None:
        if isinstance(t, bool) or not isinstance(t, (int, float)) or not (4 <= t <= 9) or (t * 2) % 1:
            raise ApiError(400, "Maqsad 4.0 dan 9.0 gacha, 0.5 qadam bilan")
        t = float(t)
    await db.set_target(uid_of(request), t)
    return web.json_response({"target": t})


@routes.get("/api/words")
async def api_words(request: web.Request):
    return web.json_response({"words": await db.list_words(uid_of(request))})


def _word_from(data: dict) -> dict:
    return {"word": text_field(data, "word", 60, required=True),
            "uz": text_field(data, "uz", 120, required=True),
            "pos": text_field(data, "pos", 20),
            "example": text_field(data, "example", 300)}


@routes.post("/api/words")
async def api_add_word(request: web.Request):
    w = await db.add_word(uid_of(request), **_word_from(await read_json(request)))
    if not w:
        raise ApiError(409, "Bu so'z allaqachon saqlangan")
    return web.json_response({"word": w}, status=201)


@routes.post("/api/words/bulk")
async def api_words_bulk(request: web.Request):
    data = await read_json(request)
    items = data.get("words")
    if not isinstance(items, list) or not 1 <= len(items) <= 30:
        raise ApiError(400, "'words' 1–30 ta bo'lishi kerak")
    words = [_word_from(w) for w in items if isinstance(w, dict)]
    total = await db.save_words(uid_of(request), words)
    return web.json_response({"total": total})


@routes.post("/api/words/{id}/review")
async def api_review(request: web.Request):
    data = await read_json(request)
    known = data.get("known")
    if not isinstance(known, bool):
        raise ApiError(400, "'known' true/false bo'lishi kerak")
    if not await db.review_word(uid_of(request), word_id(request), known):
        raise ApiError(404, "So'z topilmadi")
    return web.json_response({"ok": True})


@routes.delete("/api/words/{id}")
async def api_delete(request: web.Request):
    if not await db.delete_word(uid_of(request), word_id(request)):
        raise ApiError(404, "So'z topilmadi")
    return web.json_response({"ok": True})


# ---------------- API: AI bo'limlari ----------------
@routes.post("/api/tutor")
@ai_route
async def api_tutor(request: web.Request):
    data = await read_json(request)
    msgs = data.get("messages")
    if not isinstance(msgs, list) or not msgs:
        raise ApiError(400, "'messages' bo'sh")
    history = []
    for m in msgs[-16:]:
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant"):
            raise ApiError(400, "Xabar formati noto'g'ri")
        history.append({"role": m["role"], "content": text_field(m, "content", 4000, required=True, squash=False)})
    while history and history[0]["role"] != "user":
        history.pop(0)
    if not history or history[-1]["role"] != "user":
        raise ApiError(400, "Oxirgi xabar foydalanuvchiniki bo'lishi kerak")
    _, cefr = await user_level(uid_of(request))
    return web.json_response({"reply": await ai.tutor(history, cefr)})


@routes.post("/api/speaking/question")
@ai_route
async def api_sp_question(request: web.Request):
    part = choice(await read_json(request), "part", (1, 2, 3))
    return web.json_response(await ai.speaking_question(part))


@routes.post("/api/speaking/evaluate")
@ai_route
async def api_sp_eval(request: web.Request):
    data = await read_json(request)
    part = choice(data, "part", (1, 2, 3))
    topic = text_field(data, "topic", 300, required=True)
    items = data.get("items") or []
    if not isinstance(items, list) or len(items) > 8 or not all(isinstance(i, str) and len(i) < 400 for i in items):
        raise ApiError(400, "'items' noto'g'ri")
    answer = text_field(data, "answer", 6000, required=True, squash=False)
    if len(answer.split()) < 12:
        raise ApiError(400, "Javob juda qisqa. Kamida 2–3 gap ayting 🙂")
    r = await ai.speaking_eval(part, topic, items, answer)
    await db.add_result(uid_of(request), "Speaking", r["overall"], topic)
    return web.json_response(r)


@routes.post("/api/writing/task")
@ai_route
async def api_wr_task(request: web.Request):
    task = choice(await read_json(request), "task", (1, 2))
    return web.json_response(await ai.writing_task(task))


@routes.post("/api/writing/evaluate")
@ai_route
async def api_wr_eval(request: web.Request):
    data = await read_json(request)
    task = choice(data, "task", (1, 2))
    prompt = text_field(data, "prompt", 3000, squash=False) or "(not provided — infer from essay)"
    essay = text_field(data, "essay", 15000, required=True, squash=False)
    if len(essay.split()) < 50:
        raise ApiError(400, "Insho juda qisqa (kamida 50 so'z).")
    r = await ai.writing_eval(task, prompt, essay)
    await db.add_result(uid_of(request), f"Writing T{task}", r["overall"], prompt)
    return web.json_response(r)


@routes.post("/api/reading/test")
@ai_route
async def api_rd_test(request: web.Request):
    level = choice(await read_json(request), "level", ("5.5", "6.5", "7.5"))
    return web.json_response(await ai.reading_test(level))


@routes.post("/api/reading/result")
async def api_rd_result(request: web.Request):
    data = await read_json(request)
    title = text_field(data, "title", 200, required=True)
    correct, total = data.get("correct"), data.get("total")
    if not all(isinstance(x, int) and not isinstance(x, bool) for x in (correct, total)) or not 0 <= correct <= total <= 20:
        raise ApiError(400, "Natija noto'g'ri")
    await db.add_result(uid_of(request), "Reading", None, title, correct=correct, total=total)
    return web.json_response({"ok": True})


@routes.post("/api/vocab")
@ai_route
async def api_vocab(request: web.Request):
    topic = text_field(await read_json(request), "topic", 60, required=True)
    _, cefr = await user_level(uid_of(request))
    return web.json_response({"topic": topic, "words": await ai.vocab(topic, cefr)})


@routes.post("/api/plan")
@ai_route
async def api_plan(request: web.Request):
    data = await read_json(request)
    parts = [text_field(data, k, 60) for k in ("current", "target", "date", "hours", "weak")]
    if not any(parts):
        raise ApiError(400, "Ma'lumotlarni to'ldiring")
    text = ", ".join(p or "-" for p in parts)
    _, cefr = await user_level(uid_of(request))
    return web.json_response({"plan": await ai.study_plan(text, cefr)})


@routes.post("/api/transcribe")
@ai_route
async def api_transcribe(request: web.Request):
    mime = (request.content_type or "").lower()
    if mime not in ("audio/wav", "audio/x-wav", "audio/ogg", "audio/mpeg", "audio/mp4", "audio/aac", "audio/webm"):
        raise ApiError(415, "Audio formati qo'llanmaydi")
    if (request.content_length or 0) > MAX_AUDIO:
        raise ApiError(413, "Yozuv juda uzun (2 daqiqagacha)")
    audio = await request.read()
    if len(audio) < 2000:
        raise ApiError(400, "Yozuv juda qisqa")
    text = await ai.transcribe(audio, "audio/wav" if mime == "audio/x-wav" else mime)
    if not text:
        raise ApiError(422, "Ovozda gap aniqlanmadi, qaytadan urinib ko'ring.")
    return web.json_response({"text": text})


@routes.post("/api/tts")
@ai_route
async def api_tts(request: web.Request):
    text = text_field(await read_json(request), "text", 1500, required=True)
    data = await ai.tts(text)
    if not data:
        raise ApiError(503, "Ovoz hozircha mavjud emas")
    return web.Response(body=data, content_type="audio/mpeg")


# ---------------- API: Gemini Live (jonli Speaking) ----------------
@routes.post("/api/live/token")
@ai_route
async def api_live_token(request: web.Request):
    data = await read_json(request)
    uid = uid_of(request)
    sid = data.get("session_id")
    if sid is not None:                                   # uzilgandan keyin davom ettirish
        if not isinstance(sid, str) or len(sid) > 40:
            raise ApiError(400, "session_id noto'g'ri")
        handle = data.get("resume")
        if handle is not None and (not isinstance(handle, str) or len(handle) > 2000):
            raise ApiError(400, "resume noto'g'ri")
        return web.json_response(await ai.live.create_session(uid, 0, "B1", session_id=sid, resume_handle=handle))
    mode = choice(data, "mode", (0, 1, 2, 3, 4))
    _, cefr = await user_level(uid)
    return web.json_response(await ai.live.create_session(uid, mode, cefr))


@routes.post("/api/live/end")
async def api_live_end(request: web.Request):
    data = await read_json(request)
    sid = text_field(data, "session_id", 40, required=True)
    u = data.get("usage") if isinstance(data.get("usage"), dict) else None
    used = ai.live.end_session(uid_of(request), sid, u)
    return web.json_response({"seconds": round(used), "seconds_left": ai.live.seconds_left_today(uid_of(request))})


@routes.post("/api/speaking/live-eval")
@ai_route
async def api_live_eval(request: web.Request):
    if not (request.content_type or "").startswith("multipart/"):
        raise ApiError(415, "multipart kutilgan")
    form = await request.post()
    try:
        meta = json.loads(form.get("meta") or "{}")
    except (json.JSONDecodeError, TypeError):
        raise ApiError(400, "meta noto'g'ri")
    if not isinstance(meta, dict):
        raise ApiError(400, "meta noto'g'ri")
    mode = choice(meta, "mode", (0, 1, 2, 3, 4))
    raw = meta.get("turns")
    if not isinstance(raw, list) or not raw or len(raw) > 200:
        raise ApiError(400, "Suhbat matni bo'sh")
    turns = []
    for t in raw:
        if not isinstance(t, dict) or t.get("role") not in ("examiner", "student"):
            raise ApiError(400, "Suhbat formati noto'g'ri")
        txt = text_field(t, "text", 3000)
        if txt:
            turns.append({"role": t["role"], "text": txt})
    student_words = sum(len(t["text"].split()) for t in turns if t["role"] == "student")
    if student_words < 25:
        raise ApiError(400, "Baholash uchun juda kam gapirdingiz (kamida 25 so'z). Suhbatni davom ettiring 🙂")
    audio = None
    f = form.get("audio")
    if f is not None and hasattr(f, "file"):
        audio = f.file.read(MAX_AUDIO + 1)
        if len(audio) > MAX_AUDIO or audio[:4] != b"RIFF":
            audio = None                                  # talaffuzsiz baholaymiz
    r = await ai.speaking_eval_live(mode, turns, audio)
    await db.add_result(uid_of(request), "Speaking", r["overall"], "Live: " + ai.live.MODES[mode])
    return web.json_response(r)


# ---------------- API: Listening (Gemini TTS) ----------------
@routes.post("/api/listening/test")
@ai_route
async def api_ls_test(request: web.Request):
    section = choice(await read_json(request), "section", (1, 2, 3, 4))
    return web.json_response(await ai.listening.get_test(uid_of(request), section))


@routes.get("/api/listening/{id}/audio")
async def api_ls_audio(request: web.Request):
    m = await ai.listening.get(request.match_info["id"])
    if not m or not ai.listening.audio_path(m).exists():
        raise ApiError(404, "Audio topilmadi")
    return web.FileResponse(ai.listening.audio_path(m), headers={"Content-Type": "audio/wav"})


@routes.post("/api/listening/result")
async def api_ls_result(request: web.Request):
    data = await read_json(request)
    m = await ai.listening.get(text_field(data, "id", 40, required=True))
    if not m:
        raise ApiError(404, "Test topilmadi")
    correct, total = data.get("correct"), data.get("total")
    if not all(isinstance(x, int) and not isinstance(x, bool) for x in (correct, total)) or not 0 <= correct <= total <= 20:
        raise ApiError(400, "Natija noto'g'ri")
    uid = uid_of(request)
    await ai.listening.mark_seen(uid, m["id"])
    await db.add_result(uid, "Listening", None, m["title"], correct=correct, total=total)
    return web.json_response({"ok": True})


# ---------------- API: AI Teacher ----------------
@routes.post("/api/grammar")
@ai_route
async def api_grammar(request: web.Request):
    topic = text_field(await read_json(request), "topic", 80, required=True)
    _, cefr = await user_level(uid_of(request))
    return web.json_response({"cefr": cefr, **await ai.grammar_lesson(topic, cefr)})


@routes.post("/api/progress/advice")
@ai_route
async def api_advice(request: web.Request):
    uid = uid_of(request)
    band, cefr = await user_level(uid)
    p = await db.get_profile(uid)
    text = await ai.progress_advice(await db.summary(uid), await db.score_history(uid), cefr, p["target"])
    return web.json_response({"advice": text, "cefr": cefr, "band": band})


# ---------------- API: Admin ----------------
@routes.get("/api/admin/usage")
async def api_admin_usage(request: web.Request):
    if not is_admin(request):
        raise ApiError(403, "Faqat administrator uchun")
    rep = await ai.usage.USAGE.report() if ai.usage.USAGE else {}
    return web.json_response(rep)


@routes.get("/")
async def index(request: web.Request):
    return web.FileResponse(STATIC_DIR / "index.html")


# ---------------- ishga tushirish ----------------
def create_app(bot_token: str, dev_uid: int = 0) -> web.Application:
    app = web.Application(middlewares=[headers_mw, errors_mw, auth_mw], client_max_size=MAX_AUDIO + 1024)
    app[TOKEN_KEY] = bot_token
    app[DEV_UID_KEY] = dev_uid
    app[LIMITER_KEY] = Limiter()
    app.add_routes(routes)
    app.router.add_static("/static/", STATIC_DIR)
    return app


async def start(bot_token: str, dev_uid: int = 0) -> web.AppRunner:
    """dev_uid faqat `python webapp.py` (brauzerda sinash) rejimida beriladi; bot bilan doim 0."""
    host = os.getenv("WEBAPP_HOST", "127.0.0.1")
    port = int(os.getenv("WEBAPP_PORT", "8080"))
    runner = web.AppRunner(create_app(bot_token, dev_uid), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, host, port).start()
    log.info("Mini ilova serveri: http://%s:%d%s", host, port, "  (dev rejim)" if dev_uid else "")
    return runner


if __name__ == "__main__":
    # Faqat ilovani brauzerda ko'rish uchun (bot ishga tushmaydi):
    #   python webapp.py            → http://127.0.0.1:8080
    # .env da WEBAPP_DEV_USER=<telegram id> bo'lsa, o'sha foydalanuvchi ma'lumotlari ko'rinadi.
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    logging.basicConfig(level=logging.INFO)
    ai.setup(os.environ["GEMINI_API_KEY"], os.getenv("GEMINI_MODEL"), os.getenv("GEMINI_MODEL_FAST"))

    async def _main():
        await db.init(os.environ["DATABASE_URL"])
        await ai.attach_db(db)
        dev_uid = int(os.getenv("WEBAPP_DEV_USER", "0") or 0)
        if not dev_uid:
            log.warning("WEBAPP_DEV_USER berilmagan — brauzerda 'Telegram orqali oching' chiqadi")
        runner = await start(os.environ["BOT_TOKEN"], dev_uid)
        try:
            await asyncio.Event().wait()
        finally:
            await runner.cleanup()
            await ai.shutdown()
            await db.close()

    try:
        asyncio.run(_main())
    except KeyboardInterrupt:
        pass
