"""
Barcha AI sozlamalari bitta joyda: qaysi vazifaga qaysi model, limitlar, narxlar.

Model yoki limitni o'zgartirish uchun kodni emas, `.env` ni o'zgartiring.
Qiymatlar `load()` chaqirilganda o'qiladi (bot.py .env ni import'dan keyin yuklaydi).
"""
import os
from dataclasses import dataclass, field


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "") or default)
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, "") or default)
    except ValueError:
        return default


@dataclass
class Settings:
    # ---- vazifa → model (Google rasmiy katalogida tekshirilgan ID'lar, 2026-11-19) ----
    teacher: str = "gemini-3.5-flash-lite"            # Writing, Reading, Grammar, Vocab, AI Ustoz
    teacher_fallback: str = "gemini-3.1-flash-lite"   # asosiy model band/limitda bo'lsa
    live: str = "gemini-3.8-live"                     # jonli ovozli Speaking (WebSocket)
    tts: str = "gemini-3.8-flash-lite-tts"            # Listening audio
    tts_fallback: str = "gemini-3.8-flash-tts"        # Flash-Lite TTS osilib qolsa/limitda bo'lsa (ham Free tier)
    live_voice: str = "Kore"

    # ---- limitlar (har bir foydalanuvchiga) ----
    text_daily_per_user: int = 150         # matnli AI so'rovlar / kun
    live_session_max_min: int = 10         # bitta jonli suhbat
    live_daily_min_per_user: int = 30      # jonli suhbat daqiqalari / kun
    listening_new_daily_per_user: int = 4  # YANGI listening audio yaratish / kun (tayyorlari cheksiz)

    # ---- xarajat nazorati ----
    billing_enabled: bool = False          # Google AI Studio'da billing yoqilganmi
    monthly_budget_usd: float = 0.0        # billing yoqilganda: shu summaga yetsa AI to'xtaydi (0 = cheksiz emas, to'xtaydi)

    admin_ids: set[int] = field(default_factory=set)


# 1M token uchun USD (rasmiy narxlar sahifasi, 2026-11-19). Faqat taxminiy hisob uchun:
# billing o'chiq bo'lsa (Free tier) haqiqiy to'lov 0 — bu "pullik tarifda qancha bo'lardi" ko'rsatkichi.
PRICES = {
    "gemini-3.5-flash-lite":     {"in": 0.30, "out": 2.50},
    "gemini-3.1-flash-lite":     {"in": 0.25, "out": 1.50, "in_audio": 0.50},
    "gemini-3.8-live":           {"in": 0.75, "out": 4.50, "in_audio": 3.00, "out_audio": 12.00},
    "gemini-3.8-flash-lite-tts": {"in": 0.50, "out_audio": 6.00},
    "gemini-3.8-flash-tts":      {"in": 0.50, "out_audio": 9.00},
}

S = Settings()


def load(model: str | None = None, model_fast: str | None = None) -> Settings:
    """`.env` dan o'qiydi. Eski GEMINI_MODEL / GEMINI_MODEL_FAST ham qo'llanadi."""
    S.teacher = model or os.getenv("GEMINI_MODEL") or S.teacher
    S.teacher_fallback = model_fast or os.getenv("GEMINI_MODEL_FAST") or S.teacher_fallback
    S.live = os.getenv("GEMINI_LIVE_MODEL") or S.live
    S.tts = os.getenv("GEMINI_TTS_MODEL") or S.tts
    S.tts_fallback = os.getenv("GEMINI_TTS_FALLBACK") or S.tts_fallback
    S.live_voice = os.getenv("GEMINI_LIVE_VOICE") or S.live_voice
    S.text_daily_per_user = _int("AI_TEXT_DAILY_PER_USER", S.text_daily_per_user)
    S.live_session_max_min = _int("LIVE_SESSION_MAX_MIN", S.live_session_max_min)
    S.live_daily_min_per_user = _int("LIVE_DAILY_MIN_PER_USER", S.live_daily_min_per_user)
    S.listening_new_daily_per_user = _int("LISTENING_NEW_DAILY_PER_USER", S.listening_new_daily_per_user)
    S.billing_enabled = os.getenv("GEMINI_BILLING_ENABLED", "false").strip().lower() in ("1", "true", "yes")
    S.monthly_budget_usd = _float("AI_MONTHLY_BUDGET_USD", S.monthly_budget_usd)
    S.admin_ids = {int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x.isdigit()}
    return S


def cefr_from_band(band: float | None) -> str:
    """IELTS band → taxminiy CEFR daraja (Cambridge jadvali bo'yicha)."""
    if band is None:
        return "B1"
    if band < 4:
        return "A2"
    if band < 5.5:
        return "B1"
    if band < 7:
        return "B2"
    if band < 8.5:
        return "C1"
    return "C2"
