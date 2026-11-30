# Compile the browser bundle in a separate stage so Node stays out of the running app.
FROM node:24-alpine AS frontend
# Keep dependency installs reusable when only component code changes.
WORKDIR /build
# Copy the pinned dependency graph first.
COPY frontend/package*.json ./
# Reproduce the versions verified during development.
RUN npm ci --no-audit --no-fund
# Include the Svelte source, artwork and Vite configuration.
COPY frontend/ ./
# Produce the static site that FastAPI will serve.
RUN npm run build

# Run the API and compiled site together on a single origin.
FROM python:3.12-slim
# Flush logs immediately and avoid writing bytecode next to source.
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DB_PATH=/app/data/workshop.sqlite3
# Resolve relative paths consistently.
WORKDIR /app
# Install only runtime Python dependencies.
COPY requirements.txt .
# Avoid retaining package-download caches in the image.
RUN pip install --no-cache-dir -r requirements.txt
# Copy the API, catalog snapshot and order-mail worker.
COPY backend/ ./backend/
# Copy only compiled assets from the Node stage.
COPY --from=frontend /build/dist ./frontend/dist
# Create an unprivileged account and a writable persistent data directory.
RUN useradd --system --uid 10001 workshop && mkdir /app/data && chown workshop /app/data
# Run requests and mail delivery with restricted permissions.
USER workshop
# Use one process to coordinate SMTP delivery and the Scryfall request limit.
CMD ["python", "-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--proxy-headers", "--no-server-header"]
