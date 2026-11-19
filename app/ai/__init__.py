"""
Parvoz IELTS — AI xizmatlari (Google Gemini).

Tuzilma (har bir model o'z vazifasida):
  config.py     — vazifa → model, limitlar, narxlar (hammasi .env dan boshqariladi)
  router.py     — matnli chaqiruvlar: qayta urinish, zaxira model, kesh, hisob
  teacher.py    — AI Teacher (Flash-Lite): Writing, Reading, Speaking baho, Grammar, Vocab, reja
  live.py       — Gemini Live: jonli ovozli Speaking (ephemeral token)
  tts.py        — Gemini TTS: Listening audio (keshlangan) + gTTS tezkor ovoz
  listening.py  — Listening materiallari (yaratish va qayta ishlatish)
  usage.py      — ishlatilish, xarajat va limitlar

Eski kod uchun moslik: `ai.setup()`, `ai.tutor()`, `ai.tts()`, `ai.TTS_OK`, `ai.MODEL` ... avvalgidek ishlaydi.
"""
import os
from pathlib import Path

from . import config, listening, live, router, tts as _tts, usage
from .config import S, cefr_from_band
from .router import AIError
from .teacher import (ask_json, chat, grammar_lesson, progress_advice, reading_test, speaking_eval,
                      speaking_eval_live, speaking_question, study_plan, transcribe, tutor, vocab,
                      writing_eval, writing_task)
from .usage import LimitError, set_user

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"

TTS_OK = _tts.TTS_OK
MODEL = S.teacher
MODEL_FAST = S.teacher_fallback


def setup(api_key: str, model: str | None = None, model_fast: str | None = None, data_dir: Path | None = None):
    global MODEL, MODEL_FAST
    config.load(model, model_fast)
    MODEL, MODEL_FAST = S.teacher, S.teacher_fallback
    router.init_client(api_key)
    d = data_dir or Path(os.getenv("PARVOZ_DATA_DIR") or DATA)
    usage.init(d / "usage.json")            # eski JSON (bo'lsa) attach_db() da bazaga ko'chiriladi
    _tts.init(d / "audio")
    listening.init(d / "listening")


async def attach_db(store):
    """db.init() dan keyin: ishlatilish/sessiya/listening ma'lumotlari PostgreSQL'da saqlanadi."""
    await usage.USAGE.attach(store)
    await listening.import_legacy()


async def tts(text: str) -> bytes | None:
    """Tezkor ovoz (gTTS, MP3) — bot va "Tinglash" tugmasi uchun."""
    return await _tts.quick(text)


async def shutdown():
    """Bazaga yozilmagan ishlatilish qatorlarini saqlaydi."""
    if usage.USAGE:
        await usage.USAGE.close()
