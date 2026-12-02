FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY pyproject.toml ./
COPY snapp_bridge ./snapp_bridge
RUN pip install --no-cache-dir . && groupadd --gid 10001 bridge && \
    useradd --uid 10001 --gid bridge --no-create-home bridge

COPY alembic.ini ./
COPY migrations ./migrations

USER bridge
EXPOSE 8000
CMD ["uvicorn", "snapp_bridge.main:create_app", "--factory", "--host=0.0.0.0", "--port=8000", "--no-proxy-headers", "--no-access-log"]
