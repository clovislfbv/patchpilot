FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --default-timeout=120 --retries 10 -r requirements.txt

COPY patchpilot ./patchpilot
COPY analysis ./analysis
COPY registry ./registry
COPY scenarios ./scenarios
COPY tests ./tests
COPY pytest.ini .

# Utilisateur non root : l'agent et les tests des projets ne s'exécutent jamais en root.
RUN useradd --create-home --uid 1000 agent \
    && mkdir -p runs results \
    && chown -R agent:agent /app
USER agent

ENTRYPOINT ["python", "-m", "patchpilot"]
CMD ["check"]
