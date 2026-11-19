"""
PostgreSQL bilan ishlash (asyncpg).

Jadvallar:
  users               — Telegram foydalanuvchilari
  results             — Speaking / Writing / Reading / Listening natijalari (o'quvchi progressi shundan hisoblanadi)
  words               — saqlangan lug'at so'zlari
  ai_usage            — har bir AI chaqiruvi: model, tokenlar, taxminiy narx, xato
  ai_sessions         — jonli (Gemini Live) suhbat sessiyalari
  listening_materials — AI yaratgan Listening testlari (audio fayl data/audio/ da)
  listening_seen      — qaysi o'quvchi qaysi testni ishlagan
"""
import datetime as _dt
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

-- ===== 7-bosqich: AI ishlatilishi, jonli sessiyalar, Listening (faqat yangi jadvallar) =====
CREATE TABLE IF NOT EXISTS ai_usage (
    id          BIGSERIAL PRIMARY KEY,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    user_id     BIGINT,                          -- 0 = tizim / test
    task        TEXT NOT NULL,                   -- text, transcribe, tts, live, imported
    model       TEXT NOT NULL,
    requests    INT  NOT NULL DEFAULT 1,
    errors      INT  NOT NULL DEFAULT 0,
    in_tokens   BIGINT NOT NULL DEFAULT 0,
    out_tokens  BIGINT NOT NULL DEFAULT 0,
    audio_sec   REAL NOT NULL DEFAULT 0,
    cost_usd    NUMERIC(12,6) NOT NULL DEFAULT 0, -- pullik tarifda bo'lardi (Free tier'da haqiqiy to'lov 0)
    error       TEXT
);
CREATE INDEX IF NOT EXISTS ai_usage_time_idx ON ai_usage (created_at);
CREATE INDEX IF NOT EXISTS ai_usage_user_idx ON ai_usage (user_id, created_at);

CREATE TABLE IF NOT EXISTS ai_sessions (
    id          TEXT PRIMARY KEY,
    user_id     BIGINT NOT NULL,
    mode        SMALLINT NOT NULL,               -- 0 erkin suhbat, 1-3 Part, 4 mock
    cefr        TEXT,
    model       TEXT NOT NULL,
    max_seconds INT  NOT NULL,
    seconds     INT  NOT NULL DEFAULT 0,
    started_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at    TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS ai_sessions_user_idx ON ai_sessions (user_id, started_at DESC);

CREATE TABLE IF NOT EXISTS listening_materials (
    id          TEXT PRIMARY KEY,
    section     SMALLINT NOT NULL,
    title       TEXT NOT NULL,
    context_uz  TEXT NOT NULL DEFAULT '',
    speakers    JSONB NOT NULL DEFAULT '[]',
    voices      JSONB NOT NULL DEFAULT '{}',
    turns       JSONB NOT NULL,                  -- audio matni (transcript)
    questions   JSONB NOT NULL,
    audio_file  TEXT NOT NULL,                   -- data/audio/<fayl>.wav
    seconds     INT,
    created_by  BIGINT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS listening_section_idx ON listening_materials (section);

CREATE TABLE IF NOT EXISTS listening_seen (
    user_id     BIGINT NOT NULL,
    material_id TEXT NOT NULL REFERENCES listening_materials(id) ON DELETE CASCADE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, material_id)
);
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


# ================= 7-bosqich: AI ishlatilishi =================
async def usage_insert_many(rows: list[dict]):
    """rows: {created_at, user_id, task, model, requests, errors, in_tokens, out_tokens, audio_sec, cost_usd, error}"""
    if not rows:
        return
    await pool.executemany(
        "INSERT INTO ai_usage (created_at, user_id, task, model, requests, errors, in_tokens, out_tokens, audio_sec, cost_usd, error) "
        "VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)",
        [(r["created_at"], r["user_id"], r["task"], r["model"], r.get("requests", 1), r.get("errors", 0),
          r.get("in_tokens", 0), r.get("out_tokens", 0), r.get("audio_sec", 0.0), r.get("cost_usd", 0.0), r.get("error"))
         for r in rows])


async def usage_counters(day_start, month_start) -> tuple[dict, float]:
    """Limitlar uchun: bugungi har bir foydalanuvchi hisoblagichlari va oylik xarajat."""
    users: dict[int, dict] = {}

    def u(uid):
        return users.setdefault(int(uid or 0), {"req": 0, "text": 0, "live_sec": 0.0, "listening_new": 0, "cost": 0.0})
    for r in await pool.fetch(
            "SELECT user_id, sum(requests) AS req, sum(requests - errors) FILTER (WHERE task IN ('text','transcribe')) AS text, "
            "sum(cost_usd) AS cost FROM ai_usage WHERE created_at >= $1 GROUP BY user_id", day_start):
        x = u(r["user_id"])
        x["req"], x["text"], x["cost"] = int(r["req"] or 0), int(r["text"] or 0), float(r["cost"] or 0)
    for r in await pool.fetch(
            "SELECT user_id, sum(CASE WHEN ended_at IS NULL THEN max_seconds ELSE seconds END) AS s "
            "FROM ai_sessions WHERE started_at >= $1 GROUP BY user_id", day_start):
        u(r["user_id"])["live_sec"] = float(r["s"] or 0)
    for r in await pool.fetch(
            "SELECT created_by, count(*) AS n FROM listening_materials WHERE created_at >= $1 GROUP BY created_by", day_start):
        u(r["created_by"])["listening_new"] = int(r["n"])
    month = await pool.fetchval("SELECT coalesce(sum(cost_usd), 0) FROM ai_usage WHERE created_at >= $1", month_start)
    return users, float(month)


async def usage_report(day_start, month_start, days: int = 30) -> dict:
    per_day = await pool.fetch("""
        WITH u AS (SELECT (created_at AT TIME ZONE 'UTC')::date AS d, sum(requests) req, sum(errors) err, sum(cost_usd) cost
                   FROM ai_usage WHERE created_at >= $1 GROUP BY 1),
             s AS (SELECT (started_at AT TIME ZONE 'UTC')::date AS d, sum(seconds) sec FROM ai_sessions WHERE started_at >= $1 GROUP BY 1)
        SELECT coalesce(u.d, s.d) AS d, coalesce(req,0) req, coalesce(err,0) err, coalesce(cost,0) cost, coalesce(sec,0) sec
        FROM u FULL JOIN s ON u.d = s.d ORDER BY 1""", day_start - _dt.timedelta(days=days - 1))

    async def models(since):
        return await pool.fetch("SELECT model, sum(requests) req, sum(errors) err, sum(in_tokens) i, sum(out_tokens) o, "
                                "sum(audio_sec) a, sum(cost_usd) c FROM ai_usage WHERE created_at >= $1 GROUP BY model ORDER BY 2 DESC", since)
    mm, tm = await models(month_start), await models(day_start)
    users = await pool.fetch("""
        SELECT x.user_id, sum(x.req) req, sum(x.txt) txt, sum(x.cost) cost, sum(x.live) live, sum(x.lst) lst
        FROM (SELECT user_id, sum(requests) req, coalesce(sum(requests - errors) FILTER (WHERE task IN ('text','transcribe')), 0) txt,
                     sum(cost_usd) cost, 0 live, 0 lst FROM ai_usage WHERE created_at >= $1 GROUP BY user_id
              UNION ALL SELECT user_id, 0, 0, 0, sum(seconds), 0 FROM ai_sessions WHERE started_at >= $1 GROUP BY user_id
              UNION ALL SELECT created_by, 0, 0, 0, 0, count(*) FROM listening_materials WHERE created_at >= $1 GROUP BY created_by) x
        GROUP BY x.user_id ORDER BY 2 DESC LIMIT 50""", day_start)
    errors = await pool.fetch("SELECT created_at, model, task, user_id, error FROM ai_usage "
                              "WHERE created_at >= $1 AND errors > 0 ORDER BY created_at DESC LIMIT 20", day_start)
    sessions = await pool.fetchrow("SELECT count(*) n, coalesce(sum(seconds),0) s FROM ai_sessions WHERE started_at >= $1", month_start)
    lst = await pool.fetchrow("SELECT count(*) n, coalesce(sum(seconds),0) s FROM listening_materials")

    def mrow(r):
        return {"req": int(r["req"]), "err": int(r["err"]), "in": int(r["i"]), "out": int(r["o"]),
                "audio_sec": round(float(r["a"]), 1), "cost": round(float(r["c"]), 6)}
    return {
        "per_day": [{"day": r["d"].isoformat(), "req": int(r["req"]), "err": int(r["err"]),
                     "cost": round(float(r["cost"]), 4), "live_min": round(float(r["sec"]) / 60, 1)} for r in per_day],
        "month_models": {r["model"]: mrow(r) for r in mm},
        "today_models": {r["model"]: mrow(r) for r in tm},
        "today_users": [{"uid": int(r["user_id"] or 0), "req": int(r["req"]), "text": int(r["txt"]), "cost": round(float(r["cost"]), 6),
                         "live_sec": float(r["live"]), "listening_new": int(r["lst"])} for r in users],
        "errors": [{"t": r["created_at"].astimezone(_dt.timezone.utc).strftime("%H:%M:%S"), "model": r["model"], "task": r["task"],
                    "uid": r["user_id"], "error": (r["error"] or "")[:160]} for r in reversed(errors)],
        "live_month": {"sessions": int(sessions["n"]), "minutes": round(int(sessions["s"]) / 60, 1)},
        "listening_library": {"materials": int(lst["n"]), "minutes": round(int(lst["s"] or 0) / 60, 1)},
    }


# ================= 7-bosqich: jonli sessiyalar =================
async def live_session_start(sid: str, uid: int, mode: int, cefr: str, model: str, max_seconds: int):
    await pool.execute("INSERT INTO ai_sessions (id, user_id, mode, cefr, model, max_seconds) VALUES ($1,$2,$3,$4,$5,$6) "
                       "ON CONFLICT (id) DO NOTHING", sid, uid, mode, cefr, model, max_seconds)


async def live_session_end(sid: str, seconds: int):
    await pool.execute("UPDATE ai_sessions SET seconds = $2, ended_at = now() WHERE id = $1 AND ended_at IS NULL", sid, seconds)


async def live_sessions_close_stale():
    """Jarayon qayta yonganda yopilmay qolgan sessiyalar: ruxsat etilgan maksimal vaqt bilan yopiladi."""
    await pool.execute("UPDATE ai_sessions SET seconds = LEAST(max_seconds, EXTRACT(EPOCH FROM now() - started_at)::int), "
                       "ended_at = now() WHERE ended_at IS NULL")


# ================= 7-bosqich: Listening =================
_LST_COLS = "id, section, title, context_uz, speakers, voices, turns, questions, audio_file, seconds, created_by, created_at"


def _lst_row(r) -> dict:
    return {"id": r["id"], "section": r["section"], "title": r["title"], "context_uz": r["context_uz"],
            "speakers": json.loads(r["speakers"]), "voices": json.loads(r["voices"]), "turns": json.loads(r["turns"]),
            "questions": json.loads(r["questions"]), "audio": r["audio_file"], "seconds": r["seconds"],
            "created_by": r["created_by"], "created": int(r["created_at"].timestamp())}


async def listening_insert(m: dict):
    await pool.execute(
        f"INSERT INTO listening_materials ({_LST_COLS}) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,to_timestamp($12)) "
        "ON CONFLICT (id) DO NOTHING",
        m["id"], m["section"], m["title"], m.get("context_uz", ""), json.dumps(m.get("speakers", []), ensure_ascii=False),
        json.dumps(m.get("voices", {})), json.dumps(m["turns"], ensure_ascii=False), json.dumps(m["questions"], ensure_ascii=False),
        m["audio"], m.get("seconds"), m.get("created_by"), float(m.get("created") or _dt.datetime.now().timestamp()))


async def listening_get(mid: str) -> dict | None:
    r = await pool.fetchrow(f"SELECT {_LST_COLS} FROM listening_materials WHERE id = $1", mid)
    return _lst_row(r) if r else None


async def listening_list(section: int, unseen_by: int | None = None) -> list[dict]:
    if unseen_by is None:
        rows = await pool.fetch(f"SELECT {_LST_COLS} FROM listening_materials WHERE section = $1", section)
    else:
        rows = await pool.fetch(
            f"SELECT {_LST_COLS} FROM listening_materials m WHERE section = $1 AND NOT EXISTS "
            "(SELECT 1 FROM listening_seen s WHERE s.material_id = m.id AND s.user_id = $2)", section, unseen_by)
    return [_lst_row(r) for r in rows]


async def listening_mark_seen(uid: int, mid: str):
    await pool.execute("INSERT INTO listening_seen (user_id, material_id) VALUES ($1, $2) ON CONFLICT DO NOTHING", uid, mid)
