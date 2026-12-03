FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --upgrade pip && pip install --no-cache-dir -r requirements.txt

# The assistant's analysis sandbox needs bubblewrap AND unprivileged user namespaces, which Docker blocks by default
# (run with a seccomp profile that allows them). Without it the analysis tool is simply not offered.
# RUN apt-get update && apt-get install -y --no-install-recommends bubblewrap && rm -rf /var/lib/apt/lists/*

COPY . .

RUN chmod +x entrypoint.sh
RUN python manage.py collectstatic --noinput || true

EXPOSE 8003

ENTRYPOINT ["./entrypoint.sh"]
# threads: an assistant answer is streamed and holds its worker for several seconds; with plain sync workers a few open
# chats would block the whole ERP. --timeout is for such long answers.
CMD ["gunicorn", "config.wsgi:application", "--bind", "0.0.0.0:8003", "--workers", "3", "--worker-class", "gthread", "--threads", "8", "--timeout", "120"]
