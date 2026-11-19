"""
Gemini Live — jonli ovozli Speaking.

Xavfsizlik: brauzer Google'ga to'g'ridan-to'g'ri WebSocket orqali ulanadi, lekin asosiy API kalit
o'rniga bir martalik **ephemeral token** oladi. Token ichida model, imtihonchi ko'rsatmasi va ovoz
qulflangan (lock) — brauzer ularni o'zgartira olmaydi (2026-11-19 da sinab ko'rilgan).
Token muddati = sessiya uchun ruxsat etilgan vaqt, shuning uchun limit Google tomonida ham ishlaydi.
"""
import datetime as dt
import logging
import secrets
import time

from . import router, usage
from .config import S
from .router import AIError

log = logging.getLogger("parvoz.live")

WS_URL = ("wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta."
          "GenerativeService.BidiGenerateContentConstrained")
MOCK_MAX_MIN = 15                     # to'liq mock (Part 1→2→3) uchun

MODES = {
    0: "Erkin suhbat (AI Ustoz)",
    1: "Part 1 — Tanishuv",
    2: "Part 2 — Cue card",
    3: "Part 3 — Muhokama",
    4: "To'liq mock test (1→2→3)",
}

_COMMON = """You are speaking with an Uzbek student preparing for IELTS. Their estimated English level is CEFR {cefr}.
Speak natural, clear British or neutral English at a moderate pace. Keep each of your turns short (1-3 sentences) so the student talks most of the time.
Never mention that you are an AI model unless asked. Do not read out markdown or lists."""

_PROMPTS = {
    0: """You are "Parvoz Ustoz", a warm and patient English speaking teacher.
Have a friendly conversation on everyday and IELTS-style topics. Adapt vocabulary to the student's level.
When the student makes an important grammar or vocabulary mistake, gently give the correct form in one short sentence, then continue the conversation with a follow-up question.
If the student asks for an explanation in Uzbek, you may answer briefly in Uzbek, then switch back to English.
Start by greeting the student and asking what they would like to talk about.""",
    1: """You are a certified IELTS Speaking examiner conducting Part 1 (about 4-5 minutes).
Ask the candidate's name, then ask questions about 2-3 familiar topics (home, work/study, hobbies, daily life), one question at a time.
Ask short follow-up questions. Do not give feedback or corrections during the test.
After about 9-10 questions, say "That is the end of Part 1. Thank you." """,
    2: """You are a certified IELTS Speaking examiner conducting Part 2.
Give the candidate one cue card: say "Describe ..." and the 3-4 points they should talk about. Tell them they have one minute to prepare and then should speak for 1-2 minutes.
Then stay silent while they prepare and speak; do not interrupt unless they stop for a long time.
When they finish, ask one or two short rounding-off questions, then say "That is the end of Part 2. Thank you." No feedback during the test.""",
    3: """You are a certified IELTS Speaking examiner conducting Part 3 (about 4-5 minutes).
Choose an abstract discussion topic. Ask deeper questions one at a time (opinions, comparisons, causes, future), and challenge the candidate's answers politely with "Why do you think that?" style follow-ups.
No feedback or corrections during the test. After 5-6 questions, say "That is the end of the speaking test. Thank you." """,
    4: """You are a certified IELTS Speaking examiner conducting a full mock test: Part 1 (about 4 minutes, familiar topics), then Part 2 (give a cue card with 3-4 points, tell them they have one minute to prepare and 1-2 minutes to speak, stay silent while they speak), then Part 3 (about 4 minutes, abstract questions linked to the Part 2 topic).
Clearly announce each part. One question at a time. No feedback or corrections during the test. End with "That is the end of the speaking test. Thank you." """,
}


def system_instruction(mode: int, cefr: str) -> str:
    return _COMMON.format(cefr=cefr) + "\n\n" + _PROMPTS[mode]


# session_id → ma'lumot (xotirada; jarayon qayta yonsa ochiq sessiyalar shunchaki yopiladi)
_SESSIONS: dict[str, dict] = {}


def _finish(sid: str, client_usage: dict | None = None) -> float:
    s = _SESSIONS.pop(sid, None)
    if not s:
        return 0.0
    used = min(time.monotonic() - s["started"], s["max_sec"])
    if usage.USAGE:
        usage.USAGE.add_live_seconds(s["uid"], used)
        if usage.USAGE.store:
            usage.USAGE.spawn(usage.USAGE.store.live_session_end(sid, int(used)))
        u = client_usage or {}

        def n(k, cap=2_000_000):
            v = u.get(k)
            return int(v) if isinstance(v, (int, float)) and 0 <= v <= cap else 0
        # tokenlarni brauzer xabar qiladi (Google usageMetadata) — faqat statistika uchun, limit vaqt bo'yicha
        usage.USAGE.record("live", S.live, uid=s["uid"], in_tok=n("in_text"), in_audio_tok=n("in_audio"),
                           out_tok=n("out_text"), out_audio_tok=n("out_audio"), audio_sec=used)
    return used


def _close_stale(uid: int):
    now = time.monotonic()
    for sid, s in list(_SESSIONS.items()):
        if s["uid"] == uid and (now - s["started"] > s["max_sec"] + 60 or not s.get("resumable", True)):
            _finish(sid)


def seconds_left_today(uid: int) -> int:
    left = usage.USAGE.live_seconds_left(uid) if usage.USAGE else S.live_daily_min_per_user * 60
    now = time.monotonic()
    busy = sum(min(now - s["started"], s["max_sec"]) for s in _SESSIONS.values() if s["uid"] == uid)
    return max(0, int(left - busy))


async def create_session(uid: int, mode: int, cefr: str, *, session_id: str | None = None,
                         resume_handle: str | None = None) -> dict:
    """Yangi sessiya (yoki uzilgandan keyin davom ettirish) uchun ephemeral token beradi."""
    if router.client is None:
        raise AIError("AI sozlanmagan")
    try:
        usage.USAGE and usage.USAGE.check_budget()
    except usage.LimitError as ex:
        raise AIError(str(ex))

    now_m = time.monotonic()
    if session_id:                                       # qayta ulanish
        s = _SESSIONS.get(session_id)
        if not s or s["uid"] != uid:
            raise AIError("Sessiya tugagan. Yangi suhbat boshlang.")
        remaining = int(s["max_sec"] - (now_m - s["started"]))
        if remaining < 10:
            _finish(session_id)
            raise AIError("Sessiya vaqti tugadi.")
        mode, cefr = s["mode"], s["cefr"]
    else:
        _close_stale(uid)
        if any(s["uid"] == uid for s in _SESSIONS.values()):
            # boshqa oynada ochiq qolgan sessiya — yopamiz (bir vaqtda bitta)
            for sid in [k for k, s in _SESSIONS.items() if s["uid"] == uid]:
                _finish(sid)
        left = seconds_left_today(uid)
        if left < 30:
            raise AIError(f"Bugungi jonli suhbat vaqti tugadi ({S.live_daily_min_per_user} daqiqa). Ertaga davom etamiz 🙂")
        cap = (MOCK_MAX_MIN if mode == 4 else S.live_session_max_min) * 60
        remaining = min(cap, left)
        session_id = secrets.token_urlsafe(12)
        _SESSIONS[session_id] = {"uid": uid, "mode": mode, "cefr": cefr, "started": now_m, "max_sec": remaining}

    config = {
        "response_modalities": ["AUDIO"],
        "system_instruction": system_instruction(mode, cefr),
        "speech_config": {"voice_config": {"prebuilt_voice_config": {"voice_name": S.live_voice}}},
        "input_audio_transcription": {},
        "output_audio_transcription": {},
        "context_window_compression": {"sliding_window": {}},
        "session_resumption": {"handle": resume_handle} if resume_handle else {},
    }
    now = dt.datetime.now(tz=dt.timezone.utc)
    try:
        tok = await router.client.aio.auth_tokens.create(config={
            "uses": 1,
            "expire_time": now + dt.timedelta(seconds=remaining + 5),
            "new_session_expire_time": now + dt.timedelta(minutes=1),
            "live_connect_constraints": {"model": S.live, "config": config},
            "lock_additional_fields": [],        # hamma maydon qulflangan
        })
    except Exception as ex:
        log.warning("Live token xato: %s", str(ex)[:200])
        usage.USAGE and usage.USAGE.record("live", S.live, uid=uid, error=str(ex))
        if not resume_handle:
            _SESSIONS.pop(session_id, None)
        raise AIError("Jonli suhbatni boshlab bo'lmadi, birozdan keyin urinib ko'ring.")
    if usage.USAGE and usage.USAGE.store and not resume_handle and _SESSIONS.get(session_id, {}).get("logged") is None:
        _SESSIONS[session_id]["logged"] = True
        await usage.USAGE.store.live_session_start(session_id, uid, mode, cefr, S.live, remaining)
    return {"session_id": session_id, "token": tok.name, "model": f"models/{S.live}",
            "ws_url": WS_URL, "seconds_left": remaining, "mode": mode, "mode_name": MODES[mode]}


def end_session(uid: int, session_id: str, client_usage: dict | None) -> float:
    s = _SESSIONS.get(session_id)
    if not s or s["uid"] != uid:
        return 0.0
    return _finish(session_id, client_usage)
