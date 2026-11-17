"""Watchtower smoke pipeline: YOLO detections -> temporal Tracker -> alarms/events (PLAN section 6).

Public interface (stable; app.py and evaluate.py depend on it):
  Params(...)                       dataclass; Params.from_json(path) / params.to_json(path).
                                    `frame_conf` is not used by Tracker; it is the frame-level threshold tuned by
                                    `evaluate.py tune` and stored in the same params.json.
  Alarm(t, box, conf, track_id, event_id)   (alias: Event). box = (x1,y1,x2,y2) normalized 0..1.
  Tracker(params).update(t, dets) -> list[Alarm]   dets = [(x1,y1,x2,y2,conf)] normalized 0..1.
        Returns only alarms that OPENED a new event. All alarms (including ones merged into an open
        event by cooldown) are kept in `.alarms` in order, each carrying its `event_id`.
        `.tracks` = live Track objects (id, box, hits, alarmed, first_t, last_t, hist).
  SmokePipeline(weights, params, imgsz=1024).step(frame_bgr, t) -> (dets, tracks, new_events)
        `.detect(frame_bgr)` = raw detector only (conf >= 0.05). ultralytics is imported lazily.
`t` is wall-clock seconds (any monotonic origin). Pure stdlib: the Tracker and the self-check need no torch/numpy.
"""
from __future__ import annotations

import json
from collections import deque
from dataclasses import asdict, dataclass, field, fields


@dataclass
class Params:
    det_conf: float = 0.30     # min YOLO conf for a detection to enter tracking
    iou_match: float = 0.10    # greedy IoU match det->track (boxes normalized 0..1)
    window_s: float = 600      # look-back window
    min_age_s: float = 180     # track must span at least this long (first_hit..now)
    min_hits: int = 3          # absolute hits in window
    hit_ratio: float = 0.5     # hits / processed frames in window
    max_area: float = 0.40     # mean box area fraction; larger = fog/cloud blanket -> never alarm
    max_drift: float = 1e9     # |dx of box bottom-center| per minute (frame widths); clouds drift
    ttl_s: float = 900         # drop track after no hit for ttl_s
    cooldown_s: float = 1800   # alarms within cooldown of last event merge into that event
    frame_conf: float = 0.30   # frame-level threshold (set by evaluate.py tune; unused by Tracker)

    @classmethod
    def from_json(cls, path) -> "Params":
        d = json.load(open(path, encoding="utf-8"))
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in names})  # extra keys (tune metadata) ignored

    def to_json(self, path) -> None:
        json.dump(asdict(self), open(path, "w", encoding="utf-8"), indent=2)


@dataclass
class Alarm:
    t: float
    box: tuple
    conf: float
    track_id: int
    event_id: int


Event = Alarm


@dataclass
class Track:
    id: int
    box: tuple
    first_t: float
    last_t: float
    hist: list = field(default_factory=list)  # [(t, box, conf)] hits inside the look-back window
    alarmed: bool = False

    @property
    def hits(self) -> int:
        return len(self.hist)


def iou(a, b) -> float:
    iw = min(a[2], b[2]) - max(a[0], b[0])
    ih = min(a[3], b[3]) - max(a[1], b[1])
    if iw <= 0 or ih <= 0:
        return 0.0
    i = iw * ih
    return i / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - i)


class Tracker:
    def __init__(self, params: Params | None = None):
        self.p = params or Params()
        self.tracks: list[Track] = []
        self.alarms: list[Alarm] = []
        self._frames: deque = deque()
        self._next_id = 1
        self._event_id = 0
        self._last_event_t = None

    def update(self, t: float, dets) -> list[Alarm]:
        p = self.p
        self._frames.append(t)
        while self._frames[0] < t - p.window_s:
            self._frames.popleft()
        dets = [(tuple(d[:4]), d[4]) for d in dets if d[4] >= p.det_conf]
        # greedy match, highest IoU first
        pairs = sorted(((iou(tr.box, b), i, j) for i, tr in enumerate(self.tracks) for j, (b, _) in enumerate(dets)),
                       reverse=True)
        ut, ud = set(), set()
        for v, i, j in pairs:
            if v <= 0 or v < p.iou_match:
                break
            if i in ut or j in ud:
                continue
            ut.add(i); ud.add(j)
            tr = self.tracks[i]
            tr.box = dets[j][0]; tr.last_t = t
            tr.hist.append((t, dets[j][0], dets[j][1]))
        for j, (b, c) in enumerate(dets):
            if j not in ud:
                self.tracks.append(Track(self._next_id, b, t, t, [(t, b, c)]))
                self._next_id += 1
        self.tracks = [tr for tr in self.tracks if t - tr.last_t <= p.ttl_s]
        new = []
        for tr in self.tracks:
            tr.hist = [h for h in tr.hist if h[0] >= t - p.window_s]
            if tr.alarmed or tr.last_t != t or not self._ready(tr, t):
                continue
            tr.alarmed = True
            opened = self._last_event_t is None or t - self._last_event_t >= p.cooldown_s
            if opened:
                self._event_id += 1
                self._last_event_t = t
            a = Alarm(t, tr.box, sum(h[2] for h in tr.hist) / tr.hits, tr.id, self._event_id)
            self.alarms.append(a)
            if opened:
                new.append(a)
        return new

    def _ready(self, tr: Track, t: float) -> bool:
        p, h = self.p, tr.hist
        if len(h) < p.min_hits or t - tr.first_t < p.min_age_s:
            return False
        nframes = sum(1 for f in self._frames if f >= tr.first_t)  # frames in window, from first hit
        if len(h) < p.hit_ratio * nframes:
            return False
        if sum((b[2] - b[0]) * (b[3] - b[1]) for _, b, _ in h) / len(h) > p.max_area:
            return False
        dt = (h[-1][0] - h[0][0]) / 60.0
        # ponytail: first-vs-last hit in window; a robust slope fit if jittery boxes cause trouble
        if dt > 0 and abs((h[-1][1][0] + h[-1][1][2]) / 2 - (h[0][1][0] + h[0][1][2]) / 2) / dt > p.max_drift:
            return False
        return True


class SmokePipeline:
    """YOLO (conf>=0.05) + Tracker. One instance per source (Tracker state); share the model externally if needed."""

    def __init__(self, weights, params: Params | None = None, imgsz: int = 1024):
        from ultralytics import YOLO  # lazy: Tracker/self-check must work without torch
        self.model = YOLO(str(weights))
        self.params = params or Params()
        self.imgsz = imgsz
        self.tracker = Tracker(self.params)

    def detect(self, frame_bgr):
        r = self.model.predict(frame_bgr, imgsz=self.imgsz, conf=0.05, verbose=False)[0]
        return [(*map(float, b), float(c)) for b, c in zip(r.boxes.xyxyn.tolist(), r.boxes.conf.tolist())]

    def step(self, frame_bgr, t: float):
        dets = self.detect(frame_bgr)
        events = self.tracker.update(t, dets)
        return dets, self.tracker.tracks, events


def _selfcheck():
    box = (0.40, 0.40, 0.50, 0.50)

    def run(p, dets_at, step, T):
        tr = Tracker(p)
        t = 0
        while t <= T:
            tr.update(t, dets_at(t))
            t += step
        return tr

    p = Params()
    s = lambda t: [box + (0.6,)]
    tr = run(p, s, 60, 1200)  # static box, 60 s steps: alarms exactly at min_age_s
    assert [a.t for a in tr.alarms] == [p.min_age_s], tr.alarms
    tr = run(p, s, 1, 1200)   # 1 s steps: also exactly once, at min_age_s
    assert [a.t for a in tr.alarms] == [p.min_age_s], tr.alarms
    tr = run(p, lambda t: [box + (0.6,)] if t % 300 == 0 else [], 60, 3600)  # one-frame flicker every 5 min
    assert tr.alarms == []
    big = (0.1, 0.1, 0.1 + 0.775, 0.1 + 0.775)  # area ~0.6
    assert run(p, lambda t: [big + (0.9,)], 60, 1200).alarms == []
    drift = lambda t: [(0.2 * t / 60, 0.3, 0.2 * t / 60 + 0.5, 0.6, 0.7)]  # 0.2 widths/min, consecutive IoU ~0.18
    assert run(Params(max_drift=0.05), drift, 60, 1200).alarms == []
    assert len(run(Params(), drift, 60, 1200).alarms) == 1  # control: same motion alarms without the drift limit
    other = (0.1, 0.1, 0.2, 0.2)  # two tracks 5 min apart -> one event
    tr = run(p, lambda t: [box + (0.6,)] if t <= 240 else ([other + (0.6,)] if 300 <= t <= 600 else []), 60, 1200)
    assert len(tr.alarms) == 2 and len({a.event_id for a in tr.alarms}) == 1, tr.alarms
    assert tr.alarms[1].t - tr.alarms[0].t == 300
    q = Params(cooldown_s=60)  # control: with a short cooldown the same input gives two events
    tr = run(q, lambda t: [box + (0.6,)] if t <= 240 else ([other + (0.6,)] if 300 <= t <= 600 else []), 60, 1200)
    assert len({a.event_id for a in tr.alarms}) == 2
    import os, tempfile
    f = os.path.join(tempfile.mkdtemp(), "p.json")
    Params(det_conf=0.4).to_json(f)
    assert Params.from_json(f).det_conf == 0.4
    print("pipeline self-check OK")


if __name__ == "__main__":
    _selfcheck()
