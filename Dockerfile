# One image: the web app is built once and served by the API, so page, API and WebSocket share an origin.
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 ENV=production WEB_DIR=/app/web
WORKDIR /app
COPY backend/requirements.lock ./
RUN pip install --no-cache-dir --no-deps -r requirements.lock
COPY backend/app ./app
# Compiled now, once. Otherwise every start on a small server would spend 4 seconds on it.
RUN python -m compileall -q app
COPY --from=web /web/out ./web
RUN useradd --system --home /app fan && chown -R fan /app
USER fan
EXPOSE 8000
# One process per container: scale with more containers and REDIS_URL, not with --workers.
CMD ["python", "-m", "app", "--host", "0.0.0.0"]
