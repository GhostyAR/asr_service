# Milestone 4 Design: Dashboard, Search, Filtering, and Audio Playback

## 1. Architecture Overview
- No changes to the database schema; reuse existing tables.
- Backend: Enhance the existing `/files` and `/requests` endpoints to accept query parameters for search, filtering, and pagination.
- Frontend: Update the dashboard page to show a single table of audio files, where each file row can be expanded to show its associated transcription requests. Include search, status filter, pagination, audio playback, waveform visualization, retry functionality, and transcript viewing.

## 2. Backend Changes
### 2.1. Endpoints
- `GET /api/v1/uploads/files`:
  - Query params: `search` (string, optional, matches filename), `page` (int, default 1), `size` (int, default from dropdown, e.g., 10, 25, 50).
  - Returns paginated list of audio files for the current user.
- `GET /api/v1/requests`:
  - Query params: `search` (string, optional, matches filename or transcript), `status` (string, optional, filters by status), `page` (int, default 1), `size` (int, default from dropdown).
  - Returns paginated list of transcription requests for the current user.

### 2.2. Repository Methods
- Update `AudioFileRepository.get_by_user` to accept optional search, page, size and return paginated results.
- Update `TranscriptionRequestRepository.get_by_user` to accept optional search, status, page, size and return paginated results.

### 2.3. Service Layer
- Add helper functions in `request_service.py` to apply filters and pagination (if not already in repository).
- Ensure the `submit_transcription_request` function (used for retry) properly handles the retry logic (already exists from Milestone 3).

## 3. Frontend Changes
### 3.1. Dashboard Layout
- The dashboard page (`templates/dashboard.html`) will show:
  - A search box for filtering files by filename (debounced, e.g., 300ms).
  - A table listing audio files (each file is a row).
  - Each file row has an expand/collapse icon (�▶/�▼).
  - When expanded, the row reveals a nested table of transcription requests associated with that file.
  - Inside the expanded area:
    - A search box for filtering requests by transcript text (debounced).
    - A status filter dropdown (pending, processing, completed, failed) for requests.
    - A table of requests with columns: Status (badge), Requested At, Actions.
    - Pagination controls for the requests table (page size dropdown, prev/next, page indicator).
  - The files table also has pagination controls (page size dropdown, prev/next, page indicator) at the bottom of the files section.

### 3.2. File Row (collapsed)
- Columns: Filename, Uploaded At, File Size, Actions.
- Actions column: Play button (triggers audio playback and waveform visualization).

### 3.3. File Row (expanded)
- Shows a nested section with:
  - File info (filename, uploaded at, size) as a header.
  - Requests search box (transcript text).
  - Requests status filter dropdown.
  - Requests table.
  - Requests pagination controls.

### 3.4. Requests Table (inside expanded file)
- Columns: Status (badge), Requested At, Actions.
- Status badge color coding: pending (blue), processing (orange), completed (green), failed (red).
- Actions column:
  - For failed and completed requests: Retry button (optimistic update with rollback on failure).
  - For completed requests: View Transcript button (opens modal with transcript and disabled Download TXT button with tooltip for Milestone 5).
  - For pending/processing: no action buttons (or maybe a spinner? but we rely on polling).

### 3.5. Audio Playback and Waveform
- Clicking the Play button on a file row:
  - Fetches the audio file URL (`/api/v1/uploads/files/{file_id}/download`).
  - Creates an audio element and sets the source to the fetched URL (or blob URL).
  - Initializes wavesurfer.js on the audio element to display the waveform.
  - Shows the audio player and waveform in a modal or inline below the row (to be decided; likely a modal to avoid layout shifts).
- Use wavesurfer.js library (placed in `static/js/wavesurfer.min.js`).

### 3.6. Retry Functionality
- When user clicks Retry on a failed or completed request:
  - Optimistically update the request's status badge to "pending" immediately.
  - Send POST request to `/api/v1/requests/{request_id}/retry`.
  - On success: rely on polling to update the status as the request processes.
  - On failure (network error or API error):
    - Roll back the optimistic status to the previous status (failed or completed).
    - Show an error toast/inline message (e.g., "Retry failed: [error message]").

### 3.7. Polling Strategy
- Implement a polling loop for GET /requests (with current search, status, page, size parameters) every 2-3 seconds.
- Poll only if:
  - At least one request row is in pending or processing status (across all expanded files).
  - The document is visible (using Page Visibility API to pause when tab is hidden).
- On visibility change from hidden to visible: immediately fire one poll (do not wait for the next interval).
- On retry click: force the polling loop to restart/check immediately.
- Do NOT poll /files endpoint (file upload status is instant).

### 3.8. Empty and Loading States
- Files section:
  - If no files match the search: show message "No files uploaded yet" and a button "Upload one now" (triggers file upload UI).
  - During initial load or while waiting for API response: show skeleton loader for the files table.
- Requests section (within an expanded file):
  - If no requests match the filters: show message "No transcription requests yet for this file" and a button "Transcribe one now" (which, if there are no files, redirects/scrolls to the files section's upload CTA; if there are files but none selected, prompts to select a file to transcribe).
  - During initial load or while waiting for API response: show skeleton loader for the requests table.

### 3.9. Transcript Viewing Modal
- Clicking View Transcript on a completed request:
  - Fetches request details via GET /api/v1/requests/{request_id}.
  - Shows a modal with:
    - Transcript text in a read-only box.
    - A disabled Download TXT button with tooltip: "Download TXT will be available in Milestone 5".
    - Close button.

### 3.10. Static Assets
- Add `wavesurfer.min.js` to `static/js/`.
- Ensure FastAPI serves static files: `app.mount("/static", StaticFiles(directory="static"), name="static")` in `app/main.py`.

## 4. Data Flow
- User opens dashboard → frontend fetches first page of files (search empty, page=1, size=10) and displays skeleton loader until data arrives.
- User types in file search box → debounce → API call for files with search term → update files table (reset to page 1).
- User expands a file row → fetch first page of requests for that file (with empty transcript search, status=all, page=1, size=10) and show skeleton loader until data arrives.
- User types in request search box (inside expanded file) → debounce → API call for requests with search term → update requests table (reset to page 1).
- User changes status filter (inside expanded file) → API call with selected status → update requests table.
- User changes page size (for files or requests) → API call with new size → update table (reset to page 1).
- User clicks next/previous page → API call with new page → update table.
- Polling loop runs as described, updating request status badges when data changes.
- User clicks Play button on a file row → fetch audio file → show player and waveform.
- User clicks Retry button → optimistic update → API call → on failure rollback and show error.
- User clicks View Transcript button → fetch request details → show modal.

## 5. Error Handling
- Backend: return appropriate HTTP errors (e.g., 400 for invalid params, 404 if not found, 500 for internal errors).
- Frontend: use toast for showing error messages (e.g., retry failure, fetch failures).

## 6. Testing
- Backend: unit tests for repository methods with search, filtering, pagination.
- Frontend: manual verification of UI features; consider adding Cypress/Playwright tests later.
