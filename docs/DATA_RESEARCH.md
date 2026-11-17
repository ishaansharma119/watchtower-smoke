# Data research (verified 2026-11-17 by fetching live sources; UNVERIFIED marked)

## Smoke with bounding boxes
- **pyronear/pyro-sdis** (HF, Apache-2.0, no login). 1.32 GB parquet, v2.0 = 12,378 imgs (11,249 train / 1,129 val), 10,744 with smoke (12,137 boxes), 1,634 empty (Pyronear system false positives = hard negatives). YOLO labels, class 0 = smoke. Columns: image, annotations, image_name, partner, camera, date. Official split NOT documented as camera-disjoint -> re-split by camera. Max 10 sparse frames per smoke sequence. -> TRAIN/VAL.
- **AI For Mankind HPWREN** (github aiformankind/wildfire-smoke-dataset, CC BY-NC-SA 4.0). VOC XML, v1 744 / v2 2,192 imgs on Google Drive (UNVERIFIED access/size). Filenames like `20200521_VEGMGMT_ml-w-mobo-c_1590081617_+00960` = FIgLib frames -> overlaps FIgLib. Optional.
- **D-Fire** (gaiasd/DFireDataset, OneDrive; Kaggle mirror sayedgamal99/smoke-fire-detection-yolo). 21k+ imgs YOLO, smoke+fire, no source IDs, mixed web + HPWREN. Size/license UNVERIFIED. -> optional train only, never eval.
- **FASDD_CV** HF mirror seawsurf/fire_smoke_dataset_fasdd_cv, 3.41 GB zip, mirror claims CC BY 4.0. Web + CCTV mix. Optional pretrain.
- **PYRONEAR-2025** (github joseg20/wildfires2025, Google Drive, UNVERIFIED). 1,049 videos/640 fires, event-disjoint splits, includes cloud/fog false positives. Check Drive.

## Sequences for latency: HPWREN FIgLib
- Index https://cdn.hpwren.ucsd.edu/HPWREN-FIgLib-Data/index.html (use cdn host; main host has broken cert chain). 528 sequences 2016-2026, ~139 cameras.
- Folder `YYYYMMDD_FIRENAME_camera`, 81 JPEGs, 1/min, -40..+40 min. Filename `<epoch>_<offset_s>.jpg`; offset 0 = human-labelled first visible plume. Per-frame binary label free: offset<0 no smoke, >=0 smoke.
- Download `.../<seq>/<seq>.mp4` (summary, ~16 MB) or `.../Tar/<seq>.tgz` (~84 MB avg, extrapolated ~44 GB total). No boxes. Credit hpwren.ucsd.edu required.
- -> LATENCY test + per-frame detection eval. Split by sequence/camera only.

## Non-fire distractor video
- **HPWREN camera archive**: `https://cdn.hpwren.ucsd.edu/hpwren-cameras/<cam>/<YYYY>/<YYYYMMDD>/Q<1-8>.mp4` (3 h blocks, ~1 frame/min, 10-60 MB). Frame list `<YYYYMMDD>_<cam>_Q<n>.txt`. Camera IDs in https://www.hpwren.ucsd.edu/cameras/sites.js (364). No listing -> construct URLs, HEAD-test. Fog/haze day selection = by eye / weather data (no list exists).
- **AI For Mankind cloud set** (Drive, UNVERIFIED) hard negatives.
- **Wikimedia Commons dust/fog clips** (phone footage, not tower):
  - CC BY-SA 4.0 https://upload.wikimedia.org/wikipedia/commons/c/c8/North_Phoenix_Dust_Storm_08-08-2025_-_Wikimedia%281%29.webm
  - CC BY 3.0 https://upload.wikimedia.org/wikipedia/commons/7/70/Phoenix_DustStorm.webm
  - CC BY 3.0 https://upload.wikimedia.org/wikipedia/commons/7/7a/Phoenix_Dust_Storm_-_June_26%2C_2012.webm
  - Public domain https://upload.wikimedia.org/wikipedia/commons/8/8e/Haboob_in_Central_California%2C_November_2024.ogg
  - CC BY 3.0 fog https://upload.wikimedia.org/wikipedia/commons/f/f7/Golden_Gate_Bridge_timelapse.webm

## Benchmarks
- Govil et al. 2020 (Remote Sensing 12(1):166): reportedly <1 false positive/camera/day, detection within 15 min (snippet only, UNVERIFIED).
- PYRONEAR-2025: video P 0.793 / R 0.853; image P 0.736 / R 0.637. No false-alarm rate.
- No public false-alarm-on-fog/dust benchmark -> build own on HPWREN non-fire days.

## Unverified
Drive contents (AI For Mankind, PYRONEAR-2025), D-Fire sizes/license, FASDD official, HPWREN MP4 resolution/codec and archive reuse terms, SmokeyNet boxes, paper FA numbers, Pexels/Pixabay/Kaggle/Zenodo.
