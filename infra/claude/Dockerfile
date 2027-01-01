# syntax=docker/dockerfile:1
# Passerelle et mandataire de « Mon Claude » (ADR 0047). Bibliotheque standard seulement.
# Claude Code n'est PAS ici : le depot et ses images sont publics, ce serait le redistribuer. Il est
# telecharge chez Anthropic par fetch-claude.sh, puis monte en lecture seule dans /opt/claude.
# Meme image de base, meme empreinte que backend/Dockerfile.
FROM python:3.13-slim@sha256:e48f59cdba69a3cbd9ed2cf0f348d90d45a8d350d98134cf1070bc106ee9ed90

RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin claude
WORKDIR /app
COPY --chmod=0444 check.py gateway.py lock.py proxy.py ./
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER 10001
EXPOSE 8080
CMD ["python", "/app/gateway.py"]
