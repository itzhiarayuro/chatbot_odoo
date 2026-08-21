FROM python:3.12-slim

WORKDIR /app

# Dependencias del sistema mínimas (httpx no necesita nada extra)
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
 && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./api/requirements.txt
RUN pip install --no-cache-dir -r ./api/requirements.txt

# El código usa imports relativos (from .config import ...), así que necesita
# vivir bajo un paquete "api/" también dentro de la imagen — igual que en local.
COPY . ./api/

# Cloud Run inyecta PORT; uvicorn lo respeta.
ENV PORT=8080

CMD ["sh", "-c", "uvicorn api.main:app --host 0.0.0.0 --port ${PORT}"]
