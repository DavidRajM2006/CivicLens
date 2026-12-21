FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /srv/app
COPY requirements.txt requirements-embeddings.txt ./
ARG INSTALL_EMBEDDINGS=false
RUN pip install --no-cache-dir -r requirements.txt \
 && if [ "$INSTALL_EMBEDDINGS" = "true" ]; then pip install --no-cache-dir -r requirements-embeddings.txt; fi
COPY . .
RUN useradd --system --uid 10001 civiclens && mkdir -p /srv/uploads /srv/models && chown civiclens /srv/uploads /srv/models
USER civiclens
EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --no-access-log"]
