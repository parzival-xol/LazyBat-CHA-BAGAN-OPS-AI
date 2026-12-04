FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
COPY starter/requirements.txt /app/starter/requirements.txt
RUN pip install --no-cache-dir -r starter/requirements.txt
COPY starter /app/starter
COPY fixtures /app/fixtures
ENV OPS_DATABASE=/data/platform.sqlite3
EXPOSE 8000
CMD ["python", "starter/server.py", "--host", "0.0.0.0", "--port", "8000"]
