"""
Matn → ovoz.

* `speak()` / `dialogue()` — Gemini TTS (Flash-Lite TTS). Listening materiallari uchun: bir marta
  yaratiladi, `data/audio/` da saqlanadi va keyin qayta ishlatiladi (takroriy chaqiruv yo'q).
  Bitta so'rovda ko'pi bilan 2 ta gapiruvchi — ko'proq bo'lsa dialog bo'laklarga bo'linadi.
* `quick()` — gTTS (bepul, limitsiz). Botdagi "savolni ovozda eshitish" kabi tezkor ishlar uchun.
"""
import asyncio
import base64
import hashlib
import io
import json
import logging
import re
import time
import wave
from pathlib import Path

from . import router, usage
from .config import S
from .router import AIError

log = logging.getLogger("parvoz.tts")

AUDIO_DIR: Path | None = None
RATE = 24000            # Gemini TTS: 24 kHz, 16-bit, mono
_down: dict[str, float] = {}   # model → shu vaqtgacha ishlatilmaydi (osilib qolgan)

VOICES_F = ["Kore", "Aoede", "Leda", "Despina", "Callirrhoe"]
VOICES_M = ["Puck", "Charon", "Orus", "Fenrir", "Iapetus"]

try:
    from gtts import gTTS
    TTS_OK = True
except ImportError:
    TTS_OK = False


def init(audio_dir: Path):
    global AUDIO_DIR
    AUDIO_DIR = audio_dir
    audio_dir.mkdir(parents=True, exist_ok=True)


# ---------------- gTTS (tezkor, bepul) ----------------
async def quick(text: str) -> bytes | None:
    """Inglizcha matn → MP3 (gTTS). O'rnatilmagan bo'lsa None."""
    if not TTS_OK:
        return None

    def _make():
        buf = io.BytesIO()
        gTTS(text[:1500], lang="en").write_to_fp(buf)
        return buf.getvalue()
    try:
        return await asyncio.to_thread(_make)
    except Exception as ex:
        log.warning("gTTS xato: %s", ex)
        return None


# ---------------- WAV yordamchilari ----------------
def _pcm_of(wav_bytes: bytes) -> bytes:
    with wave.open(io.BytesIO(wav_bytes)) as w:
        if w.getframerate() != RATE or w.getsampwidth() != 2 or w.getnchannels() != 1:
            raise AIError("TTS kutilmagan audio formatini qaytardi")
        return w.readframes(w.getnframes())


def _wav_of(pcm: bytes) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)
    return buf.getvalue()


def wav_seconds(wav_bytes: bytes) -> float:
    with wave.open(io.BytesIO(wav_bytes)) as w:
        return w.getnframes() / w.getframerate()


# ---------------- Gemini TTS ----------------
async def _call(content: list[dict], speech_config) -> bytes:
    """Bitta TTS so'rovi → PCM bayt. Ishlatilish hisoblanadi."""
    if router.client is None:
        raise AIError("AI sozlanmagan")
    plan = [m for m in dict.fromkeys([S.tts, S.tts_fallback]) if _down.get(m, 0) < time.monotonic()]
    plan = plan or [S.tts_fallback]
    r, last = None, ""
    for i, model in enumerate(plan):
        try:
            r = await asyncio.wait_for(router.client.aio.interactions.create(
                model=model, input=[{"type": "user_input", "content": content}],
                response_format={"type": "audio"}, generation_config={"speech_config": speech_config}),
                40 if i < len(plan) - 1 else 75)
            break
        except Exception as ex:
            last = "DEADLINE: javob kelmadi" if isinstance(ex, asyncio.TimeoutError) else str(ex)
            log.warning("TTS xato (%s): %s", model, last[:200])
            usage.USAGE and usage.USAGE.record("tts", model, error=last)
            if "400" in last and "INVALID" in last.upper():
                break                            # so'rov xato — boshqa model ham rad etadi
            # osilib qolgan / limitdagi / band modelni 10 daqiqa chetlab o'tamiz
            _down[model] = time.monotonic() + 600
    if r is None:
        if "429" in last or "RESOURCE_EXHAUSTED" in last:
            raise AIError("Ovoz yaratish limiti tugadi, keyinroq urinib ko'ring.")
        raise AIError("Ovoz yaratib bo'lmadi, qayta urinib ko'ring.")
    pcm = _pcm_of(base64.b64decode(r.output_audio.data))
    u = getattr(r, "usage", None)
    if usage.USAGE:
        usage.USAGE.record("tts", model, in_tok=getattr(u, "total_input_tokens", 0) or 0,
                           out_audio_tok=getattr(u, "total_output_tokens", 0) or 0, audio_sec=len(pcm) / (RATE * 2))
    return pcm


def _cache_path(kind: str, payload) -> Path:
    h = hashlib.sha256(json.dumps([kind, S.tts, payload], ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:32]
    return AUDIO_DIR / f"{h}.wav"


async def speak(text: str, voice: str = "Kore", style: str | None = None) -> Path:
    """Bitta ovoz. Natija fayl yo'li (keshlangan)."""
    path = _cache_path("one", [text, voice, style])
    if path.exists():
        return path
    item = {"type": "text", "text": text}
    if style:
        item["annotations"] = [{"type": "speech_metadata", "style": style}]
    pcm = await _call([item], [{"voice": voice}])
    path.write_bytes(_wav_of(pcm))
    return path


CHUNK_WORDS = 120          # bitta TTS so'roviga ~45 s audio — tez va ishonchli


def _split_long(t: dict) -> list[dict]:
    """Juda uzun replikani (monolog, ma'ruza) gaplar bo'yicha bo'laklarga ajratadi."""
    words = t["text"].split()
    if len(words) <= CHUNK_WORDS:
        return [t]
    parts, cur = [], []
    for s in re.split(r"(?<=[.!?])\s+", t["text"]):
        if cur and len(" ".join(cur + [s]).split()) > CHUNK_WORDS:
            parts.append(" ".join(cur))
            cur = []
        cur.append(s)
    if cur:
        parts.append(" ".join(cur))
    return [{"speaker": t["speaker"], "text": p} for p in parts]


def _chunks(turns: list[dict]) -> list[list[dict]]:
    """Replikalarni bo'laklarga ajratadi: har birida ko'pi bilan 2 gapiruvchi va ~120 so'z."""
    out, cur, who, n = [], [], set(), 0
    for t in (x for turn in turns for x in _split_long(turn)):
        w = len(t["text"].split())
        if cur and ((t["speaker"] not in who and len(who) == 2) or n + w > CHUNK_WORDS):
            out.append(cur)
            cur, who, n = [], set(), 0
        cur.append(t)
        who.add(t["speaker"])
        n += w
    if cur:
        out.append(cur)
    return out


async def dialogue(turns: list[dict], voices: dict[str, str]) -> Path:
    """turns: [{"speaker": "Anna", "text": "..."}], voices: {"Anna": "Kore", ...}.
    Bir nechta gapiruvchi bo'lsa ham bitta WAV fayl qaytaradi (keshlangan)."""
    path = _cache_path("dlg", [turns, voices])
    if path.exists():
        return path
    pause = bytes(int(RATE * 0.6) * 2)          # bo'laklar orasida 0.6 s jimlik
    pcm = bytearray()
    for part in _chunks(turns):
        speakers = list(dict.fromkeys(t["speaker"] for t in part))
        content = [{"type": "text", "text": t["text"],
                    "annotations": [{"type": "speech_metadata", "speaker": t["speaker"]}]} for t in part]
        if len(speakers) == 1:
            cfg = [{"voice": voices[speakers[0]]}]
            content = [{"type": "text", "text": " ".join(t["text"] for t in part)}]
        else:
            cfg = {"speakers": [{"speaker": s, "voice": voices[s]} for s in speakers]}
        if pcm:
            pcm += pause
        pcm += await _call(content, cfg)
    path.write_bytes(_wav_of(bytes(pcm)))
    return path
