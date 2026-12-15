FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONFAULTHANDLER=1 \
    PIP_NO_CACHE_DIR=1

RUN groupadd --system --gid 10001 raidhub \
    && useradd --system --uid 10001 --gid 10001 \
       --no-create-home --home-dir /nonexistent \
       --shell /usr/sbin/nologin raidhub

WORKDIR /app
COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --disable-pip-version-check -r requirements.txt

COPY --chown=root:root app.py index.html maintenance.html entrypoint.sh ./
RUN chmod 0444 app.py index.html maintenance.html requirements.txt \
    && chmod 0555 entrypoint.sh \
    && mkdir -p /tmp \
    && chown root:root /app /tmp

USER 10001:10001
EXPOSE 8000
ENTRYPOINT ["/app/entrypoint.sh"]
