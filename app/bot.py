"""
Parvoz IELTS — Telegram bot (aiogram 3 + Google Gemini API)

Bo'limlar: AI Ustoz, Speaking (matn yoki ovoz), Writing, Reading (quiz),
Lug'at, O'qish rejasi, Kalkulyatorlar, Natijalar + Mini ilova (webapp.py).

AI prompt'lari — ai.py, ma'lumotlar bazasi — db.py.
"""
import asyncio
import html
import logging
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent   # loyiha ildizi (parvoz-bot/)

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode, PollType
from aiogram.filters import Command, CommandStart
from aiogram.types import (BotCommand, BufferedInputFile, CallbackQuery,
                           InlineKeyboardButton, InlineKeyboardMarkup, MenuButtonDefault,
                           MenuButtonWebApp, Message, WebAppInfo)

import ai
import db
import webapp

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass

# ---------------- sozlamalar ----------------
BOT_TOKEN = os.environ["BOT_TOKEN"]
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
MODEL_FAST = os.getenv("GEMINI_MODEL_FAST", "gemini-3.1-flash-lite")
DATA_FILE = Path(os.getenv("DATA_FILE", ROOT / "data" / "data.json"))   # faqat eski ma'lumotni ko'chirish uchun
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
# Mini ilovaning HTTPS manzili (cloudflared / ngrok / domen). Bo'sh bo'lsa ilova tugmasi ko'rsatilmaydi.
WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip().rstrip("/")

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("parvoz")

if not GEMINI_API_KEY:
    raise SystemExit("❌ .env faylida GEMINI_API_KEY yozilmagan. aistudio.google.com/apikey dan oling.")
if not DATABASE_URL:
    raise SystemExit("❌ .env faylida DATABASE_URL yozilmagan. Masalan: postgresql://postgres:parol@localhost:5432/parvoz")

ai.setup(GEMINI_API_KEY, MODEL, MODEL_FAST)
bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()


@dp.update.outer_middleware()
async def _ai_user_mw(handler, event, data):
    """AI ishlatilishini foydalanuvchi bo'yicha hisoblash uchun (ai.usage)."""
    u = data.get("event_from_user")
    ai.set_user(u.id if u else 0)
    return await handler(event, data)

STT_OK = True            # ovozni matnga aylantirish Gemini'ning o'zida
WEBAPP_OK = WEBAPP_URL.startswith("https://")

# ---------------- vaqtinchalik holat (xotirada) ----------------
users: dict[int, dict] = {}


def st(uid: int) -> dict:
    return users.setdefault(uid, {"mode": None, "history": []})


# ---------------- yordamchilar ----------------
e = html.escape


def md_to_html(t: str) -> str:
    t = e(t)
    t = re.sub(r"^#{1,4}\s*(.+)$", r"<b>\1</b>", t, flags=re.M)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"`(.+?)`", r"<code>\1</code>", t)
    t = re.sub(r"^\s*[-*]\s+", "• ", t, flags=re.M)
    return t


async def send_long(m: Message, text: str, **kw):
    """Telegram 4096 belgi chegarasi uchun bo'lib yuborish."""
    while text:
        if len(text) <= 4000:
            await m.answer(text, **kw)
            return
        cut = text.rfind("\n", 0, 4000)
        cut = cut if cut > 1000 else 4000
        await m.answer(text[:cut], **kw)
        text = text[cut:]


async def typing(m: Message):
    try:
        await bot.send_chat_action(m.chat.id, "typing")
    except Exception:
        pass


async def tts_send(m: Message, text: str, name: str = "parvoz.mp3"):
    data = await ai.tts(text)
    if data:
        await m.answer_audio(BufferedInputFile(data, name), title="Parvoz IELTS")


async def voice_to_text(m: Message) -> str:
    media = m.voice or m.audio
    f = await bot.get_file(media.file_id)
    buf = await bot.download_file(f.file_path)
    return await ai.transcribe(buf.read(), getattr(media, "mime_type", None) or "audio/ogg")


async def fail(m: Message, ex: Exception):
    log.warning("Xato: %r", ex)
    msg = str(ex) if isinstance(ex, ai.AIError) else "Kutilmagan xatolik, qayta urinib ko'ring."
    await m.answer(f"⚠️ {e(msg[:200])}")


def kb(rows):
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=t, callback_data=d) for t, d in r] for r in rows])


def app_button(text: str, tab: str = "") -> InlineKeyboardButton:
    url = WEBAPP_URL + (f"/?tab={tab}" if tab else "/")
    return InlineKeyboardButton(text=text, web_app=WebAppInfo(url=url))


MAIN_KB = kb([
    [("🤖 AI Ustoz", "m:ustoz"), ("🎤 Speaking", "m:speaking")],
    [("✍️ Writing", "m:writing"), ("📖 Reading", "m:reading")],
    [("🧠 Lug'at", "m:lugat"), ("🗓️ O'qish rejasi", "m:reja")],
    [("🧮 Kalkulyator", "m:calc"), ("📊 Natijalarim", "m:stats")],
])
if WEBAPP_OK:
    MAIN_KB.inline_keyboard.append([app_button("📱 Ilovani ochish")])


def bands_text(overall, criteria) -> str:
    s = f"🏆 <b>Umumiy: {e(str(overall))}</b>\n"
    s += "\n".join(f"• {n}: <b>{'–' if v is None else v}</b>" for n, v in criteria)
    return s


def mistakes_text(lst) -> str:
    if not lst:
        return ""
    out = "\n\n🔍 <b>Xatolar:</b>"
    for x in lst:
        out += f"\n❌ <s>{e(x.get('wrong', ''))}</s>\n✅ {e(x.get('right', ''))}\n<i>{e(x.get('why_uz', ''))}</i>"
    return out


# ---------------- /start va menyu ----------------
@dp.message(CommandStart())
async def start(m: Message):
    st(m.from_user.id).update(mode=None, history=[])
    await db.touch_user(m.from_user.id, m.from_user.username, m.from_user.first_name)
    await m.answer(
        f"Salom, <b>{e(m.from_user.first_name or '')}</b>! ✈️\n\n"
        "<b>Parvoz IELTS</b> — AI ustoz bilan IELTS'ga tayyorlaning:\n"
        "• speaking'da ovozli mashq va baholash\n• writing tekshiruvi\n• reading testlari\n"
        "• lug'at va shaxsiy reja\n\nBo'limni tanlang 👇", reply_markup=MAIN_KB)


@dp.message(Command("menu"))
async def menu(m: Message):
    st(m.from_user.id)["mode"] = None
    await m.answer("Bo'limni tanlang 👇", reply_markup=MAIN_KB)


@dp.callback_query(F.data.startswith("m:"))
async def open_mode(c: CallbackQuery):
    mode = c.data[2:]
    s = st(c.from_user.id)
    s["mode"] = mode
    await c.answer()
    m = c.message
    if mode == "ustoz":
        s["history"] = []
        await m.answer("🤖 <b>AI Ustoz</b>\nIstalgan savolingizni yozing (o'zbek yoki ingliz tilida)"
                       + (" yoki ovozli xabar yuboring." if STT_OK else ".")
                       + "\n\nMasalan: <i>Present Perfect'ni tushuntir</i> yoki <i>Let's talk about travel</i>.\n/menu — orqaga")
    elif mode == "speaking":
        await m.answer("🎤 <b>Speaking trener</b>\nQaysi qism?", reply_markup=kb([[("Part 1", "sp:1"), ("Part 2", "sp:2"), ("Part 3", "sp:3")]]))
    elif mode == "writing":
        await m.answer("✍️ <b>Writing tekshiruv</b>\nQaysi task?", reply_markup=kb([[("Task 2 (Essay)", "wr:2"), ("Task 1 (Academic)", "wr:1")]]))
    elif mode == "reading":
        await m.answer("📖 <b>Reading test</b>\nDarajani tanlang:", reply_markup=kb([[("Band 5–5.5", "rd:5.5"), ("Band 6–6.5", "rd:6.5"), ("Band 7+", "rd:7.5")]]))
    elif mode == "lugat":
        rows = [[InlineKeyboardButton(text=t, callback_data=d) for t, d in r] for r in
                [[("Environment", "vc:Environment"), ("Technology", "vc:Technology")],
                 [("Education", "vc:Education"), ("Health", "vc:Health")],
                 [("⭐ Saqlanganlarim", "vc:__saved")]]]
        if WEBAPP_OK:
            rows.append([app_button("🃏 Kartochkalarda takrorlash", "words")])
        await m.answer("🧠 <b>Lug'at</b>\nMavzu yozing (masalan: <i>environment</i>) yoki tanlang:",
                       reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    elif mode == "reja":
        await m.answer("🗓️ <b>O'qish rejasi</b>\nBitta xabarda yozing:\n"
                       "<i>hozirgi ball, maqsad ball, imtihon sanasi, kuniga necha soat, eng zaif bo'lim</i>\n\n"
                       "Masalan: <code>5.5, 7, 2026-03-15, 2 soat, writing</code>")
    elif mode == "calc":
        await m.answer("🧮 <b>Kalkulyatorlar</b>\n\n"
                       "<b>Overall ball:</b> <code>/overall 6.5 7 6 6.5</code>\n(Listening Reading Writing Speaking)\n\n"
                       "<b>To'g'ri javob → band:</b> <code>/band L 30</code>\n(L = Listening, RA = Reading Academic, RG = Reading General)")
    elif mode == "stats":
        await show_stats(m, c.from_user.id)


# ---------------- SPEAKING ----------------
@dp.callback_query(F.data.startswith("sp:"))
async def sp_new(c: CallbackQuery):
    part = int(c.data[3:])
    s = st(c.from_user.id)
    s["mode"] = "speaking"
    await c.answer("Savol tayyorlanmoqda...")
    m = c.message
    await typing(m)
    try:
        d = await ai.speaking_question(part)
    except Exception as ex:
        await fail(m, ex)
        return
    s["sp"] = d
    if part == 2:
        txt = f"🗂 <b>{e(d['topic'])}</b>\n" + "\n".join("• " + e(p) for p in d["points"])
        txt += "\n\n⏳ 1 daqiqa tayyorlaning, so'ng 1–2 daqiqa gapiring."
        speak = d["topic"] + ". " + ". ".join(d["points"])
    else:
        txt = f"🏷 <b>{e(d['topic'])}</b>\n" + "\n".join(f"{i+1}. {e(q)}" for i, q in enumerate(d["questions"]))
        speak = " ... ".join(d["questions"])
    how = "🎙 <b>Ovozli xabar</b> yuboring yoki javobni yozing." if STT_OK else "✍️ Javobingizni yozing."
    await m.answer(txt + "\n\n" + how)
    await tts_send(m, speak, "savol.mp3")


async def sp_eval(m: Message, answer: str):
    sp = st(m.from_user.id).get("sp")
    if not sp:
        await m.answer("Avval savol oling:", reply_markup=kb([[("Part 1", "sp:1"), ("Part 2", "sp:2"), ("Part 3", "sp:3")]]))
        return
    if len(answer.split()) < 12:
        await m.answer("Javob juda qisqa. Kamida 2–3 gap ayting 🙂")
        return
    await typing(m)
    try:
        r = await ai.speaking_eval(sp["part"], sp["topic"], sp["points"] or sp["questions"], answer)
    except Exception as ex:
        await fail(m, ex)
        return
    await db.add_result(m.from_user.id, "Speaking", r["overall"], sp["topic"])
    txt = bands_text(r["overall"], r["criteria"])
    txt += f"\n\n💬 {e(r['feedback_uz'])}" + mistakes_text(r["mistakes"])
    txt += f"\n\n🌟 <b>Namuna javob (Band 8):</b>\n<i>{e(r['better_answer'])}</i>\n\n<i>Talaffuz matn orqali baholanmaydi.</i>"
    await send_long(m, txt, reply_markup=kb([[("🔁 Yana savol", f"sp:{sp['part']}"), ("🏠 Menyu", "home")]]))
    await tts_send(m, r["better_answer"], "namuna.mp3")


# ---------------- WRITING ----------------
@dp.callback_query(F.data.startswith("wr:"))
async def wr_new(c: CallbackQuery):
    task = int(c.data[3:])
    s = st(c.from_user.id)
    s["mode"] = "writing"
    await c.answer("Mavzu tayyorlanmoqda...")
    await typing(c.message)
    try:
        d = await ai.writing_task(task)
    except Exception as ex:
        await fail(c.message, ex)
        return
    s["wr"] = d
    mn = 250 if task == 2 else 150
    await c.message.answer(f"📝 <b>Task {task}</b>\n\n<pre>{e(d['prompt'])}</pre>\n\nInshongizni bitta xabarda yuboring (kamida {mn} so'z).")


async def wr_eval(m: Message, essay: str):
    wr = st(m.from_user.id).get("wr") or {"task": 2, "prompt": "(not provided — infer from essay)"}
    if len(essay.split()) < 50:
        await m.answer("Insho juda qisqa (kamida 50 so'z).")
        return
    await m.answer("⏳ Tekshirilmoqda...")
    await typing(m)
    try:
        r = await ai.writing_eval(wr["task"], wr["prompt"], essay)
    except Exception as ex:
        await fail(m, ex)
        return
    await db.add_result(m.from_user.id, f"Writing T{wr['task']}", r["overall"], wr["prompt"])
    txt = f"📄 {r['words']} so'z\n" + bands_text(r["overall"], r["criteria"])
    txt += f"\n\n💬 {e(r['feedback_uz'])}" + mistakes_text(r["mistakes"])
    txt += "\n\n🚀 <b>Ballni oshirish uchun:</b>\n" + "\n".join("• " + e(t) for t in r["tips_uz"])
    txt += f"\n\n🌟 <b>Kirish (Band 8):</b>\n<i>{e(r['improved_intro'])}</i>"
    await send_long(m, txt, reply_markup=kb([[("🔁 Yangi mavzu", f"wr:{wr['task']}"), ("🏠 Menyu", "home")]]))


# ---------------- READING (Telegram quiz) ----------------
@dp.callback_query(F.data.startswith("rd:"))
async def rd_new(c: CallbackQuery):
    lvl = c.data[3:]
    await c.answer("Matn tayyorlanmoqda...")
    m = c.message
    await m.answer("⏳ Matn va savollar tayyorlanmoqda...")
    await typing(m)
    try:
        d = await ai.reading_test(lvl)
    except Exception as ex:
        await fail(m, ex)
        return
    await send_long(m, f"📖 <b>{e(d['title'])}</b>\n\n{e(d['passage'])}")
    await m.answer("👇 Savollarga javob bering:")
    for i, q in enumerate(d["questions"], 1):
        try:
            await bot.send_poll(m.chat.id, question=f"{i}. {q['q']}"[:300],
                                options=[o[:100] for o in q["options"]],
                                type=PollType.QUIZ, correct_option_id=q["answer"],
                                explanation=q["explain_uz"][:200], is_anonymous=False)
        except Exception as ex:
            log.warning("poll xato: %s", ex)
    await db.add_result(c.from_user.id, "Reading", None, d["title"])
    await m.answer("Tugatgach:", reply_markup=kb([[("🔁 Yangi test", f"rd:{lvl}"), ("🏠 Menyu", "home")]]))


# ---------------- LUG'AT ----------------
async def send_words(m: Message, uid: int, topic: str):
    await typing(m)
    try:
        words = await ai.vocab(topic)
    except Exception as ex:
        await fail(m, ex)
        return
    st(uid)["last_words"] = words
    txt = f"🧠 <b>{e(topic)}</b>\n"
    for i, w in enumerate(words, 1):
        txt += f"\n<b>{i}. {e(w['word'])}</b> <i>({e(w['pos'])})</i> — <tg-spoiler>{e(w['uz'])}</tg-spoiler>\n   <i>{e(w['example'])}</i>\n"
    txt += "\n💡 Tarjimani ko'rish uchun yashirin matnni bosing."
    await send_long(m, txt, reply_markup=kb([[("⭐ Hammasini saqlash", "vc:__save"), ("🔊 Talaffuz", "vc:__say")], [("🏠 Menyu", "home")]]))


@dp.callback_query(F.data.startswith("vc:"))
async def vc_cb(c: CallbackQuery):
    arg = c.data[3:]
    uid = c.from_user.id
    st(uid)["mode"] = "lugat"
    if arg == "__save":
        lw = st(uid).get("last_words", [])
        total = await db.save_words(uid, lw)
        await c.answer(f"⭐ Saqlandi! Jami: {total} ta so'z", show_alert=True)
    elif arg == "__say":
        await c.answer()
        lw = st(uid).get("last_words", [])
        await tts_send(c.message, ". ".join(w["word"] for w in lw), "sozlar.mp3")
    elif arg == "__saved":
        await c.answer()
        saved = await db.get_words(uid)
        if not saved:
            await c.message.answer("Hali so'z saqlanmagan.")
            return
        txt = f"⭐ <b>Saqlangan so'zlar ({len(saved)})</b>\n" + "\n".join(f"• <b>{e(w['word'])}</b> — {e(w['uz'])}" for w in saved[-60:])
        await send_long(c.message, txt)
    else:
        await c.answer()
        await send_words(c.message, uid, arg)


# ---------------- KALKULYATORLAR ----------------
TABLES = {
    "L":  [(39, 9), (37, 8.5), (35, 8), (32, 7.5), (30, 7), (26, 6.5), (23, 6), (18, 5.5), (16, 5), (13, 4.5), (10, 4), (8, 3.5), (6, 3), (4, 2.5), (0, 0)],
    "RA": [(39, 9), (37, 8.5), (35, 8), (33, 7.5), (30, 7), (27, 6.5), (23, 6), (19, 5.5), (15, 5), (13, 4.5), (10, 4), (8, 3.5), (6, 3), (4, 2.5), (0, 0)],
    "RG": [(40, 9), (39, 8.5), (37, 8), (36, 7.5), (34, 7), (32, 6.5), (30, 6), (27, 5.5), (23, 5), (19, 4.5), (15, 4), (12, 3.5), (9, 3), (6, 2.5), (0, 0)],
}


@dp.message(Command("overall"))
async def overall(m: Message):
    try:
        v = [float(x.replace(",", ".")) for x in m.text.split()[1:5]]
        assert len(v) == 4 and all(0 <= x <= 9 for x in v)
    except Exception:
        await m.answer("Format: <code>/overall 6.5 7 6 6.5</code>")
        return
    avg = sum(v) / 4
    res = round(avg * 2) / 2   # IELTS: .25 → .5, .75 → keyingi butun
    await m.answer(f"🧮 O'rtacha: {avg:.2f}\n🏆 <b>Overall: {res:.1f}</b>")


@dp.message(Command("band"))
async def band(m: Message):
    try:
        _, sec, raw = m.text.split()[:3]
        sec, raw = sec.upper(), int(raw)
        assert sec in TABLES and 0 <= raw <= 40
    except Exception:
        await m.answer("Format: <code>/band L 30</code> (L, RA yoki RG; 0–40)")
        return
    b = next(b for mn, b in TABLES[sec] if raw >= mn)
    await m.answer(f"✅ {raw}/40 → <b>Band {b:.1f}</b>\n<i>Jadval taxminiy.</i>")


# ---------------- NATIJALAR ----------------
async def show_stats(m: Message, uid: int):
    r = await db.get_results(uid)
    if not r:
        await m.answer("📊 Hali natija yo'q. Mashq qilishni boshlang!", reply_markup=MAIN_KB)
        return

    def avg(t):
        xs = [x["score"] for x in r if x["type"].startswith(t) and x["score"] is not None]
        return (f"{sum(xs)/len(xs):.1f}", len(xs)) if xs else ("–", 0)
    sp, wr = avg("Speaking"), avg("Writing")
    rd = sum(1 for x in r if x["type"] == "Reading")
    txt = (f"📊 <b>Natijalarim</b>\n\n🎤 Speaking o'rtacha: <b>{sp[0]}</b> ({sp[1]} ta)\n"
           f"✍️ Writing o'rtacha: <b>{wr[0]}</b> ({wr[1]} ta)\n📖 Reading testlar: <b>{rd}</b> ta\n"
           f"⭐ Saqlangan so'zlar: <b>{await db.count_words(uid)}</b>\n\n<b>So'nggi natijalar:</b>\n")
    txt += "\n".join(f"{e(x['date'])} · {e(x['type'])} · <b>{'test' if x['score'] is None else x['score']}</b>" for x in r[-10:][::-1])
    rows = [[InlineKeyboardButton(text="🏠 Menyu", callback_data="home")]]
    if WEBAPP_OK:
        rows.insert(0, [app_button("📈 Grafikda ko'rish", "stats")])
    await m.answer(txt, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@dp.message(Command("natijalar"))
async def stats_cmd(m: Message):
    await show_stats(m, m.from_user.id)


@dp.callback_query(F.data == "home")
async def home(c: CallbackQuery):
    st(c.from_user.id)["mode"] = None
    await c.answer()
    await c.message.answer("Bo'limni tanlang 👇", reply_markup=MAIN_KB)


# ---------------- USTOZ va umumiy matn ----------------
async def tutor(m: Message, text: str):
    s = st(m.from_user.id)
    s["history"].append({"role": "user", "content": text})
    s["history"] = s["history"][-16:]
    if s["history"][0]["role"] != "user":
        s["history"].pop(0)
    await typing(m)
    try:
        ans = await ai.tutor(s["history"])
    except Exception as ex:
        s["history"].pop()
        await fail(m, ex)
        return
    s["history"].append({"role": "assistant", "content": ans})
    await send_long(m, md_to_html(ans))


async def plan(m: Message, text: str):
    await m.answer("⏳ Reja tuzilmoqda...")
    await typing(m)
    try:
        ans = await ai.study_plan(text)
    except Exception as ex:
        await fail(m, ex)
        return
    await send_long(m, md_to_html(ans), reply_markup=kb([[("🏠 Menyu", "home")]]))


async def route_text(m: Message, text: str):
    mode = st(m.from_user.id).get("mode")
    if mode == "speaking":
        await sp_eval(m, text)
    elif mode == "writing":
        await wr_eval(m, text)
    elif mode == "lugat":
        await send_words(m, m.from_user.id, text[:60])
    elif mode == "reja":
        await plan(m, text)
    else:  # ustoz yoki tanlanmagan → ustoz
        st(m.from_user.id)["mode"] = "ustoz"
        await tutor(m, text)


@dp.message(F.voice | F.audio)
async def on_voice(m: Message):
    if not STT_OK:
        await m.answer("🎙 Ovozli xabarlar hozircha o'chirilgan. Iltimos, matn bilan yozing.")
        return
    await m.answer("🎧 Tinglanmoqda...")
    try:
        text = await voice_to_text(m)
    except Exception as ex:
        log.warning("STT xato: %r", ex)
        await m.answer("⚠️ Ovozni o'qib bo'lmadi, qaytadan urinib ko'ring.")
        return
    if not text.strip():
        await m.answer("Ovozda gap aniqlanmadi, qaytadan urinib ko'ring.")
        return
    await m.answer(f"📝 <i>Siz aytdingiz:</i>\n{e(text)}")
    await route_text(m, text)


@dp.message(F.text & ~F.text.startswith("/"))
async def on_text(m: Message):
    await route_text(m, m.text)


async def main():
    await db.init(DATABASE_URL, DATA_FILE)
    await ai.attach_db(db)
    await bot.set_my_commands([
        BotCommand(command="start", description="Boshlash"),
        BotCommand(command="menu", description="Asosiy menyu"),
        BotCommand(command="natijalar", description="Natijalarim"),
        BotCommand(command="overall", description="Overall ball: /overall 6.5 7 6 6.5"),
        BotCommand(command="band", description="Javoblar → band: /band L 30"),
    ])
    runner = await webapp.start(BOT_TOKEN)
    if WEBAPP_OK:
        await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text="📱 Ilova", web_app=WebAppInfo(url=WEBAPP_URL)))
        log.info("Mini ilova tugmasi: %s", WEBAPP_URL)
    else:
        await bot.set_chat_menu_button(menu_button=MenuButtonDefault())
        if WEBAPP_URL:
            log.warning("WEBAPP_URL https:// bilan boshlanishi kerak — ilova tugmasi o'chirildi")
    log.info("Bot ishga tushdi (v4). TTS=%s model=%s", ai.TTS_OK, MODEL)
    try:
        await dp.start_polling(bot)
    finally:
        await runner.cleanup()
        await ai.shutdown()
        await db.close()


if __name__ == "__main__":
    asyncio.run(main())
