# syntax=docker/dockerfile:1

FROM python:3.14-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY manage.py ./
COPY sign_language_learning_web_app/ ./sign_language_learning_web_app/
COPY learning/ ./learning/
COPY static/ ./static/
COPY templates/ ./templates/
RUN python manage.py collectstatic --noinput

ENV DJANGO_ENV=production
USER 10001:10001
EXPOSE 8080

CMD ["gunicorn", "--bind", "0.0.0.0:8080", "--threads", "4", "--timeout", "60", "sign_language_learning_web_app.wsgi:application"]
