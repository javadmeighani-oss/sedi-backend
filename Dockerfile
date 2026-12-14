# syntax=docker/dockerfile:1
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt /tmp/requirements.txt
RUN pip install --upgrade pip \
    && pip install -r /tmp/requirements.txt

# R-187: Sedi's own Persian voice model (alifthi/persian-TTS, pinned revision, CC BY 4.0); the SHA-256 is checked at build AND at runtime.
RUN python - <<'PY'
import hashlib, os, urllib.request
rev = '6187d7638c4f22ec8b1ab79a07f7f369ffd94661'
files = {'model.onnx': '1485d0360f92045b8a682cdfefa9d072cec604399f9e4585edaa2dcf5b77130b',
         'model.onnx.json': '7fd9193e5e1cc80d998535cee64b053e930f5cd28237bbcf9de9c9a7638b07c4'}
os.makedirs('/opt/sedi/voice', exist_ok=True)
for name, sha in files.items():
    url = f'https://huggingface.co/alifthi/persian-TTS/resolve/{rev}/onnx/{name}'
    data = urllib.request.urlopen(url, timeout=300).read()
    assert hashlib.sha256(data).hexdigest() == sha, name
    open(f'/opt/sedi/voice/{name}', 'wb').write(data)
PY

COPY backend ./backend

EXPOSE 8000

CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
