FROM mcr.microsoft.com/playwright/python:v1.66.0-noble
RUN python -m pip install --no-cache-dir uv==0.9.18
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --extra firestore --no-install-project
COPY src/ src/
RUN uv sync --locked --no-dev --extra firestore --no-editable && mkdir data && chown pwuser data
COPY docker-entrypoint.sh /app/
ENV SUSCINE_BROWSER=chromium PATH="/app/.venv/bin:$PATH"
USER pwuser
ENTRYPOINT ["sh", "/app/docker-entrypoint.sh"]
CMD ["worker", "--plan"]
