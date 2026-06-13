# SurveillanceIQ

Full-stack surveillance video analytics platform.
FastAPI backend + vanilla JS frontend with real-time incident detection.

## Architecture

```
app/
├── backend/
│   ├── main.py           # FastAPI app — all routes + background processing
│   └── requirements.txt
└── frontend/
    ├── index.html         # Upload page
    ├── dashboard.html     # Live dashboard
    ├── analytics.html     # Analytics + incident viewer
    ├── style.css
    ├── api.js             # Shared API client
    ├── upload.js
    ├── dashboard.js
    └── analytics.js
```

## Backend Setup

```bash
cd backend
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

Requires Python 3.9+ with OpenCV, Pillow, FastAPI, httpx.

## Frontend Setup

Serve the frontend from any static server, e.g.:

```bash
cd frontend
python -m http.server 3000
# or: npx serve .
```
Then open http://localhost:3000

Or just open `index.html` directly in a browser (CORS must allow localhost).

## Flow

1. **Upload** a video on the Upload page. Set a prompt and detection categories.
2. The backend starts a background session:
   - Every **10 seconds**, extracts 40 frames.
   - Calls `locate_anything` (object detection + bounding box annotation) on sampled frames.
   - Calls `query_server` (video-language AI) on the 10s clip.
   - Extracts structured analytics (objects, events, alerts, counts) from AI response.
   - Clips the 10s video segment for any detected incident.
3. **Dashboard** shows live KPIs, detection timeline, object frequency, and alert feed.
4. **Analytics** shows per-window charts, processing log, and the **incident grid** at the bottom with thumbnails, severity badges, and a detail modal with the clipped video.

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/session/start` | Upload video, start processing |
| GET  | `/api/sessions` | List all sessions |
| GET  | `/api/session/{id}` | Session detail |
| GET  | `/api/session/{id}/status` | Live status + last window |
| GET  | `/api/analytics` | Global analytics store |
| GET  | `/api/incidents` | All incidents (filterable) |
| GET  | `/api/incidents/{id}` | Full incident detail |
| GET  | `/api/incidents/{id}/clip` | Download incident video clip |
| DELETE | `/api/analytics/reset` | Reset all data |

## Gradio Endpoints Used

- `POST /run/predict` fn_index=0 → `locate_anything(image, category)`
- `POST /run/predict` fn_index=1 → `query_server(video, prompt)`

Update `GRADIO_BASE` in `main.py` when the Gradio URL changes.

## Customization

- **GRADIO_BASE** in `main.py` — update to your Gradio deployment URL
- **fn_index** values — adjust if the Gradio app's API order differs
- **alert keywords** in `is_incident()` — add domain-specific trigger words
- **Processing interval** — change `window = 10.0` in `process_video_session()`
- **Frame count** — change `n_frames=40` in `extract_frames()` call
