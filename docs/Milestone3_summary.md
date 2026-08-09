# Milestone 3: Request Submission and ASR Integration - Implementation Summary

## Overview

Milestone 3 implemented the request submission and ASR integration functionality for the ASR Service Management System. This enables users to submit transcription requests for their uploaded audio files, which are then processed asynchronously by communicating with an external ASR service.

## Key Components Implemented

### 1. TranscriptionRequest Model (`app/db/models/transcription_request.py`)

SQLAlchemy 2.0 async model for transcription requests.

**Fields:**
- `id`: UUID primary key (auto-generated)
- `user_id`: Foreign key to users table
- `audio_file_id`: Foreign key to audio_files table
- `status`: ENUM field with values (pending, processing, completed, failed)
- `created_at`: Timestamp with timezone (auto-set)
- `updated_at`: Timestamp with timezone (auto-updated)
- `completed_at`: Optional timestamp when processing finishes
- `result_text`: Text field for transcription results
- `error_message`: Text field for error details
- `stored_filename`: Filename of the associated audio file (copied from AudioFile at request creation)

**Relationships:**
- `user`: Relationship to User model (`back_populates="transcription_requests"`)
- `audio_file`: Relationship to AudioFile model (`back_populates="transcription_requests"`)

**Key Design Decision:** The `TranscriptionRequest` model does NOT include denormalized file fields (`file_path`, `mime_type`, `file_size`, `sha256_checksum`) — these are stored on the `AudioFile` model. The `stored_filename` is copied from AudioFile at request creation time to support search/filtering without a join. This design decision was made to fix a 500 error on retry caused by the `unique=True` constraint on `sha256_checksum` when creating duplicate requests for the same audio file.

### 2. Pydantic Schemas (`app/schemas/transcription_request.py`)

- `TranscriptionRequestCreate`: Schema for creating new transcription requests
  - Requires `audio_file_id` (UUID)
- `TranscriptionRequestRead`: Schema for returning transcription request data
  - Includes all model fields: `id`, `user_id`, `audio_file_id`, `status`, `created_at`, `updated_at`, `completed_at`, `result_text`, `error_message`, `stored_filename`

### 3. TranscriptionRequest Repository (`app/db/repositories/transcription_request_repo.py`)

Standard CRUD operations and specialized query methods:
- `create()`: Creates a new transcription request
- `get()`: Retrieves a request by ID
- `get_by_id_and_user()`: Retrieves a request by ID and user ID (for authorization)
- `get_by_user_simple()`: Gets all requests for a user (simple list)
- `get_by_user()`: Gets all requests for a user with **search, status filter, audio_file_id filter, and pagination support** (returns `(List[TranscriptionRequest], total_count)`)
- `get_by_audio_file()`: Gets all requests for a specific audio file
- `update_status()`: Updates the status of a request
- `update_result()`: Updates the result text when processing completes
- `update_error()`: Updates the error message when processing fails

**Search support:** The `get_by_user()` method supports substring search on `stored_filename` and `result_text` via `ilike()` queries with `or_()` conditions.

### 4. ASR Client Service (`app/services/asr_client.py`)

Handles communication with the external ASR service.

**Key features:**
- Async HTTP client using httpx
- Configurable timeout (default 120 seconds via `ASR_TIMEOUT_SECONDS`)
- Retry logic with exponential backoff (1s, 2s delays — maximum 2 retries)
- Retries on connection errors, timeouts, and 5xx HTTP errors
- No retry on 4xx errors (client errors)
- Proper resource cleanup via `close()` method
- Returns transcription result text from response `{"text": "transcription result"}`

### 5. Request Service (`app/services/request_service.py`)

Core business logic for transcription requests.

**Main function: `submit_transcription_request()`**
- Validates audio file ownership (via `AudioFileRepository.get_by_id`)
- Creates transcription request record with `stored_filename` from audio file
- Schedules background processing task
- Returns request ID

**Background task: `_process_transcription_request()`**
- Creates its own async DB session for isolation (via `AsyncSessionLocal`)
- Updates request status to "processing"
- Retrieves audio file path using `storage.get_file_path()`
- Calls ASR client to transcribe audio
- Updates request with result and status "completed", or error and status "failed"
- Ensures ASR client is closed in a `finally` block

**Retry support:** The `submit_transcription_request()` function is reused by the Milestone 4 retry endpoint — calling it again creates a new request for the same audio file.

### 6. API Endpoints (`app/api/v1/endpoints/requests.py`)

Secure endpoints requiring JWT authentication:

- `POST /requests`: Submit a new transcription request
  - Requires `audio_file_id` in request body (embedded JSON via `Body(embed=True)`)
  - Returns full `TranscriptionRequestRead` with 201 status
- `GET /requests/{request_id}`: Get status/result of a specific request
  - Includes authorization check (user must own request)
- `GET /requests`: List all transcription requests for the current user
  - Supports **pagination** (`page`, `size` query parameters)
  - Supports **search** (substring match on `stored_filename` and `result_text`)
  - Supports **status filtering** (filter by status enum values)
  - Supports **audio_file_id filtering**
  - Returns paginated response with `items`, `total`, `page`, `size`, `pages`
- `POST /requests/{request_id}/retry`: Retry a failed or completed request (Milestone 4 addition)
  - Only works if status is `failed` or `completed`
  - Returns 201 with the new request data

### 7. Database Migration (`alembic/versions/`)

- Creates the `transcription_requests` table with all required columns
- Creates ENUM type for request status (`requeststatus`)
- Sets up foreign key relationships to users and audio_files tables
- Includes proper downgrade functionality

### 8. Model Relationships Updated
- Updated User model (`app/db/models/user.py`): Added `transcription_requests` relationship with `lazy="selectin"`
- Updated AudioFile model (`app/db/models/audio_file.py`): Added `transcription_requests` relationship with `lazy="selectin"`

## Technical Implementation Details

### Architecture Decisions
- **Fully Async Stack**: All database operations use SQLAlchemy 2.0 async sessions with asyncpg driver
- **Background Processing**: Uses FastAPI BackgroundTasks for asynchronous transcription processing
- **Repository Pattern**: Data access logic encapsulated in repository classes
- **Service Layer**: Business logic separated from API endpoints
- **Dependency Injection**: Database sessions and services injected via FastAPI Depends

### Error Handling and Resilience
- **ASR Communication**:
  - 120-second timeout for ASR service calls
  - Retry mechanism with exponential backoff (1s, 2s delays, max 2 retries)
  - Retries only on transient failures (connection errors, timeouts, 5xx errors)
  - No retry on client errors (4xx errors)
- **Database Operations**:
  - Proper exception handling in repository methods
  - Transaction management for data consistency
- **Background Tasks**:
  - Each background task creates its own DB session for isolation
  - Exception catching prevents task failures from affecting the system
  - Proper logging for debugging and monitoring

### Security Considerations
- **Authentication**: All endpoints require valid JWT tokens
- **Authorization**: Users can only access their own transcription requests and audio files
- **File Validation**: Leverages existing upload service validation (MIME type, file size limits)
- **Data Protection**: No sensitive data exposed in API responses

### Performance Optimizations
- **Lazy Loading**: Relationships use `lazy="selectin"` to prevent MissingGreenlet errors in async context
- **Database Indexes**: Primary key index on `id`, foreign key indexes
- **Connection Pooling**: Proper SQLAlchemy engine configuration for async operations
- **Pagination**: All list endpoints use offset/limit pagination

## Testing

Comprehensive test suite covering:
- **Model Tests**: Verification of TranscriptionRequest model creation and schema validation
- **Repository Tests**: CRUD operations for transcription requests
- **Service Tests**: Request submission logic with mocked dependencies
- **API Endpoint Tests**: Authentication, validation, and response handling
- **Integration Tests**: End-to-end flow testing
- **ASR Client Tests**: Mocked HTTP client tests for success and error scenarios

## Verification

The implementation has been verified through:
1. **Manual Testing**: Application starts correctly via Docker Compose
2. **API Testing**: Endpoints accessible and functional via curl and Swagger UI
3. **Database Verification**: Tables created with correct schema and constraints
4. **Test Suite**: All tests pass via `pytest`
5. **Health Check**: Application reports healthy status

## Future Considerations

Potential enhancements for future milestones:
- WebSocket support for real-time status updates (currently uses polling)
- Additional audio format support
- Advanced transcription options (language selection, custom vocabularies)
- Request prioritization and queue management
- Detailed analytics and usage metrics