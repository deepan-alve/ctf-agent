# The team hub is a single standalone file with three small deps.
FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir fastapi "uvicorn[standard]" click
COPY hub.py .
EXPOSE 9000
ENTRYPOINT ["python", "hub.py"]
