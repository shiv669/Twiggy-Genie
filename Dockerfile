FROM python:3.12.16-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000

WORKDIR /app
COPY requirements-linux.lock /app/requirements-linux.lock
RUN python -m pip install --no-cache-dir --disable-pip-version-check -r requirements-linux.lock \
    && useradd --system --uid 10001 --create-home twiggy

COPY --chown=twiggy:twiggy src /app/src
COPY --chown=twiggy:twiggy twiggy /app/twiggy
COPY --chown=twiggy:twiggy scripts /app/scripts
COPY --chown=twiggy:twiggy migrations /app/migrations
COPY --chown=twiggy:twiggy twiggy_genie_v1 /app/twiggy_genie_v1
COPY --chown=twiggy:twiggy certs/rds-ap-southeast-2.crt /app/certs/rds-ap-southeast-2.crt

USER twiggy
EXPOSE 8000
CMD ["sh", "-c", "exec python -m uvicorn server:app --app-dir src --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --no-access-log"]
