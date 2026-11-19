"""
AI ishlatilishini hisoblash va limitlar.

Har bir chaqiruv: foydalanuvchi, model, tokenlar, audio soniyalar, xato — kun bo'yicha yig'iladi.
Hozircha `data/usage.json` da saqlanadi (bazaga ko'chirish 7-bosqichda, ruxsat bilan).

Joriy foydalanuvchi `contextvars` orqali uzatiladi: webapp/bot so'rov boshida `set_user(uid)` qiladi,
shuning uchun AI funksiyalariga uid parametrini qo'shish shart emas.
"""
import contextvars
import json
import logging
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from .config import PRICES, S

log = logging.getLogger("parvoz.usage")

current_user: contextvars.ContextVar[int] = contextvars.ContextVar("ai_user", default=0)


def set_user(uid: int | None):
    current_user.set(int(uid or 0))


class LimitError(RuntimeError):
    """Foydalanuvchiga ko'rsatiladigan limit xabari."""


def _today() -> str:
    # Google bepul limiti Tinch okeani vaqti bilan yangilanadi; biz soddalik uchun UTC kunini olamiz
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def estimate_cost(model: str, in_tok: int = 0, out_tok: int = 0, in_audio_tok: int = 0, out_audio_tok: int = 0) -> float:
    p = PRICES.get(model)
    if not p:
        return 0.0
    usd = (in_tok * p.get("in", 0) + out_tok * p.get("out", 0)
           + in_audio_tok * p.get("in_audio", p.get("in", 0))
           + out_audio_tok * p.get("out_audio", p.get("out", 0)))
    return usd / 1_000_000


class Usage:
    KEEP_DAYS = 62

    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.Lock()
        self._dirty_at = 0.0
        try:
            self.data = json.loads(path.read_text("utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            self.data = {"days": {}}
        self.data.setdefault("days", {})

    # ---------------- yozish ----------------
    def _day(self, day: str | None = None) -> dict:
        return self.data["days"].setdefault(day or _today(), {"models": {}, "users": {}, "errors": []})

    def record(self, task: str, model: str, *, in_tok: int = 0, out_tok: int = 0,
               in_audio_tok: int = 0, out_audio_tok: int = 0, audio_sec: float = 0.0,
               error: str | None = None, uid: int | None = None):
        uid = current_user.get() if uid is None else uid
        cost = 0.0 if error else estimate_cost(model, in_tok, out_tok, in_audio_tok, out_audio_tok)
        with self.lock:
            d = self._day()
            m = d["models"].setdefault(model, {"req": 0, "err": 0, "in": 0, "out": 0, "audio_sec": 0.0, "cost": 0.0, "tasks": {}})
            m["req"] += 1
            m["tasks"][task] = m["tasks"].get(task, 0) + 1
            if error:
                m["err"] += 1
                d["errors"] = (d["errors"] + [{"t": datetime.now(timezone.utc).strftime("%H:%M:%S"), "model": model,
                                               "task": task, "uid": uid, "error": error[:160]}])[-50:]
            else:
                m["in"] += in_tok + in_audio_tok
                m["out"] += out_tok + out_audio_tok
                m["audio_sec"] = round(m["audio_sec"] + audio_sec, 1)
                m["cost"] = round(m["cost"] + cost, 6)
            u = d["users"].setdefault(str(uid), {"req": 0, "text": 0, "live_sec": 0.0, "listening_new": 0, "cost": 0.0})
            u["req"] += 1
            if task in ("text", "transcribe"):
                u["text"] += 1
            u["cost"] = round(u["cost"] + cost, 6)
        self._save_soon()

    def add_live_seconds(self, uid: int, seconds: float):
        with self.lock:
            u = self._day()["users"].setdefault(str(uid), {"req": 0, "text": 0, "live_sec": 0.0, "listening_new": 0, "cost": 0.0})
            u["live_sec"] = round(u["live_sec"] + max(0.0, seconds), 1)
        self._save_soon()

    def add_listening_new(self, uid: int):
        with self.lock:
            u = self._day()["users"].setdefault(str(uid), {"req": 0, "text": 0, "live_sec": 0.0, "listening_new": 0, "cost": 0.0})
            u["listening_new"] += 1
        self._save_soon()

    # ---------------- limitlar ----------------
    def user_today(self, uid: int) -> dict:
        return self.data["days"].get(_today(), {}).get("users", {}).get(str(uid),
                                                                        {"req": 0, "text": 0, "live_sec": 0.0, "listening_new": 0, "cost": 0.0})

    def month_cost(self) -> float:
        prefix = _today()[:7]
        return round(sum(m["cost"] for day, d in self.data["days"].items() if day.startswith(prefix)
                         for m in d["models"].values()), 4)

    def check_budget(self):
        """Billing yoqilgan bo'lsa va oylik byudjet tugagan bo'lsa — barcha AI so'rovlarini to'xtatadi."""
        if S.billing_enabled and self.month_cost() >= S.monthly_budget_usd:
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
    def report(self, days: int = 30) -> dict:
        with self.lock:
            keys = sorted(self.data["days"])[-days:]
            today = self.data["days"].get(_today(), {"models": {}, "users": {}, "errors": []})
            per_day = []
            for k in keys:
                d = self.data["days"][k]
                per_day.append({"day": k,
                                "req": sum(m["req"] for m in d["models"].values()),
                                "err": sum(m["err"] for m in d["models"].values()),
                                "cost": round(sum(m["cost"] for m in d["models"].values()), 4),
                                "live_min": round(sum(u["live_sec"] for u in d["users"].values()) / 60, 1)})
            month = {}
            prefix = _today()[:7]
            for k, d in self.data["days"].items():
                if not k.startswith(prefix):
                    continue
                for name, m in d["models"].items():
                    a = month.setdefault(name, {"req": 0, "err": 0, "in": 0, "out": 0, "audio_sec": 0.0, "cost": 0.0})
                    for f in a:
                        a[f] = round(a[f] + m[f], 6)
            users = sorted(({"uid": int(k), **v} for k, v in today["users"].items()), key=lambda x: -x["req"])[:50]
            return {"today": _today(), "per_day": per_day, "month_models": month, "today_models": today["models"],
                    "today_users": users, "errors": today["errors"][-20:], "month_cost": self.month_cost(),
                    "settings": {"billing_enabled": S.billing_enabled, "monthly_budget_usd": S.monthly_budget_usd,
                                 "text_daily_per_user": S.text_daily_per_user,
                                 "live_session_max_min": S.live_session_max_min,
                                 "live_daily_min_per_user": S.live_daily_min_per_user,
                                 "listening_new_daily_per_user": S.listening_new_daily_per_user,
                                 "models": {"teacher": S.teacher, "fallback": S.teacher_fallback,
                                            "live": S.live, "tts": S.tts}}}

    # ---------------- saqlash ----------------
    def _save_soon(self):
        now = time.monotonic()
        if now - self._dirty_at > 5:           # ko'pi bilan 5 soniyada bir marta diskka
            self._dirty_at = now
            self.save()

    def save(self):
        with self.lock:
            keep = sorted(self.data["days"])[-self.KEEP_DAYS:]
            self.data["days"] = {k: self.data["days"][k] for k in keep}
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps(self.data, ensure_ascii=False), "utf-8")
                tmp.replace(self.path)
            except OSError as ex:
                log.warning("usage.json saqlanmadi: %s", ex)


USAGE: Usage | None = None


def init(path: Path) -> Usage:
    global USAGE
    USAGE = Usage(path)
    return USAGE
