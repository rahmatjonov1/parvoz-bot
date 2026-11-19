"""
IELTS Listening: AI ssenariy + savollar yozadi (Flash-Lite), TTS ovozlashtiradi.

Tejamkorlik: har bir yaratilgan material bazada (`listening_materials`), audio `data/audio/` da
saqlanadi va boshqa o'quvchilarga ham beriladi. Yangi material faqat o'quvchi shu bo'limdagi barcha
tayyor testlarni ishlab bo'lgandan keyin yaratiladi (kunlik limit bilan).
Eski `data/listening/*.json` fayllar birinchi ishga tushishda bazaga ko'chiriladi.
"""
import asyncio
import json
import logging
import random
import re
import secrets
import time
from pathlib import Path

from . import tts, usage
from .router import AIError
from .teacher import ask_json, clean_questions

log = logging.getLogger("parvoz.listening")

LIB: Path | None = None
_lock = asyncio.Lock()

SECTIONS = {
    1: ("Section 1 — Kundalik suhbat", "a conversation between TWO people in an everyday social context (e.g. booking, enquiry, registration), with names, numbers, dates, prices and addresses"),
    2: ("Section 2 — Monolog", "a MONOLOGUE by ONE speaker in an everyday social context (e.g. a tour guide, radio announcement, facility introduction)"),
    3: ("Section 3 — Akademik muhokama", "a conversation between TWO or THREE people in an educational context (e.g. students and a tutor discussing an assignment)"),
    4: ("Section 4 — Ma'ruza", "an academic LECTURE by ONE speaker on a university subject"),
}
ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,40}$")


def init(lib_dir: Path):
    """lib_dir — eski JSON fayllar papkasi (faqat import uchun)."""
    global LIB
    LIB = lib_dir


def _store():
    s = usage.USAGE.store if usage.USAGE else None
    if s is None:
        raise AIError("Listening uchun baza ulanmagan")
    return s


async def import_legacy():
    """data/listening/*.json → listening_materials, seen.json → listening_seen (bir marta)."""
    if not LIB or not LIB.exists():
        return
    store, n = _store(), 0
    for p in sorted(LIB.glob("*.json")):
        if p.name == "seen.json":
            continue
        try:
            await store.listening_insert(json.loads(p.read_text("utf-8")))
            p.rename(p.with_suffix(".json.migrated"))
            n += 1
        except (OSError, json.JSONDecodeError, KeyError) as ex:
            log.warning("%s ko'chirilmadi: %s", p.name, ex)
    seen = LIB / "seen.json"
    if seen.exists():
        try:
            for uid, ids in json.loads(seen.read_text("utf-8")).items():
                for mid in ids:
                    if await store.listening_get(mid):
                        await store.listening_mark_seen(int(uid), mid)
            seen.rename(seen.with_suffix(".json.migrated"))
        except (OSError, json.JSONDecodeError, ValueError) as ex:
            log.warning("seen.json ko'chirilmadi: %s", ex)
    if n:
        log.info("Listening: %d ta material bazaga ko'chirildi", n)


async def mark_seen(uid: int, mid: str):
    await _store().listening_mark_seen(uid, mid)


def _has_audio(m: dict) -> bool:
    return audio_path(m).exists()


async def get(mid: str) -> dict | None:
    if not ID_RE.match(mid or ""):
        return None
    return await _store().listening_get(mid)


def audio_path(m: dict) -> Path:
    return tts.AUDIO_DIR / m["audio"]


def public(m: dict, reused: bool) -> dict:
    return {"id": m["id"], "section": m["section"], "section_name": SECTIONS[m["section"]][0],
            "title": m["title"], "context_uz": m.get("context_uz", ""), "seconds": m.get("seconds"),
            "questions": m["questions"], "transcript": m["turns"], "reused": reused}


async def _generate(section: int, uid: int = 0) -> dict:
    name, kind = SECTIONS[section]
    multi = section in (1, 3)
    d = await ask_json(f"""Write an original IELTS Listening {name.split(" — ")[0]} recording script: {kind}.
Length 260-380 words in total. Natural spoken English (fillers like "right", "let me see" are fine), but clear.
{"Give each speaker a first name and a gender. Speakers take turns." if multi else "One speaker only."}
Then write 6 multiple-choice questions (A-D, 4 options each) that can be answered ONLY by listening; follow the order of the recording; include details like names, numbers or reasons.
JSON: {{"title":"short title","context_uz":"1 sentence in Uzbek: who is talking and where",
"speakers":[{{"name":string,"gender":"female"|"male"}}],
"turns":[{{"speaker":"name","text":"what they say"}}],
"questions":[{{"q":string,"options":[4 strings],"answer":index,"explain_uz":"short Uzbek explanation quoting the key phrase"}}]}}""",
                       max_tokens=3500, temperature=0.9)
    speakers = [s for s in d.get("speakers", []) if isinstance(s, dict) and s.get("name")][:3]
    names = {s["name"] for s in speakers}
    turns = [{"speaker": str(t["speaker"]), "text": " ".join(str(t["text"]).split())}
             for t in d.get("turns", []) if isinstance(t, dict) and t.get("speaker") in names and t.get("text")]
    qs = clean_questions(d.get("questions"))
    words = sum(len(t["text"].split()) for t in turns)
    if not speakers or len(turns) < (4 if multi else 1) or not 150 <= words <= 700 or len(qs) < 4:
        log.warning("Listening JSON tekshiruvdan o'tmadi: S%d speakers=%d turns=%d/%d words=%d questions=%d",
                     section, len(speakers), len(turns), len(d.get("turns") or []), words, len(qs))
        raise AIError("AI Listening materialini to'liq tuza olmadi, qayta urinib ko'ring.")

    f, m = list(tts.VOICES_F), list(tts.VOICES_M)
    random.shuffle(f)
    random.shuffle(m)
    voices = {s["name"]: (f if s.get("gender") == "female" else m).pop(0) for s in speakers}
    path = await tts.dialogue(turns, voices)

    mid = secrets.token_urlsafe(9)
    mat = {"id": mid, "section": section, "title": str(d.get("title") or name), "context_uz": str(d.get("context_uz", "")),
           "speakers": speakers, "voices": voices, "turns": turns, "questions": qs[:6],
           "audio": path.name, "seconds": round(tts.wav_seconds(path.read_bytes())), "created": int(time.time()),
           "created_by": uid}
    await _store().listening_insert(mat)
    log.info("Yangi Listening material: %s (S%d, %ss)", mid, section, mat["seconds"])
    return mat


async def get_test(uid: int, section: int) -> dict:
    """Avval o'quvchi hali ishlamagan tayyor materialni beradi (API chaqiruvisiz)."""
    store = _store()
    ready = [m for m in await store.listening_list(section, unseen_by=uid) if _has_audio(m)]
    if ready:
        return public(random.choice(ready), True)
    try:
        usage.USAGE and usage.USAGE.check("listening_new", uid)
    except usage.LimitError as ex:
        done = [m for m in await store.listening_list(section) if _has_audio(m)]
        if done:                                   # limit tugagan — eskisini qayta beramiz
            return public(random.choice(done), True)
        raise AIError(str(ex))
    async with _lock:                              # bir vaqtda bitta generatsiya (bepul limitni asrash)
        try:
            mat = await _generate(section, uid)
        except AIError as ex:
            if "to'liq tuza olmadi" not in str(ex):
                raise
            log.info("Listening JSON to'liq emas — bir marta qayta urinamiz")
            mat = await _generate(section, uid)
    usage.USAGE and usage.USAGE.add_listening_new(uid)
    return public(mat, False)
