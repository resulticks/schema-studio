# --- build the React editor
FROM node:22-slim AS ui
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build -- --outDir /ui/dist

# --- Schema Studio: extractor + DocGen + OntoView
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 STUDIO_DATA_DIR=/data
WORKDIR /app
COPY requirements.txt requirements-drivers.txt ./
ARG INSTALL_DRIVERS=true
RUN pip install --no-cache-dir -r requirements.txt \
 && if [ "$INSTALL_DRIVERS" = "true" ]; then pip install --no-cache-dir -r requirements-drivers.txt; fi
COPY studio ./studio
COPY extractor ./extractor
COPY docgen ./docgen
COPY ontoview ./ontoview
COPY --from=ui /ui/dist ./extractor/static
RUN useradd --create-home --uid 10001 svc && mkdir -p /data && chown -R svc /data
USER svc
EXPOSE 8080
VOLUME ["/data"]
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8080/studio/health')"
# One worker: re-entered passwords, project locks and running documentation jobs live in process memory.
CMD ["python", "-m", "studio", "serve", "--host", "0.0.0.0", "--port", "8080"]
