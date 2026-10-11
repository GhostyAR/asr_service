/**
 * Dashboard application logic — Sonic Precision redesign.
 *
 * ES module extracted from the inline script in dashboard.html.
 * Uses data-action event delegation instead of inline onclick handlers.
 *
 * Key architectural decisions:
 * - fetch() instead of XMLHttpRequest (modern, promise-based)
 * - Event delegation: data-action + data-id on buttons, single delegated listener per table
 * - Polling logic unchanged: setInterval(pollRequests, 3000), respects document.hidden
 * - No DOM diffing — full table re-render on each poll (out of scope to optimize)
 */

const API_BASE = '/api/v1';
const STATUS_BADGE_CLASS = {
  pending: 'sp-badge-pending',
  processing: 'sp-badge-processing',
  completed: 'sp-badge-completed',
  failed: 'sp-badge-failed'
};

// ===== Auth =====
function getAuthToken() {
  return localStorage.getItem('access_token');
}

function authHeaders(extra = {}) {
  const token = getAuthToken();
  return token ? { ...extra, 'Authorization': `Bearer ${token}` } : extra;
}

function handleAuthFailure() {
  // A stale/invalid token in localStorage poisons every API call (the
  // backend validates the header before falling back to the session
  // cookie). Clear it and let the user sign in again.
  localStorage.removeItem('access_token');
  window.location.href = '/login';
}

// ===== Utilities =====
function formatFileSize(bytes) {
  return (bytes / (1024 * 1024)).toFixed(2) + ' MB';
}

function formatDate(isoString) {
  return new Date(isoString).toLocaleString();
}

function formatTime(seconds) {
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return m + ':' + s.toString().padStart(2, '0');
}

// ===== Toast / Result Display =====
let toastTimeout = null;

function showToast(message, type = 'success') {
  // Remove any existing toast
  const existing = document.querySelector('.sp-toast');
  if (existing) {
    existing.remove();
    if (toastTimeout) clearTimeout(toastTimeout);
  }

  const toast = document.createElement('div');
  toast.className = `sp-toast show sp-toast-${type}`;

  const icon = document.createElement('span');
  icon.className = 'sp-toast-icon';
  icon.textContent = type === 'success' ? '✓' : '⚠';

  const text = document.createElement('span');
  text.textContent = message;

  toast.appendChild(icon);
  toast.appendChild(text);
  document.body.appendChild(toast);

  toastTimeout = setTimeout(() => {
    toast.classList.remove('show');
    setTimeout(() => toast.remove(), 300);
  }, 4000);
}

function showResult(message, type) {
  // For upload result area (if present)
  const el = document.getElementById('upload-result');
  if (el) {
    el.innerHTML = `<div class="alert alert-${type} alert-dismissible fade show" role="alert">
      ${message}
      <button type="button" class="btn-close" data-bs-dismiss="alert" aria-label="Close"></button>
    </div>`;
    setTimeout(() => { el.innerHTML = ''; }, 5000);
  }
}

// ===== Upload Section =====
const uploadZone = document.getElementById('upload-zone');
const fileInput = document.getElementById('file-input');
const progressBar = document.getElementById('upload-progress-bar');
const progressPercent = document.getElementById('progress-percent');
const uploadTexture = document.getElementById('upload-texture-bars');
const uploadResult = document.getElementById('upload-result');

function initUpload() {
  if (!uploadZone || !fileInput) return;

  uploadZone.addEventListener('click', () => fileInput.click());

  fileInput.addEventListener('change', (e) => {
    if (e.target.files.length > 0) {
      uploadFile(e.target.files[0]);
    }
  });

  uploadZone.addEventListener('dragover', (e) => {
    e.preventDefault();
    uploadZone.classList.add('sp-upload-dragover');
  });

  uploadZone.addEventListener('dragleave', () => {
    uploadZone.classList.remove('sp-upload-dragover');
  });

  uploadZone.addEventListener('drop', (e) => {
    e.preventDefault();
    uploadZone.classList.remove('sp-upload-dragover');
    if (e.dataTransfer.files.length > 0) {
      uploadFile(e.dataTransfer.files[0]);
    }
  });
}

function uploadFile(file) {
  const allowedExtensions = ['.mp3', '.wav', '.m4a', '.ogg', '.flac'];
  const fileExt = file.name.substring(file.name.lastIndexOf('.')).toLowerCase();
  if (!allowedExtensions.includes(fileExt)) {
    showResult('Invalid file type. Only audio files are allowed.', 'danger');
    return;
  }

  if (progressBar) progressBar.style.width = '0%';
  if (progressPercent) progressPercent.textContent = '';
  if (uploadResult) uploadResult.innerHTML = '';
  if (uploadZone) uploadZone.classList.add('sp-upload-dragover');

  const formData = new FormData();
  formData.append('file', file);

  const xhr = new XMLHttpRequest();
  xhr.withCredentials = true;
  xhr.open('POST', `${API_BASE}/uploads/upload`, true);
  const headers = authHeaders();
  if (headers['Authorization']) {
    xhr.setRequestHeader('Authorization', headers['Authorization']);
  }

  xhr.upload.onprogress = (e) => {
    if (e.lengthComputable) {
      const percentComplete = (e.loaded / e.total) * 100;
      if (progressBar) progressBar.style.width = percentComplete + '%';
      if (progressPercent) progressPercent.textContent = Math.round(percentComplete) + '%';

      // Update waveform texture preview — fixed 3px bars, varying count fills left to right
      if (uploadTexture) {
        const barWidth = 3;
        const gap = 1;
        const step = barWidth + gap;
        const textureWidth = uploadTexture.offsetWidth || 4;  // guard against 0 width
        const maxBars = Math.floor(textureWidth / step);
        const activeBars = Math.min(maxBars, Math.round(maxBars * (percentComplete / 100)));
        let html = '';
        for (let i = 0; i < activeBars; i++) {
          const height = Math.floor(Math.random() * 60) + 20;
          html += `<span style="height: ${height}%; opacity: ${0.3 + (percentComplete / 100) * 0.7};"></span>`;
        }
        uploadTexture.innerHTML = html;
      }
    }
  };

  xhr.onload = () => {
    if (uploadZone) uploadZone.classList.remove('sp-upload-dragover');
    if (xhr.status === 401) {
      handleAuthFailure();
      return;
    }
    if (xhr.status >= 200 && xhr.status < 300) {
      const response = JSON.parse(xhr.responseText);
      showResult(`File uploaded successfully: ${response.filename}`, 'success');
      if (fileInput) fileInput.value = '';
      loadFiles();
      // Keep 100% progress display briefly before resetting
      setTimeout(() => {
        if (progressBar) progressBar.style.width = '0%';
        if (progressPercent) progressPercent.textContent = '';
        if (uploadTexture) uploadTexture.innerHTML = '';
      }, 1500);
    } else {
      // Reset immediately on error
      if (progressBar) progressBar.style.width = '0%';
      if (progressPercent) progressPercent.textContent = '';
      if (uploadTexture) uploadTexture.innerHTML = '';
      let errorMsg = 'Upload failed';
      try {
        const errorData = JSON.parse(xhr.responseText);
        errorMsg = 'Upload failed: ' + (errorData.detail || errorMsg);
      } catch (e) { /* keep default */ }
      showResult(errorMsg, 'danger');
    }
  };

  xhr.onerror = () => {
    if (uploadZone) uploadZone.classList.remove('sp-upload-dragover');
    if (progressBar) progressBar.style.width = '0%';
    if (progressPercent) progressPercent.textContent = '';
    if (uploadTexture) uploadTexture.innerHTML = '';
    showResult('Upload error: network issue', 'danger');
  };

  xhr.send(formData);
}

// ===== File Table =====
let fileState = { search: '', page: 1, size: 10 };

function loadFiles(search, page, size) {
  search = search || '';
  page = page || fileState.page;
  size = size || fileState.size;
  fileState.search = search;
  fileState.page = page;
  fileState.size = size;

  const params = new URLSearchParams();
  if (search) params.set('search', search);
  params.set('page', page);
  params.set('size', size);

  const xhr = new XMLHttpRequest();
  xhr.withCredentials = true;
  xhr.open('GET', `${API_BASE}/uploads/files?${params.toString()}`, true);
  const headers = authHeaders();
  if (headers['Authorization']) {
    xhr.setRequestHeader('Authorization', headers['Authorization']);
  }

  xhr.onload = () => {
    if (xhr.status === 401) {
      handleAuthFailure();
      return;
    }
    if (xhr.status >= 200 && xhr.status < 300) {
      const data = JSON.parse(xhr.responseText);
      renderFileTable(data);
    } else {
      const tbody = document.getElementById('file-table-body');
      if (tbody) tbody.innerHTML =
        '<tr><td colspan="4" class="sp-text-danger text-center">Failed to load files</td></tr>';
    }
  };

  xhr.onerror = () => {
    const tbody = document.getElementById('file-table-body');
    if (tbody) tbody.innerHTML =
      '<tr><td colspan="4" class="sp-text-danger text-center">Error loading files</td></tr>';
  };

  xhr.send();
}

function renderFileTable(data) {
  const tbody = document.getElementById('file-table-body');
  if (!tbody) return;

  if (data.items.length === 0) {
    tbody.innerHTML = '<tr><td colspan="4" class="sp-text-muted text-center">No files uploaded yet.</td></tr>';
  } else {
    tbody.innerHTML = data.items.map(function(file) {
      return `<tr id="file-row-${file.id}">`
        + `<td><strong>${file.filename}</strong></td>`
        + `<td class="sp-text-muted">${formatDate(file.uploaded_at)}</td>`
        + `<td>${formatFileSize(file.file_size)}</td>`
        + `<td>`
        + `<button class="sp-btn-ghost sp-btn-sonic" data-action="openPlayer" data-id="${file.id}">▶ Play</button>`
        + `<button class="sp-btn-ghost sp-btn-ghost-primary" data-action="submitTranscription" data-id="${file.id}">Submit Transcription</button>`
        + `<a href="${API_BASE}/uploads/files/${file.id}/download" class="sp-btn-ghost" target="_blank">↓ Download</a>`
        + `</td>`
        + `</tr>`;
    }).join('');
  }
  renderPagination('file-pagination', data.page, data.pages, function(p) {
    loadFiles(fileState.search, p, fileState.size);
  });
}

// ===== Transcription Submission =====
function submitTranscriptionRequest(fileId) {
  const row = document.getElementById(`file-row-${fileId}`);
  const submitBtn = row ? row.querySelector('[data-action="submitTranscription"]') : null;
  const originalHtml = submitBtn ? submitBtn.innerHTML : '';

  if (submitBtn) {
    submitBtn.disabled = true;
    submitBtn.innerHTML = '<span class="spinner-border spinner-border-sm" role="status" aria-hidden="true"></span> Submitting…';
  }

  const xhr = new XMLHttpRequest();
  xhr.withCredentials = true;
  xhr.open('POST', `${API_BASE}/requests/`);
  xhr.setRequestHeader('Content-Type', 'application/json');
  const headers = authHeaders();
  if (headers['Authorization']) {
    xhr.setRequestHeader('Authorization', headers['Authorization']);
  }

  xhr.onload = () => {
    if (submitBtn) {
      submitBtn.disabled = false;
      submitBtn.innerHTML = originalHtml;
    }
    if (xhr.status === 401) {
      handleAuthFailure();
      return;
    }
    if (xhr.status >= 200 && xhr.status < 300) {
      showToast('Transcription request submitted successfully!', 'success');
      loadRequests(requestState.search, requestState.status, requestState.page, requestState.size);
    } else {
      let errorMsg = 'Failed to submit transcription request';
      try {
        const errorData = JSON.parse(xhr.responseText);
        errorMsg = errorData.detail || errorMsg;
      } catch (e) { /* keep default */ }
      showToast('Error: ' + errorMsg, 'danger');
    }
  };

  xhr.onerror = () => {
    if (submitBtn) {
      submitBtn.disabled = false;
      submitBtn.innerHTML = originalHtml;
    }
    showToast('Network error submitting transcription request', 'danger');
  };

  xhr.send(JSON.stringify({ audio_file_id: fileId }));
}

// ===== Request Table =====
let requestState = { search: '', status: '', page: 1, size: 10 };

// ETag from the last /requests/statuses response. When the server answers 304
// this stays untouched, so the next tick reuses it. Reset whenever the visible
// view changes so the next poll re-establishes a baseline.
let lastStatusesEtag = null;

function loadRequests(search, status, page, size) {
  search = search || '';
  status = status || '';
  page = page || requestState.page;
  size = size || requestState.size;

  // A different filter/page is a different baseline; drop the cached ETag so
  // the next poll establishes a fresh one instead of comparing across views.
  if (
    search !== requestState.search ||
    status !== requestState.status ||
    page !== requestState.page ||
    size !== requestState.size
  ) {
    lastStatusesEtag = null;
  }

  requestState.search = search;
  requestState.status = status;
  requestState.page = page;
  requestState.size = size;

  const params = new URLSearchParams();
  if (search) params.set('search', search);
  if (status) params.set('status', status);
  params.set('page', page);
  params.set('size', size);

  const xhr = new XMLHttpRequest();
  xhr.withCredentials = true;
  xhr.open('GET', `${API_BASE}/requests/?${params.toString()}`, true);
  const headers = authHeaders();
  if (headers['Authorization']) {
    xhr.setRequestHeader('Authorization', headers['Authorization']);
  }

  xhr.onload = () => {
    if (xhr.status === 401) {
      handleAuthFailure();
      return;
    }
    if (xhr.status >= 200 && xhr.status < 300) {
      const data = JSON.parse(xhr.responseText);
      renderRequestTable(data);
    } else {
      const tbody = document.getElementById('request-table-body');
      if (tbody) tbody.innerHTML =
        '<tr><td colspan="5" class="sp-text-danger text-center">Failed to load requests</td></tr>';
    }
  };

  xhr.onerror = () => {
    const tbody = document.getElementById('request-table-body');
    if (tbody) tbody.innerHTML =
      '<tr><td colspan="5" class="sp-text-danger text-center">Error loading requests</td></tr>';
  };

  xhr.send();
}

function renderRequestTable(data) {
  const tbody = document.getElementById('request-table-body');
  if (!tbody) return;

  if (data.items.length === 0) {
    tbody.innerHTML = '<tr><td colspan="5" class="sp-text-muted text-center">No transcription requests yet.</td></tr>';
  } else {
    tbody.innerHTML = data.items.map(function(req) {
      const createdAt = formatDate(req.created_at);
      const badgeClass = STATUS_BADGE_CLASS[req.status] || 'sp-badge-pending';
      const badgeText = req.status.charAt(0).toUpperCase() + req.status.slice(1);

      // Waveform thumbnail + result display
      const waveHtml = renderWaveThumbnail(req);
      const resultPreview = req.result_text
        ? req.result_text.substring(0, 80) + (req.result_text.length > 80 ? '…' : '')
        : '';
      const errorDisplay = req.error_message
        ? `<span class="sp-text-muted small">${req.error_message}</span>`
        : '';

      // Build result cell with waveform + text
      let resultCell = '';
      if (req.status === 'completed') {
        resultCell = waveHtml + `<div style="font-family:var(--sp-font-transcript);font-size:12px;color:var(--sp-text-muted);max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${resultPreview}">` + resultPreview + '</div>';
      } else if (req.status === 'processing') {
        resultCell = `<div style="color:var(--sp-text-muted);font-size:13px;margin-bottom:4px;">Transcribing audio…</div>` + waveHtml;
      } else if (req.status === 'failed') {
        resultCell = errorDisplay;
      } else {
        resultCell = '<span class="sp-text-muted">Queued — waiting to start…</span>';
      }

      // Build actions
      let actions = '';
      if (req.status === 'failed') {
        actions += `<button class="sp-btn-ghost sp-btn-sonic sp-btn-ghost-danger" data-action="retryRequest" data-id="${req.id}">↻ Retry</button>`;
      } else if (req.status === 'pending') {
        actions += `<button class="sp-btn-ghost sp-btn-sonic" data-action="retryRequest" data-id="${req.id}">Retry</button>`;
      }
      if (req.status === 'completed') {
        actions += ` <button class="sp-btn-ghost sp-btn-ghost-primary" data-action="viewTranscript" data-id="${req.id}">View Transcript</button>`;
        actions += ` <button class="sp-btn-ghost" data-action="exportTxtFromRow" data-id="${req.id}">↓ Export TXT</button>`;
        actions += ` <button class="sp-btn-ghost sp-btn-sonic" data-action="retryRequest" data-id="${req.id}">↻ Retry</button>`;
      }
      if (req.status === 'processing') {
        actions += `<button class="sp-btn-ghost" style="background:var(--sp-canvas);border-color:var(--sp-border);color:var(--sp-text-muted);" disabled>Cancel</button>`;
      }

      // Status column with badge + wave
      const statusCell = `<span class="sp-badge-status ${badgeClass}">`
        + `<span class="sp-status-dot sp-dot-${req.status}"></span>`
        + badgeText
        + `</span>`
        + waveHtml;

      return `<tr id="request-row-${req.id}">`
        + `<td>${statusCell}</td>`
        + `<td>${req.stored_filename || ''}</td>`
        + `<td class="sp-text-muted">${createdAt}</td>`
        + `<td>${resultCell}</td>`
        + `<td>${actions}</td>`
        + `</tr>`;
    }).join('');
  }

  renderPagination('request-pagination', data.page, data.pages, function(p) {
    loadRequests(requestState.search, requestState.status, p, requestState.size);
  });
  updatePolling();
}

function renderWaveThumbnail(req) {
  // Static waveform thumbnail — cyan for completed, gray for others
  let colorClass = 'gray';
  let pulseClass = '';
  let bars = [];

  if (req.status === 'completed') {
    colorClass = 'cyan';
    // Settled cyan bars
    const heights = [30, 10, 50, 25, 40, 70, 45, 90, 55, 75];
    for (let i = 0; i < 10; i++) {
      bars.push(`<span style="height: ${heights[i]}%;"></span>`);
    }
  } else if (req.status === 'processing') {
    colorClass = 'gray';
    pulseClass = 'sp-wave-pulse';
    const delays = ['', '-delay-1', '-delay-2', '-delay-3', '-delay-4'];
    const heights = [30, 18, 42, 12, 28];
    for (let i = 0; i < 5; i++) {
      bars.push(`<span style="height: ${heights[i]}%;" class="${pulseClass + delays[i % delays.length]}"></span>`);
    }
  } else {
    colorClass = 'gray';
    const heights = [15, 10, 8, 12, 6];
    for (let i = 0; i < 5; i++) {
      bars.push(`<span style="height: ${heights[i]}%;"></span>`);
    }
  }

  return `<div class="sp-wave-thumb ${colorClass}" style="margin-top:6px;">${bars.join('')}</div>`;
}

// ===== Pagination =====
function renderPagination(containerId, currentPage, totalPages, onPageClick) {
  const container = document.getElementById(containerId);
  if (!container || totalPages <= 1) {
    if (container) container.innerHTML = '';
    return;
  }

  let html = '<nav><ul class="sp-pagination">';
  const maxVisible = 5;
  let start = Math.max(1, currentPage - Math.floor(maxVisible / 2));
  let end = Math.min(totalPages, start + maxVisible - 1);
  if (end - start < maxVisible - 1) {
    start = Math.max(1, end - maxVisible + 1);
  }

  html += `<li class="sp-page-item" data-page="${currentPage - 1}" ${currentPage === 1 ? 'style="visibility:hidden"' : ''}>‹</li>`;
  for (let p = start; p <= end; p++) {
    html += `<li class="sp-page-item ${p === currentPage ? 'sp-page-item-active' : ''}" data-page="${p}">${p}</li>`;
  }
  html += `<li class="sp-page-item" data-page="${currentPage + 1}" ${currentPage === totalPages ? 'style="visibility:hidden"' : ''}>›</li>`;
  html += '</ul></nav>';
  container.innerHTML = html;

  container.querySelectorAll('.sp-page-item[data-page]').forEach(function(item) {
    const pageNum = parseInt(item.getAttribute('data-page'));
    if (pageNum >= 1 && pageNum <= totalPages) {
      item.addEventListener('click', function() {
        onPageClick(pageNum);
      });
    }
  });
}

// ===== Audio Playback =====
let currentWavesurfer = null;
let audioBlobUrl = null;
let audioModalInstance = null;

function openAudioModal(fileId) {
  stopCurrentPlayer();

  const modalEl = document.getElementById('audioModal');
  const modal = new bootstrap.Modal(modalEl);
  audioModalInstance = modal;

  // Reset modal content
  const waveformEl = document.getElementById('audio-waveform');
  if (waveformEl) waveformEl.innerHTML = '<p class="sp-text-muted">Loading audio…</p>';
  const errorEl = document.getElementById('audio-error');
  if (errorEl) { errorEl.style.display = 'none'; errorEl.textContent = ''; }
  const timeEl = document.getElementById('audio-time');
  if (timeEl) timeEl.textContent = '0:00 / 0:00';
  const playBtn = document.getElementById('audio-play-pause');
  if (playBtn) playBtn.textContent = 'Play';

  modal.show();

  // Fetch audio as blob with auth header
  const xhr = new XMLHttpRequest();
  xhr.withCredentials = true;
  xhr.open('GET', `${API_BASE}/uploads/files/${fileId}/download`);
  const headers = authHeaders();
  if (headers['Authorization']) {
    xhr.setRequestHeader('Authorization', headers['Authorization']);
  }
  xhr.responseType = 'blob';

  xhr.onload = () => {
    if (xhr.status === 401) {
      handleAuthFailure();
      return;
    }
    if (xhr.status >= 200 && xhr.status < 300) {
      const blob = xhr.response;
      audioBlobUrl = URL.createObjectURL(blob);
      initWavesurfer(audioBlobUrl);
    } else {
      if (waveformEl) waveformEl.innerHTML = '';
      if (errorEl) {
        errorEl.textContent = 'Failed to load audio file.';
        errorEl.style.display = 'block';
      }
    }
  };

  xhr.onerror = () => {
    if (errorEl) {
      errorEl.textContent = 'Network error loading audio.';
      errorEl.style.display = 'block';
    }
  };

  xhr.send();
}

function initWavesurfer(url) {
  const waveformEl = document.getElementById('audio-waveform');
  if (!waveformEl) return;

  waveformEl.innerHTML = '';

  currentWavesurfer = WaveSurfer.create({
    container: waveformEl,
    waveColor: '#38BDF0',       // Sonic cyan (player-only)
    progressColor: '#A78BFA',   // Resonance violet (player-only)
    cursorWidth: 1,
    interact: true,
    normalize: true,
    height: 60
  });

  currentWavesurfer.load(url);

  currentWavesurfer.on('ready', function() {
    const timeEl = document.getElementById('audio-time');
    if (timeEl) {
      timeEl.textContent = formatTime(0) + ' / ' + formatTime(currentWavesurfer.getDuration());
    }
  });

  currentWavesurfer.on('audioprocess', function() {
    if (currentWavesurfer) {
      const timeEl = document.getElementById('audio-time');
      if (timeEl) {
        timeEl.textContent =
          formatTime(currentWavesurfer.getCurrentTime()) + ' / ' +
          formatTime(currentWavesurfer.getDuration());
      }
    }
  });

  currentWavesurfer.on('finish', function() {
    const playBtn = document.getElementById('audio-play-pause');
    if (playBtn) playBtn.textContent = 'Play';
  });

  currentWavesurfer.on('error', function(err) {
    const errorEl = document.getElementById('audio-error');
    if (errorEl) {
      errorEl.textContent = 'Audio playback error: ' + err;
      errorEl.style.display = 'block';
    }
  });
}

function stopCurrentPlayer() {
  if (currentWavesurfer) {
    currentWavesurfer.stop();
    currentWavesurfer = null;
  }
  if (audioBlobUrl) {
    URL.revokeObjectURL(audioBlobUrl);
    audioBlobUrl = null;
  }
}

function closeAudioModal() {
  if (audioModalInstance) {
    audioModalInstance.hide();
  }
  stopCurrentPlayer();
}

// ===== Retry =====
function retryRequest(requestId) {
  const row = document.getElementById(`request-row-${requestId}`);
  const badge = row ? row.querySelector('.sp-status-dot').parentElement : null;
  const originalClass = badge ? badge.className : '';
  const originalText = badge ? badge.textContent : '';
  const originalDot = badge ? badge.querySelector('.sp-status-dot')?.className : '';

  // Optimistic: update badge to Pending immediately
  if (badge) {
    badge.className = 'sp-badge-status sp-badge-pending';
    badge.innerHTML = `<span class="sp-status-dot sp-dot-pending"></span> Pending`;
  }

  const xhr = new XMLHttpRequest();
  xhr.withCredentials = true;
  xhr.open('POST', `${API_BASE}/requests/${requestId}/retry`);
  const headers = authHeaders();
  if (headers['Authorization']) {
    xhr.setRequestHeader('Authorization', headers['Authorization']);
  }

  xhr.onload = () => {
    if (xhr.status === 401) {
      handleAuthFailure();
      return;
    }
    if (xhr.status >= 200 && xhr.status < 300) {
      showToast('Retry submitted! A new request has been created.', 'success');
      loadRequests(requestState.search, requestState.status, requestState.page, requestState.size);
    } else {
      // Rollback badge
      if (badge) {
        badge.className = originalClass;
        badge.innerHTML = `<span class="${originalDot}"></span> ${originalText}`;
      }
      let errorMsg = 'Retry failed';
      try {
        const errorData = JSON.parse(xhr.responseText);
        errorMsg = errorData.detail || errorMsg;
      } catch (e) { /* keep default */ }
      showToast('Error: ' + errorMsg, 'danger');
    }
  };

  xhr.onerror = () => {
    if (badge) {
      badge.className = originalClass;
      badge.innerHTML = `<span class="${originalDot}"></span> ${originalText}`;
    }
    showToast('Network error during retry', 'danger');
  };

  xhr.send();
}

// ===== Transcript Modal =====
let currentTranscriptRequest = null;
let transcriptModalInstance = null;

function viewTranscript(requestId) {
  const xhr = new XMLHttpRequest();
  xhr.withCredentials = true;
  xhr.open('GET', `${API_BASE}/requests/${requestId}`);
  const headers = authHeaders();
  if (headers['Authorization']) {
    xhr.setRequestHeader('Authorization', headers['Authorization']);
  }

  xhr.onload = () => {
    if (xhr.status === 401) {
      handleAuthFailure();
      return;
    }
    if (xhr.status >= 200 && xhr.status < 300) {
      const req = JSON.parse(xhr.responseText);
      currentTranscriptRequest = req;
      const textarea = document.getElementById('transcript-text');
      if (textarea) textarea.value = req.result_text || '';

      const modalEl = document.getElementById('transcriptModal');
      transcriptModalInstance = new bootstrap.Modal(modalEl);
      transcriptModalInstance.show();
    } else {
      showToast('Failed to load transcript', 'danger');
    }
  };

  xhr.onerror = () => {
    showToast('Error loading transcript', 'danger');
  };

  xhr.send();
}

function exportTxt() {
  if (currentTranscriptRequest) {
    const link = document.createElement('a');
    link.href = `${API_BASE}/requests/${currentTranscriptRequest.id}/download`;
    link.download = 'transcript.txt';
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  }
}

function exportTxtFromRow(requestId) {
  const link = document.createElement('a');
  link.href = `${API_BASE}/requests/${requestId}/download`;
  link.download = 'transcript.txt';
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
}

// ===== Polling =====
let pollInterval = null;

function updatePolling() {
  const rows = document.querySelectorAll('#request-table-body tr');
  let needsPolling = false;
  rows.forEach(function(row) {
    const badge = row.querySelector('.sp-badge-status');
    if (badge) {
      const text = badge.textContent.toLowerCase();
      if (text.includes('pending') || text.includes('processing')) {
        needsPolling = true;
      }
    }
  });

  if (needsPolling && !pollInterval) {
    pollInterval = setInterval(pollRequests, 3000);
  } else if (!needsPolling && pollInterval) {
    clearInterval(pollInterval);
    pollInterval = null;
  }
}

function pollRequests() {
  if (document.hidden) return;
  pollStatuses();
}

// Cheap change-detector: asks only for id+status of the rows currently in view.
// A 304 means nothing changed, so the expensive full load is skipped entirely.
function pollStatuses() {
  const params = new URLSearchParams();
  if (requestState.search) params.set('search', requestState.search);
  if (requestState.status) params.set('status', requestState.status);
  params.set('page', requestState.page);
  params.set('size', requestState.size);

  const xhr = new XMLHttpRequest();
  xhr.withCredentials = true;
  xhr.open('GET', `${API_BASE}/requests/statuses?${params.toString()}`, true);
  const headers = authHeaders();
  if (headers['Authorization']) {
    xhr.setRequestHeader('Authorization', headers['Authorization']);
  }
  if (lastStatusesEtag) {
    xhr.setRequestHeader('If-None-Match', lastStatusesEtag);
  }

  xhr.onload = () => {
    if (xhr.status === 401) {
      handleAuthFailure();
      return;
    }
    if (xhr.status === 304) {
      return; // nothing changed — no work to do
    }
    if (xhr.status >= 200 && xhr.status < 300) {
      const nextEtag = xhr.getResponseHeader('ETag');
      if (nextEtag) {
        // First poll of this view: adopt the ETag as the baseline without
        // reloading, because the full load already rendered these rows.
        if (lastStatusesEtag === null) {
          lastStatusesEtag = nextEtag;
          return;
        }
        if (nextEtag === lastStatusesEtag) {
          return;
        }
        lastStatusesEtag = nextEtag;
      }
      // The visible row set or a visible status changed — do the full load.
      loadRequests(requestState.search, requestState.status, requestState.page, requestState.size);
    }
  };

  xhr.onerror = () => {
    // Leave lastStatusesEtag untouched so the next tick re-sends it and can
    // still short-circuit with a 304.
  };

  xhr.send();
}

// ===== Event Delegation =====
function initEventDelegation() {
  // File table — delegate actions
  const fileTable = document.getElementById('file-table-body');
  if (fileTable) {
    fileTable.addEventListener('click', function(e) {
      const btn = e.target.closest('[data-action]');
      if (!btn) return;
      const action = btn.dataset.action;
      const id = btn.dataset.id;
      if (action === 'openPlayer') {
        openAudioModal(id);
      } else if (action === 'submitTranscription') {
        submitTranscriptionRequest(id);
      }
    });
  }

  // Request table — delegate actions
  const requestTable = document.getElementById('request-table-body');
  if (requestTable) {
    requestTable.addEventListener('click', function(e) {
      const btn = e.target.closest('[data-action]');
      if (!btn) return;
      const action = btn.dataset.action;
      const id = btn.dataset.id;
      if (action === 'retryRequest') {
        retryRequest(id);
      } else if (action === 'viewTranscript') {
        viewTranscript(id);
      } else if (action === 'exportTxtFromRow') {
        exportTxtFromRow(id);
      }
    });
  }

  // Play/pause button in audio modal
  const playPauseBtn = document.getElementById('audio-play-pause');
  if (playPauseBtn) {
    playPauseBtn.addEventListener('click', function() {
      if (currentWavesurfer) {
        currentWavesurfer.playPause();
        const isPlaying = currentWavesurfer.isPlaying();
        this.textContent = isPlaying ? 'Pause' : 'Play';
      }
    });
  }

  // Close audio modal
  const audioModalEl = document.getElementById('audioModal');
  if (audioModalEl) {
    audioModalEl.addEventListener('hidden.bs.modal', function() {
      stopCurrentPlayer();
    });
  }

  // Filter controls
  const applyFileSearch = document.getElementById('apply-file-search');
  if (applyFileSearch) {
    applyFileSearch.addEventListener('click', function() {
      const searchInput = document.getElementById('search-files');
      loadFiles(searchInput ? searchInput.value.trim() : '', 1, 10);
    });
  }

  const applyFilters = document.getElementById('apply-filters');
  const resetFilters = document.getElementById('reset-filters');

  if (applyFilters) {
    applyFilters.addEventListener('click', function() {
      const searchInput = document.getElementById('search-transcription');
      const statusSelect = document.getElementById('filter-status');
      loadRequests(
        searchInput ? searchInput.value.trim() : '',
        statusSelect ? statusSelect.value : '',
        1, 10
      );
    });
  }

  if (resetFilters) {
    resetFilters.addEventListener('click', function() {
      const searchInput = document.getElementById('search-transcription');
      const statusSelect = document.getElementById('filter-status');
      if (searchInput) searchInput.value = '';
      if (statusSelect) statusSelect.value = '';
      loadRequests('', '', 1, 10);
    });
  }

  // Transcript export button
  const transcriptExport = document.getElementById('transcript-export');
  if (transcriptExport) {
    transcriptExport.addEventListener('click', exportTxt);
  }
}

// ===== Initialize =====
document.addEventListener('DOMContentLoaded', function() {
  initUpload();
  initEventDelegation();
  loadFiles();
  loadRequests();
});

// Export for module visibility (if needed by template)
export {
  loadFiles,
  loadRequests,
  openAudioModal,
  closeAudioModal,
  viewTranscript,
  exportTxt,
  exportTxtFromRow,
  submitTranscriptionRequest,
  retryRequest
};
