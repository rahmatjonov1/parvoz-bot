# Parvoz IELTS — bot + Mini App API + statik frontend (bitta Python jarayoni)
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    WEBAPP_HOST=0.0.0.0 \
    WEBAPP_PORT=8080

WORKDIR /srv/parvoz

# Avval faqat kutubxonalar — kod o'zgarsa ham bu qatlam keshdan olinadi
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app/ app/
COPY webapp/ webapp/

# root'siz foydalanuvchi; data/ (audio, listening, usage) volume'da saqlanadi
RUN useradd --create-home --uid 10001 parvoz && mkdir -p data && chown parvoz:parvoz data
USER parvoz
VOLUME ["/srv/parvoz/data"]

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/', timeout=4).status == 200 else 1)"

CMD ["python", "app/bot.py"]
