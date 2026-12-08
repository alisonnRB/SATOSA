FROM python:3.12-slim
RUN pip install --no-cache-dir flask authlib requests
WORKDIR /app
COPY app.py smoke_test.py ./
COPY templates ./templates
CMD ["python", "app.py"]
