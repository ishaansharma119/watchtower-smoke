"""Watchtower operator console: video sources -> SmokePipeline -> MJPEG + events.

Run:  uvicorn app:app --host 127.0.0.1 --port 8000
Env:  WT_WEIGHTS (default models/watchtower_yolo11s.pt, dev fallback models/yolo11s.pt)
      WT_PARAMS  (default models/params.json, fallback Params() defaults)
"""
import collections
import copy
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit, urlunsplit

import cv2
import numpy as np
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from pipeline import Params, SmokePipeline, Tracker

ROOT = Path(__file__).resolve().parent
RUN_DIR = ROOT / "runs" / "app"
UPLOAD_DIR = RUN_DIR / "uploads"
SNAP_DIR = RUN_DIR / "snapshots"
EVENTS_LOG = RUN_DIR / "events.jsonl"
for d in (UPLOAD_DIR, SNAP_DIR):
    d.mkdir(parents=True, exist_ok=True)

ALLOWED_EXT = {".mp4", ".webm", ".avi", ".mov", ".mkv", ".ogg", ".ogv"}
MAX_UPLOAD = 2 * 1024**3
FILE_ROOTS = (UPLOAD_DIR, ROOT / "data")  # local paths accepted by POST /sources
STREAM_W = 960  # MJPEG output width
# One-click demo: held-out test clips (fire + two distractors), HPWREN timelapse = 60 s per frame.
DEMOS = [
    ("data/raw/figlib/20170520_FIRE_pi-w-mobo-c/20170520_FIRE_pi-w-mobo-c.mp4",
     "fire|Real wildfire - test camera pi-w (2017)|smoke alarm after plume appears"),
    ("data/raw/clips/hp-e-mobo-c_20261011_Q4.mp4", "fog|Fog bank - test camera hp-e (no fire)|no alarm, fog is a distractor"),
    ("data/raw/clips/dwpgm-w-mobo-c_20260901_Q6.mp4",
     "glare|Sunset glare - test camera dwpgm-w (no fire)|no alarm, glare is a distractor"),
]


def _resolve_weights():
    env = os.environ.get("WT_WEIGHTS")
    if env:
        return Path(env), f"weights: {Path(env).name}", False
    trained = ROOT / "models" / "watchtower_yolo11s.pt"
    if trained.exists():
        return trained, f"weights: {trained.name} (smoke-trained)", False
    return ROOT / "models" / "yolo11s.pt", "DEV: COCO weights, untrained for smoke", True


def _resolve_params():
    p = Path(os.environ.get("WT_PARAMS", ROOT / "models" / "params.json"))
    if p.exists():
        return Params.from_json(p), f"params: {p.name}", False
    return Params(), "params: built-in defaults (not tuned)", True


WEIGHTS, WEIGHTS_LABEL, WEIGHTS_DEV = _resolve_weights()
PARAMS, PARAMS_LABEL, PARAMS_DEV = _resolve_params()

# ponytail: one global lock around the shared model; add per-GPU batching if >~4 streams are needed.
MODEL_LOCK = threading.Lock()
_base_pipe = None


def new_pipeline():
    """Per-source pipeline with its own Tracker, sharing the single loaded YOLO model."""
    global _base_pipe
    with MODEL_LOCK:
        if _base_pipe is None:
            if not WEIGHTS.exists():
                raise HTTPException(503, f"weights not found: {WEIGHTS}")
            _base_pipe = SmokePipeline(str(WEIGHTS), PARAMS, imgsz=1024)
    pipe = copy.copy(_base_pipe)  # shallow: same .model
    pipe.tracker = Tracker(PARAMS)
    return pipe


EVENTS = []  # in-memory, each has a monotonically increasing "seq"
EVENTS_LOCK = threading.Lock()
SOURCES = {}
SOURCES_LOCK = threading.Lock()


def redact(url):
    """Hide credentials in rtsp://user:pass@host URLs before showing/logging them."""
    s = urlsplit(url)
    if s.username or s.password:
        return urlunsplit(s._replace(netloc="***@" + s.netloc.rsplit("@", 1)[1]))
    return url


def draw(frame, dets, tracks, status, alarm):
    h, w = frame.shape[:2]
    if w > STREAM_W:
        frame = cv2.resize(frame, (STREAM_W, round(h * STREAM_W / w)), interpolation=cv2.INTER_AREA)
        h, w = frame.shape[:2]

    def px(b):
        return int(b[0] * w), int(b[1] * h), int(b[2] * w), int(b[3] * h)

    for x1, y1, x2, y2, conf in dets:  # green: raw detections
        a, b, c, d = px((x1, y1, x2, y2))
        cv2.rectangle(frame, (a, b), (c, d), (0, 200, 0), 1)
        cv2.putText(frame, f"{conf:.2f}", (a, max(b - 4, 10)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 220, 0), 1, cv2.LINE_AA)
    for tr in tracks:  # orange: tracks, red: alarmed
        col = (0, 0, 255) if tr.alarmed else (0, 140, 255)
        a, b, c, d = px(tr.box)
        cv2.rectangle(frame, (a, b), (c, d), col, 3 if tr.alarmed else 2)
        cv2.putText(frame, f"T{tr.id}", (a, min(d + 16, h - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, col, 1, cv2.LINE_AA)
    bar = (0, 0, 170) if alarm else (25, 25, 25)
    cv2.rectangle(frame, (0, 0), (w, 22), bar, -1)
    cv2.putText(frame, status, (6, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (240, 240, 240), 1, cv2.LINE_AA)
    return frame


class Source:
    def __init__(self, url, interval_s, timelapse_s, label=None):
        self.id = uuid.uuid4().hex[:8]
        self.url = url
        self.label = label or redact(url)
        self.interval_s = interval_s
        self.timelapse_s = timelapse_s
        self.kind = "webcam" if url.startswith("webcam:") else ("file" if "://" not in url else "stream")
        self.status = "starting"
        self.frames = 0
        self.n_events = 0
        self.alarm = False
        self.jpeg = None
        self.version = 0
        self.conf_hist = collections.deque(maxlen=120)  # top detection conf per processed frame, for the UI sparkline
        self.first_alarm_t = None
        self.cond = threading.Condition()
        self.stop = threading.Event()
        self.pipe = new_pipeline()
        self.thread = threading.Thread(target=self._run, name=f"src-{self.id}", daemon=True)
        self.thread.start()

    def info(self):
        return {"id": self.id, "label": self.label, "kind": self.kind, "status": self.status,
                "frames": self.frames, "events": self.n_events, "alarm": self.alarm,
                "interval_s": self.interval_s, "timelapse_s": self.timelapse_s,
                "conf": list(self.conf_hist), "first_alarm_t": self.first_alarm_t}

    def _open(self):
        if self.kind == "webcam":
            return cv2.VideoCapture(int(self.url.split(":", 1)[1]))
        if self.kind == "stream":  # without timeouts FFmpeg can block for minutes on a dead RTSP host
            return cv2.VideoCapture(self.url, cv2.CAP_FFMPEG, [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 10000,
                                                                cv2.CAP_PROP_READ_TIMEOUT_MSEC, 10000])
        return cv2.VideoCapture(self.url)

    def _run(self):
        try:
            if self.kind == "file":
                self._run_file()
            else:
                self._run_live()
        except Exception as e:  # surface in UI instead of dying silently
            self.status = f"error: {type(e).__name__}: {e}"[:200]

    def _run_file(self):
        cap = self._open()
        if not cap.isOpened():
            self.status = "error: cannot open file"
            return
        self.status = "opened, running model"
        idx, next_t, wall0 = -1, 0.0, time.monotonic()
        while not self.stop.is_set():
            if not cap.grab():
                break
            idx += 1
            if self.timelapse_s:
                # each frame is timelapse_s of real time; shown at one frame per interval_s
                t = idx * self.timelapse_s
                time.sleep(max(0.0, wall0 + idx * self.interval_s - time.monotonic()))
            else:
                t = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
                if t + 1e-6 < next_t:
                    continue  # drop frames between processing instants
                next_t = t + self.interval_s
                time.sleep(max(0.0, wall0 + t - time.monotonic()))  # play at video speed
            ok, frame = cap.retrieve()
            if ok:
                self._process(frame, t)
        cap.release()
        if not self.stop.is_set():
            self.status = "finished"

    def _run_live(self):
        backoff, next_wall = 1.0, 0.0
        while not self.stop.is_set():
            self.status = "connecting"
            cap = self._open()
            if not cap.isOpened():
                cap.release()
                self.status = f"reconnect in {backoff:.0f}s (open failed)"
                self.stop.wait(backoff)
                backoff = min(backoff * 2, 30.0)
                continue
            self.status = "opened, running model"
            fails = 0
            while not self.stop.is_set():
                ok, frame = cap.read()  # keep reading so the buffer never goes stale
                if not ok:
                    fails += 1
                    if fails >= 10:
                        break
                    time.sleep(0.05)
                    continue
                fails, backoff = 0, 1.0
                now = time.time()
                if now >= next_wall:
                    next_wall = now + self.interval_s
                    self._process(frame, now)
            cap.release()
            if not self.stop.is_set():
                self.status = f"reconnect in {backoff:.0f}s (stream lost)"
                self.stop.wait(backoff)
                backoff = min(backoff * 2, 30.0)

    def _process(self, frame, t):
        with MODEL_LOCK:
            dets, tracks, new_events = self.pipe.step(frame, t)
        self.frames += 1
        self.conf_hist.append(round(max((float(d[4]) for d in dets), default=0.0), 3))
        if self.status.startswith("opened"):
            self.status = "running"
        self.alarm = self.alarm or any(tr.alarmed for tr in tracks)
        clock = f"t={t:.0f}s" if self.kind == "file" else time.strftime("%H:%M:%S", time.localtime(t))
        name = self.label.split("|")[1] if self.label.count("|") >= 2 else self.label  # "kind|title|expect" labels
        status = (f"{name[:48]}  {clock}  #{self.frames}  dets {len(dets)}  tracks {len(tracks)}"
                  + ("  ALARM" if self.alarm else "") + ("  [DEV weights]" if WEIGHTS_DEV else ""))
        img = draw(frame, dets, tracks, status, self.alarm)
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
        if not ok:
            return
        jpeg = buf.tobytes()
        for ev in new_events:
            self._record(ev, jpeg)
        with self.cond:
            self.jpeg = jpeg
            self.version += 1
            self.cond.notify_all()

    def _record(self, ev, jpeg):
        self.n_events += 1
        if self.first_alarm_t is None:
            self.first_alarm_t = float(ev.t)
        with EVENTS_LOCK:
            seq = len(EVENTS) + 1
            snap = f"{self.id}_{seq:06d}.jpg"
            (SNAP_DIR / snap).write_bytes(jpeg)
            rec = {"seq": seq, "source_id": self.id, "source": self.label, "wall_time": time.time(),
                   "t": float(ev.t), "conf": round(float(ev.conf), 4),
                   "box": [round(float(v), 4) for v in ev.box], "track_id": ev.track_id,
                   "event_id": ev.event_id, "snapshot": f"/snapshots/{snap}"}
            EVENTS.append(rec)
            with EVENTS_LOG.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec) + "\n")

    def frames_iter(self):
        seen = -1
        while not self.stop.is_set():
            with self.cond:
                if self.version == seen:
                    self.cond.wait(timeout=1.0)
                if self.version == seen or self.jpeg is None:
                    continue
                seen, jpeg = self.version, self.jpeg
            yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                   + str(len(jpeg)).encode() + b"\r\n\r\n" + jpeg + b"\r\n")


def add_source(url, interval_s, timelapse_s, label=None):
    src = Source(url, interval_s, timelapse_s, label)
    with SOURCES_LOCK:
        SOURCES[src.id] = src
    return src


app = FastAPI(title="Watchtower Smoke")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])  # blocks DNS rebinding


@app.middleware("http")
async def same_origin_writes(request: Request, call_next):
    # Blocks other web pages from POSTing (e.g. multipart upload) to this local console.
    origin = request.headers.get("origin")
    if request.method not in ("GET", "HEAD") and origin:
        if urlsplit(origin).netloc != request.headers.get("host"):
            return JSONResponse({"detail": "cross-origin request refused"}, status_code=403)
    if request.url.path == "/upload" and int(request.headers.get("content-length") or 0) > MAX_UPLOAD + 1024**2:
        return JSONResponse({"detail": "file exceeds 2 GB"}, status_code=413)  # before the body is spooled
    return await call_next(request)


@app.on_event("startup")
def _warmup():
    # Load weights + first CUDA predict in the background so the first source isn't stalled by it.
    def run():
        try:
            pipe = new_pipeline()
            with MODEL_LOCK:
                pipe.detect(np.zeros((720, 1280, 3), np.uint8))
        except Exception as e:
            print("model warmup failed:", repr(e))
    threading.Thread(target=run, name="warmup", daemon=True).start()


@app.on_event("shutdown")
def _shutdown():
    for s in list(SOURCES.values()):
        s.stop.set()


class SourceIn(BaseModel):
    url: str = Field(..., max_length=2048)
    interval_s: float = Field(1.0, gt=0, le=3600)
    timelapse_s: Optional[float] = Field(None, gt=0, le=86400)
    label: Optional[str] = Field(None, max_length=120)


def check_url(url):
    if re.fullmatch(r"webcam:\d{1,2}", url) or re.match(r"(rtsps?|https?)://[^\s]+$", url, re.I):
        return url
    p = Path(url).resolve()
    if any(p.is_relative_to(r.resolve()) for r in FILE_ROOTS) and p.is_file():
        return str(p)
    raise HTTPException(400, "url must be rtsp://, http(s)://, webcam:N, or a video file under runs/app/uploads or data/")


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/info")
def info():
    return {"weights": WEIGHTS.name, "weights_label": WEIGHTS_LABEL, "weights_dev": WEIGHTS_DEV,
            "params_label": PARAMS_LABEL, "params_dev": PARAMS_DEV, "params": vars(PARAMS)}


@app.post("/sources")
def post_source(body: SourceIn):
    src = add_source(check_url(body.url.strip()), body.interval_s, body.timelapse_s, body.label)
    return {"id": src.id}


@app.post("/demos")
def load_demos():
    ids = [add_source(check_url(str(ROOT / p)), 0.5, 60.0, label).id for p, label in DEMOS if (ROOT / p).is_file()]
    return {"ids": ids}


@app.post("/upload")
def upload(file: UploadFile = File(...), interval_s: float = Form(1.0),
           timelapse_s: Optional[float] = Form(None)):
    if not (0 < interval_s <= 3600) or (timelapse_s is not None and not 0 < timelapse_s <= 86400):
        raise HTTPException(400, "bad interval_s / timelapse_s")
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(400, f"extension must be one of {sorted(ALLOWED_EXT)}")
    dest = UPLOAD_DIR / f"{uuid.uuid4().hex}{ext}"  # never trust the client filename
    size = 0
    try:
        with dest.open("wb") as f:
            while chunk := file.file.read(1024**2):
                size += len(chunk)
                if size > MAX_UPLOAD:
                    raise HTTPException(413, "file exceeds 2 GB")
                f.write(chunk)
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    label = f"upload: {Path(file.filename).name[:60]}"
    src = add_source(str(dest), interval_s, timelapse_s, label)
    return {"id": src.id}


@app.get("/sources")
def list_sources():
    with SOURCES_LOCK:
        return [s.info() for s in SOURCES.values()]


@app.delete("/sources/{sid}")
def delete_source(sid: str):
    with SOURCES_LOCK:
        src = SOURCES.pop(sid, None)
    if not src:
        raise HTTPException(404, "no such source")
    src.stop.set()
    with src.cond:
        src.cond.notify_all()
    return {"stopped": sid}


@app.get("/stream/{sid}")
def stream(sid: str):
    src = SOURCES.get(sid)
    if not src:
        raise HTTPException(404, "no such source")
    return StreamingResponse(src.frames_iter(), media_type="multipart/x-mixed-replace; boundary=frame",
                             headers={"Cache-Control": "no-store"})


@app.get("/events")
def events(since: int = 0):
    with EVENTS_LOCK:
        return {"last": len(EVENTS), "events": EVENTS[since:] if since >= 0 else []}


app.mount("/snapshots", StaticFiles(directory=SNAP_DIR), name="snapshots")
