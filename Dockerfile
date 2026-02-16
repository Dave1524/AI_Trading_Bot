# PolyScalper AI — Single image for all agents and dashboard
# PYTHONPATH=src; agents run via scripts/run_agent.py AGENT=name
FROM node:20-alpine AS dashboard-build
WORKDIR /app/dashboard
COPY dashboard/package*.json ./
RUN npm ci 2>/dev/null || npm install
COPY dashboard/ ./
RUN npm run build

FROM python:3.11-slim

WORKDIR /app

# Install deps (no keys in image)
COPY requirements.txt pyproject.toml ./
RUN pip install --no-cache-dir -r requirements.txt

COPY config/ config/
COPY src/ src/
COPY scripts/ scripts/
COPY --from=dashboard-build /app/dashboard/dist ./dashboard/dist

ENV PYTHONPATH=/app/src
ENV PYTHONUNBUFFERED=1

# Default: run agent dispatcher; override command per service
ENTRYPOINT ["python", "scripts/run_agent.py"]
