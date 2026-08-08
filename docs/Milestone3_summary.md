# Milestone 3: Request Submission and ASR Integration - Implementation Summary

## Overview

Milestone 3 focused on implementing the request submission and ASR integration functionality for the ASR Service Management System. This milestone enables users to submit transcription requests, which are then processed asynchronously by communicating with an external ASR service.

## Key Components Implemented

### 1. TranscriptionRequest Model (`app/db/models/transcription_request.py`)
- SQLAlchemy 2.0 async model for transcription requests
- Fields:
  - `id`: UUID primary key
  - `user_id`: Foreign key to users table
  - `audio_file_id`: Foreign key to audio_files table
  - `status`: ENUM field with values (pending, processing, completed, failed)
  - `created_at`: Timestamp with timezone (auto-set)
  - `updated_at`: Timestamp with timezone (auto-updated)
  - `completed_at`: Optional timestamp when processing finishes
  - `result_text`: Text field for transcription results
  - `error_message`: Text field for error details
  - `stored_filename`: Filename stored in the system
  - `file_path`: Path to the audio file
  - `mime_type`: MIME type of the audio file
  - `file_size`: Size of the audio file in bytes
  - `sha256_checksum`: Unique checksum for deduplication
- Relationships:
  - `user`: Relationship to User model
  - `audio_file`: Relationship to AudioFile model
- Constraints:
  - Unique constraint on `sha256_checksum` to prevent duplicate uploads
  - Foreign key constraints to users and audio_files tables

### 2. Pydantic Schemas (`app/schemas/transcription_request.py`)
- `TranscriptionRequestCreate`: Schema for creating new transcription requests
  - Requires `audio_file_id`
- `TranscriptionRequestRead`: Schema for returning transcription request data
  - Includes all model fields for API responses

### 3. TranscriptionRequest Repository (`app/db/repositories/transcription_request_repo.py`)
- Standard CRUD operations:
  - `create()`: Creates a new transcription request
  - `get_by_id()`: Retrieves a request by ID and user ID (for authorization)
  - `get_by_user()`: Gets all requests for a specific user
  - `update_status()`: Updates the status of a request
  - `update_result()`: Updates the result text when processing completes
  - `update_error()`: Updates the error message when processing fails

### 4. ASR Client Service (`app/services/asr_client.py`)
- Handles communication with external ASR service
- Key features:
  - Async HTTP client using httpx
  - Configurable timeout (default 120 seconds)
  - Retry logic with exponential backoff (1s, 2s delays)
  - Retries on connection errors, timeouts, and 5xx HTTP errors
  - No retry on 4xx errors (client errors)
  - Proper resource cleanup with async context manager
  - Returns transcription result in expected format: `{"text": "transcription result"}`

### 5. Request Service (`app/services/request_service.py`)
- Core business logic for transcription requests
- Main functions:
  - `submit_transcription_request()`:
    - Validates audio file ownership
    - Creates transcription request record
    - Schedules background processing task
    - Returns request ID
  - `_process_transcription_request()` (background task):
    - Updates request status to "processing"
    - Retrieves audio file path from storage
    - Calls ASR client to transcribe audio
    - Updates request with result or error
    - Handles exceptions and ensures proper cleanup

### 6. API Endpoints (`app/api/v1/endpoints/requests.py`)
- Secure endpoints requiring JWT authentication:
  - `POST /requests`: Submit a new transcription request
    - Requires audio_file_id in request body
    - Returns transcription request ID
  - `GET /requests/{request_id}`: Get status/result of a specific request
    - Returns full transcription request details
    - Includes authorization check (user must own request)
  - `GET /requests`: List all transcription requests for the current user
    - Supports pagination (skip/limit parameters)
    - Returns list of transcription requests

### 7. Database Migration (`alembic/versions/dfc103ea2ed0_create_transcription_requests_table.py`)
- Creates the transcription_requests table with all required columns
- Includes proper data types, constraints, and indexes
- Creates ENUM type for request status
- Sets up foreign key relationships to users and audio_files tables
- Includes proper downgrade functionality

### 8. Related Model Updates
- Updated User model (`app/db/models/user.py`):
  - Added `transcription_requests` relationship with `lazy="selectin"`
- Updated AudioFile model (`app/db/models/audio_file.py`):
  - Added `transcription_requests` relationship with `lazy="selectin"`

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
  - Retry mechanism with exponential backoff (1s, 2s delays)
  - Retries only on transient failures (connection errors, timeouts, 5xx errors)
  - No retry on client errors (4xx errors)
- **Database Operations**:
  - Proper exception handling in repository methods
  - Transaction management for data consistency
- **Background Tasks**:
  - Exception catching to prevent task failures from affecting the system
  - Proper logging for debugging and monitoring

### Security Considerations
- **Authentication**: All endpoints require valid JWT tokens
- **Authorization**: Users can only access their own transcription requests and audio files
- **File Validation**: Leverages existing upload service validation (MIME type, file size limits)
- **Data Protection**: No sensitive data exposed in API responses

### Performance Optimizations
- **Lazy Loading**: Relationships use `lazy="selectin"` to prevent MissingGreenlet errors in async context
- **Database Indexes**: Primary key and unique constraint on sha256_checksum for efficient lookups
- **Connection Pooling**: Proper SQLAlchemy engine configuration for async operations

## Testing

Comprehensive test suite covering:
- **Model Tests**: Verification of TranscriptionRequest model creation and schema validation
- **Repository Tests**: CRUD operations for transcription requests
- **Service Tests**: Request submission logic with mocked dependencies
- **API Endpoint Tests**: Authentication, validation, and response handling
- **Integration Tests**: End-to-end flow testing

All 42 tests pass, including both existing tests from previous milestones and new tests for Milestone 3 functionality.

## Configuration

Updated configuration files:
- **schemas/__init__.py**: Exported all schemas for easy importing
- **Environment Variables**: ASR_TIMEOUT_SECONDS set to 120.0 (increased from 30.0 for better reliability)
- **Dependencies**: All required packages listed in requirements.txt

## Verification

The implementation has been verified through:
1. **Manual Testing**: Application starts correctly via Docker Compose
2. **API Testing**: Endpoints accessible and functional via curl and Swagger UI
3. **Database Verification**: Tables created with correct schema and constraints
4. **Test Suite**: All 42 unit tests pass
5. **Health Check**: Application reports healthy status

## Future Considerations

Potential enhancements for future milestones:
- WebSocket support for real-time status updates (currently uses polling)
- Additional audio format support
- Advanced transcription options (language selection, custom vocabularies)
- Request prioritization and queue management
- Detailed analytics and usage metrics