# Milestone 5 Design: Sonic Precision UI Redesign

## Status: PROPOSED

## 1. Overview

A visual design pass over the existing ASR Service UI, implementing a "sonic precision" aesthetic that makes the audio waveform the signature visual element instead of treating it as a utilitarian widget. Zero backend or API changes — this is a styling + frontend-architecture pass only.

### Subject / Audience / Job
- **Subject**: ASR (Automatic Speech Recognition) transcription service — converting audio waveforms into text.
- **Audience**: Professionals and individuals who upload audio and need accurate transcription results.
- **Page's single job**: Make the sound-to-text transformation process feel transparent, precise, and trustworthy.

## 2. Token System

### 2.1 Color Palette

A six-color palette drawn from the audio spectrum, scoped so that interactive/decorative colors never collide with the locked status badge colors (blue/pending, orange/processing, green/completed, red/failed).

| Name | Hex | Scope | Description |
|---|---|---|---|
| **Canvas** | `#F8FAFC` | Page background | Cool-toned, not warm cream — the workspace surface |
| **Paper** | `#FFFFFF` | Cards, tables | Clean surface for content |
| **Studio** | `#0F172A` | Waveform player modal only | Dark "studio monitor" shell — the player is a distinct instrument |
| **Sonic** | `#38BDF0` | Waveform active/progress — player modal only | Cyan (high-frequency end of spectrum) — waveform fill when active |
| **Resonance** | `#A78BFA` | Waveform base/pulse — player modal only | Violet (low-frequency end) — processing animation color |
| **Charcoal** | `#1E2937` | Primary text | Not pure black — gentler on eyes |

**Scoping rules:**
- Sonic and Resonance are used **exclusively** inside the waveform player's dark Studio shell. No hero-section gradients, no section-divider tints, no general decorative accents outside the player.
- **Exception**: The Play button that opens the player may use a restrained version of Resonance on hover/focus only (a subtle glow or border tint, well below the saturation used inside the player) — not a persistent color change.
- **Table-row status indicator**: A small grayscale SVG waveform pulses in opacity during "processing" state. This is a quiet status indicator, not the signature moment. The full Resonance violet breathing waveform lives only in the modal. This is a deliberate two-tier approach: subtle summons in the table, rich revelation in the modal.
- Status badges remain unchanged: pending (blue), processing (orange), completed (green), failed (red).

### 2.2 Typography

Three-font stack, loaded from Google Fonts via `<link>` in `base.html`:

| Role | Font | Google Fonts link | Purpose |
|---|---|---|---|
| Display (headings, hero) | **Space Grotesk** | `family=Space+Grotesk:wght@400;500;600;700` | Geometric sans, slightly futuristic, named "Space" for the audio-frequency connection. Used with restraint — hero + section headings only. Extra letter-spacing. |
| Body (UI text, cards, labels) | **Inter** | `family=Inter:wght@400;500;600;700` | Gold standard for screen UI readability. Neutral but not generic. |
| Transcript | **JetBrains Mono** | `family=JetBrains+Mono:wght@400;500;600;700` | Purpose-built for precision tools. Distinctive monospace feel makes machine-generated transcripts look authentically like output, not prose. |

**Type scale:**

| Element | Size | Weight | Letter spacing |
|---|---|---|---|
| Hero heading | 3.5rem (56px) | 700 | -0.02em |
| Section heading (h2) | 1.75rem (28px) | 600 | -0.01em |
| Card/subsection heading (h3) | 1.25rem (20px) | 600 | 0 |
| Body text | 1rem (16px) | 400 | 0 |
| Transcript text | 0.875rem (14px) | 400 | 0 |
| Caption / meta | 0.75rem (12px) | 500 | 0.02em |

**Memorable treatment:** Headings use extra letter-tracking (Space Grotesk looks intentional when spread out). Transcription results get a subtable `font-feature-settings: "tnum"` for tabular number alignment on timestamps, with a subtle `#F1F5F9` background fill.

## 3. Layout

### 3.1 Dashboard Structure

The current layout pins all content into `col-md-8 offset-md-2` (8 of 12 columns, centered). The redesign uses full-width sections:

```
┌── Full-width Upload Command Rail ───────────────────────────────────┐
│  ┌─ Dark Studio shell (#0F172A) ─ Waveform preview / upload icon ─┐ │
│  │                                                             │ │
│  │  Drag & drop or click to select audio file                  │ │
│  │  Supports: MP3, WAV, M4A, OGG, FLAC                         │ │
│  └─────────────────────────────────────────────────────────────┘ │
│  ┌─ Waveform-textured progress bar (Sonic cyan fill) ───────────┐ │
│  │  [■■■■□□□□□□ 40%]                                              │ │
│  └─────────────────────────────────────────────────────────────┘ │
└───────────────────────────────────────────────────────────────────┘

┌── Full-width My Files section ─────────────────────────────────────┐
│  [search] [filter]                                                 │
│  ┌──────────────────────────────────────────────────────────────┐ │
│  │ Filename  | Uploaded | Size | Actions [Play] [Transcribe]     │ │
│  └──────────────────────────────────────────────────────────────┘ │
└────────────────────────────────────────────────────────────────────┘

┌── Full-width My Requests section ───────────────────────────────────┐
│  [search] [status filter] [reset]                                  │
│  ┌──────────────────────────────────────────────────────────────┐ │
│  │ Status | File | Requested | Result | Actions                  │ │
│  │ ─────────────────────────────────────────────────────────── │ │
│  │ [pulse anim] | f1.mp3 | 2h ago | [static waveform thumb]     │ │
│  │              |       |        | "Hello world..." [View]      │ │
│  └──────────────────────────────────────────────────────────────┘ │
└────────────────────────────────────────────────────────────────────┘
```

**Key layout changes:**
1. Upload zone → full-width "command rail" (all 12 columns), not a narrow centered column.
2. Both tables widen from `col-md-8 offset-md-2` to full 12-column width.
3. Tables remain **functionally independent** — both load all data via separate API calls, filter independently. No master-detail linking.
4. Upload progress bar uses waveform-textured fill (individual bars that light up as upload progresses), not a solid fill.
5. Status pipeline replaces bare badge with a horizontal timeline: `pending → processing → completed/failed`. During "processing," an animated pulse appears.
6. Static (non-interactive) waveform SVG thumbnails on completed request rows — visual indicator only, no playback. Playback remains modal-only, triggered from file row "Play" button.

### 3.2 Player Modal (Studio Shell)

The audio playback modal becomes the "studio monitor" — the only element using the dark `Studio` background (`#0F172A`):

```
┌─ Modal: Dark Studio shell (#0F172A) ──────────────────────────────┐
│                                                                 │
│  ┌───── Full-width waveform (Sonic cyan, interactive) ──────────┐ │
│  │  ▁▂▃▄▅▆▇▆▅▄▃▂▁  ← live waveform, click to seek              │ │
│  └──────────────────────────────────────────────────────────────┘ │
│                                                                 │
│  [◄ ◺] Play/Pause   0:32 / 2:45   [volume]                      │
│  ┌──── Resonance violet breathing wave ───┐  ← only when proc  │
│  │ ▁▂▃▄▅▆▇▆▅▄▃▂▁ (pulsing in #A78BFA)      │  │
│  └──────────────────────────────────────────┘                    │
└──────────────────────────────────────────────────────────────────┘
```

wavesurfer.js config updated:
```javascript
WaveSurfer.create({
  container: waveformEl,
  waveColor: '#38BDF0',     // Sonic cyan (was #495057 gray)
  progressColor: '#A78BFA', // Resonance violet (was #0d6efd blue)
  height: 60,
  // ... existing options preserved
});
```

## 4. Signature Element

**The "breathing waveform"** — an animated audio waveform that pulsates during transcription processing, displayed inside the dark Studio player shell.

### Two-tier execution:
| Context | Waveform | Color | Purpose |
|---|---|---|---|
| Table row status indicator | Small grayscale SVG, 3-4 bars, pulses in opacity | `#94A3B8` (slate-400) | Pure status indicator: "something is alive" |
| Modal Studio shell | Full-width breathing waveform, sine-wave amplitude modulation | Resonance `#A78BFA` against Studio `#0F172A` | The signature moment: "the system is actively listening" |

### Pipeline states:
- **Pending**: Static grayscale waveform outline, no animation. Badge: blue.
- **Processing**: Table row — grayscale pulse (opacity sine wave, 2s cycle). Modal — full Resonance violet breathing. Badge: orange.
- **Completed**: Settled solid cyan waveform. Badge: green. Result text appears.
- **Failed**: Static waveform, no animation. Badge: red. Error message shown.

### Justification:
- Embodies "alive audio" — a breathing waveform says "sound is happening here, the system is listening."
- Domain-specific — no other admin panel uses breathing waveforms as status indicators.
- Consolidates all prior decisions: dark shell (Studio), violet pulse (Resonance), cyan settled (Sonic), monospace for transcript.
- Takes one real aesthetic risk: making the processing indicator the page's most striking animated element.

## 5. Motion & Micro-interactions

### Three deliberate animations (the entire motion budget):

**Animation 1 — Processing pulse** (table row, when status = processing):
- Grayscale waveform SVG bars fade in opacity in a staggered sine wave (each bar at a slightly different phase, 2s total cycle).
- Only runs when the tab is visible (respect `document.hidden` — existing polling code already checks this).
- No hover effects — ambient, not interactive.

**Animation 2 — Completion transition** (table row, on status change to completed):
- Grayscale pulse morphs to settled cyan waveform — smooth SVG path/opacity transition over 300ms.
- Badge fades from orange to green simultaneously.
- Result text fades in.

**Animation 3 — Modal reveal** (click Play → opens player):
- Dark Studio shell fades in over 200ms.
- Waveform draws itself left-to-right over 400ms (oscilloscope trace init), then enters breathing pulse.

### Restraint:
- No hover effects on buttons (just standard color change — no scale or shadow micro-interactions).
- No scroll-triggered reveals.
- No page-load sequences.
- `prefers-reduced-motion: reduce` media query disables all animations — everything becomes instant or simple fade.

### Known limitation:
- The existing polling loop (every 2-3 seconds) does a full table re-render. This may interrupt the 300ms completion transition. Acceptable for this pass — the data will be correct, animation may snap to terminal state. The diffing optimization is explicitly out of scope (see §6.3).

## 6. Implementation Plan

### 6.1 Files Created
- `static/css/styles.css` — NEW: token system (CSS custom properties), layout classes, animations, type scale
- `static/js/dashboard.js` — NEW: all JS extracted from inline `<script>` in dashboard.html

### 6.2 Files Modified
- `templates/base.html` — Add Google Fonts `<link>` (Space Grotesk, Inter, JetBrains Mono), add `styles.css` link, update navbar to full-width
- `templates/index.html` — Restructure hero into full-width command-style section (not a centered card)
- `templates/dashboard.html` — Restructure layout (full-width upload rail, widened tables), remove inline `<script>`, add `<script src="/static/js/dashboard.js" type="module">`, update modal to dark Studio shell
- **`templates/auth/login.html`** — No changes (auth forms stay as-is with inline scripts)
- **`templates/auth/register.html`** — No changes (auth forms stay as-is with inline scripts)

### 6.3 Event Handling Refactor (REQUIRED, not scope creep)

The current inline JavaScript uses `onclick="functionName('id')"` HTML attributes in dynamically generated table rows:
```javascript
// Current pattern in renderFileTable and renderRequestTable:
'<button onclick="openAudioModal(\'' + file.id + '\')">Play</button>'
'<button onclick="retryRequest(\'' + req.id + '\')">Retry</button>'
```

These five functions need event delegation conversion:
1. `openAudioModal(fileId)` — file row Play button
2. `submitTranscriptionRequest(fileId)` — file row Submit button
3. `retryRequest(requestId)` — request row Retry button
4. `viewTranscript(requestId)` — request row View Transcript button
5. `exportTxtFromRow(requestId)` — request row Export TXT button

**Conversion approach:** Replace inline `onclick` attributes with `data-action` + `data-id` attributes, and add a single delegated click handler on each table container:
```javascript
document.getElementById('file-table').addEventListener('click', function(e) {
  const btn = e.target.closest('[data-action]');
  if (!btn) return;
  const action = btn.dataset.action;
  const id = btn.dataset.id;
  // dispatch to the right function
});
```
This is **required** for the ES module extraction to work — module-scoped functions aren't on `window`. It is not optional.

### 6.4 Out of Scope (Explicitly Not Changing)
- **Polling logic**: The existing `setInterval(pollRequests, 3000)` full-table re-render stays exactly as-is. No DOM diffing optimization in this pass.
- **Backend/API**: Zero changes to endpoints, repositories, schemas, or models.
- **Database**: Zero schema changes.
- **wavesurfer.js library**: Upgrading from 6.x to 7.x (as noted in codebase) is a separate task.
- **Auth flow**: Login/register JS stays in inline `<script>` tags (they're simple and not part of the dashboard overhaul).

### 6.5 Google Fonts Integration
```html
<!-- In base.html <head> -->
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;500;600;700&family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600;700&display=swap" rel="stylesheet">
```

CSS font-family assignments in `styles.css`:
```css
:root {
  --font-display: 'Space Grotesk', sans-serif;
  --font-body: 'Inter', sans-serif;
  --font-transcript: 'JetBrains Mono', monospace;
}
```

### 6.6 Testing
- Manual verification of all dashboard functionality: upload, search, filter, pagination, playback, retry, transcript view, polling, export
- Test in Docker container (`docker compose exec asr_app pytest` for backend tests, manual browser testing for frontend)
- **After running tests, restart the Docker container** (per CLAUDE.md)

## 7. Files Reference

### Existing API endpoints (no changes):
- `GET /` — landing page
- `GET /login` — login page
- `GET /register` — register page
- `GET /logout` — logout
- `GET /dashboard` — dashboard (requires auth)
- `POST /api/v1/auth/register`
- `POST /api/v1/auth/login`
- `GET /api/v1/auth/me`
- `POST /api/v1/uploads/upload`
- `GET /api/v1/uploads/files`
- `GET /api/v1/uploads/files/{file_id}/download`
- `POST /api/v1/requests/`
- `GET /api/v1/requests/`
- `GET /api/v1/requests/{request_id}`
- `POST /api/v1/requests/{request_id}/retry`
- `GET /api/v1/requests/{request_id}/download`

---

*Design session completed on 2026-08-16*
