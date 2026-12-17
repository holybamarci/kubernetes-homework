FROM python:3.12-slim

ARG APP_VERSION=1.0
ARG APP_MESSAGE="Hello from Python!"

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    APP_MODE=server \
    APP_VERSION=${APP_VERSION} \
    APP_MESSAGE=${APP_MESSAGE}

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py .

EXPOSE 5000

CMD ["python", "app.py"]
