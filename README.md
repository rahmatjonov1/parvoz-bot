# Parvoz IELTS — Telegram bot

AI ustoz bilan IELTS'ga tayyorlaydigan Telegram bot.

**Bo'limlar:** 🤖 AI Ustoz · 🔴 Jonli Speaking (Gemini Live, mock test) · 🎧 Listening (AI ovoz) · ✍️ Writing tekshiruv · 📖 Reading · 📘 Grammatika · 🧠 Lug'at · 🗓️ O'qish rejasi · 📈 AI tahlil · 🧮 Kalkulyator · 📊 Natijalar · 🛠 Admin panel

## AI modellari (har biri o'z vazifasida)

| Vazifa | Model | Qayerda |
|---|---|---|
| Writing, Reading, Grammar, Vocab, AI Ustoz, baholash | `gemini-3.5-flash-lite` (zaxira `gemini-3.1-flash-lite`) | `app/ai/teacher.py` |
| Jonli ovozli suhbat (Speaking Part 1–3, mock) | `gemini-3.8-live` | `app/ai/live.py`, `webapp/js/live.js` |
| Listening audio (1–3 gapiruvchi) | `gemini-3.8-flash-lite-tts` (zaxira `gemini-3.8-flash-tts`) | `app/ai/tts.py`, `app/ai/listening.py` |

Hammasi Gemini API **Free tier**'da ishlaydi (billing yoqilmagan). Modellar va limitlar `.env` dan o'zgartiriladi — `.env.example` ga qarang.

**Xavfsizlik va tejamkorlik:**
- Jonli suhbatda brauzer API kalitni ko'rmaydi: backend bir martalik *ephemeral token* beradi; imtihonchi ko'rsatmasi, model va ovoz token ichida qulflangan. Token muddati = sessiya limiti.
- Listening audio bir marta yaratiladi, `data/` da saqlanadi va boshqa o'quvchilarga ham beriladi. Grammar va Vocab javoblari keshlanadi.
- Har bir foydalanuvchiga kunlik limit (matn so'rovlari, jonli suhbat daqiqalari, yangi audio). Ishlatilish `data/usage.json` da, **Admin panel**da ko'rinadi (`ADMIN_IDS`).
- Billing yoqilsa (`GEMINI_BILLING_ENABLED=true`), `AI_MONTHLY_BUDGET_USD` ga yetganda AI so'rovlari avtomatik to'xtaydi.

## 1. Kerakli narsalar

1. **Bot token.** Telegramda [@BotFather](https://t.me/BotFather) ga yozing → `/newbot` → bot nomi va username'ini bering → token beriladi.
2. **Gemini API kalit (bepul).** [aistudio.google.com/apikey](https://aistudio.google.com/apikey) ga Google akkaunt bilan kiring → *Create API key* → `AIza...` kalitni nusxalang. Bepul tarifda kunlik limit bor.
3. **Python 3.10+** o'rnatilgan kompyuter yoki server.
4. **PostgreSQL 14+.** Windows: [postgresql.org/download/windows](https://www.postgresql.org/download/windows/) (o'rnatishda `postgres` foydalanuvchisiga parol qo'yasiz). So'ng baza yarating:

   ```bat
   psql -U postgres -c "CREATE DATABASE parvoz;"
   ```

   `.env` ga yozing: `DATABASE_URL=postgresql://postgres:PAROLINGIZ@localhost:5432/parvoz`

   Jadvallar (`users`, `results`, `words`) bot birinchi marta yonganda avtomatik yaratiladi.

## 2. O'rnatish (Windows)

```bat
cd parvoz-bot
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

`.env` faylini Notepad'da ochib, `BOT_TOKEN` va `GEMINI_API_KEY` ni yozing.

## 3. Ishga tushirish

```bat
python app\bot.py
```

"Bot ishga tushdi" yozuvi chiqsa — Telegramda botingizga `/start` yozing.

> Bot faqat shu oyna ochiq turganda ishlaydi. Doimiy ishlashi uchun serverga qo'ying (pastga qarang).

## 4. Ovoz funksiyalari

- **Jonli suhbat** — Gemini Live: mikrofon → Google (WebSocket) → ovozli javob. Quloqchin tavsiya etiladi; AI gapirayotganda mikrofon o'zi pauza qiladi.
- **Ovozli javobni matnga aylantirish** — Gemini'ning o'zi bajaradi (qo'shimcha o'rnatish shart emas).
- **Listening audio** — Gemini TTS (bir marta yaratilib, qayta ishlatiladi).
- **Savolni ovozda yuborish** — `gTTS` (bepul, internet kerak).

## 5. Mini ilova (Telegram Web App)

Bot ichida ochiladigan ilova — botning barcha bo'limlari bir joyda: 🏠 bosh sahifa (joriy daraja, grafik, haftalik faollik), 🤖 AI Ustoz (chat + ovoz), 🎤 Speaking (mikrofon bilan), ✍️ Writing (qoralama saqlanadi), 📖 Reading (darhol tekshirish), 🧠 Lug'at (kartochkalar, AI yangi so'zlar), 🗓️ O'qish rejasi, 🧮 Kalkulyator, 📊 Natijalar.

Papkalar tuzilishi:

```
parvoz-bot/
├── app/              Python backend
│   ├── bot.py          Telegram bot (asosiy fayl)
│   ├── ai/             Gemini xizmatlari
│   │   ├── config.py     vazifa → model, limitlar, narxlar
│   │   ├── router.py     qayta urinish, zaxira model, kesh
│   │   ├── teacher.py    AI Teacher (Flash-Lite)
│   │   ├── live.py       Gemini Live (ephemeral token)
│   │   ├── tts.py        Gemini TTS + gTTS
│   │   ├── listening.py  Listening materiallari
│   │   └── usage.py      ishlatilish va limitlar
│   ├── db.py           PostgreSQL
│   └── webapp.py       Mini ilova serveri (API)
├── webapp/           Mini ilova frontendi (HTML, CSS, JS)
├── data/             audio, listening, usage.json (git'ga tushmaydi)
├── scripts/start.bat Bir bosishda ishga tushirish (Docker'siz)
├── tools/            cloudflared.exe (HTTPS tunnel, git'ga tushmaydi)
├── Dockerfile, docker-compose.yml, docker-compose.dev.yml
├── .env              Maxfiy kalitlar (.env.example dan nusxa, git'ga tushmaydi)
└── requirements.txt
```

| Fayl | Vazifasi |
|---|---|
| `app/ai/` | Barcha Gemini chaqiruvlari (bot ham, ilova ham shundan foydalanadi) |
| `webapp/js/live.js` | Jonli suhbat: WebSocket protokoli, mikrofon (16 kHz), karnay (24 kHz) |
| `app/db.py` | PostgreSQL |
| `app/webapp.py` | Ilova backend'i (aiohttp, bot bilan birga `http://127.0.0.1:8080`) |
| `webapp/index.html`, `css/app.css` | Ilova qobig'i va dizayni |
| `webapp/js/core.js` | API, ikonkalar, umumiy UI |
| `webapp/js/main.js` | Sahifalar orasida yurish |
| `webapp/js/pages/*.js` | Har bir bo'lim alohida modul |

- Har bir so'rov Telegram `initData` imzosi bilan tekshiriladi — boshqa birov sizning ma'lumotingizni ko'ra olmaydi.
- AI so'rovlari har bir foydalanuvchi uchun cheklangan: bir vaqtda 2 ta, 10 daqiqada 40 ta.
- Speaking'da ovoz 16 kHz WAV qilib yoziladi va Gemini matnga aylantiradi. Mikrofon ishlamasa, matn bilan yozish mumkin.

**Brauzerda ko'rish (Telegram'siz):** `.env` da `WEBAPP_DEV_USER=<telegram id>` bo'lsin, so'ng

```bat
venv\Scripts\python app\webapp.py
```

va brauzerda `http://127.0.0.1:8080` ni oching. (Bot ishlayotgan bo'lsa, `WEBAPP_PORT=8081` qilib ishga tushiring.)

**Telegram'da ochish:** Telegram faqat HTTPS manzilni qabul qiladi. Sinash uchun bepul tunnel:

1. [cloudflared](https://github.com/cloudflare/cloudflared/releases/latest) dan `cloudflared-windows-amd64.exe` ni yuklab, `tools/cloudflared.exe` deb saqlang (allaqachon bor).
2. Botni yoqing (`scriptsstart.bat`), boshqa terminalda: `tools\cloudflared.exe tunnel --url http://localhost:8080`
3. Chiqqan `https://....trycloudflare.com` manzilni `.env` ga yozing: `WEBAPP_URL=https://....trycloudflare.com`
4. Botni qayta ishga tushiring — chatda **📱 Ilova** tugmasi paydo bo'ladi.

> trycloudflare manzili har safar o'zgaradi. Doimiy ishlashi uchun domen + server kerak.

## 6. Docker bilan ishga tushirish (lokal)

Kerak: [Docker Desktop](https://www.docker.com/products/docker-desktop/) (Windows'da avval admin PowerShell'da `wsl --install` va qayta yoqish).

`.env` da `POSTGRES_PASSWORD` bo'lsin (`.env.example` ga qarang), so'ng:

```bat
:: production rejim (bot + ilova + PostgreSQL)
docker compose up -d --build
docker compose logs -f app

:: development rejim (kod jonli ulanadi + bepul HTTPS tunnel)
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build
```

- PostgreSQL ma'lumotlari `pgdata` volume'da, audio va statistika `appdata` volume'da — `docker compose down` dan keyin ham saqlanadi (`down -v` esa **o'chiradi**).
- Jadvallar bot birinchi yonganda avtomatik yaratiladi.
- Lokal bazadagi eski ma'lumotni ko'chirish: `pg_dump -U postgres -d parvoz -Fc -f parvoz.dump`, keyin `docker compose cp parvoz.dump db:/tmp/` va `docker compose exec db pg_restore -U parvoz -d parvoz --clean --if-exists /tmp/parvoz.dump`.
- API kalitlar image ichiga yozilmaydi (`.dockerignore`), faqat ishga tushganda `.env` dan o'qiladi.

## 7. Serverga qo'yish (24/7)

Arzon VPS (Linux) yoki Railway / Render kabi xizmatlar:

```bash
sudo apt install python3-venv
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
nohup python app/bot.py &
```

Yaxshiroq usul — `systemd` service yoki `pm2` (bot o'chsa avtomatik qayta yonadi).

## Eslatmalar

- Foydalanuvchilar, natijalar va saqlangan so'zlar PostgreSQL'da saqlanadi (`db.py`). Eski `data.json` bo'lsa, birinchi ishga tushishda bazaga ko'chiriladi va `data.json.migrated` deb qayta nomlanadi.
- Suhbat tarixi xotirada turadi: bot qayta yonsa tozalanadi.
- AI baholari taxminiy; bu rasmiy IELTS materiali emas.
- Bepul limit tugasa, bot "1 daqiqadan keyin qayta urinib ko'ring" deydi. Ko'p foydalanuvchi bo'lsa, AI Studio'da billing ulab limitni oshirish mumkin.
- Gemini Pro (Google One) obunasi API limitiga ta'sir qilmaydi — API alohida.
