# Milestone 3: Request Submission & ASR Integration - Design Specification

## Overview
Implement request submission functionality allowing users to submit uploaded audio files for transcription via an external ASR service. Requests are processed asynchronously using FastAPI BackgroundTasks, with results stored in the database for retrieval. The `TranscriptionRequest` model stores a `stored_filename` reference (copied from `AudioFile` at creation) but does NOT duplicate file metadata fields (`file_path`, `mime_type`, `file_size`, `sha256_checksum`) — those remain on the `AudioFile` model.

## Architecture & Components

### System Overview
1. **Frontend (Browser)**: User interface for submitting transcription requests
2. **Backend API (FastAPI)**: Handles API requests, coordinates background processing
3. **ASR Service**: External service performing speech-to-text transcription
4. **Database (PostgreSQL)**: Stores transcription request metadata and results
5. **File Storage**: Stores uploaded audio files (reusing existing uploads directory)

### Component Responsibilities

**Frontend**:
- Displays uploads with "Transcribe" button next to each file
- After submission, polls for status updates every 2-3 seconds
- Displays transcript and download button when completed

**Backend API**:
- `POST /requests`: Creates transcription request record (status: pending)
- Schedules background task via FastAPI BackgroundTasks
- `GET /requests/{id}`: Returns request status and result
- `GET /requests`: Lists user's requests with **pagination, search, status filter, and audio_file_id filter**

**Background Processing**:
- Creates its own async DB session for isolation (via `AsyncSessionLocal`)
- Updates request status to "processing"
- Retrieves audio file path from `AudioFile.storage.get_file_path()`
- Calls ASR service with file upload
- On success: Updates request with result text and status "completed"
- On failure: Updates request with error message and status "failed"

**ASR Client Service**:
- Thin wrapper around `httpx.AsyncClient`
- POSTs audio file to ASR service `/transcribe` endpoint
- Handles timeouts, retries, and error responses
- Returns transcription text from ASR service response

**Database**:
- Stores transcription request records with relationships to User and AudioFile
- Tracks status transitions and results

**File Storage**:
- Reuses existing uploads directory structure (`./uploads/<user_id>/<uuid>.<ext>`)
- File path is resolved at processing time from the `AudioFile` record

### Data Flow
1. User clicks "Transcribe" on uploaded file → Frontend
2. Frontend POSTs to `/requests` with audio_file_id → Backend API
3. Backend creates TranscriptionRequest record (status: pending) → Database
4. Backend schedules background task → Background Processing
5. Background task updates status to processing → Database
6. Background task retrieves file path from AudioFile → File Storage
7. Background task calls ASR service with file upload → ASR Service
8. ASR service returns transcription text → Background task
9. Background task updates request with result and status: completed → Database
10. Frontend polls and displays completed transcript → User

## Database Schema

### Transcription Requests Table
```sql
CREATE TABLE transcription_requests (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id UUID NOT NULL REFERENCES users(id),
    audio_file_id UUID NOT NULL REFERENCES audio_files(id),
    status ENUM('pending', 'processing', 'completed', 'failed') NOT NULL DEFAULT 'pending',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    completed_at TIMESTAMP WITH TIME ZONE NULL,
    result_text TEXT NULL,
    error_message TEXT NULL,
    stored_filename VARCHAR NOT NULL  -- Copied from AudioFile at creation time
);
```

**Note:** The following fields that were in the original design have been **removed** from the model because they caused a 500 error on retry due to the `unique=True` constraint on `sha256_checksum` when creating duplicate requests for the same file:
- `file_path`
- `mime_type`
- `file_size`
- `sha256_checksum`

These fields remain on the `AudioFile` model, which is referenced via the `audio_file_id` foreign key.

### Relationships
- Many-to-one with `users` (a user can have many transcription requests)
- Many-to-one with `audio_files` (an audio file can have many transcription requests)

### Key Design Decisions
1. **ENUM for status**: Ensures data integrity at database level
2. **Nullable timestamps**: `completed_at` only set when request finishes
3. **Separate result/error fields**: `result_text` for successes, `error_message` for failures
4. **Foreign key constraints**: Maintains referential integrity with existing tables
5. **stored_filename**: Copied from AudioFile to enable search without joins

### SQLAlchemy Model Features
- UUID primary keys (consistent with User and AudioFile)
- Bidirectional relationships with back_populates and lazy="selectin" to prevent MissingGreenlet errors in async context:
  - `User.transcription_requests` (one-to-many)
  - `AudioFile.transcription_requests` (one-to-many)
  - `TranscriptionRequest.user` (many-to-one)
  - `TranscriptionRequest.audio_file` (many-to-one)
- SQLAlchemy Enum for status field (maps to PostgreSQL ENUM named `requeststatus`)
- No cascade rules (preserve history — requests remain even if audio file is deleted)

## ASR Service Integration

### Integration Overview
The ASR client service handles all communication with the external speech-to-text service.

### Request Format
- Method: POST
- Endpoint: `{ASR_SERVICE_URL}/transcribe` (from environment variable)
- Content-Type: multipart/form-data
- Form field: `file` containing the audio file
- Includes filename and content-type from uploaded file

### Response Format
- Success: 200 OK with JSON `{"text": "transcription result"}`
- Error: 4xx/5xx with JSON error response

### Error Handling & Retry Logic
**Timeout**: Configurable via `ASR_TIMEOUT_SECONDS` (default 120 seconds)

**Retry Conditions** (transient errors):
- Connection errors (network issues)
- Timeout errors
- HTTP 5xx responses (service-side issues)

**No Retry Conditions** (permanent errors):
- HTTP 4xx responses (client errors)

**Retry Strategy**:
- Maximum 2 retries
- Exponential backoff: 1s, 2s delays

## Background Processing

### Implementation
Implemented in request service using FastAPI BackgroundTasks:
1. Request endpoint creates TranscriptionRequest record (status: pending)
2. Schedules background task via `background_tasks.add_task()`
3. Returns immediately with 201 Created and request data
4. Background task (`_process_transcription_request`) creates its own async DB session, updates status to processing, calls ASR client, updates result or error

### Status Transitions
```
pending → processing → [completed OR failed]
```
Note: Once completed or failed, status does not change (no retries in background task)

### Future Enhancement Note
UI retry capability for failed transcripts was implemented in Milestone 4 dashboard via `POST /requests/{request_id}/retry`, which creates a new request by reusing `submit_transcription_request()`.

## API Endpoints

### POST /requests
- **Purpose**: Submit transcription request
- **Auth**: Required (JWT)
- **Input**: JSON `{ "audio_file_id": "uuid" }` (embedded via `Body(embed=True)`)
- **Output**: 201 Created + TranscriptionRequestRead
- **Flow**:
  1. Validate audio_file_id belongs to user
  2. Create DB record (status: pending)
  3. Schedule background task
  4. Return request metadata

### GET /requests/{id}
- **Purpose**: Get request status/result
- **Auth**: Required (JWT)
- **Path**: request_id (UUID)
- **Output**: 200 OK + TranscriptionRequestRead
- **Includes**: status, result_text (if completed), error_message (if failed), timestamps

### GET /requests
- **Purpose**: List user's requests with search, filtering, and pagination
- **Auth**: Required (JWT)
- **Query Params**:
  - `search` (string, optional): Substring match on `stored_filename` or `result_text`
  - `status` (string, optional): Filter by status (pending, processing, completed, failed)
  - `audio_file_id` (string, optional): Filter by audio file ID
  - `page` (int, default 1): Page number (min 1)
  - `size` (int, default 10): Items per page (min 1, max 100)
- **Output**: 200 OK + `{ items: [...], total: int, page: int, size: int, pages: int }`

### POST /requests/{request_id}/retry
- **Purpose**: Retry a failed or completed transcription request (Milestone 4 addition)
- **Auth**: Required (JWT)
- **Path**: request_id (UUID)
- **Output**: 201 Created + TranscriptionRequestRead (the new request)
- **Validation**: Only allows retry if status is `failed` or `completed` (returns 400 otherwise)
- **Flow**:
  1. Find the original request (with ownership check)
  2. Validate status is `failed` or `completed`
  3. Verify associated audio file still exists
  4. Call `submit_transcription_request()` to create a new request
  5. Return the new request

### GET /requests/{id}/download (Milestone 5)
- **Purpose**: Download TXT transcript (not yet implemented — planned for Milestone 5)
- **Auth**: Required (JWT)
- **Output**: 200 OK + PlainTextResponse
- **Headers**: Content-Type: text/plain, Content-Disposition: attachment; filename="transcript.txt"

### Request/Response Models

#### TranscriptionRequestCreate
```python
audio_file_id: UUID4
```

#### TranscriptionRequestRead
```python
id: UUID4
user_id: UUID4
audio_file_id: UUID4
status: str  # Literal['pending', 'processing', 'completed', 'failed']
created_at: datetime
updated_at: datetime
completed_at: Optional[datetime]
result_text: Optional[str]
error_message: Optional[str]
stored_filename: str
```

### Implementation Notes
- Use dependency injection for DB session and current user
- Validate ownership: ensure audio_file_id belongs to current user
- Handle 404 if request not found or not owned by user
- Use HTTPException for error responses (consistent with existing code)
- Return Pydantic models for automatic serialization/documentation

## Testing Strategy

### Test Categories
1. **Unit Tests**: ASR client, request service, repository
2. **Integration Tests**: Request submission, status polling, authentication, retry
3. **Mocking Strategy**: Use httpx.MockTransport or respx to mock HTTP calls

### Test Files
- `tests/test_asr_client.py`: Unit tests for ASR service client
- `tests/test_request_service.py`: Unit tests for background processing logic
- `tests/test_request_submit.py`: Integration test: request submission
- `tests/test_request_status_polling.py`: Integration test: status polling flow
- `tests/test_request_auth.py`: Security tests: authentication required
- `tests/test_request_repo.py`: Unit tests for TranscriptionRequestRepository

### Mocking the ASR Service
- Use `httpx.MockTransport` or `respx` to mock HTTP calls
- Mock successful transcription responses
- Mock various error conditions (400, 500, timeouts)
- Test retry logic with simulated transient failures
- Ensure no actual calls to external ASR service during tests

### Key Test Scenarios

**Success Cases**:
- Valid request submission → 201 with request ID
- Successful transcription → completed status
- Result text properly stored
- Correct status transitions
- Search and pagination return correct results
- Retry creates new request with 201 status

**Failure Cases**:
- Invalid audio_file_id (404)
- Unauthorized access (401)
- ASR service error → failed status
- Error message properly stored
- Retry exhaustion handling
- Retry on non-retryable status returns 400
- Retry on non-existent request returns 404

**Edge Cases**:
- Duplicate requests for same audio file (now works after field removal)
- Large transcription results
- Special characters in transcript
- Concurrent requests for same user
- Status endpoint returns correct fields

### Testing BackgroundTasks
- **Option 1**: Use TestClient with BackgroundTasks - FastAPI runs them synchronously in tests
- **Option 2**: Manually call the background function in tests
- **Recommended**: Combine Option 1 for integration tests and Option 2 for unit tests

## Dependencies
- No new external dependencies required (uses existing httpx, pytest)
- Leverages existing project structure and patterns from Milestones 0-2