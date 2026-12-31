FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PHISH_HOST=0.0.0.0 PHISH_PORT=5000 PHISH_BEHIND_PROXY=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py cloner.py capture.py ./
COPY templates ./templates
COPY static ./static

RUN mkdir -p /app/data/clones
EXPOSE 5000
CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "2", "--threads", "8", "--timeout", "90", "app:app"]
