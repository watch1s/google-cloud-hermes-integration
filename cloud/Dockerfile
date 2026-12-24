FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir Flask==3.1.2 gunicorn==23.0.0 google-cloud-firestore==2.21.0 requests==2.32.5
COPY policy.py app.py ./
CMD ["gunicorn","-b",":8080","--threads","6","--timeout","45","app:app"]
