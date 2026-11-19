"""
PostgreSQL bilan ishlash (asyncpg).

Jadvallar:
  users   — Telegram foydalanuvchilari
  results — Speaking / Writing / Reading natijalari
  words   — saqlangan lug'at so'zlari
"""
import json
import logging
import os
from pathlib import Path

import asyncpg

log = logging.getLogger("parvoz.db")

pool: asyncpg.Pool | None = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id          BIGINT PRIMARY KEY,              -- Telegram user id
    username    TEXT,
    first_name  TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS results (
    id          BIGSERIAL PRIMARY KEY,
    user_id     BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    type        TEXT NOT NULL,                   -- Speaking, Writing T1, Writing T2, Reading
    score       NUMERIC(3,1),                    -- band (0–9); Reading uchun NULL
    detail      TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS results_user_idx ON results (user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS words (
    id          BIGSERIAL PRIMARY KEY,
    user_id     BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    word        TEXT NOT NULL,
    pos         TEXT NOT NULL DEFAULT '',
    uz          TEXT NOT NULL DEFAULT '',
    example     TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (user_id, word)
);
-- mini ilova: maqsad band va kartochkalarni takrorlash
ALTER TABLE users ADD COLUMN IF NOT EXISTS target      NUMERIC(2,1);
ALTER TABLE results ADD COLUMN IF NOT EXISTS correct   SMALLINT;   -- Reading: to'g'ri javoblar
ALTER TABLE results ADD COLUMN IF NOT EXISTS total     SMALLINT;   -- Reading: jami savollar
ALTER TABLE words ADD COLUMN IF NOT EXISTS known       BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE words ADD COLUMN IF NOT EXISTS reviews     INT     NOT NULL DEFAULT 0;
ALTER TABLE words ADD COLUMN IF NOT EXISTS last_review TIMESTAMPTZ;
"""


def _num(x):
    try:
        return round(float(str(x).replace(",", ".")), 1)
    except (TypeError, ValueError):
        return None


async def init(dsn: str, json_file: Path | None = None):
    """Ulanish, jadvallarni yaratish va (bir marta) data.json'ni ko'chirish."""
    global pool
    pool = await asyncpg.create_pool(dsn, min_size=1, max_size=5)
    async with pool.acquire() as con:
        await con.execute(SCHEMA)
    if json_file and json_file.exists():
        await _migrate_json(json_file)
    log.info("PostgreSQL ulandi")


async def close():
    if pool:
        await pool.close()


async def _migrate_json(path: Path):
    try:
        data = json.loads(path.read_text("utf-8"))
    except Exception as ex:
        log.warning("%s o'qilmadi: %s", path, ex)
        return
    async with pool.acquire() as con, con.transaction():
        for uid, u in data.items():
            uid = int(uid)
            await con.execute("INSERT INTO users (id) VALUES ($1) ON CONFLICT DO NOTHING", uid)
            for r in u.get("results", []):
                await con.execute(
                    "INSERT INTO results (user_id, type, score, detail, created_at) "
                    "VALUES ($1, $2, $3, $4, COALESCE(to_timestamp($5, 'YYYY-MM-DD HH24:MI'), now()))",
                    uid, r.get("type", ""), _num(r.get("score")), r.get("detail", ""), r.get("date"))
            for w in u.get("words", []):
                await con.execute(
                    "INSERT INTO words (user_id, word, pos, uz, example) VALUES ($1,$2,$3,$4,$5) "
                    "ON CONFLICT (user_id, word) DO NOTHING",
                    uid, w["word"], w.get("pos", ""), w.get("uz", ""), w.get("example", ""))
    path.rename(path.with_suffix(".json.migrated"))
    log.info("%s → PostgreSQL ko'chirildi (%d foydalanuvchi)", path, len(data))


# ---------------- foydalanuvchilar ----------------
async def touch_user(uid: int, username: str | None = None, first_name: str | None = None):
    await pool.execute(
        "INSERT INTO users (id, username, first_name) VALUES ($1, $2, $3) "
        "ON CONFLICT (id) DO UPDATE SET username = COALESCE(EXCLUDED.username, users.username), "
        "first_name = COALESCE(EXCLUDED.first_name, users.first_name), last_seen = now()",
        uid, username, first_name)


# ---------------- natijalar ----------------
async def add_result(uid: int, typ: str, score, detail: str = "",
                     correct: int | None = None, total: int | None = None):
    await touch_user(uid)
    await pool.execute(
        "INSERT INTO results (user_id, type, score, detail, correct, total) VALUES ($1, $2, $3, $4, $5, $6)",
        uid, typ, _num(score), detail[:60], correct, total)


async def get_results(uid: int, limit: int = 200) -> list[dict]:
    """Eng eskisidan yangisiga qarab (oxirgi `limit` ta)."""
    rows = await pool.fetch(
        "SELECT type, score, detail, created_at FROM results WHERE user_id = $1 "
        "ORDER BY created_at DESC, id DESC LIMIT $2", uid, limit)
    return [{"type": r["type"],
             "score": float(r["score"]) if r["score"] is not None else None,
             "detail": r["detail"],
             "date": r["created_at"].astimezone().strftime("%Y-%m-%d %H:%M")}
            for r in reversed(rows)]


# ---------------- so'zlar ----------------
async def save_words(uid: int, words: list[dict]) -> int:
    """So'zlarni saqlaydi (takrorlanganlarini o'tkazib yuboradi). Jami sonini qaytaradi."""
    await touch_user(uid)
    async with pool.acquire() as con, con.transaction():
        await con.executemany(
            "INSERT INTO words (user_id, word, pos, uz, example) VALUES ($1,$2,$3,$4,$5) "
            "ON CONFLICT (user_id, word) DO NOTHING",
            [(uid, w["word"], w.get("pos", ""), w.get("uz", ""), w.get("example", "")) for w in words])
        return await con.fetchval("SELECT count(*) FROM words WHERE user_id = $1", uid)


async def get_words(uid: int) -> list[dict]:
    rows = await pool.fetch(
        "SELECT word, pos, uz, example FROM words WHERE user_id = $1 ORDER BY id", uid)
    return [dict(r) for r in rows]


async def count_words(uid: int) -> int:
    return await pool.fetchval("SELECT count(*) FROM words WHERE user_id = $1", uid)


# ---------------- mini ilova uchun ----------------
async def get_profile(uid: int) -> dict:
    r = await pool.fetchrow("SELECT first_name, username, target FROM users WHERE id = $1", uid)
    if not r:
        return {"first_name": None, "username": None, "target": None}
    return {"first_name": r["first_name"], "username": r["username"],
            "target": float(r["target"]) if r["target"] is not None else None}


async def set_target(uid: int, target: float | None):
    await touch_user(uid)
    await pool.execute("UPDATE users SET target = $2 WHERE id = $1", uid, target)


async def score_history(uid: int, limit: int = 60) -> list[dict]:
    """Grafik uchun: ballari bor natijalar, eskisidan yangisiga."""
    rows = await pool.fetch(
        "SELECT id, type, score, detail, correct, total, created_at FROM results "
        "WHERE user_id = $1 ORDER BY created_at DESC, id DESC LIMIT $2", uid, limit)
    return [{"id": r["id"], "type": r["type"],
             "score": float(r["score"]) if r["score"] is not None else None,
             "correct": r["correct"], "total": r["total"],
             "detail": r["detail"], "at": r["created_at"].isoformat()}
            for r in reversed(rows)]


def _word_row(r) -> dict:
    return {"id": r["id"], "word": r["word"], "pos": r["pos"], "uz": r["uz"],
            "example": r["example"], "known": r["known"], "reviews": r["reviews"]}


async def list_words(uid: int) -> list[dict]:
    """Yangi qo'shilganlari birinchi."""
    rows = await pool.fetch(
        "SELECT id, word, pos, uz, example, known, reviews FROM words "
        "WHERE user_id = $1 ORDER BY id DESC", uid)
    return [_word_row(r) for r in rows]


async def add_word(uid: int, word: str, uz: str, pos: str = "", example: str = "") -> dict | None:
    """Qo'lda so'z qo'shish. So'z allaqachon bo'lsa None."""
    await touch_user(uid)
    r = await pool.fetchrow(
        "INSERT INTO words (user_id, word, pos, uz, example) VALUES ($1,$2,$3,$4,$5) "
        "ON CONFLICT (user_id, word) DO NOTHING "
        "RETURNING id, word, pos, uz, example, known, reviews",
        uid, word, pos, uz, example)
    return _word_row(r) if r else None


async def review_word(uid: int, word_id: int, known: bool) -> bool:
    res = await pool.execute(
        "UPDATE words SET known = $3, reviews = reviews + 1, last_review = now() "
        "WHERE id = $2 AND user_id = $1", uid, word_id, known)
    return res.endswith(" 1")


async def delete_word(uid: int, word_id: int) -> bool:
    res = await pool.execute("DELETE FROM words WHERE id = $2 AND user_id = $1", uid, word_id)
    return res.endswith(" 1")


async def summary(uid: int) -> dict:
    """Natijalar paneli uchun umumiy ko'rsatkichlar (bitta so'rovda)."""
    r = await pool.fetchrow("""
        SELECT
          (SELECT round(avg(score), 1) FROM results WHERE user_id = $1 AND type = 'Speaking')            AS sp_avg,
          (SELECT count(*)             FROM results WHERE user_id = $1 AND type = 'Speaking')            AS sp_n,
          (SELECT round(avg(score), 1) FROM results WHERE user_id = $1 AND type LIKE 'Writing%')         AS wr_avg,
          (SELECT count(*)             FROM results WHERE user_id = $1 AND type LIKE 'Writing%')         AS wr_n,
          (SELECT count(*)             FROM results WHERE user_id = $1 AND type = 'Reading')             AS rd_n,
          (SELECT round(100.0 * sum(correct) / nullif(sum(total), 0))
                                       FROM results WHERE user_id = $1 AND type = 'Reading')             AS rd_pct,
          (SELECT count(*)             FROM words   WHERE user_id = $1)                                  AS words_n,
          (SELECT count(*)             FROM words   WHERE user_id = $1 AND known)                        AS words_known,
          (SELECT count(DISTINCT created_at::date) FROM results
             WHERE user_id = $1 AND created_at > now() - interval '7 days')                            AS active_days
    """, uid)
    f = lambda v: float(v) if v is not None else None
    return {"speaking": {"avg": f(r["sp_avg"]), "count": r["sp_n"]},
            "writing": {"avg": f(r["wr_avg"]), "count": r["wr_n"]},
            "reading": {"count": r["rd_n"], "accuracy": int(r["rd_pct"]) if r["rd_pct"] is not None else None},
            "words": {"total": r["words_n"], "known": r["words_known"]},
            "active_days_7": r["active_days"]}
