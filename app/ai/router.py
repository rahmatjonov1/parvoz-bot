"""
AI router: vazifa → model, qayta urinish, zaxira model, ishlatilishni hisoblash, kesh.

Barcha matnli Gemini chaqiruvlari shu yerdan o'tadi.
"""
import asyncio
import hashlib
import json
import logging
import time

from google import genai
from google.genai import types

from . import usage
from .config import S

log = logging.getLogger("parvoz.ai")

client: genai.Client | None = None


class AIError(RuntimeError):
    """Foydalanuvchiga ko'rsatsa bo'ladigan xato (o'zbekcha matn)."""


def init_client(api_key: str):
    global client
    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(api_version="v1beta"))


def _record_ok(task: str, model: str, r):
    um = getattr(r, "usage_metadata", None)
    if not um or not usage.USAGE:
        return
    in_audio = sum((d.token_count or 0) for d in (um.prompt_tokens_details or [])
                   if str(getattr(d, "modality", "")).upper().endswith("AUDIO"))
    in_total = um.prompt_token_count or 0
    out = (um.candidates_token_count or 0) + (um.thoughts_token_count or 0)
    usage.USAGE.record(task, model, in_tok=in_total - in_audio, in_audio_tok=in_audio, out_tok=out)


async def generate(contents, config, *, task: str = "text", primary: bool = True):
    """Gemini chaqiruvi. Band (500/503) bo'lsa qisqa pauza bilan qayta urinadi,
    keyin zaxira modelga o'tadi. Limit (429) yoki model yo'q (404) bo'lsa darhol zaxiraga."""
    if client is None:
        raise AIError("AI sozlanmagan")
    try:
        usage.USAGE and usage.USAGE.check("text")
    except usage.LimitError as ex:
        raise AIError(str(ex))
    first, second = (S.teacher, S.teacher_fallback) if primary else (S.teacher_fallback, S.teacher)
    plan = [(first, 0), (first, 1.5)]
    if second != first:
        plan += [(second, 0), (second, 3)]
    last, skip = "", set()
    for m, delay in plan:
        if m in skip:
            continue
        if delay:
            await asyncio.sleep(delay)
        try:
            r = await asyncio.wait_for(client.aio.models.generate_content(model=m, contents=contents, config=config), 90)
            _record_ok(task, m, r)
            return r
        except asyncio.TimeoutError:
            last = "DEADLINE: 90s javob kelmadi"
        except Exception as ex:
            last = str(ex)
        log.warning("Gemini xato (%s): %s", m, last[:200])
        usage.USAGE and usage.USAGE.record(task, m, error=last)
        if any(c in last for c in ("429", "RESOURCE_EXHAUSTED", "404", "NOT_FOUND")):
            skip.add(m)          # limit yoki model yo'q — shu modelni qayta urinishning foydasi yo'q
            continue
        if not any(c in last for c in ("500", "503", "UNAVAILABLE", "INTERNAL", "DEADLINE")):
            raise AIError("AI so'rovni bajara olmadi, qayta urinib ko'ring.")
    if "429" in last or "RESOURCE_EXHAUSTED" in last:
        raise AIError("Bepul limit tugadi, birozdan keyin qayta urinib ko'ring.")
    raise AIError("AI hozir band, bir daqiqadan keyin qayta urinib ko'ring.")


# ---------------- kesh (bir xil so'rovga qayta pul/limit sarflamaslik) ----------------
_cache: dict[str, tuple[float, object]] = {}
_CACHE_MAX = 500


def cache_key(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:32]


async def cached(key: str, ttl: int, make):
    """make() natijasini `ttl` soniya xotirada saqlaydi. Xato natijalar keshlanmaydi."""
    hit = _cache.get(key)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    value = await make()
    if len(_cache) >= _CACHE_MAX:
        for k in sorted(_cache, key=lambda k: _cache[k][0])[: _CACHE_MAX // 5]:
            _cache.pop(k, None)
    _cache[key] = (time.monotonic() + ttl, value)
    return value
