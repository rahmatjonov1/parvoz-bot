"""
AI ishlatilishini hisoblash va limitlar.

* Har bir chaqiruv `ai_usage` jadvaliga yoziladi (fonda, paket bilan — so'rovni sekinlashtirmaydi).
* Limitlarni tez tekshirish uchun bugungi hisoblagichlar xotirada; bot yonganda bazadan tiklanadi.
* Jonli suhbat vaqti `ai_sessions`, yangi Listening soni `listening_materials` jadvalidan hisoblanadi.
* Baza ulanmagan bo'lsa (masalan, alohida skript) — faqat xotirada ishlaydi.

Joriy foydalanuvchi `contextvars` orqali uzatiladi: webapp/bot so'rov boshida `set_user(uid)` qiladi.
"""
import asyncio
import contextvars
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from .config import PRICES, S

log = logging.getLogger("parvoz.usage")

current_user: contextvars.ContextVar[int] = contextvars.ContextVar("ai_user", default=0)


def set_user(uid: int | None):
    current_user.set(int(uid or 0))


class LimitError(RuntimeError):
    """Foydalanuvchiga ko'rsatiladigan limit xabari."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def day_start(t: datetime | None = None) -> datetime:
    # Google bepul limiti Tinch okeani vaqti bilan yangilanadi; biz soddalik uchun UTC kunini olamiz
    t = t or _now()
    return t.replace(hour=0, minute=0, second=0, microsecond=0)


def month_start(t: datetime | None = None) -> datetime:
    return day_start(t).replace(day=1)


def estimate_cost(model: str, in_tok: int = 0, out_tok: int = 0, in_audio_tok: int = 0, out_audio_tok: int = 0) -> float:
    p = PRICES.get(model)
    if not p:
        return 0.0
    usd = (in_tok * p.get("in", 0) + out_tok * p.get("out", 0)
           + in_audio_tok * p.get("in_audio", p.get("in", 0))
           + out_audio_tok * p.get("out_audio", p.get("out", 0)))
    return usd / 1_000_000


def _blank() -> dict:
    return {"req": 0, "text": 0, "live_sec": 0.0, "listening_new": 0, "cost": 0.0}


class Usage:
    MAX_PENDING = 2000

    def __init__(self, legacy_json: Path | None = None):
        self.store = None                    # db moduli (attach() dan keyin)
        self.legacy_json = legacy_json
        self.day = day_start()
        self.month = month_start()
        self.users: dict[int, dict] = {}     # bugungi hisoblagichlar
        self.month_cost = 0.0
        self.pending: list[dict] = []        # bazaga yozilmagan qatorlar
        self._flush_task: asyncio.Task | None = None
        self._bg: set[asyncio.Task] = set()

    # ---------------- baza ----------------
    async def attach(self, store):
        """db.init() dan keyin chaqiriladi: eski JSON'ni import qiladi va hisoblagichlarni tiklaydi."""
        self.store = store
        await store.live_sessions_close_stale()
        await self._import_legacy()
        await self.reload()
        await self.flush()

    async def reload(self):
        self.day, self.month = day_start(), month_start()
        if self.store:
            self.users, self.month_cost = await self.store.usage_counters(self.day, self.month)

    async def _import_legacy(self):
        p = self.legacy_json
        if not p or not p.exists():
            return
        try:
            data = json.loads(p.read_text("utf-8"))
        except (OSError, json.JSONDecodeError) as ex:
            log.warning("%s o'qilmadi: %s", p, ex)
            return
        rows = []
        for day, d in data.get("days", {}).items():
            at = datetime.fromisoformat(day).replace(hour=12, tzinfo=timezone.utc)
            for model, m in d.get("models", {}).items():
                rows.append({"created_at": at, "user_id": 0, "task": "imported", "model": model,
                             "requests": int(m.get("req", 0)), "errors": int(m.get("err", 0)),
                             "in_tokens": int(m.get("in", 0)), "out_tokens": int(m.get("out", 0)),
                             "audio_sec": float(m.get("audio_sec", 0)), "cost_usd": float(m.get("cost", 0)),
                             "error": None})
        await self.store.usage_insert_many(rows)
        p.rename(p.with_suffix(".json.migrated"))
        log.info("usage.json → ai_usage: %d qator ko'chirildi", len(rows))

    def _roll(self):
        if day_start() != self.day:
            self.day, self.users = day_start(), {}
        if month_start() != self.month:
            self.month, self.month_cost = month_start(), 0.0

    def spawn(self, coro):
        """Fon vazifasi (so'rovni kutmasdan bazaga yozish)."""
        try:
            t = asyncio.get_running_loop().create_task(coro)
        except RuntimeError:
            coro.close()
            return
        self._bg.add(t)
        t.add_done_callback(self._bg.discard)

    def _schedule_flush(self):
        if self.store and (self._flush_task is None or self._flush_task.done()):
            try:
                self._flush_task = asyncio.get_running_loop().create_task(self._flush_soon())
            except RuntimeError:
                pass

    async def _flush_soon(self):
        await asyncio.sleep(1)               # 1 soniya ichidagi qatorlar bitta paketda
        await self.flush()

    async def flush(self):
        if not self.store or not self.pending:
            return
        rows, self.pending = self.pending, []
        try:
            await self.store.usage_insert_many(rows)
        except Exception as ex:
            log.warning("ai_usage yozilmadi (%d qator, keyin qayta urinamiz): %s", len(rows), ex)
            self.pending = (rows + self.pending)[-self.MAX_PENDING:]

    async def close(self):
        if self._flush_task and not self._flush_task.done():
            self._flush_task.cancel()
        if self._bg:
            await asyncio.gather(*self._bg, return_exceptions=True)
        await self.flush()

    # ---------------- yozish ----------------
    def _u(self, uid: int) -> dict:
        self._roll()
        return self.users.setdefault(int(uid or 0), _blank())

    def record(self, task: str, model: str, *, in_tok: int = 0, out_tok: int = 0,
               in_audio_tok: int = 0, out_audio_tok: int = 0, audio_sec: float = 0.0,
               error: str | None = None, uid: int | None = None):
        uid = current_user.get() if uid is None else int(uid or 0)
        cost = 0.0 if error else estimate_cost(model, in_tok, out_tok, in_audio_tok, out_audio_tok)
        u = self._u(uid)
        u["req"] += 1
        if task in ("text", "transcribe") and not error:
            u["text"] += 1
        u["cost"] += cost
        self.month_cost += cost
        self.pending.append({"created_at": _now(), "user_id": uid, "task": task, "model": model,
                             "requests": 1, "errors": 1 if error else 0,
                             "in_tokens": in_tok + in_audio_tok, "out_tokens": out_tok + out_audio_tok,
                             "audio_sec": round(audio_sec, 1), "cost_usd": round(cost, 6),
                             "error": error[:500] if error else None})
        if len(self.pending) > self.MAX_PENDING:
            self.pending = self.pending[-self.MAX_PENDING:]
        self._schedule_flush()

    def add_live_seconds(self, uid: int, seconds: float):
        self._u(uid)["live_sec"] += max(0.0, seconds)

    def add_listening_new(self, uid: int):
        self._u(uid)["listening_new"] += 1

    # ---------------- limitlar ----------------
    def user_today(self, uid: int) -> dict:
        self._roll()
        return self.users.get(int(uid or 0), _blank())

    def check_budget(self):
        """Billing yoqilgan bo'lsa va oylik byudjet tugagan bo'lsa — barcha AI so'rovlarini to'xtatadi."""
        self._roll()
        if S.billing_enabled and self.month_cost >= S.monthly_budget_usd:
            raise LimitError("Bu oy uchun AI byudjeti tugadi. Administrator bilan bog'laning.")

    def check(self, kind: str, uid: int | None = None):
        uid = current_user.get() if uid is None else uid
        self.check_budget()
        if not uid:          # tizim/test chaqiruvlari
            return
        u = self.user_today(uid)
        if kind == "text" and u["text"] >= S.text_daily_per_user:
            raise LimitError(f"Bugungi AI limiti tugadi ({S.text_daily_per_user} ta so'rov). Ertaga davom etamiz 🙂")
        if kind == "live" and u["live_sec"] >= S.live_daily_min_per_user * 60:
            raise LimitError(f"Bugungi jonli suhbat vaqti tugadi ({S.live_daily_min_per_user} daqiqa). Ertaga davom etamiz 🙂")
        if kind == "listening_new" and u["listening_new"] >= S.listening_new_daily_per_user:
            raise LimitError("Bugun yangi audio yaratish limiti tugadi — tayyor testlardan foydalaning.")

    def live_seconds_left(self, uid: int) -> int:
        return max(0, int(S.live_daily_min_per_user * 60 - self.user_today(uid)["live_sec"]))

    # ---------------- admin hisobot ----------------
    def _settings(self) -> dict:
        return {"billing_enabled": S.billing_enabled, "monthly_budget_usd": S.monthly_budget_usd,
                "text_daily_per_user": S.text_daily_per_user,
                "live_session_max_min": S.live_session_max_min,
                "live_daily_min_per_user": S.live_daily_min_per_user,
                "listening_new_daily_per_user": S.listening_new_daily_per_user,
                "models": {"teacher": S.teacher, "fallback": S.teacher_fallback,
                           "live": S.live, "tts": S.tts, "tts_fallback": S.tts_fallback}}

    async def report(self, days: int = 30) -> dict:
        await self.flush()                   # oxirgi qatorlar ham hisobotga tushsin
        self._roll()
        base = {"today": self.day.date().isoformat(), "month_cost": round(self.month_cost, 4), "settings": self._settings()}
        if not self.store:
            return {**base, "per_day": [], "month_models": {}, "today_models": {}, "today_users": [], "errors": [],
                    "live_month": {}, "listening_library": {}}
        rep = await self.store.usage_report(self.day, self.month, days)
        base["month_cost"] = round(sum(m["cost"] for m in rep["month_models"].values()), 4)
        return {**base, **rep}


USAGE: Usage | None = None


def init(legacy_json: Path | None = None) -> Usage:
    global USAGE
    USAGE = Usage(legacy_json)
    return USAGE
