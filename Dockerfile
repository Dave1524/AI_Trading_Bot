# PolyScalper AI — Single image for all agents and dashboard
# PYTHONPATH=src; agents run via scripts/run_agent.py AGENT=name
FROM node:20-alpine AS dashboard-build
WORKDIR /app
COPY package*.json ./
COPY vite.config.ts tsconfig*.json eslint.config.js index.html ./
COPY frontend/ ./frontend/
COPY public/ ./public/
RUN npm ci || npm install
RUN npm run build

FROM python:3.11-slim

WORKDIR /app

# Install deps (no keys in image)
COPY requirements.txt pyproject.toml ./
RUN pip install --no-cache-dir -r requirements.txt

# Docker CLI + Compose plugin so dashboard_api can run "docker compose" via mounted socket
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates curl \
    && install -m 0755 -d /etc/apt/keyrings \
    && curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc \
    && chmod a+r /etc/apt/keyrings/docker.asc \
    && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian bookworm stable" > /etc/apt/sources.list.d/docker.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends docker-ce-cli docker-compose-plugin \
    && apt-get remove -y curl \
    && rm -rf /var/lib/apt/lists/*

COPY config/ config/
COPY src/ src/
COPY scripts/ scripts/
COPY docker-compose.yml ./
# Empty .env so "docker compose up" from dashboard container does not fail (narrative_agent has env_file: .env)
RUN touch .env
COPY --from=dashboard-build /app/dist ./dist

ENV PYTHONPATH=/app/src
ENV PYTHONUNBUFFERED=1

# Default: run agent dispatcher; override command per service
ENTRYPOINT ["python", "scripts/run_agent.py"]
