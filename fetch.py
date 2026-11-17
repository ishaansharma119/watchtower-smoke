"""Resumable downloader + dataset subcommands. stdlib only (pandas/pyarrow only for row-count check)."""
import argparse, csv, json, re, ssl, sys, time, urllib.request, urllib.error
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


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in [("pyro", cmd_pyro), ("weights", cmd_weights), ("figlib-index", cmd_figlib_index)]:
        sub.add_parser(name).set_defaults(fn=fn)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
