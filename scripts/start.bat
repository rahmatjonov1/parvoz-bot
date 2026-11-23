@echo off
cd /d "%~dp0.."
rem PostgreSQL (conda bilan o'rnatilgan) ishlamayotgan bo'lsa yoqamiz
set "PGBIN=%USERPROFILE%\pgsql\Library\bin"
set "PGDATA=%USERPROFILE%\pgsql-data"
if exist "%PGBIN%\pg_ctl.exe" (
  "%PGBIN%\pg_ctl.exe" -D "%PGDATA%" status >nul 2>&1 || (
    echo PostgreSQL ishga tushirilmoqda...
    "%PGBIN%\pg_ctl.exe" -D "%PGDATA%" -l "%PGDATA%\server.log" -o "-p 5432 -c listen_addresses=localhost" start
  )
)
if not exist venv (
  echo Birinchi marta: virtual muhit yaratilmoqda...
  python -m venv venv
)
call venv\Scripts\activate
echo Kutubxonalar tekshirilmoqda...
pip install -q -r requirements.txt
python app\bot.py
pause
