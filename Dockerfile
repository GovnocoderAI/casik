FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend backend
COPY frontend/public frontend/public

USER 65534:65534
ENTRYPOINT ["python", "-m", "backend.app.main"]
