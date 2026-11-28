# Single image: React build served by Django (WhiteNoise) on one origin, gunicorn for the API.
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN VITE_BASE=/static/ npm run build

FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 FRONTEND_DIST=/app/frontend_dist
WORKDIR /app
COPY backend/ ./
RUN pip install --no-cache-dir . && useradd --system --uid 1000 app
COPY --from=web /web/dist /app/frontend_dist
COPY deploy/start.sh /app/start.sh
RUN DJANGO_SECRET_KEY=build-only-not-used-at-runtime python manage.py collectstatic --noinput && chmod 755 /app/start.sh
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/api/health/' % os.environ.get('PORT', '8000'), timeout=4)"
# Migrations, read-only role, job recovery, optional superuser/demo data, optional in-container worker, gunicorn.
CMD ["/app/start.sh"]
