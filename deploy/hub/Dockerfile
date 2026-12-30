# The team hub: the shared board plus the live team dashboard.
# Build from the repo root so the backend paths resolve:
#   sudo docker build -t ctf-hub:local -f deploy/hub/Dockerfile .
# Only the light modules are copied; models.py lazy-imports the heavy ML stack,
# which the hub never touches, so there is no boto3 / pydantic-ai in the image.
FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir fastapi "uvicorn[standard]" click pyyaml
COPY backend/__init__.py backend/hub.py backend/fleet.py backend/models.py backend/tracing.py backend/
COPY backend/dashboard_static/ backend/dashboard_static/
EXPOSE 9000
ENTRYPOINT ["python", "-m", "backend.hub"]
CMD ["--port", "9000", "--host", "0.0.0.0", "--work", "/data"]
