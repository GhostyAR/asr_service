# Milestone 4 Design: Dashboard, Search, Filtering, and Audio Playback

## Status: IMPLEMENTED

## 1. Architecture Overview
- No changes to the database schema; reuse existing tables.
- Backend: Enhanced the existing `/requests` and `/uploads/files` endpoints to accept query parameters for search, filtering, and pagination.
- Frontend: Updated the dashboard page (`templates/dashboard.html`) to show two tables: **My Files** and **My Requests**. Each files row includes audio playback with wavesurfer.js waveform visualization. Each requests row includes status badges, retry buttons, and transcript viewing.

## 2. Backend Changes

### 2.1. Endpoints

#### `GET /api/v1/uploads/files`
- **Query params:**
  - `search` (string, optional): Substring match on filename
  - `page` (int, default 1): Page number (min 1)
  - `size` (int, default 10): Items per page (min 1, max 100)
- **Returns:** Paginated list of audio files for the current user (`{ items, total, page, size, pages }`)

#### `GET /api/v1/uploads/files/{file_id}/download`
- **Protected:** Requires JWT authentication
- **Output:** 200 OK + `FileResponse` (serves the audio file from disk)
- **Headers:** Proper `Content-Type` and `Content-Disposition` from file metadata

#### `GET /api/v1/requests`
- **Query params:**
  - `search` (string, optional): Substring match on `stored_filename` or `result_text`
  - `status` (string, optional): Filter by status (pending, processing, completed, failed)
  - `audio_file_id` (string, optional): Filter by audio file ID
  - `page` (int, default 1): Page number (min 1)
  - `size` (int, default 10): Items per page (min 1, max 100)
- **Returns:** Paginated list of transcription requests (`{ items, total, page, size, pages }`)

#### `POST /api/v1/requests/{request_id}/retry`
- **Protected:** Requires JWT authentication
- **Path:** request_id (UUID string)
- **Validates:** Request exists and belongs to the current user; status must be `failed` or `completed` (returns 400 otherwise)
- **Output:** 201 Created + `TranscriptionRequestRead` (the newly created request)
- **Flow:**
  1. Find the original request (with ownership check via `get_by_id_and_user`)
  2. Validate status is `failed` or `completed`
  3. Verify associated audio file still exists
  4. Call `submit_transcription_request()` to create a new request
  5. Return the new request

### 2.2. Repository Methods

- **Updated** `AudioFileRepository.get_by_user()` to accept optional `search`, `page`, `size` and return `(List[AudioFile], total_count)`.
- **Updated** `TranscriptionRequestRepository.get_by_user()` to accept optional `search`, `status`, `audio_file_id`, `page`, `size` and return `(List[TranscriptionRequest], total_count)`.

### 2.3. Service Layer

- `submit_transcription_request()` is reused by the retry endpoint to create a new request for the same audio file.
- No additional helper functions needed — filtering and pagination are implemented directly in the repository methods.

### 2.4. Static Assets

- `wavesurfer.min.js` added to `static/js/`
- FastAPI mounts static files at `/static` via `app.mount("/static", StaticFiles(directory="static"), name="static")` in `app/main.py`

## 3. Frontend Changes

### 3.1. Dashboard Layout

The dashboard page (`templates/dashboard.html`) shows:
- **My Files** table with columns: Filename, Uploaded At, File Size, Actions (Play button)
- **My Requests** table with columns: Status (badge), Stored Filename, Requested At, Actions (Retry, View Transcript)
- File upload section with drag & drop zone and progress bar
- Search box for filtering files by filename (debounced, 300ms)
- Page size selector and pagination controls for both tables
- Audio playback modal with HTML5 `<audio>` and wavesurfer.js waveform

### 3.2. Audio Playback and Waveform

- Clicking the Play button on a file row:
  - Opens a modal with an HTML5 `<audio>` element
  - Sets the source to `/api/v1/uploads/files/{file_id}/download`
  - Initializes wavesurfer.js on the audio element to display the waveform
  - User can play/pause and seek through the audio

### 3.3. Retry Functionality

- When user clicks Retry on a failed or completed request:
  - Sends POST to `/api/v1/requests/{request_id}/retry`
  - On success: The new request appears in the My Requests table with status "pending"
  - On failure (network error or API error): Shows an error message via toast

### 3.4. Status Polling Strategy

- Polling loop for `GET /requests` every 2-3 seconds via `setInterval`
- Polls only if at least one request row is in `pending` or `processing` status
- Uses Page Visibility API to pause polling when tab is hidden
- On visibility change from hidden to visible: immediately fires one poll

### 3.5. Empty and Loading States

- Files section:
  - If no files match the search: show message "No files uploaded yet"
  - During loading: show skeleton loader
- Requests section:
  - If no requests match the filters: show message "No transcription requests yet"
  - During loading: show skeleton loader

### 3.6. Transcript Viewing Modal

- Clicking View Transcript on a completed request:
  - Fetches request details via `GET /api/v1/requests/{request_id}`
  - Shows a modal with:
    - Transcript text in a read-only box
    - Download TXT button (downloads transcript as plain text file)
    - Close button

### 3.7. Static Assets

- `wavesurfer.min.js` is located in `static/js/`
- FastAPI serves static files from the `static/` directory at `/static`

## 4. Data Flow

- User opens dashboard → frontend fetches first page of files (search empty, page=1, size=10) and requests (page=1, size=10)
- User types in file search box → debounce → API call for files with search term → update files table (reset to page 1)
- User clicks Play → open modal → initialize wavesurfer.js
- User clicks Retry → POST /requests/{id}/retry → new request appears in list
- User clicks View Transcript → fetch request details → show modal with transcript
- Polling loop runs as described, updating request status badges when data changes

## 5. Error Handling

- Backend: Returns appropriate HTTP errors (400 for invalid params, 404 if not found, 500 for internal errors)
- Frontend: Uses toast notifications for showing error messages (e.g., retry failure, fetch failures)

## 6. Testing

Backend tests for Milestone 4 features:
- `tests/test_request_filter_search.py`: Tests filtering and pagination for requests endpoint
- `tests/test_audio_endpoint.py`: Tests file serving and download endpoint

Frontend: Manual verification of UI features; consider adding Cypress/Playwright tests later.

## 7. Files Modified/Created

### Created Files
- `static/js/wavesurfer.min.js` — WaveSurfer library for waveform visualization

### Modified Files
- `app/api/v1/endpoints/requests.py` — Added `search`, `status`, `audio_file_id`, `page`, `size` query params to `GET /requests`; Added `POST /requests/{request_id}/retry` endpoint
- `app/api/v1/endpoints/uploads.py` — Added `search`, `page`, `size` query params to `GET /files`; Added `GET /files/{file_id}/download` endpoint; Added `PaginatedAudioFiles` response model
- `app/db/repositories/transcription_request_repo.py` — Updated `get_by_user()` to support search, status, audio_file_id filters and pagination; Added `get_by_audio_file()` method
- `app/db/repositories/audio_file_repo.py` — Updated `get_by_user()` to support search and pagination
- `templates/dashboard.html` — Added My Files table, My Requests table, audio playback modal, wavesurfer.js initialization, polling, retry, and transcript view

---

*Design completed and implemented on 2026-08-08*