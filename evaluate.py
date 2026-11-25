"""Evaluation (PLAN section 7). Subcommands: cache | tune | test | latency | selfcheck.

cache --split val|test   run the detector once per frame -> data/cache/<split>.jsonl
                         {source, kind(figlib|clip|wiki), t, offset|null, dets:[[x1,y1,x2,y2,conf]...]} conf>=0.05
tune                     reads ONLY data/cache/val.jsonl -> models/params.json
test [--rerun REASON]    refuses without models/params.json; logs its sha256 before computing; runs once
                         (a re-run needs --rerun REASON, which is logged) -> runs/eval/metrics.json + results.md
latency                  ms/frame p50/p95 over 500 FIgLib test frames -> runs/eval/latency.json
selfcheck                synthetic known-answer checks (no torch/numpy/data needed)

Everything except cache/test-mAP/latency is stdlib; numpy/cv2/ultralytics are imported lazily.
"""
from __future__ import annotations

import argparse, csv, hashlib, json, math, re, statistics, sys, time
from dataclasses import asdict
from pathlib import Path

from pipeline import Alarm, Params, Tracker

ROOT = Path(__file__).resolve().parent
DATA, CACHE, EVAL = ROOT / "data", ROOT / "data" / "cache", ROOT / "runs" / "eval"
PARAMS = ROOT / "models" / "params.json"
WEIGHTS = ROOT / "models" / "watchtower_yolo11s.pt"
EXCLUDED_TAGS = {"smoke_present", "unusable", "night"}
GROUPS = {"fog+low_cloud": {"fog", "low_cloud"}, "cloud": {"cloud"}, "haze+dust": {"haze", "dust"},
          "other": {"rain", "glare", "clear"}}
GAP_S = 600          # frame gaps above this are excluded from hours
FIG_RE = re.compile(r"(\d+)_([+-]?\d+)\.jpg$")
VIDEO_EXT = {".webm", ".ogg", ".ogv", ".mp4", ".mkv", ".avi", ".mov"}


# ---------------------------------------------------------------- statistics
def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def _chi2_ppf_approx(q, df):
    # Wilson-Hilferty approximation; good to <1% for df>=2 at the 2.5/97.5% quantiles (documented approximation)
    from statistics import NormalDist
    a = 2 / (9 * df)
    return df * (1 - a + NormalDist().inv_cdf(q) * math.sqrt(a)) ** 3


def poisson_ci(k, alpha=0.05):
    """Exact (Garwood) CI for a Poisson count; scipy if installed, else k=0 closed form / Wilson-Hilferty."""
    if k == 0:
        return (0.0, -math.log(alpha / 2))  # exact
    try:
        from scipy.stats import chi2
        ppf = chi2.ppf
    except ImportError:
        ppf = _chi2_ppf_approx
    return (ppf(alpha / 2, 2 * k) / 2, ppf(1 - alpha / 2, 2 * k + 2) / 2)


def rate(k, n):
    lo, hi = wilson(k, n)
    return {"k": k, "n": n, "rate": k / n if n else None, "lo": lo, "hi": hi}


def fa_rate(events, hours):
    lo, hi = poisson_ci(events)
    h = hours or float("nan")
    return {"events": events, "hours": hours, "per_h": events / hours if hours else None,
            "lo": lo / h if hours else None, "hi": hi / h if hours else None}


def prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "n": tp + fp + fn, "precision": p, "recall": r,
            "f1": 2 * p * r / (p + r) if p + r else 0.0}


def pct(xs, q):
    xs = sorted(xs)
    i = (len(xs) - 1) * q
    lo, hi = math.floor(i), math.ceil(i)
    return xs[lo] + (xs[hi] - xs[lo]) * (i - lo)


# ---------------------------------------------------------------- replay primitives (pure)
def hours(times, gap=GAP_S):
    """Sum of consecutive frame gaps <= gap seconds, in hours."""
    ts = sorted(times)
    return sum(b - a for a, b in zip(ts, ts[1:]) if b - a <= gap) / 3600.0


def replay(frames, params):
    """frames: [(t, offset, dets)] sorted by t -> every Alarm the Tracker raises (incl. merged ones)."""
    tr = Tracker(params)
    for t, _, dets in frames:
        tr.update(t, dets)
    return tr.alarms


def events_of(alarms):
    """First alarm of each event_id (= the event as counted for FA/h)."""
    seen = {}
    for a in alarms:
        seen.setdefault(a.event_id, a)
    return list(seen.values())


def seq_outcome(alarms, frames):
    """FIgLib sequence: pre_fa = an EVENT opened before offset 0; latency = first ALARM (event or merged) at offset>=0."""
    off = {t: o for t, o, _ in frames}
    pre = sum(1 for e in events_of(alarms) if off[e.t] < 0)
    post = [off[a.t] for a in alarms if off[a.t] >= 0]
    return {"pre_events": pre, "latency_min": min(post) / 60 if post else None}


def cooldown_count(times, cooldown):
    n, last = 0, None
    for t in sorted(times):
        if last is None or t - last >= cooldown:
            n, last = n + 1, t
    return n


def parse_epochs(text):
    """Frame times from a Q-block txt (PROBES c): first 10-digit epoch per line; 'echo ...' metadata line skipped.
    Handles 2022 ls-style, 2023 '00001 1686834006.jpg captured ...', 2024 bare '1718456405.jpg', and fetch.py's epoch-per-line."""
    out = []
    for ln in text.splitlines():
        m = None if ln.startswith("echo ") else re.search(r"(?<!\d)(\d{10})(?!\d)", ln)
        if m:
            out.append(int(m[1]))
    return out


_EPOCHS = {}


def clip_frame_time(clip_id, idx):
    """Real epoch of frame idx from data/raw/clips/<clip_id>.txt; None if the txt has no such frame (never guessed)."""
    if clip_id not in _EPOCHS:
        _EPOCHS[clip_id] = parse_epochs((DATA / "raw" / "clips" / f"{clip_id}.txt").read_text(errors="replace"))
    ep = _EPOCHS[clip_id]
    return float(ep[idx]) if idx < len(ep) else None


# ---------------------------------------------------------------- data access
def figlib_frames(seq):
    """Yield (jpg_name, BGR) for one FIgLib sequence. On disk (fetch.py): <seq>.mp4 + frames.txt (jpg names in
    offset order; mp4 frame i <-> name i, count checked), or, for tgz-fallback sequences, the jpgs themselves."""
    import cv2
    d = DATA / "raw" / "figlib" / seq
    names = (d / "frames.txt").read_text().split() if (d / "frames.txt").exists() else []
    mp4 = next(iter(sorted(d.glob("*.mp4"))), None)
    if mp4 and names:
        cap = cv2.VideoCapture(str(mp4))
        assert int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) == len(names), f"{seq}: mp4 frames != frames.txt"
        for nm in names:
            ok, img = cap.read()
            if not ok:
                break
            yield nm, img
        cap.release()
    else:
        for p in sorted(d.glob("*.jpg")):
            img = cv2.imread(str(p))
            if img is not None:
                yield p.name, img


def load_cache(split):
    src = {}
    for line in open(CACHE / f"{split}.jsonl", encoding="utf-8"):
        r = json.loads(line)
        s = src.setdefault(r["source"], {"kind": r["kind"], "frames": []})
        s["frames"].append((r["t"], r["offset"], r["dets"]))
    for s in src.values():
        s["frames"].sort(key=lambda f: f[0])
    return src


def load_tags():
    f = DATA / "distractors.csv"
    return {r["clip_id"]: r for r in csv.DictReader(open(f, encoding="utf-8"))} if f.exists() else {}


def group_of(tag):
    return next((g for g, tags in GROUPS.items() if tag in tags), None)


def split_seqs(split):
    sp = json.load(open(DATA / "splits.json", encoding="utf-8"))
    # ponytail: exact key layout belongs to prep.py; try the likely ones
    for k in ("figlib", "figlib_sequences", "sequences"):
        if isinstance(sp.get(k), dict) and split in sp[k]:
            return sorted(x if isinstance(x, str) else x["seq"] for x in sp[k][split])
    raise SystemExit(f"splits.json: no FIgLib sequence list for split {split!r}; adapt split_seqs()")


# ---------------------------------------------------------------- summaries from a cache
def summarize(cache, params, tags):
    """All sequence / FA numbers for one Params over one cache."""
    seqs, pre_ev, pre_t, nf_ev, nf_t, nf_pre_ev = [], 0, [], 0, [], 0
    grp = {g: {"events": 0, "times": [], "nofilter": 0, "clips": 0} for g in GROUPS}
    wiki = {}
    for name, s in cache.items():
        fr, k = s["frames"], s["kind"]
        al = replay(fr, params)
        if k == "figlib":
            o = seq_outcome(al, fr)
            seqs.append(o)
            pre_ev += o["pre_events"]
            pre = [t for t, off, _ in fr if off < 0]
            pre_t.append(pre)
            nf_pre_ev += cooldown_count([t for t, off, d in fr if off < 0 and any(x[4] >= params.det_conf for x in d)],
                                        params.cooldown_s)
        elif k == "clip":
            g = group_of(tags.get(name, {}).get("tag"))
            if g is None:
                continue
            G = grp[g]
            G["events"] += len(events_of(al)); G["clips"] += 1; G["times"].append([t for t, _, _ in fr])
            G["nofilter"] += cooldown_count([t for t, _, d in fr if any(x[4] >= params.det_conf for x in d)],
                                            params.cooldown_s)
        elif k == "wiki":
            wiki[name] = {"events": len(events_of(al)), "seconds": fr[-1][0] - fr[0][0], "frames": len(fr)}
    lat = [o["latency_min"] for o in seqs if o["latency_min"] is not None]
    for G in grp.values():
        G["hours"] = sum(hours(t) for t in G["times"]); del G["times"]
    return {"seqs": seqs, "lat": lat, "fig_pre_events": pre_ev, "fig_pre_nofilter": nf_pre_ev,
            "fig_pre_hours": sum(hours(t) for t in pre_t), "fig_pre_frames": sum(len(t) for t in pre_t),
            "groups": grp, "wiki": wiki}


def pooled_fa(sm):
    """val-tuning pool: distractor clips + FIgLib pre-ignition."""
    ev = sm["fig_pre_events"] + sum(g["events"] for g in sm["groups"].values())
    h = sm["fig_pre_hours"] + sum(g["hours"] for g in sm["groups"].values())
    return ev, h


def det_within(sm, minutes):
    return sum(1 for x in sm["lat"] if x <= minutes)


# ---------------------------------------------------------------- cache
def _detector(weights):
    from pipeline import SmokePipeline
    return SmokePipeline(weights, Params())


def cmd_cache(a):
    import cv2
    pipe = _detector(a.weights)
    tags, out = load_tags(), []
    CACHE.mkdir(parents=True, exist_ok=True)

    def put(f, source, kind, t, off, frame):
        d = [[round(v, 4) for v in x] for x in pipe.detect(frame)]
        f.write(json.dumps({"source": source, "kind": kind, "t": t, "offset": off, "dets": d}) + "\n")

    with open(CACHE / f"{a.split}.jsonl", "w", encoding="utf-8") as f:
        for seq in split_seqs(a.split):
            n = 0
            for name, img in figlib_frames(seq):
                m = FIG_RE.search(name)
                put(f, seq, "figlib", float(m[1]), int(m[2]), img); n += 1
            print(f"figlib {seq}: {n} frames", flush=True)
        for cid, r in sorted(tags.items()):
            if r["split"] != a.split or r["tag"] in EXCLUDED_TAGS:
                continue
            mp4 = DATA / "raw" / "clips" / f"{cid}.mp4"
            if not mp4.exists():
                print(f"MISSING clip {cid}", file=sys.stderr); continue
            cap, i = cv2.VideoCapture(str(mp4)), 0
            print(f"clip {cid} ({r['tag']})", flush=True)
            while True:
                ok, img = cap.read()
                if not ok:
                    break
                t = clip_frame_time(cid, i)
                if t is None:
                    print(f"WARN {cid}: frame {i} has no time in txt; skipped", file=sys.stderr)
                else:
                    put(f, cid, "clip", t, None, img)
                i += 1
        if a.split == "test":  # Wikimedia phone clips: test only, 1.0 s intervals
            for w in sorted((DATA / "raw" / "wiki").glob("*")):
                if w.suffix.lower() not in VIDEO_EXT:
                    continue
                cap, nxt = cv2.VideoCapture(str(w)), 0.0
                print(f"wiki {w.name}", flush=True)
                while True:
                    ok, img = cap.read()
                    if not ok:
                        break
                    ts = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0
                    if ts >= nxt:
                        put(f, w.stem, "wiki", ts, None, img); nxt = ts + 1.0
    print("wrote", CACHE / f"{a.split}.jsonl")


# ---------------------------------------------------------------- tune (VAL only)
def best_frame_conf(cache):
    fr = [(max((d[4] for d in dets), default=0.0), off >= 0) for s in cache.values() if s["kind"] == "figlib"
          for _, off, dets in s["frames"]]
    best = (-1, 0.3)
    for i in range(5, 96):
        c = i / 100
        tp = sum(1 for m, y in fr if m >= c and y); fp = sum(1 for m, y in fr if m >= c and not y)
        fn = sum(1 for m, y in fr if m < c and y)
        f1 = prf(tp, fp, fn)["f1"]
        if f1 > best[0]:
            best = (f1, c)
    return best[1], best[0], len(fr)


def cmd_tune(a):
    cache, tags = load_cache("val"), load_tags()  # VAL only; test cache is never opened here
    base, rows = Params(), []
    for dc in (0.2, 0.3, 0.4, 0.5):
        for w, age in ((300, 120), (600, 180), (900, 300)):
            for hr in (0.34, 0.5, 0.67):
                for ma in (0.25, 0.4, 1.0):
                    for md in (0.05, 0.1, 1e9):
                        p = Params(det_conf=dc, window_s=w, min_age_s=age, hit_ratio=hr, max_area=ma, max_drift=md)
                        sm = summarize(cache, p, tags)
                        ev, h = pooled_fa(sm)
                        n = len(sm["seqs"])
                        rows.append((p, ev / h if h else float("inf"), det_within(sm, 30) / n if n else 0.0,
                                     statistics.median(sm["lat"]) if sm["lat"] else float("inf"), ev, h, n))
    ok = [r for r in rows if r[1] <= 0.05]
    if ok:
        best, met = min(ok, key=lambda r: (-r[2], r[3])), True
    else:
        best, met = min(rows, key=lambda r: (r[1], -r[2], r[3])), False
        print("WARNING: no combination reaches val FA/h <= 0.05; picked minimum FA/h")
    fc, f1, nfr = best_frame_conf(cache)
    p = best[0]; p.frame_conf = fc
    d = asdict(p)
    d["tune_info"] = {"grid": len(rows), "constraint_met": met, "val_fa_per_h": best[1], "val_events": best[4],
                      "val_hours": best[5], "val_det_rate_30min": best[2], "val_n_sequences": best[6],
                      "val_median_latency_min": best[3] if best[3] != float("inf") else None,
                      "frame_conf_val_f1": f1, "frame_conf_val_n_frames": nfr}
    PARAMS.parent.mkdir(exist_ok=True)
    json.dump(d, open(PARAMS, "w", encoding="utf-8"), indent=2)
    print(json.dumps(d, indent=2))


# ---------------------------------------------------------------- test
def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def frame_level(cache, conf):
    out = {}
    fr = [(max((d[4] for d in dets), default=0.0) >= conf, off) for s in cache.values() if s["kind"] == "figlib"
          for _, off, dets in s["frames"]]
    for name, keep in (("all", lambda o: True), ("excl_onset_0_300s", lambda o: not (0 <= o < 300))):
        x = [(p, o >= 0) for p, o in fr if keep(o)]
        out[name] = prf(sum(1 for p, y in x if p and y), sum(1 for p, y in x if p and not y),
                        sum(1 for p, y in x if not p and y))
    return out


def test_metrics(cache, params, tags):
    sm = summarize(cache, params, tags)
    n = len(sm["seqs"])
    lat = sm["lat"]
    seq = {"n_sequences": n, "detected_any": rate(len(lat), n),
           "detected_le_10min": rate(det_within(sm, 10), n), "detected_le_20min": rate(det_within(sm, 20), n),
           "latency_min": {"n": len(lat), "median": statistics.median(lat) if lat else None,
                           "p90": pct(lat, 0.9) if lat else None, "mean": statistics.fmean(lat) if lat else None},
           "sequences_with_preignition_false_alarm": rate(sum(1 for o in sm["seqs"] if o["pre_events"]), n)}
    groups, tot_ev, tot_h, tot_nf = {}, 0, 0.0, 0
    for g, G in sm["groups"].items():
        groups[g] = {"clips": G["clips"], "filtered": fa_rate(G["events"], G["hours"]),
                     "no_temporal_filter": fa_rate(G["nofilter"], G["hours"])}
        tot_ev += G["events"]; tot_h += G["hours"]; tot_nf += G["nofilter"]
    groups["all_distractor_clips"] = {"clips": sum(G["clips"] for G in sm["groups"].values()),
                                      "filtered": fa_rate(tot_ev, tot_h), "no_temporal_filter": fa_rate(tot_nf, tot_h)}
    pre = {"frames": sm["fig_pre_frames"], "sequences": n, "filtered": fa_rate(sm["fig_pre_events"], sm["fig_pre_hours"]),
           "no_temporal_filter": fa_rate(sm["fig_pre_nofilter"], sm["fig_pre_hours"])}
    pe, ph, pn = tot_ev + sm["fig_pre_events"], tot_h + sm["fig_pre_hours"], tot_nf + sm["fig_pre_nofilter"]
    return {"figlib_frame_level": frame_level(cache, params.frame_conf), "figlib_sequence_level": seq,
            "false_alarms_per_hour": {"by_tag_group": groups, "figlib_preignition": pre,
                                      "overall_pooled": {"filtered": fa_rate(pe, ph), "no_temporal_filter": fa_rate(pn, ph)}},
            "wikimedia_raw": sm["wiki"]}


def _fmt_ci(x):
    return f"{x['rate']:.3f} [{x['lo']:.3f}, {x['hi']:.3f}] (k={x['k']}, n={x['n']})" if x["rate"] is not None else f"n/a (n={x['n']})"


def _fmt_fa(x):
    if x["per_h"] is None:
        return f"n/a (events={x['events']}, 0 h)"
    return f"{x['per_h']:.3f} /h [{x['lo']:.3f}, {x['hi']:.3f}] (events={x['events']}, {x['hours']:.1f} h)"


def markdown(m):
    s, f = m["figlib_sequence_level"], m["figlib_frame_level"]
    L = ["| Metric | Value |", "|---|---|"]
    for k in ("all", "excl_onset_0_300s"):
        v = f[k]
        L.append(f"| FIgLib frame P/R/F1 ({k}) | {v['precision']:.3f} / {v['recall']:.3f} / {v['f1']:.3f} (n={v['n']}) |")
    for k in ("detected_any", "detected_le_10min", "detected_le_20min", "sequences_with_preignition_false_alarm"):
        L.append(f"| FIgLib {k} | {_fmt_ci(s[k])} |")
    la = s["latency_min"]
    L.append(f"| Latency min median/p90/mean | {la['median']}/{la['p90']}/{la['mean']} (n={la['n']}) |")
    fa = m["false_alarms_per_hour"]
    for g, v in fa["by_tag_group"].items():
        L.append(f"| FA/h {g} (filtered) | {_fmt_fa(v['filtered'])} ({v['clips']} clips) |")
        L.append(f"| FA/h {g} (no temporal filter) | {_fmt_fa(v['no_temporal_filter'])} |")
    L.append(f"| FA/h FIgLib pre-ignition (filtered) | {_fmt_fa(fa['figlib_preignition']['filtered'])} |")
    L.append(f"| FA/h FIgLib pre-ignition (no filter) | {_fmt_fa(fa['figlib_preignition']['no_temporal_filter'])} |")
    L.append(f"| FA/h overall pooled (filtered) | {_fmt_fa(fa['overall_pooled']['filtered'])} |")
    L.append(f"| FA/h overall pooled (no filter) | {_fmt_fa(fa['overall_pooled']['no_temporal_filter'])} |")
    for k, v in m["wikimedia_raw"].items():
        L.append(f"| Wikimedia {k} | {v['events']} events in {v['seconds']:.0f} s ({v['frames']} frames) |")
    if "pyro_test" in m:
        p = m["pyro_test"]
        L.append(f"| pyro-sdis test mAP50 / mAP50-95 | {p['map50']:.3f} / {p['map50_95']:.3f} (images n={p['n_images']}) |")
        v = p["image_level"]
        L.append(f"| pyro-sdis test image P/R/F1 | {v['precision']:.3f} / {v['recall']:.3f} / {v['f1']:.3f} (n={v['n']}) |")
    return "\n".join(L)


def pyro_test(weights, params):
    pipe = _detector(weights)
    import cv2
    r = pipe.model.val(data=str(DATA / "smoke.yaml"), split="test", imgsz=1024, batch=8, workers=0, plots=False,
                       verbose=False)
    imgs = sorted(p for p in (DATA / "yolo" / "test" / "images").glob("*") if p.suffix.lower() in {".jpg", ".png"})
    tp = fp = fn = 0
    for p in imgs:
        lab = DATA / "yolo" / "test" / "labels" / (p.stem + ".txt")
        pos = lab.exists() and lab.stat().st_size > 0
        pred = max((d[4] for d in pipe.detect(cv2.imread(str(p)))), default=0.0) >= params.frame_conf
        tp += pred and pos; fp += pred and not pos; fn += (not pred) and pos
    # AIFM second test set: ponytail: not wired until prep.py defines its yolo layout; reported as unavailable
    return {"map50": float(r.box.map50), "map50_95": float(r.box.map), "n_images": len(imgs),
            "image_level": prf(tp, fp, fn), "aifm_test": "not evaluated"}


def cmd_test(a):
    if not PARAMS.exists():
        raise SystemExit("refusing to run test: models/params.json missing (run `evaluate.py tune` first)")
    EVAL.mkdir(parents=True, exist_ok=True)
    h, log, mj = sha256(PARAMS), EVAL / "test_log.jsonl", EVAL / "metrics.json"
    if mj.exists() and not a.rerun:
        raise SystemExit("test already run once; a re-run needs --rerun REASON (it is logged)")
    print("params.json sha256:", h, flush=True)
    with open(log, "a", encoding="utf-8") as f:
        f.write(json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "params_sha256": h, "rerun_reason": a.rerun}) + "\n")
    params = Params.from_json(PARAMS)
    m = test_metrics(load_cache("test"), params, load_tags())
    m["params_sha256"] = h
    m["params"] = asdict(params)
    if Path(a.weights).exists() and (DATA / "smoke.yaml").exists():
        m["pyro_test"] = pyro_test(a.weights, params)
    else:
        m["pyro_test"] = None
        print("NOTE: weights or data/smoke.yaml missing; boxed pyro-sdis test skipped", file=sys.stderr)
        m.pop("pyro_test")
    json.dump(m, open(mj, "w", encoding="utf-8"), indent=2)
    (EVAL / "results.md").write_text(markdown(m), encoding="utf-8")
    print(markdown(m))


# ---------------------------------------------------------------- latency
def cmd_latency(a):
    import cv2
    pipe = _detector(a.weights)
    # keep ~500 frames only: every 21st of ~10.6k (holding all decoded frames needs ~100 GB)
    imgs, k = [], 0
    for seq in split_seqs("test"):
        for _, im in figlib_frames(seq):
            if k % 21 == 0 and len(imgs) < 500:
                imgs.append(im)
            k += 1
    ms = []
    for i, im in enumerate(imgs[:20] + imgs):  # first 20 are warmup (repeated afterwards, only the 500 are timed)
        t0 = time.perf_counter()
        pipe.detect(im)
        if i >= 20:
            ms.append((time.perf_counter() - t0) * 1000)
    dev = "cpu"
    try:
        import torch
        dev = torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu"
    except Exception:
        pass
    r = {"n": len(ms), "warmup": 20, "imgsz": 1024, "device": dev, "p50_ms": pct(ms, .5), "p95_ms": pct(ms, .95)}
    EVAL.mkdir(parents=True, exist_ok=True)
    json.dump(r, open(EVAL / "latency.json", "w"), indent=2)
    print(r)


# ---------------------------------------------------------------- selfcheck
def cmd_selfcheck(_=None):
    # txt parser: the three real formats + epoch-per-line
    assert parse_epochs("-rw-r--r-- 1 hpwren hpwren 251291 Jun 15 06:00 /x/large/20220615/Q3/1655298003.jpg") == [1655298003]
    assert parse_epochs("echo Metadata: title=x timestamp=20230615:0600-0859:Q3 > /a/20230615_x_Q3.txt\n"
                        "00001 1686834006.jpg captured 20230615_060006-0700\n"
                        "00002 1686834066.jpg captured 20230615_060106-0700") == [1686834006, 1686834066]
    assert parse_epochs("1718456405.jpg\n1718456466.jpg\n1718456526\n") == [1718456405, 1718456466, 1718456526]
    # FA/h: 2 events over 4 one-hour clips = 0.5/h; a 2 h hole (> gap) is excluded from hours
    clip = [i * 60.0 for i in range(61)]
    assert abs(hours(clip) - 1.0) < 1e-9
    assert abs(hours(clip + [t + 10800 for t in clip]) - 2.0) < 1e-9
    r = fa_rate(2, 4 * hours(clip))
    assert r["per_h"] == 0.5 and r["lo"] < 0.5 < r["hi"], r
    assert poisson_ci(0)[0] == 0 and abs(poisson_ci(0)[1] - 3.689) < 1e-3
    lo, hi = _chi2_ppf_approx(0.025, 20) / 2, _chi2_ppf_approx(0.975, 22) / 2  # exact 4.795, 18.39
    assert abs(lo - 4.795) < 0.1 and abs(hi - 18.39) < 0.3, (lo, hi)
    assert wilson(0, 10)[0] == 0 and abs(wilson(0, 10)[1] - 0.2775) < 1e-3
    w = wilson(5, 10); assert abs(w[0] - 0.2366) < 1e-3 and abs(w[1] - 0.7634) < 1e-3
    assert prf(1, 1, 2)["precision"] == 0.5 and abs(prf(1, 1, 2)["recall"] - 1 / 3) < 1e-9
    assert cooldown_count([0, 100, 5000, 5100], 1800) == 2
    # sequence outcome: an event before offset 0 is a FA; a merged alarm at +7 min still gives latency 7 min
    t0 = 1_000_000.0
    frames = [(t0 + o, o, []) for o in range(-2400, 2401, 60)]
    al = [Alarm(t0 - 600, (0, 0, .1, .1), .5, 1, 1), Alarm(t0 + 420, (0, 0, .1, .1), .5, 2, 1)]
    o = seq_outcome(al, frames)
    assert o["pre_events"] == 1 and o["latency_min"] == 7.0, o
    assert seq_outcome([Alarm(t0 + 420, (0, 0, .1, .1), .5, 1, 1)], frames) == {"pre_events": 0, "latency_min": 7.0}
    assert seq_outcome([], frames) == {"pre_events": 0, "latency_min": None}
    # end to end through the Tracker: plume from offset 0 on -> alarm 180 s later, no pre-ignition FA
    box = [0.4, 0.4, 0.5, 0.5, 0.6]
    fr = [(t, off, [box] if off >= 0 else []) for t, off, _ in frames]
    o = seq_outcome(replay(fr, Params()), fr)
    assert o == {"pre_events": 0, "latency_min": 3.0}, o
    # same plume present from -1200 s -> pre-ignition FA, but the open event's alarm count as FA once
    fr2 = [(t, off, [box] if off >= -1200 else []) for t, off, _ in frames]
    assert seq_outcome(replay(fr2, Params()), fr2)["pre_events"] == 1
    # summarize(): one distractor clip with a persistent detection = 1 event / 1 h; fog group
    cache = {"c1": {"kind": "clip", "frames": [(t, None, [box]) for t in clip]},
             "s1": {"kind": "figlib", "frames": fr}}
    sm = summarize(cache, Params(), {"c1": {"tag": "fog"}})
    assert sm["groups"]["fog+low_cloud"]["events"] == 1 and abs(sm["groups"]["fog+low_cloud"]["hours"] - 1) < 1e-9
    assert sm["groups"]["fog+low_cloud"]["nofilter"] == 3 and det_within(sm, 5) == 1
    assert pooled_fa(sm)[0] == 1
    m = test_metrics(cache, Params(), {"c1": {"tag": "fog"}})
    assert m["figlib_sequence_level"]["detected_le_10min"]["k"] == 1
    assert "FA/h" in markdown(m)
    print("evaluate self-check OK")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("cache"); c.add_argument("--split", choices=["val", "test"], required=True)
    for n, fn in (("tune", cmd_tune), ("test", cmd_test), ("latency", cmd_latency), ("selfcheck", cmd_selfcheck)):
        p = sub.add_parser(n)
        p.set_defaults(fn=fn)
        if n == "test":
            p.add_argument("--rerun", default=None, help="reason; required if metrics.json already exists")
        if n in ("test", "latency"):
            p.add_argument("--weights", default=str(WEIGHTS))
    c.add_argument("--weights", default=str(WEIGHTS)); c.set_defaults(fn=cmd_cache)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
