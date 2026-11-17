# T2 probes (observed 2026-11-17; client = stdlib urllib, generic UA, TLS verification on)

## Index
- `https://cdn.hpwren.ucsd.edu/HPWREN-FIgLib-Data/index.html` -> 200. Rows are `<a href=<seq>/index.html>`; 529 anchors = 528 sequences + `Tar/index.html`. 42 distinct sites (camera.split('-')[0]).
- Folder naming is NOT uniform: `20160604_FIRE_rm-n-mobo-c`, but also `20190814_FIRE-pi-s-mobo-c`, `20200906-BobcatFire-wilson-e-mobo-c`, `20250123_GilmanFire_tdllns-mobo-c` (camera `tdllns-mobo-c`, no direction token). Parsed by camera regex on the tail (fetch.py `CAM`); all 528 parse.
- `https://www.hpwren.ucsd.edu/cameras/sites.js` -> fetched OK (182,008 bytes), `var sites = {JSON}`; per-site `lat`/`long`, `cams`. Sites with NO entry in sites.js under their FIgLib code: `ml`, `sp`, `lo`, `tdllns` (no longitude -> treated as non-coastal, listed in splits.json `site_lon_unknown`). `smer` maps to `smertcs3/8/9/10`, `bl` to `bl2` via camera names.

## (a) FIgLib tgz vs mp4 (sequence 20200521_VEGMGMT_ml-w-mobo-c)
- `.../HPWREN-FIgLib-Data/Tar/20200521_VEGMGMT_ml-w-mobo-c.tgz` HEAD 200, 60,791,107 bytes, application/x-tar, Accept-Ranges bytes.
- `.../HPWREN-FIgLib-Data/20200521_VEGMGMT_ml-w-mobo-c/20200521_VEGMGMT_ml-w-mobo-c.mp4` HEAD 200, 16,169,634 bytes, video/mp4.
- Sequence index.html says "MP4 summary for 81 images". tgz has 83 members (the folder entry, the sequence mp4, and 81 jpg); 81 jpgs extracted, all 2048x1536, mean 560,374 bytes. Names `1590078257_-02400.jpg` .. `1590083057_+02400.jpg` (offset in s, 60 s step).
- mp4 (cv2): CAP_PROP_FRAME_COUNT 81, 2048x1536, 4.0 fps, fourcc h264. Frame count = jpg count, same resolution (long side 2048 >= 1280). Not verified: pixel-level equality / frame order vs jpg order (offset = -2400 + 60*i is implied by jpg names, not checked against mp4 content).

## (b) Q-archive naming and years (`https://cdn.hpwren.ucsd.edu/hpwren-cameras/<cam>/<YYYY>/<YYYYMMDD>/Q3.mp4`, date = YYYY0615)
Camera naming matches FIgLib camera names. HEAD status (content-length):
| cam | 2019 | 2021 | 2023 |
|---|---|---|---|
| ml-w-mobo-c | 200 (38,808,528) | 200 (44,722,549; first try ConnectionReset) | 403 |
| rm-n-mobo-c | 200 (45,656,216) | 200 (58,607,859) | 200 (27,652,398) |
| lp-e-mobo-c | 403 | 200 (42,779,816) | 200 (24,211,724) |
rm-n-mobo-c other years: 2020 200 (43,961,205), 2022 200 (40,272,684), 2024 200 (7,433,257). 403 (application/xml) = object absent. Directory URLs (`.../<cam>/`, `.../<year>/`, `.../<date>/`) -> 403, no listing.

**BLOCKER: GET of any Q*.mp4 returns 403 `<Error><Code>AccessDenied</Code>` although HEAD returns 200.** Observed with urllib and curl, with and without Range and with a Referer, on 11 files across rm-n/ml-w/lp-e, years 2020-2024, Q1/Q3/Q4/Q5 (e.g. `rm-n-mobo-c/2023/20230615/Q3.mp4`, `ml-w-mobo-c/2020/20200521/Q4.mp4`). Same host serves FIgLib mp4 GET with 206 and the Q txt GET with 200. `https://www.hpwren.ucsd.edu/hpwren-cameras/...` -> 404; `https://hpwren.ucsd.edu/...` -> 302 (not followed). Q mp4 content (resolution, frame count) therefore NOT probed. Fallback in PLAN §10 may apply.

## (c) Q frame-time txt location and format
No single naming; varies by year (rm-n-mobo-c, 20XX0615, Q3), GET status:
- 2019/2020/2021: neither `<date>_<cam>_Q3.txt` nor `Q3.txt` exists (403).
- 2022: `.../2022/20220615/Q3.txt` 200, 20,470 bytes, 178 lines, `ls -l` style; epoch is in the file name, clock time is local, no tz:
  `-rw-r--r-- 1 hpwren hpwren 251291 Jun 15 06:00 /hpwren-mta/archive-ng/rm-n-mobo-c/large/20220615/Q3/1655298003.jpg`
  last: `-rw-r--r-- 1 hpwren hpwren 723671 Jun 15 08:59 /hpwren-mta/archive-ng/rm-n-mobo-c/large/20220615/Q3/1655308741.jpg`
- 2023: `.../2023/20230615/20230615_rm-n-mobo-c_Q3.txt` 200, 9,369 bytes, 181 lines. Line 1:
  `echo Metadata: title=rm-n-mobo-c timestamp=20230615:0600-0859:Q3  location=rm-n-mobo-c copyright=HPWREN > /hpwren-ceph/archive-ng/rm-n-mobo-c/large/20230615/MP4/20230615_rm-n-mobo-c_Q3.txt`
  then one line per frame: `00001 1686834006.jpg captured 20230615_060006-0700` ... last `00180 1686844746.jpg captured 20230615_085906-0700`.
- 2024: `.../2024/20240615/20240615_rm-n-mobo-c_Q3.txt` 200, 2,700 bytes, 180 lines, bare names: `1718456405.jpg`, `1718456466.jpg`, `1718456526.jpg` ... last `1718467146.jpg`.
- lp-e-mobo-c 2023 txt also 200, 9,369 bytes (same size as rm-n).
Facts: a Q3 block has ~178-180 frames over 3 h (06:00-08:59 local, -0700), spacing observed 58-61 s (not exactly 60 s). Frame time = the epoch in each frame name (uniform parse: first `\d{10}` in the line, ignoring the echo line).

## Pyro (T1)
HF tree API lists 4 parquet files: train-00000/00001/00002-of-00003 (366,066,784 / 349,068,852 / 481,398,764 B) and val-00000-of-00001 (121,991,632 B). Total rows 12,378 (pandas+pyarrow). Sizes match API.

## (d) Root cause of Q*.mp4 403 (lead check, 2026-11-17)
HEAD on old Q mp4 shows `x-amz-storage-class: DEEP_ARCHIVE`; S3 refuses GET on Glacier Deep Archive objects without a restore (only the bucket owner can restore). rm-n-mobo-c Q4 GET results: 20261116, 20261110, 20261020, 20260915 -> 206 (no storage-class header = STANDARD); 20260701, 20260301, 20251201 -> 403 (DEEP_ARCHIVE). Usable window = roughly the last ~2-3 months only. Rule: a clip is downloadable iff HEAD has no `x-amz-storage-class: DEEP_ARCHIVE`.
