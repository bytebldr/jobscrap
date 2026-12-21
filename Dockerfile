FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md ./
COPY api.py utils.py ./
COPY jobscrap ./jobscrap

RUN pip install --no-cache-dir ".[api]"

ENV JOBSCRAP_DB_PATH=/data/jobs.db
EXPOSE 8000
VOLUME ["/data"]

CMD ["jobscrap", "serve", "--host", "0.0.0.0", "--port", "8000"]
