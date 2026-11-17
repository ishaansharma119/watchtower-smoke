"""Resumable downloader + dataset subcommands. stdlib only (pandas/pyarrow only for row-count check)."""
import argparse, csv, datetime as dt, json, random, re, ssl, sys, tarfile, threading, time, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data" / "raw"
UA = "Mozilla/5.0 (compatible; research-downloader/1.0)"
CTX = ssl.create_default_context()  # never disable verification
CDN = "https://cdn.hpwren.ucsd.edu"


def _open(url, headers=None, method="GET", timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})}, method=method)
    return urllib.request.urlopen(req, timeout=timeout, context=CTX)


def head(url):
    """-> (status, content-length or None, headers). HTTP errors are returned, not raised."""
    try:
        with _open(url, method="HEAD") as r:
            n = r.headers.get("Content-Length")
            return r.status, int(n) if n else None, dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, None, dict(e.headers)


def _retry(fn, tries=6):
    for i in range(tries):
        try:
            return fn()
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404, 410):  # permanent
                raise
            err = e
        except Exception as e:  # network / TLS / timeout
            err = e
        if i == tries - 1:
            raise err
        wait = 2 ** i
        print(f"  retry {i+1}/{tries-1} in {wait}s: {err!r}", file=sys.stderr)
        time.sleep(wait)


def get_bytes(url):
    def f():
        with _open(url) as r:
            return r.read()
    return _retry(f)


def download(url, dest, expected=None):
    """Resume via Range into dest.part; verify size vs Content-Length (or expected). Skips if complete."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if expected is not None and dest.exists() and dest.stat().st_size == expected:
        return dest
    part = dest.with_name(dest.name + ".part")

    def attempt():
        have = part.stat().st_size if part.exists() else 0
        hdr = {"Range": f"bytes={have}-"} if have else {}
        try:
            r = _open(url, hdr, timeout=60)
        except urllib.error.HTTPError as e:
            if e.code == 416:  # already have everything
                return
            raise
        with r:
            if have and r.status != 206:  # server ignored Range: restart
                have = 0
            cl = r.headers.get("Content-Length")
            total = (int(cl) + have) if cl else expected
            with open(part, "ab" if have else "wb") as f:
                while chunk := r.read(1 << 20):
                    f.write(chunk)
        size = part.stat().st_size
        want = expected if expected is not None else total
        if want is not None and size != want:
            if size > want:
                part.unlink()
            raise IOError(f"size {size} != expected {want}")

    _retry(attempt)
    if expected is not None and part.stat().st_size != expected:
        raise IOError(f"{dest.name}: size {part.stat().st_size} != {expected}")
    part.replace(dest)
    return dest


# ---------------------------------------------------------------- subcommands
def cmd_pyro(a):
    api = "https://huggingface.co/api/datasets/pyronear/pyro-sdis/tree/main?recursive=1"
    tree = json.loads(get_bytes(api))
    files = [t for t in tree if t["type"] == "file" and t["path"].endswith(".parquet")]
    for t in files:
        print(t["path"], t["size"])
    out = RAW / "pyro"
    for t in files:
        p = download(f"https://huggingface.co/datasets/pyronear/pyro-sdis/resolve/main/{t['path']}",
                     out / Path(t["path"]).name, t["size"])
        print("ok", p.name, p.stat().st_size)
    try:
        import pandas as pd
        n = sum(len(pd.read_parquet(p, columns=["image_name"])) for p in sorted(out.glob("*.parquet")))
    except ImportError:
        import pyarrow.parquet as pq
        n = sum(pq.ParquetFile(p).metadata.num_rows for p in sorted(out.glob("*.parquet")))
    print("rows", n)
    assert n == 12378, f"row count {n} != 12378"


def cmd_weights(a):
    base = "https://github.com/ultralytics/assets/releases/"
    for u in (base + "latest/download/yolo11s.pt", base + "download/v8.3.0/yolo11s.pt"):
        try:
            p = download(u, ROOT / "models" / "yolo11s.pt")  # size checked vs Content-Length
            print("ok", u, p.stat().st_size)
            return
        except Exception as e:
            print("fail", u, repr(e), file=sys.stderr)
    sys.exit("weights download failed")


FIG = CDN + "/HPWREN-FIgLib-Data/"


CAM = re.compile(r"[-_]((?:[a-z0-9]+-(?:[nsew]|tcs\d+)|tdllns)-(?:mobo-c|mobo-m|mobo|iqeye))$")


def parse_index(html):
    """Folder names (YYYYMMDD[_-]FIRE...[_-]camera) -> rows (seq,date,firename,camera,site)."""
    rows = []
    for s in sorted(set(re.findall(r"href=([^/>\s]+)/index\.html", html)) - {"Tar"}):
        m = CAM.search(s)
        cam = m.group(1)
        rows.append((s, s[:8], s[9:m.start()], cam, cam.split("-")[0]))
    return rows


def cmd_figlib_index(a):
    RAW.mkdir(parents=True, exist_ok=True)
    html = get_bytes(FIG + "index.html").decode("utf-8", "replace")
    (RAW / "figlib_index.html").write_text(html, encoding="utf-8")
    rows = parse_index(html)
    with open(RAW / "figlib_index.csv", "w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["seq", "date", "firename", "camera", "site"])
        w.writerows(rows)
    print("sequences", len(rows), "sites", len({r[4] for r in rows}))
    try:
        (RAW / "sites.js").write_bytes(get_bytes("https://www.hpwren.ucsd.edu/cameras/sites.js"))
    except Exception as e:  # main host has a broken chain; try cdn
        print("sites.js main host failed:", repr(e), file=sys.stderr)
        (RAW / "sites.js").write_bytes(get_bytes(CDN + "/cameras/sites.js"))
    print("sites.js", (RAW / "sites.js").stat().st_size)


# ---------------------------------------------------------------- FIgLib sequences (mp4 + frame list)
def _frame_count(path):
    import cv2
    cap = cv2.VideoCapture(str(path))
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    cap.release()
    return n


def _jpg_key(name):
    return int(re.search(r"_([+-]\d+)\.jpg$", name).group(1))


def _safe_extract_jpgs(tgz, outdir):
    """Extract only regular .jpg members, flattened to basename; reject absolute / '..' member paths."""
    with tarfile.open(tgz) as t:
        for m in t.getmembers():
            pp = Path(m.name)
            if pp.is_absolute() or ".." in pp.parts or m.name.startswith(("/", "\\")):
                raise ValueError(f"unsafe tar member {m.name!r}")
            if m.isfile() and m.name.endswith(".jpg"):
                m.name = pp.name
                t.extract(m, outdir)


def fetch_sequence(seq):
    """-> 'mp4' | 'tgz' | 'done'. Raises on failure. frames.txt is written last (= done marker)."""
    d = RAW / "figlib" / seq
    d.mkdir(parents=True, exist_ok=True)
    if (d / "frames.txt").exists():
        return "done"
    html = get_bytes(f"{FIG}{seq}/index.html").decode("utf-8", "replace")
    jpgs = sorted({u.replace("%2B", "+") for u in re.findall(r"href=(\d{10}_(?:%2B|[+-])\d+\.jpg)", html)}, key=_jpg_key)  # positive offsets are href-encoded in older sequences
    if not jpgs:
        raise RuntimeError("no jpg names in sequence index")
    mp4 = d / f"{seq}.mp4"
    try:
        mm = re.search(r"href=([^>\s]+\.mp4)", html)  # remote name may differ from folder name (older sequences)
        if not mm:
            raise RuntimeError("no mp4 in sequence index")
        url = f"{FIG}{seq}/{mm.group(1)}"
        st, n, _ = head(url)
        if st != 200:
            raise RuntimeError(f"mp4 HEAD {st}")
        download(url, mp4, n)
        fc = _frame_count(mp4)
        if fc != len(jpgs):
            raise RuntimeError(f"mp4 frames {fc} != {len(jpgs)} jpgs")
        how = "mp4"
    except Exception as e:
        print(f"  {seq}: mp4 path failed ({e!r}); tgz fallback", file=sys.stderr)
        mp4.unlink(missing_ok=True)
        tgz = d / f"{seq}.tgz"
        download(f"{FIG}Tar/{seq}.tgz", tgz)
        _safe_extract_jpgs(tgz, d)
        tgz.unlink()
        got = sorted(p.name for p in d.glob("*.jpg"))
        if got != sorted(jpgs):  # some sequences legitimately have <81 frames
            raise RuntimeError(f"tgz gave {len(got)} jpgs")
        how = "tgz"
    (d / "frames.txt").write_text("\n".join(jpgs) + "\n")
    return how


def _pool(fn, items, workers=2):
    """Run fn over items with <=workers threads -> {item: result or Exception}."""
    out = {}

    def one(x):
        try:
            out[x] = fn(x)
        except Exception as e:
            out[x] = e
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(one, items))
    return out


def cmd_figlib(a):
    sp = json.loads((ROOT / "data" / "splits.json").read_text())["figlib"]
    seqs = sorted(s for k in a.split.split(",") for s in sp[k])
    print("sequences", len(seqs))
    t0, done, lock = time.time(), [0], threading.Lock()

    def run(s):
        try:
            r = fetch_sequence(s)
        except Exception as e:
            print(f"FAIL {s} {e!r}", flush=True)
            raise
        with lock:
            done[0] += 1
            print(f"[{done[0]}/{len(seqs)}] {s} {r} {time.time()-t0:.0f}s", flush=True)
        return r
    res = _pool(run, seqs, a.workers)
    fails = [f"{s}\t{r!r}" for s, r in res.items() if isinstance(r, Exception)]
    log = RAW / "figlib_failed.txt"
    log.write_text("\n".join(fails) + ("\n" if fails else ""))
    from collections import Counter
    print("results", Counter(r if isinstance(r, str) else "FAIL" for r in res.values()), "failed log:", log)
    if fails:
        sys.exit(1)


# ---------------------------------------------------------------- HPWREN Q-block distractor clips
WIN0, WIN1 = dt.date(2026, 8, 15), dt.date(2026, 11, 16)  # non-archived window (PROBES d)
LIVE_PROBE_DATES = ["20261116", "20261110", "20261020", "20260915"]
MANI = ["clip_id", "url", "site", "cam", "date", "q", "split", "window_reason", "bytes", "n_frames"]


def _clip_url(cam, d, q, ext="mp4"):
    base = f"{CDN}/hpwren-cameras/{cam}/{d[:4]}/{d}/"
    return base + (f"Q{q}.mp4" if ext == "mp4" else f"{d}_{cam}_Q{q}.txt")


def _downloadable(url):
    """-> (ok, bytes). Not ok on 403/404 or x-amz-storage-class DEEP_ARCHIVE (or network failure after retries)."""
    for i in range(4):
        try:
            st, n, h = head(url)
            break
        except Exception:
            if i == 3:
                return False, None
            time.sleep(2 ** i)
    h = {k.lower(): v for k, v in h.items()}
    return st == 200 and h.get("x-amz-storage-class") != "DEEP_ARCHIVE", n


def _parse_epochs(text):
    out = []
    for ln in text.splitlines():
        if not ln.startswith("echo "):
            m = re.search(r"\b(\d{10})\b", ln)
            if m:
                out.append(int(m.group(1)))
    return out


def cmd_hpwren_clips(a):
    S = json.loads((ROOT / "data" / "splits.json").read_text())
    idx = list(csv.DictReader(open(RAW / "figlib_index.csv")))
    sites, coastal, lon = set(S["sites"][a.split]), set(S["coastal_sites"][a.split]), S["site_lon"]
    cams = sorted({r["camera"] for r in idx if r["site"] in sites})
    fire = {}  # site -> fire dates, all splits
    for r in idx:
        fire.setdefault(r["site"], []).append(dt.datetime.strptime(r["date"], "%Y%m%d").date())
    site = lambda c: c.split("-")[0]
    live = [c for c in cams if any(_downloadable(_clip_url(c, d, 4))[0] for d in LIVE_PROBE_DATES)]
    print(f"{a.split}: cameras {len(cams)}, live in 2026 archive {len(live)}: {live}", flush=True)
    days = [WIN0 + dt.timedelta(i) for i in range((WIN1 - WIN0).days + 1)]
    pools = {"fog_lowcloud": [], "haze_dust": [], "cloud_rain": [], "glare": []}
    for c in live:
        s = site(c)
        for d in days:
            if any(abs((d - f).days) <= 2 for f in fire[s]):
                continue
            autumn = d >= dt.date(2026, 10, 1)
            if s in coastal:
                pools["fog_lowcloud"] += [(c, d, q) for q in (2, 3)]
            if autumn and s not in coastal and lon.get(s) is not None and lon[s] > -116.8:
                pools["haze_dust"] += [(c, d, q) for q in (4, 5, 6)]
            if autumn:
                pools["cloud_rain"] += [(c, d, q) for q in (4, 5, 6)]
            if c.split("-")[1] == "w":
                pools["glare"].append((c, d, 6))
    rng = random.Random(0)
    for k in sorted(pools):
        pools[k] = sorted(set(pools[k]))
        rng.shuffle(pools[k])
        print(" pool", k, len(pools[k]))
    # round-robin over reasons; HEAD each candidate until n accepted; cap per camera for spread
    chosen, used, cam_n, dead = [], set(), {}, {}
    reasons = [k for k in sorted(pools) if pools[k]]
    ptr = {k: 0 for k in reasons}
    cap = max(3, 2 * a.n // max(1, len(live)))
    while len(chosen) < a.n and reasons:
        for k in list(reasons):
            if len(chosen) >= a.n:
                break
            while ptr[k] < len(pools[k]):
                c, d, q = pools[k][ptr[k]]
                ptr[k] += 1
                cid = f"{c}_{d:%Y%m%d}_Q{q}"
                if cid in used or dead.get(c, 0) >= 12 or cam_n.get(c, 0) >= cap:
                    continue
                ok, nb = _downloadable(_clip_url(c, f"{d:%Y%m%d}", q))
                if not ok:
                    dead[c] = dead.get(c, 0) + 1
                    continue
                used.add(cid)
                cam_n[c] = cam_n.get(c, 0) + 1
                chosen.append((cid, c, f"{d:%Y%m%d}", q, k, nb))
                break
            else:
                reasons.remove(k)
    print("chosen", len(chosen), "bytes", sum(x[5] for x in chosen), flush=True)
    out = RAW / "clips"
    out.mkdir(parents=True, exist_ok=True)
    mp = out / "manifest.csv"
    rows = {r["clip_id"]: r for r in csv.DictReader(open(mp))} if mp.exists() else {}
    lock = threading.Lock()

    def one(x):
        cid, c, d, q, why, nb = x
        url = _clip_url(c, d, q)
        download(url, out / f"{cid}.mp4", nb)
        ep = None
        for u in (_clip_url(c, d, q, "txt"), f"{CDN}/hpwren-cameras/{c}/{d[:4]}/{d}/Q{q}.txt"):
            try:
                ep = _parse_epochs(get_bytes(u).decode("utf-8", "replace"))
                break
            except urllib.error.HTTPError:
                continue
        if not ep:
            raise RuntimeError("no frame-times txt")
        (out / f"{cid}.txt").write_text("\n".join(map(str, ep)) + "\n")
        n = _frame_count(out / f"{cid}.mp4")
        with lock:
            rows[cid] = dict(clip_id=cid, url=url, site=site(c), cam=c, date=d, q=q, split=a.split,
                             window_reason=why, bytes=nb, n_frames=n)
            print(f"ok {cid} {why} {nb} frames={n} txt_lines={len(ep)}", flush=True)
            with open(mp, "w", newline="") as f:
                w = csv.DictWriter(f, MANI, lineterminator="\n")
                w.writeheader()
                w.writerows(rows[k] for k in sorted(rows))
    res = _pool(one, chosen, a.workers)
    fails = [f"{x[0]}\t{r!r}" for x, r in res.items() if isinstance(r, Exception)]
    with open(out / "clips_failed.txt", "a") as f:
        f.write("".join(l + "\n" for l in fails))
    print("downloaded", len(chosen) - len(fails), "failed", len(fails), fails)


# ---------------------------------------------------------------- Wikimedia clips, AI For Mankind
WIKI = [  # (license, url) per docs/DATA_RESEARCH.md
    ("CC BY-SA 4.0", "https://upload.wikimedia.org/wikipedia/commons/c/c8/North_Phoenix_Dust_Storm_08-08-2025_-_Wikimedia%281%29.webm"),
    ("CC BY 3.0", "https://upload.wikimedia.org/wikipedia/commons/7/70/Phoenix_DustStorm.webm"),
    ("CC BY 3.0", "https://upload.wikimedia.org/wikipedia/commons/7/7a/Phoenix_Dust_Storm_-_June_26%2C_2012.webm"),
    ("Public domain", "https://upload.wikimedia.org/wikipedia/commons/8/8e/Haboob_in_Central_California%2C_November_2024.ogg"),
    ("CC BY 3.0", "https://upload.wikimedia.org/wikipedia/commons/f/f7/Golden_Gate_Bridge_timelapse.webm"),
]


def cmd_wiki(a):
    import cv2
    from urllib.parse import unquote
    out = RAW / "wiki"
    lic = ["# name<TAB>license<TAB>url<TAB>cv2 probe. License as given in docs/DATA_RESEARCH.md (Commons file pages)."]
    for l, u in WIKI:
        name = unquote(u.rsplit("/", 1)[1])
        p = None
        for i in range(4):  # retry with backoff beyond the downloader's own
            try:
                p = download(u, out / name)
                break
            except Exception as e:
                print("  wiki retry", name, repr(e), file=sys.stderr)
                time.sleep(5 * (i + 1))
        if p is None:
            lic.append(f"{name}\t{l}\t{u}\tDOWNLOAD FAILED")
            print("FAIL", name)
            continue
        cap = cv2.VideoCapture(str(p))
        info = (f"opens={cap.isOpened()} frames={int(cap.get(cv2.CAP_PROP_FRAME_COUNT))} "
                f"fps={cap.get(cv2.CAP_PROP_FPS):.2f} res={int(cap.get(3))}x{int(cap.get(4))} bytes={p.stat().st_size}")
        cap.release()
        print(name, info)
        lic.append(f"{name}\t{l}\t{u}\t{info}")
    (out / "LICENSES.txt").write_text("\n".join(lic) + "\n", encoding="utf-8")


AIFM_V2 = "https://drive.google.com/drive/folders/1IKXN2-hxTrEQsIIKOxiUAuLgoxubA9Wq"


def cmd_aifm(a):
    """Optional. AI For Mankind v2 via gdown (pip install gdown). Failure is logged, never worked around."""
    out = RAW / "aifm"
    out.mkdir(parents=True, exist_ok=True)
    log = out / "aifm_failed.txt"
    try:
        import truststore  # use the OS cert store (interception root); verification stays ON
        truststore.inject_into_ssl()
        import gdown
        files = gdown.download_folder(AIFM_V2, output=str(out / "v2"), quiet=False, resume=True, retries=3)
        n = len(files or [])
        print("aifm files", n)
        log.write_text(f"gdown.download_folder returned {n} files (resume=True)\n")
    except Exception as e:
        log.write_text(f"aifm failed: {e!r}\n")
        print("aifm failed:", repr(e), file=sys.stderr)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in [("pyro", cmd_pyro), ("weights", cmd_weights), ("figlib-index", cmd_figlib_index),
                     ("wiki", cmd_wiki), ("aifm", cmd_aifm)]:
        sub.add_parser(name).set_defaults(fn=fn)
    p = sub.add_parser("figlib"); p.add_argument("--split", default="val,test"); p.add_argument("--workers", type=int, default=2); p.set_defaults(fn=cmd_figlib)
    p = sub.add_parser("hpwren-clips"); p.add_argument("--split", required=True, choices=["train", "val", "test"])
    p.add_argument("--n", type=int, required=True); p.add_argument("--workers", type=int, default=2); p.set_defaults(fn=cmd_hpwren_clips)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
