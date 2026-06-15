import os
import re
import json
import uuid
import time
import asyncio
import base64
import tempfile
import threading
import shutil
import subprocess
from pathlib import Path
from typing import Optional, List, Dict, Any
from datetime import datetime
from dotenv import load_dotenv
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
import httpx

from fastapi import FastAPI, UploadFile, File, HTTPException, BackgroundTasks, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
import uvicorn
load_dotenv()

app = FastAPI(title="Surveillance Analytics API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# In-memory store (replace with DB in production)
sessions: Dict[str, Any] = {}
incidents: List[Dict] = []
analytics_store: Dict[str, Any] = {
    "total_frames_processed": 0,
    "total_incidents": 0,
    "detections_over_time": [],
    "object_frequency": {},
    "alert_types": {},
    "processing_log": [],
}

GRADIO_BASE = os.getenv("GRADIO_LINK")
os.makedirs("./tmp",exist_ok=True)
UPLOAD_DIR = Path("./tmp/surveillance_uploads")
CLIPS_DIR = Path("./tmp/surveillance_clips")
UPLOAD_DIR.mkdir(exist_ok=True)
CLIPS_DIR.mkdir(exist_ok=True)

FFMPEG_AVAILABLE = shutil.which("ffmpeg") is not None
if not FFMPEG_AVAILABLE:
    print("[startup] WARNING: ffmpeg not found on PATH — incident clips will fall back to "
          "OpenCV encoding, which may not play in browsers.")

# ─── POST-PROCESSING (from provided code) ─────────────────────────────────────

def get_color_for_label(label: str) -> tuple:
    palette = [
        (220, 50, 50), (50, 150, 220), (50, 200, 100),
        (230, 160, 30), (160, 60, 200), (30, 200, 200),
        (220, 100, 180), (100, 180, 60),
    ]
    idx = hash(label.lower()) % len(palette)
    return palette[idx]


def _load_font(size=20):
    try:
        return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", size)
    except Exception:
        return ImageFont.load_default()


def parse_mixed_results(text, category_str=""):
    results = []
    expected_cats = [c.strip().lower() for c in category_str.split("</c>") if c.strip()]

    ref_box_pattern = r"(<ref>.*?</ref>)|(<box>.*?</box>)"
    current_label = None
    found_structured = False

    for m in re.finditer(ref_box_pattern, text, flags=re.IGNORECASE | re.DOTALL):
        token = m.group(0)
        if token.lower().startswith("<ref>"):
            label_raw = re.sub(r"</?ref>", "", token, flags=re.IGNORECASE).strip()
            if label_raw:
                current_label = label_raw
        else:
            content = re.sub(r"</?box>", "", token, flags=re.IGNORECASE)
            nums = re.findall(r"<\s*([0-9]+(?:\.[0-9]+)?)\s*>", content)
            coords = [float(n) for n in nums]
            if not coords:
                continue
            label = current_label
            if label is None:
                label = expected_cats[0] if expected_cats else "object"
            if len(coords) == 4:
                results.append({"type": "box", "coords": coords, "label": label})
            elif len(coords) == 2:
                results.append({"type": "point", "coords": coords, "label": label})
            found_structured = True

    if found_structured:
        return results

    box_pattern = r"<box>(.*?)</box>"
    parts = re.split(box_pattern, text)
    for i in range(1, len(parts), 2):
        preceding_text = parts[i - 1].lower()
        content = parts[i]
        label = expected_cats[0] if expected_cats else "object"
        for cat in expected_cats:
            if cat in preceding_text:
                label = cat
                break
        nums = re.findall(r"<\s*([0-9]+(?:\.[0-9]+)?)\s*>", content)
        coords = [float(n) for n in nums]
        if len(coords) == 4:
            results.append({"type": "box", "coords": coords, "label": label})
        elif len(coords) == 2:
            results.append({"type": "point", "coords": coords, "label": label})

    return results


def draw_on_frame(frame_bgr, results, draw_label=True):
    pil_img = Image.fromarray(cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB))
    img_draw = pil_img.convert("RGBA")
    overlay = Image.new("RGBA", img_draw.size, (255, 255, 255, 0))
    draw = ImageDraw.Draw(overlay)
    font = _load_font(20)
    w_img, h_img = pil_img.size

    parsed = []
    for res in results:
        label = res.get("label", "object")
        color = get_color_for_label(label)
        if res.get("type") == "point":
            c = res["coords"]
            cx = max(0, min(w_img, c[0] * w_img / 1000))
            cy = max(0, min(h_img, c[1] * h_img / 1000))
            parsed.append(("point", label, color, cx, cy))
            continue
        if "is_pixel" in res:
            x1, y1, bw, bh = res["coords"]
            x2, y2 = x1 + bw, y1 + bh
        else:
            c = res["coords"]
            if len(c) < 4:
                continue
            x1 = c[0] * w_img / 1000
            y1 = c[1] * h_img / 1000
            x2 = c[2] * w_img / 1000
            y2 = c[3] * h_img / 1000
        x1, y1, x2, y2 = max(0, x1), max(0, y1), min(w_img, x2), min(h_img, y2)
        x1, x2 = min(x1, x2), max(x1, x2)
        y1, y2 = min(y1, y2), max(y1, y2)
        parsed.append(("box", label, color, x1, y1, x2, y2))

    for item in parsed:
        if item[0] == "box":
            _, _, color, x1, y1, x2, y2 = item
            fill_color = color + (65,)
            draw.rectangle([x1, y1, x2, y2], fill=fill_color, outline=color, width=4)
        elif item[0] == "point":
            _, _, color, cx, cy = item
            r = 10
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color, outline="white", width=2)

    if draw_label:
        for item in parsed:
            if item[0] == "box":
                _, label, color, x1, y1, x2, y2 = item
                if not label:
                    continue
                t_box = draw.textbbox((0, 0), label, font=font)
                th = t_box[3] - t_box[1]
                tw = t_box[2] - t_box[0]
                pad_x, pad_y = 7, 4
                tag_h = th + pad_y * 2
                tag_w = tw + pad_x * 2
                tag_y = y1 - tag_h - 2
                if tag_y < 0:
                    tag_y = y2 + 2
                draw.rectangle([x1, tag_y, x1 + tag_w, tag_y + tag_h], fill=color)
                draw.text((x1 + pad_x, tag_y + pad_y), label, fill="white", font=font)
            elif item[0] == "point":
                _, label, color, cx, cy = item
                if not label:
                    continue
                t_box = draw.textbbox((0, 0), label, font=font)
                th, tw = t_box[3] - t_box[1], t_box[2] - t_box[0]
                tx, ty = cx + 14, cy - th // 2
                draw.rectangle([tx - 2, ty - 2, tx + tw + 6, ty + th + 4], fill=color)
                draw.text((tx + 2, ty), label, fill="white", font=font)

    combined = Image.alpha_composite(img_draw, overlay).convert("RGB")
    return cv2.cvtColor(np.array(combined), cv2.COLOR_RGB2BGR)


# ─── ANALYTICS EXTRACTION ─────────────────────────────────────────────────────

# Severity ranking for the alert vocabulary used in the query_server prompt.
ALERT_SEVERITY = {
    "fire": "high",
    "weapon": "high",
    "fight": "high",
    "intrusion": "high",
    "danger": "high",
    "incident": "medium",
    "warning": "medium",
    "alert": "medium",
    "fall": "medium",
}

ALL_ALERT_KEYWORDS = list(ALERT_SEVERITY.keys()) + ["unauthorized", "emergency"]


def _strip_code_fences(text: str) -> str:
    return re.sub(r"```(?:json)?", "", text, flags=re.IGNORECASE).strip()


def extract_analytics_from_query_response(raw_text: str, timestamp: float, session_id: str) -> Dict:
    """Parse query_server response for structured analytics.

    Expected primary format (per the analysis prompt):
        [{"event": "...", "alert": "<type>|null", "summary": "..."}]

    Also supports a legacy/alternate object format:
        {"objects": [...], "events": [...], "alerts": [...], "counts": {...}, "summary": "..."}
    """
    analytics = {
        "timestamp": timestamp,
        "session_id": session_id,
        "raw": raw_text,
        "objects": [],
        "events": [],
        "alerts": [],
        "counts": {},
        "summary": "",
        "structured": False,
    }

    cleaned = _strip_code_fences(raw_text)

    if not cleaned:
        analytics["summary"] = (
            "No response received from the video analysis model for this window "
            "(query_server returned empty — check connectivity to GRADIO_BASE)."
        )
        return analytics

    # ── Primary format: JSON array of {event, alert, summary} ──
    arr_match = re.search(r'\[[\s\S]*\]', cleaned)
    if arr_match:
        try:
            items = json.loads(arr_match.group(0))
            if isinstance(items, list):
                if items and isinstance(items[0], dict) and (
                    "event" in items[0] or "alert" in items[0] or "summary" in items[0]
                ):
                    summaries = []
                    for item in items:
                        if not isinstance(item, dict):
                            continue
                        event = item.get("event")
                        alert = item.get("alert")
                        summary = item.get("summary", "")
                        if event:
                            analytics["events"].append(event)
                        if alert and str(alert).lower() not in ("null", "none", ""):
                            analytics["alerts"].append({
                                "type": str(alert).lower(),
                                "event": event,
                                "summary": summary,
                            })
                        if summary:
                            summaries.append(summary)
                    analytics["summary"] = " ".join(summaries)[:300]
                    analytics["structured"] = True
                    return analytics
                else:
                    # Plain array of detections/objects (legacy)
                    analytics["objects"] = items
                    analytics["structured"] = True
                    return analytics
        except Exception:
            pass

    # ── Legacy object format ──
    json_match = re.search(r'\{[\s\S]*\}', cleaned)
    if json_match:
        try:
            data = json.loads(json_match.group(0))
            analytics["objects"] = data.get("objects", data.get("detections", []))
            analytics["events"] = data.get("events", [])
            analytics["alerts"] = data.get("alerts", data.get("incidents", []))
            analytics["counts"] = data.get("counts", data.get("object_counts", {}))
            analytics["summary"] = data.get("summary", data.get("description", ""))
            analytics["structured"] = True
            return analytics
        except Exception:
            pass

    # ── Heuristic extraction from unstructured text ──
    lines = cleaned.strip().split("\n")
    for line in lines:
        line = line.strip()
        if not line:
            continue
        # Count patterns: "person: 3" or "3 persons"
        count_match = re.match(r'(\w[\w\s]*?):\s*(\d+)', line)
        if count_match:
            analytics["counts"][count_match.group(1).strip()] = int(count_match.group(2))
        # Alert keywords
        for kw in ALL_ALERT_KEYWORDS:
            if kw in line.lower():
                analytics["alerts"].append({"type": kw, "event": None, "summary": line[:200]})
                break
        # Summary line
        if "summary" in line.lower() or len(line) > 60:
            analytics["summary"] = line[:200]

    return analytics


def is_incident(analytics: Dict) -> Optional[Dict]:
    """Decide if this analytics snapshot constitutes an incident, and at what severity."""
    alerts = analytics.get("alerts", [])
    if alerts:
        first = alerts[0]
        if isinstance(first, dict):
            alert_type = str(first.get("type", "alert")).lower()
            detail = first.get("summary") or first.get("event") or alert_type
        else:
            alert_type = str(first).lower()
            detail = str(first)
        severity = ALERT_SEVERITY.get(alert_type, "medium")
        return {"type": alert_type, "severity": severity, "detail": detail}

    if analytics.get("structured"):
        # Already parsed cleanly with no alerts present — don't fall back to
        # scanning the raw JSON text, which would false-positive on keys
        # like "alert": null.
        return None

    raw = analytics.get("raw", "").lower()
    for kw in ALL_ALERT_KEYWORDS:
        if kw in raw:
            severity = ALERT_SEVERITY.get(kw, "medium")
            return {"type": kw, "severity": severity, "detail": f"Detected: {kw}"}
    return None


# ─── GRADIO API CLIENTS ────────────────────────────────────────────────────────

from gradio_client import Client, handle_file
import traceback

_gradio_client = None
def get_gradio_client():
    global _gradio_client
    if _gradio_client is None:
        # Generous timeout — video-language queries can take a while, and the
        # default httpx timeout (a few seconds) causes silent empty results.
        _gradio_client = Client(GRADIO_BASE, httpx_kwargs={"timeout": 180})
    return _gradio_client


async def call_locate_anything(image_b64: str, category: str) -> Dict:
    """Call the locate_anything Gradio endpoint."""
    def _sync_call():
        try:
            with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
                tmp.write(base64.b64decode(image_b64))
                tmp_path = tmp.name

            client = get_gradio_client()
            result = client.predict(
                image_path=handle_file(tmp_path),
                category=category,
                api_name="/locate_anything"
            )
            os.unlink(tmp_path)
            # result is a tuple: (detection_result, raw_output)
            raw_out = str(result[1]) if isinstance(result, (list, tuple)) and len(result) > 1 else str(result)
            return {"raw": raw_out, "result": result}
        except Exception as e:
            print(f"[call_locate_anything] ERROR: {e}")
            traceback.print_exc()
            return {"error": str(e), "raw": ""}

    return await asyncio.to_thread(_sync_call)


async def call_query_server(video_b64: str, prompt: str, retries: int = 1) -> Dict:
    """Call the query_server Gradio endpoint, with a retry on failure/empty response."""
    def _sync_call():
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tmp:
                tmp.write(base64.b64decode(video_b64))
                tmp_path = tmp.name

            client = get_gradio_client()
            result = client.predict(
                video_path={"video": handle_file(tmp_path), "subtitles": None},
                text_prompt=prompt,
                api_name="/query_server"
            )
            raw = str(result) if result is not None else ""
            return {"raw": raw, "result": result}
        except Exception as e:
            print(f"[call_query_server] ERROR: {e}")
            traceback.print_exc()
            return {"error": str(e), "raw": ""}
        finally:
            if tmp_path and os.path.exists(tmp_path):
                os.unlink(tmp_path)

    last = await asyncio.to_thread(_sync_call)
    attempt = 0
    while (not last.get("raw")) and attempt < retries:
        print(f"[call_query_server] empty/failed response (attempt {attempt + 1}), retrying...")
        last = await asyncio.to_thread(_sync_call)
        attempt += 1

    if not last.get("raw"):
        print(f"[call_query_server] giving up after {attempt + 1} attempt(s). "
              f"Last error: {last.get('error')}")
    return last


# ─── BACKGROUND PROCESSING ────────────────────────────────────────────────────

def extract_frames(video_path: str, start_sec: float, duration: float = 10.0, n_frames: int = 40) -> List[np.ndarray]:
    """Extract n_frames evenly spaced within a 10s window."""
    cap = cv2.VideoCapture(video_path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    
    start_frame = int(start_sec * fps)
    end_frame = min(total - 1, int((start_sec + duration) * fps))
    
    frames = []
    if start_frame <= end_frame:
        indices = np.linspace(start_frame, end_frame, n_frames, dtype=int)
        for idx in indices:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(idx))
            ret, frame = cap.read()
            if ret:
                frames.append(frame)
    cap.release()
    return frames


def clip_video_segment(video_path: str, start_sec: float, duration: float = 10.0) -> str:
    """
    Cut a video clip starting at start_sec for `duration` seconds, re-encoded as
    browser-compatible H.264 (yuv420p) + AAC inside an MP4 container with the
    moov atom moved to the front (`+faststart`) so it streams/plays correctly
    in <video> tags.

    Falls back to OpenCV's VideoWriter if ffmpeg is unavailable or fails, trying
    progressively more compatible codecs.
    """
    clip_id = str(uuid.uuid4())[:8]
    out_path = str(CLIPS_DIR / f"incident_{clip_id}.mp4")
    start_sec = max(0.0, start_sec)

    if FFMPEG_AVAILABLE:
        cmd = [
            "ffmpeg", "-y",
            "-ss", f"{start_sec:.3f}",
            "-i", video_path,
            "-t", f"{duration:.3f}",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "23",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-ar", "44100",
            "-movflags", "+faststart",
            out_path,
        ]
        try:
            result = subprocess.run(cmd, capture_output=True, timeout=120)
            if result.returncode == 0 and Path(out_path).exists() and Path(out_path).stat().st_size > 0:
                return out_path
            print(f"[clip_video_segment] ffmpeg returned {result.returncode}: "
                  f"{result.stderr.decode(errors='ignore')[-500:]}")
        except Exception as e:
            print(f"[clip_video_segment] ffmpeg failed: {e}")

    # ── Fallback: OpenCV writer ──────────────────────────────
    return _clip_video_segment_cv2(video_path, start_sec, duration, out_path)


def _clip_video_segment_cv2(video_path: str, start_sec: float, duration: float, out_path: str) -> str:
    """OpenCV fallback. Tries H.264-ish fourccs first, falls back to mp4v."""
    cap = cv2.VideoCapture(video_path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    out = None
    for fourcc_str in ("avc1", "H264", "mp4v"):
        candidate = cv2.VideoWriter(out_path, cv2.VideoWriter_fourcc(*fourcc_str), fps, (w, h))
        if candidate.isOpened():
            out = candidate
            break
        candidate.release()

    if out is None:
        out = cv2.VideoWriter(out_path, cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))

    start_frame = int(start_sec * fps)
    end_frame = int((start_sec + duration) * fps)
    cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)
    for _ in range(end_frame - start_frame):
        ret, frame = cap.read()
        if not ret:
            break
        out.write(frame)
    cap.release()
    out.release()
    return out_path


async def process_video_session(session_id: str, video_path: str, prompt: str, category: str):
    """Main async loop: every 10s, extract 40 frames, call both APIs."""
    session = sessions[session_id]
    cap = cv2.VideoCapture(video_path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    duration = total_frames / fps
    cap.release()

    session["status"] = "processing"
    session["duration"] = duration
    session["progress"] = 0

    current_sec = 0.0
    window = 10.0

    while current_sec < duration and session.get("status") == "processing":
        window_frames = extract_frames(video_path, current_sec, window, n_frames=40)
        session["progress"] = min(99, int((current_sec / duration) * 100))

        # --- locate_anything on the 40th frame ---
        locate_results = []
        target_frame = None
        if len(window_frames) == 40:
            target_frame = window_frames[39]
        elif window_frames:
            target_frame = window_frames[-1]

        loc_resp = None
        person_count = 0
        if target_frame is not None:
            ret, buf = cv2.imencode(".jpg", target_frame)
            if ret:
                img_b64 = base64.b64encode(buf.tobytes()).decode()
                loc_resp = await call_locate_anything(img_b64, category)
                raw_loc = loc_resp.get("raw", "")
                detections = parse_mixed_results(raw_loc, category)

                person_count = sum(1 for d in detections if "person" in d.get("label", "").lower())

                annotated = draw_on_frame(target_frame, detections) if detections else target_frame
                ret2, buf2 = cv2.imencode(".jpg", annotated)
                ann_b64 = base64.b64encode(buf2.tobytes()).decode() if ret2 else ""
                locate_results.append({
                    "frame_idx": 39 if len(window_frames) == 40 else len(window_frames) - 1,
                    "detections": detections,
                    "annotated_frame": ann_b64,
                    "raw": raw_loc,
                    "person_count": person_count,
                })
                # Update object frequency
                for d in detections:
                    lbl = d.get("label", "object")
                    analytics_store["object_frequency"][lbl] = \
                        analytics_store["object_frequency"].get(lbl, 0) + 1

        # --- query_server on the 10s clip ---
        clip_path = clip_video_segment(video_path, current_sec, window)
        with open(clip_path, "rb") as f:
            clip_b64 = base64.b64encode(f.read()).decode()

        q_resp = await call_query_server(clip_b64, prompt)
        raw_query = q_resp.get("raw", "")
        analytics = extract_analytics_from_query_response(raw_query, current_sec, session_id)
        if q_resp.get("error"):
            analytics["query_error"] = q_resp["error"]

        # --- DEBUG OUTPUT ---
        debug_path = f"./tmp/debug_{session_id}_{int(current_sec)}.json"
        with open(debug_path, "w") as f:
            json.dump({
                "time_sec": current_sec,
                "locate_anything_raw": loc_resp if loc_resp else None,
                "query_server_raw": q_resp
            }, f, indent=2)

        if locate_results:
            analytics.setdefault("counts", {})["person"] = locate_results[0].get("person_count", person_count)
        else:
            analytics.setdefault("counts", {})["person"] = person_count

        # Update global analytics
        analytics_store["total_frames_processed"] += len(window_frames)
        analytics_store["detections_over_time"].append({
            "time": current_sec,
            "count": sum(len(r["detections"]) for r in locate_results),
        })
        for k, v in analytics.get("counts", {}).items():
            analytics_store["object_frequency"][k] = \
                analytics_store["object_frequency"].get(k, 0) + (v if isinstance(v, int) else 0)
        for alert in analytics.get("alerts", []):
            if isinstance(alert, dict):
                key = str(alert.get("type", "alert"))[:50]
            else:
                key = str(alert)[:50]
            analytics_store["alert_types"][key] = analytics_store["alert_types"].get(key, 0) + 1

        analytics_store["processing_log"].append({
            "time": current_sec,
            "summary": analytics.get("summary", ""),
            "detect_count": sum(len(r["detections"]) for r in locate_results),
        })

        # Incident detection
        incident_info = is_incident(analytics)
        if incident_info or (locate_results and len(locate_results[0]["detections"]) > 2):
            inc = {
                "id": str(uuid.uuid4())[:8],
                "session_id": session_id,
                "timestamp": current_sec,
                "timestamp_label": f"{int(current_sec // 60):02d}:{int(current_sec % 60):02d}",
                "type": incident_info["type"] if incident_info else "detection",
                "severity": incident_info["severity"] if incident_info else "low",
                "detail": incident_info["detail"] if incident_info else f"{len(locate_results)} objects detected",
                "clip_path": clip_path,
                "annotated_frame": locate_results[0]["annotated_frame"] if locate_results else "",
                "detections": [r["detections"] for r in locate_results],
                "analytics": analytics,
                "created_at": datetime.utcnow().isoformat(),
            }
            incidents.append(inc)
            analytics_store["total_incidents"] += 1
            session.setdefault("incidents", []).append(inc["id"])

        session["last_window"] = {
            "locate_results": locate_results,
            "analytics": analytics,
            "timestamp": current_sec,
        }

        current_sec += window
        await asyncio.sleep(0.1)  # yield

    session["status"] = "complete"
    session["progress"] = 100


# ─── ROUTES ───────────────────────────────────────────────────────────────────

# Default prompt sent to query_server for each 10s window. Matches the format
# parsed by extract_analytics_from_query_response()/is_incident().
DEFAULT_ANALYSIS_PROMPT = (
    "Analyze this video clip and identify all distinct events. "
    "Return ONLY a valid JSON array (no extra text, no markdown fences) where each item has: "
    '"event" (short description of what is happening), '
    '"alert" (one of: alert, warning, danger, incident, intrusion, fire, weapon, fall, fight — '
    "or null if the event is not alert-worthy), "
    '"summary" (1-2 sentence explanation of the event). '
    "If nothing notable happens, return a single item describing the general activity with "
    '"alert": null.'
)


@app.post("/api/session/start")
async def start_session(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    prompt: str = DEFAULT_ANALYSIS_PROMPT,
    category: str = "person",
):
    session_id = str(uuid.uuid4())
    video_path = str(UPLOAD_DIR / f"{session_id}_{file.filename}")

    content = await file.read()
    with open(video_path, "wb") as f:
        f.write(content)

    sessions[session_id] = {
        "id": session_id,
        "filename": file.filename,
        "video_path": video_path,
        "prompt": prompt,
        "category": category,
        "status": "queued",
        "progress": 0,
        "incidents": [],
        "created_at": datetime.utcnow().isoformat(),
    }

    background_tasks.add_task(process_video_session, session_id, video_path, prompt, category)
    return {"session_id": session_id, "status": "queued"}


@app.get("/api/session/{session_id}")
async def get_session(session_id: str):
    if session_id not in sessions:
        raise HTTPException(404, "Session not found")
    s = sessions[session_id].copy()
    s.pop("video_path", None)
    return s


@app.get("/api/session/{session_id}/status")
async def session_status(session_id: str):
    if session_id not in sessions:
        raise HTTPException(404)
    s = sessions[session_id]
    return {
        "status": s["status"],
        "progress": s["progress"],
        "last_window": s.get("last_window"),
    }


@app.get("/api/analytics")
async def get_analytics():
    return analytics_store


@app.get("/api/incidents")
async def get_incidents(session_id: Optional[str] = None, severity: Optional[str] = None):
    result = incidents
    if session_id:
        result = [i for i in result if i["session_id"] == session_id]
    if severity:
        result = [i for i in result if i["severity"] == severity]
    # Don't send large base64 in list
    slim = []
    for inc in result:
        s = {k: v for k, v in inc.items() if k not in ("detections",)}
        if s.get("annotated_frame"):
            s["has_thumbnail"] = True
            s["annotated_frame"] = s["annotated_frame"][:100] + "..."  # truncate for list
        slim.append(s)
    return slim


@app.get("/api/incidents/{incident_id}")
async def get_incident(incident_id: str):
    for inc in incidents:
        if inc["id"] == incident_id:
            return inc
    raise HTTPException(404, "Incident not found")


@app.get("/api/incidents/{incident_id}/clip")
async def get_incident_clip(incident_id: str, request: Request):
    for inc in incidents:
        if inc["id"] == incident_id:
            clip_path = inc.get("clip_path")
            if not clip_path or not Path(clip_path).exists():
                raise HTTPException(404, "Clip not found")

            file_size = Path(clip_path).stat().st_size
            range_header = request.headers.get("range")

            if range_header is None:
                return FileResponse(clip_path, media_type="video/mp4")

            # Parse "bytes=start-end"
            try:
                range_val = range_header.strip().split("=")[1]
                start_str, end_str = range_val.split("-")
                start = int(start_str) if start_str else 0
                end = int(end_str) if end_str else file_size - 1
            except Exception:
                start, end = 0, file_size - 1

            end = min(end, file_size - 1)
            chunk_size = (end - start) + 1

            def iter_file(path, start, chunk_size):
                with open(path, "rb") as f:
                    f.seek(start)
                    remaining = chunk_size
                    block = 1024 * 1024
                    while remaining > 0:
                        data = f.read(min(block, remaining))
                        if not data:
                            break
                        remaining -= len(data)
                        yield data

            headers = {
                "Content-Range": f"bytes {start}-{end}/{file_size}",
                "Accept-Ranges": "bytes",
                "Content-Length": str(chunk_size),
                "Content-Type": "video/mp4",
            }
            return StreamingResponse(iter_file(clip_path, start, chunk_size), status_code=206, headers=headers)
    raise HTTPException(404, "Clip not found")


@app.get("/api/sessions")
async def list_sessions():
    return [
        {
            "id": s["id"],
            "filename": s["filename"],
            "status": s["status"],
            "progress": s["progress"],
            "created_at": s["created_at"],
            "incident_count": len(s.get("incidents", [])),
        }
        for s in sessions.values()
    ]


@app.delete("/api/analytics/reset")
async def reset_analytics():
    analytics_store.update({
        "total_frames_processed": 0,
        "total_incidents": 0,
        "detections_over_time": [],
        "object_frequency": {},
        "alert_types": {},
        "processing_log": [],
    })
    incidents.clear()
    return {"ok": True}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000, reload=True)