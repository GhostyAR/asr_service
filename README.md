# ASR Service Management System

A web-based system for managing speech-to-text transcription requests, built with FastAPI, PostgreSQL, and Bootstrap 5.

## Features

- User registration and JWT authentication
- Audio file upload with drag-and-drop UI, progress bar, and MIME validation
- Content-addressable file storage with cross-user deduplication
- Transcription request submission with background processing
- ASR service integration (retry logic, exponential backoff)
- Request status tracking (pending → processing → completed/failed)
- Request retry, TXT export, and audio playback with waveforms
- Responsive dashboard with search, filtering, and pagination

## Tech Stack

- **Backend:** Python 3.12, FastAPI, SQLAlchemy 2.0 (async), asyncpg, PostgreSQL
- **Auth:** JWT access tokens, bcrypt password hashing
- **Frontend:** Jinja2 templates, Bootstrap 5, vanilla ES6+ JavaScript, wavesurfer.js
- **Infrastructure:** Docker Compose, Alembic migrations, loguru (structured JSON logs)

## Prerequisites

- Docker and Docker Compose

## Quick Start

```bash
# 1. Copy environment file and fill in values
cp .env.example .env

# 2. Start the stack
docker compose up --build

# 3. Visit the app
#    - App: http://localhost:8000
#    - API docs (Swagger): http://localhost:8000/docs
#    - ReDoc: http://localhost:8000/redoc
#    - Health: http://localhost:8000/health
```

## Development

```bash
# Run the development server
make dev

# Run tests (inside container — required by project rules)
make test

# Restart container after tests (they drop tables)
docker compose restart asr_app

# Apply migrations
make migrate-up

# View logs
make logs

# Seed data
make seed
```

## API Endpoints

### Authentication
- `POST /api/v1/auth/register` — Register a new user
- `POST /api/v1/auth/login` — Login (returns JWT + sets cookie)
- `GET /api/v1/auth/me` — Get current user info

### File Uploads
- `POST /api/v1/uploads/upload` — Upload an audio file (multipart/form-data)
- `GET /api/v1/uploads/files` — List user's files (search + pagination)
- `GET /api/v1/uploads/files/{file_id}/download` — Download an audio file

### Transcription Requests
- `POST /api/v1/requests/` — Submit a transcription request
- `GET /api/v1/requests/{request_id}` — Get request details
- `GET /api/v1/requests` — List requests (search, status, pagination)
- `POST /api/v1/requests/{request_id}/retry` — Retry a failed/completed request
- `GET /api/v1/requests/{request_id}/download` — Download transcript as TXT

## Environment Variables

See `.env.example` for all required variables. Key settings:

| Variable | Description | Default |
|----------|-------------|---------|
| `POSTGRES_USER` | PostgreSQL username | - |
| `POSTGRES_PASSWORD` | PostgreSQL password | - |
| `POSTGRES_DB` | PostgreSQL database name | - |
| `SECRET_KEY` | JWT signing secret | - |
| `ALGORITHM` | JWT algorithm | HS256 |
| `ASR_SERVICE_URL` | ASR service base URL | - |
| `ASR_TIMEOUT_SECONDS` | ASR request timeout | 30.0 |
| `UPLOAD_DIR` | Upload directory path | ./uploads |
| `DEBUG` | Enable debug mode | True |

## Logging

Structured JSON logs are emitted to stdout via loguru. Each log entry includes timestamp, level, message, module, and function info. In Docker, view with:

```bash
docker compose logs -f asr_app
```

## Project Structure

```
app/
  api/        # Route definitions
  core/       # Config, security, utilities, logging
  db/         # SQLAlchemy models, session, repositories
  schemas/    # Pydantic models
  services/   # Business logic (ASR integration, file processing)
templates/    # Jinja2 HTML templates
static/       # CSS, JS, and third-party assets
tests/        # Test suite (unit + integration)
alembic/      # Database migrations
mock_asr_service/  # Mock ASR service for development
```

## Testing

Tests must be run inside the Docker container (Python dependencies cannot be resolved locally):

```bash
make test
```

After running tests, restart the container — the test suite drops all database tables:

```bash
docker compose restart asr_app
```
