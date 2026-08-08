# Milestone 3: Request Submission & ASR Integration - Design Specification

## Overview
Implement request submission functionality allowing users to submit uploaded audio files for transcription via an external ASR service. Requests are processed asynchronously using FastAPI BackgroundTasks, with results stored in the database for retrieval.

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
- `GET /requests`: Lists user's requests with filtering/pagination (for dashboard)

**Background Processing**:
- Updates request status to "processing"
- Retrieves audio file path from database
- Calls ASR service with file upload
- On success: Updates request with result text and status "completed"
- On failure: Updates request with error message and status "failed"

**ASR Client Service**:
- Thin wrapper around httpx.AsyncClient
- POSTs audio file to ASR service `/transcribe` endpoint
- Handles timeouts, retries, and error responses
- Returns transcription text from ASR service response

**Database**:
- Stores transcription request records with relationships to User and AudioFile
- Tracks status transitions and results

**File Storage**:
- Reuses existing uploads directory structure (`./uploads/<user_id>/<uuid>.<ext>`)

### Data Flow
1. User clicks "Transcribe" on uploaded file → Frontend
2. Frontend POSTs to `/requests` with audio_file_id → Backend API
3. Backend creates TranscriptionRequest record (status: pending) → Database
4. Backend schedules background task → Background Processing
5. Background task updates status to processing → Database
6. Background task retrieves file path → File Storage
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
    error_message TEXT NULL
);
```

### Relationships
- Many-to-one with `users` (a user can have many transcription requests)
- Many-to-one with `audio_files` (an audio file can have many transcription requests)

### Key Design Decisions
1. **ENUM for status**: Ensures data integrity at database level
2. **Nullable timestamps**: `completed_at` only set when request finishes
3. **Separate result/error fields**: `result_text` for successes, `error_message` for failures
4. **Foreign key constraints**: Maintains referential integrity with existing tables

### SQLAlchemy Model Features
- UUID primary keys (consistent with User and AudioFile)
- Bidirectional relationships with back_populates and lazy="selectin" to prevent MissingGreenlet errors in async context:
  - `User.transcription_requests` (one-to-many)
  - `AudioFile.transcription_requests` (one-to-many)
  - `TranscriptionRequest.user` (many-to-one)
  - `TranscriptionRequest.audio_file` (many-to-one)
- SQLAlchemy Enum for status field (maps to PostgreSQL ENUM)
- Proper cascading rules (no cascade, preserve history)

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
2. Defines async inner function that:
   - Updates status to processing
   - Retrieves audio file path from storage
   - Calls ASR client service
   - Handles success/failure cases
   - Updates database with result or error
3. Schedules the inner function via `background_tasks.add_task()`
4. Returns immediately with 201 Created and request ID

### Status Transitions
```
pending → processing → [completed OR failed]
```
Note: Once completed or failed, status does not change (no retries in background task)

### Future Enhancement Note
UI retry capability for failed transcripts will be implemented in Milestone 4 dashboard.

## API Endpoints

### POST /requests
- **Purpose**: Submit transcription request
- **Auth**: Required (JWT)
- **Input**: JSON `{ "audio_file_id": "uuid" }`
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
- **Purpose**: List user's requests
- **Auth**: Required (JWT)
- **Query**: search, status, page, size
- **Output**: 200 OK + List[TranscriptionRequestRead]
- **Features**: Pagination, status filtering, text search (filename/result)

### GET /requests/{id}/download (Milestone 5)
- **Purpose**: Download TXT transcript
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
status: Literal['pending', 'processing', 'completed', 'failed']
created_at: datetime
updated_at: datetime
completed_at: Optional[datetime]
result_text: Optional[str]
error_message: Optional[str]
```

### Implementation Notes
- Use dependency injection for DB session and current user
- Validate ownership: ensure audio_file_id belongs to current user
- Handle 404 if request not found or not owned by user
- Use HTTPException for error responses (consistent with existing code)
- Return Pydantic models for automatic serialization/documentation
- Add endpoints to app/api/v1/api.py under /requests prefix

## Testing Strategy

### Test Categories
1. **Unit Tests**: ASR client, request service, repository
2. **Integration Tests**: Request submission, status polling, authentication
3. **Mocking Strategy**: Use httpx.MockTransport or respx to mock HTTP calls

### Test Files to Create
- `test_asr_client.py`: Unit tests for ASR service client
- `test_request_service.py`: Unit tests for background processing logic
- `test_request_submit.py`: Integration test: request submission
- `test_request_status.py`: Integration test: status polling flow
- `test_request_auth.py`: Security tests: authentication required
- `test_request_repo.py`: Unit tests for TranscriptionRequestRepository

### Mocking the ASR Service
- Use `httpx.MockTransport` or `respx` to mock HTTP calls
- Mock successful transcription responses
- Mock various error conditions (400, 500, timeouts)
- Test retry logic with simulated transient failures
- Ensure no actual calls to external ASR service during tests

### Key Test Scenarios
**Success Cases**:
- Valid request submission
- Successful transcription → completed status
- Result text properly stored
- Correct status transitions

**Failure Cases**:
- Invalid audio_file_id (404)
- Unauthorized access (401)
- ASR service error → failed status
- Error message properly stored
- Retry exhaustion handling

**Edge Cases**:
- Duplicate requests for same audio file
- Large transcription results
- Special characters in transcript
- Concurrent requests for same user
- Status endpoint returns correct fields

### Testing BackgroundTasks
- **Option 1**: Use TestClient with BackgroundTasks - FastAPI runs them synchronously in tests
- **Option 2**: Manually call the background function in tests
- **Option 3**: Mock the background task entirely and test the scheduling
- **Recommended**: Combine Option 1 for integration tests and Option 2 for unit tests

## Dependencies
- No new external dependencies required (uses existing httpx, pytest)
- Leverages existing project structure and patterns

## Open Issues
None - all design decisions have been validated through the brainstorming process.

---
*Design completed and approved via brainstorming process on 2026-08-07*