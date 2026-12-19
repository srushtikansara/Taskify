FROM python:3.12-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app app
COPY static static
ENV DB_PATH=/data/tracker.db PORT=8000
RUN mkdir -p /data
CMD ["sh","-c","uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
