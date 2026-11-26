# Watchtower

Early wildfire smoke detection for fixed lookout cameras. A YOLO11s detector proposes smoke boxes on each frame, and a temporal filter raises an alarm only when a plume persists in the same place. Fog, low cloud and sun glare are mostly filtered out.

## Results (held-out test set, run once)

| Metric | Value |
|---|---|
| Detector mAP@0.5 (pyro-sdis test, unseen cameras) | 0.679 |
| Fire sequences alarmed (FIgLib test) | 62 / 133 (46.6%) |
| Median delay after first smoke | 9.0 min (p90 20 min) |
| False alarms per camera-hour, no filter vs Watchtower | 0.249 vs 0.054 (240.8 h) |
| Latency per frame (RTX 4060 laptop) | 24.4 ms |

Full table: `docs/results.md`, raw numbers: `docs/metrics.json`.

**Limits.** The detector was trained for only 10 epochs (30 minutes), so the detection rate is too low for real use. Haze, dust and night were not tested. Only 62 test distractor clips were tagged (52 usable). HPWREN clips older than about 3 months are in S3 deep archive, so the marine-layer fog season is missing. Details in `docs/paper`.

## Run the console

```
.venv\Scripts\python -m uvicorn app:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000 and click **Load demo clips** (one real fire and two distractors from the test set), or add a webcam, RTSP stream or video upload. Alarms are logged to `runs/app/events.jsonl` with snapshots.

Weights: `models/watchtower_yolo11s.pt` (`WT_WEIGHTS` to override). Alarm rules: `models/params.json` (`WT_PARAMS`).

## Reproduce

Python 3.10, CUDA 12.4. Install torch from the cu124 index first (see `requirements.txt`), then `pip install -r requirements.txt`.

```
python fetch.py pyro
python fetch.py weights
python fetch.py figlib-index
python fetch.py figlib --split val,test --workers 1
python fetch.py hpwren-clips --split test --n 90 --workers 1
python prep.py split
python prep.py build-yolo
python prep.py verify          # must print PASS (no train/test near-duplicates)
yolo detect train model=models/yolo11s.pt data=data/smoke.yaml imgsz=832 batch=12 epochs=10 time=0.5 workers=2 project=D:/watchtower-smoke/runs/detect name=smoke30m
python evaluate.py cache --split val
python evaluate.py tune
python evaluate.py cache --split test
python evaluate.py test        # once; reruns need --rerun "<reason>"
python evaluate.py latency
```

Plan and data notes: `docs/PLAN.md`, `docs/DATA_RESEARCH.md`, `docs/PROBES.md`. Paper and deck build scripts: `docs/paper/build_paper.py`, `docs/ppt/build_deck.cjs`.

## Data

Pyro-SDIS (training images), FIgLib / HPWREN (fire sequences and distractor timelapses). All public; splits are by camera so test cameras are never seen in training.
