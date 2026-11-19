"""Dataset prep: split, contact-sheets, build-yolo, verify."""
import argparse, csv, hashlib, json, re, shutil, sys, datetime as dt
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "data" / "raw"
COAST_LON = -117.0


def h(s):
    return hashlib.sha1(s.encode()).hexdigest()


def fill(keys, weight, fracs, salt):
    """Greedy: order keys by sha1(key+salt); fill test to >=fracs[0] of total, then val to >=fracs[1]; rest train."""
    total = sum(weight.values())
    out = {"train": [], "val": [], "test": []}
    n = {"test": 0, "val": 0}
    for k in sorted(keys, key=lambda k: h(k + salt)):
        for s, f in zip(("test", "val"), fracs):
            if n[s] < f * total:
                out[s].append(k); n[s] += weight[k]; break
        else:
            out["train"].append(k)
    return {s: sorted(v) for s, v in out.items()}


def site_lons(sites):
    """Longitude per FIgLib site from sites.js: exact key, else mean over sites.js entries that own its cameras.
    Sites not found stay None (never guessed) and count as non-coastal."""
    js = (RAW / "sites.js").read_text(encoding="utf-8")
    S = json.loads(js[js.index("{"):js.rindex("}") + 1])
    owner = {c: k for k, v in S.items() for c in v["cams"]}
    lon = {}
    for site, cams in sites.items():
        if site in S:
            lon[site] = S[site]["long"]
        else:
            ls = [S[owner[c]]["long"] for c in cams if c in owner]
            lon[site] = sum(ls) / len(ls) if ls else None
    return lon


def cmd_split(a):
    idx = RAW / "figlib_index.csv"
    rows = list(csv.DictReader(open(idx, newline="")))
    cams = {}
    for r in rows:
        cams.setdefault(r["site"], set()).add(r["camera"])
    lon = site_lons(cams)
    nseq = {}
    for r in rows:
        nseq[r["site"]] = nseq.get(r["site"], 0) + 1
    coastal = lambda s: lon[s] is not None and lon[s] < COAST_LON
    salt = 0
    while True:
        sp = fill(nseq, nseq, (0.25, 0.15), str(salt))
        if sum(map(coastal, sp["test"])) >= 2 and sum(map(coastal, sp["val"])) >= 1:
            break
        salt += 1
        assert salt < 10000, "no salt satisfies coastal constraint"
    site_split = {s: k for k, v in sp.items() for s in v}
    figlib = {k: sorted(r["seq"] for r in rows if site_split[r["site"]] == k) for k in sp}

    import pandas as pd  # pyro: only metadata columns (no image bytes)
    df = pd.concat([pd.read_parquet(p, columns=["partner", "camera"]) for p in sorted((RAW / "pyro").glob("*.parquet"))])
    key = (df["partner"].astype(str) + "/" + df["camera"].astype(str)).value_counts().to_dict()
    pyro = fill(key, key, (0.15, 0.15), "wt0")

    for a_ in ("train", "val", "test"):
        for b_ in ("train", "val", "test"):
            if a_ < b_:
                assert not set(sp[a_]) & set(sp[b_]) and not set(pyro[a_]) & set(pyro[b_])
    out = {
        "salt": salt, "index_sha256": hashlib.sha256(idx.read_bytes()).hexdigest(),
        "coastal_lon_below": COAST_LON,
        "sites": sp, "site_lon": {s: lon[s] for s in sorted(lon)},
        "site_lon_unknown": sorted(s for s in lon if lon[s] is None),
        "coastal_sites": {k: [s for s in v if coastal(s)] for k, v in sp.items()},
        "figlib": figlib, "pyro_cameras": pyro,
    }
    p = ROOT / "data" / "splits.json"
    p.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
    print("salt", salt, "sha256", hashlib.sha256(p.read_bytes()).hexdigest())
    for k in ("train", "val", "test"):
        print(f"{k}: sites={len(sp[k])} figlib_seqs={len(figlib[k])} pyro_cameras={len(pyro[k])} "
              f"pyro_images={sum(key[c] for c in pyro[k])} coastal_sites={out['coastal_sites'][k]}")
    print("unknown-lon sites:", out["site_lon_unknown"])


# ---------------------------------------------------------------- build-yolo
YOLO = ROOT / "data" / "yolo"
EXCL_TAGS = {"smoke_present", "unusable", "night"}
SPLITS = ("train", "val", "test")


def clip_frames(mp4, step=15):
    """Every `step`-th frame as (index, BGR). Q clips are ~60 s apart so 15 -> ~15 min. ponytail: frame count, not txt times."""
    import cv2
    cap = cv2.VideoCapture(str(mp4))
    i = 0
    while cap.grab():
        if i % step == 0:
            ok, fr = cap.retrieve()
            if ok:
                yield i, fr
        i += 1
    cap.release()


def distractor_rows(split):
    p = ROOT / "data" / "distractors.csv"
    if not p.exists():
        return None
    return [r for r in csv.DictReader(open(p, newline="", encoding="utf-8"))
            if r["split"] == split and r["tag"] not in EXCL_TAGS]


def cmd_build_yolo(a):
    import cv2, pyarrow.parquet as pq
    pyro = json.loads((ROOT / "data" / "splits.json").read_text())["pyro_cameras"]
    split_of = {c: s for s, v in pyro.items() for c in v}
    shutil.rmtree(YOLO, ignore_errors=True)
    for s in SPLITS:
        for d in ("images", "labels"):
            (YOLO / s / d).mkdir(parents=True)
    st = {s: dict(images=0, boxes=0, negatives=0, src_boxes=0) for s in SPLITS}
    seen = set()
    for f in sorted((RAW / "pyro").glob("*.parquet")):
        for b in pq.ParquetFile(f).iter_batches(batch_size=64):
            for r in b.to_pylist():
                name = r["image_name"]
                assert name not in seen, f"duplicate image_name {name}"
                seen.add(name)
                s = split_of[f"{r['partner']}/{r['camera']}"]
                lines = [l.strip() for l in (r["annotations"] or "").splitlines() if l.strip()]
                assert all(l.split()[0] == "0" and len(l.split()) == 5 for l in lines), (name, lines)
                stem = Path(name).stem
                (YOLO / s / "images" / f"{stem}.jpg").write_bytes(r["image"]["bytes"])
                (YOLO / s / "labels" / f"{stem}.txt").write_text("".join(l + "\n" for l in lines))
                st[s]["images"] += 1
                st[s]["src_boxes"] += len(lines)
                st[s]["negatives"] += not lines
    # hpwren hard negatives (train only); total negatives <= 20% of train images <=> neg <= pos/4
    if a.hpwren_negatives:
        rows = distractor_rows("train")
        if rows is None:
            print("NOTE: data/distractors.csv missing; skipping --hpwren-negatives")
        else:
            pos = st["train"]["images"] - st["train"]["negatives"]
            room = max(0, pos // 4 - st["train"]["negatives"])
            allf = []
            for r in sorted(rows, key=lambda r: r["clip_id"]):
                mp4 = RAW / "clips" / f"{r['clip_id']}.mp4"
                if mp4.exists():
                    allf += [(r["clip_id"], i, fr) for i, fr in clip_frames(mp4)]
                else:
                    print("NOTE: clip missing, skipped:", r["clip_id"])
            keep = allf if len(allf) <= room else [allf[int(k * len(allf) / room)] for k in range(room)]
            for cid, i, fr in keep:
                stem = f"hpwren_{cid}_{i:04d}"
                cv2.imwrite(str(YOLO / "train" / "images" / f"{stem}.jpg"), fr, [cv2.IMWRITE_JPEG_QUALITY, 90])
                (YOLO / "train" / "labels" / f"{stem}.txt").write_text("")
                st["train"]["images"] += 1
                st["train"]["negatives"] += 1
            print(f"hpwren negatives: candidates={len(allf)} room={room} added={len(keep)}")
    tr = st["train"]
    assert tr["negatives"] <= 0.2 * tr["images"] + 1, f"train negatives {tr['negatives']}/{tr['images']} exceed 20% cap"
    # acceptance: label boxes on disk == source boxes
    for s in SPLITS:
        n = sum(1 for p in (YOLO / s / "labels").glob("*.txt") for l in p.read_text().splitlines() if l.strip())
        st[s]["boxes"] = n
        assert n == st[s]["src_boxes"], f"{s}: label boxes {n} != source boxes {st[s]['src_boxes']}"
        assert len(list((YOLO / s / "images").glob("*.jpg"))) == len(list((YOLO / s / "labels").glob("*.txt"))) == st[s]["images"]
    (ROOT / "data" / "smoke.yaml").write_text(
        f"path: {YOLO.as_posix()}\ntrain: train/images\nval: val/images\ntest: test/images\nnames:\n  0: smoke\n")
    for s in SPLITS:
        print(f"{s}: images={st[s]['images']} boxes={st[s]['boxes']} (source {st[s]['src_boxes']}) negatives={st[s]['negatives']}")
    print("wrote", ROOT / "data" / "smoke.yaml")


# -------------------------------------------------------------------- contact-sheets
def cmd_contact_sheets(a):
    """12 evenly spaced frames per clip, 4x3 tiles 320 px wide, local-time (America/Los_Angeles) stamp from the txt epochs."""
    import cv2, numpy as np
    from zoneinfo import ZoneInfo
    tz = ZoneInfo("America/Los_Angeles")
    out = RAW / "sheets"
    out.mkdir(parents=True, exist_ok=True)
    n = skipped = 0
    for mp4 in sorted((RAW / "clips").glob("*.mp4")):
        cid, txt = mp4.stem, mp4.with_suffix(".txt")
        if mp4.with_name(mp4.name + ".part").exists() or not txt.exists():
            skipped += 1
            continue
        ep = [int(m[1]) for ln in txt.read_text().splitlines() if (m := re.search(r"(?<!\d)(\d{10})(?!\d)", ln))]
        cap = cv2.VideoCapture(str(mp4))
        nf = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if nf < 12 or nf != len(ep):  # incomplete download or txt mismatch: never guess times
            print("skip", cid, "frames", nf, "txt", len(ep))
            skipped += 1
            continue
        tiles = []
        for i in [round(k * (nf - 1) / 11) for k in range(12)]:
            cap.set(cv2.CAP_PROP_POS_FRAMES, i)
            ok, fr = cap.read()
            if not ok:
                break
            fr = cv2.resize(fr, (320, round(fr.shape[0] * 320 / fr.shape[1])), interpolation=cv2.INTER_AREA)
            label = dt.datetime.fromtimestamp(ep[i], tz).strftime("%Y-%m-%d %H:%M %Z") + f" #{i}"
            cv2.putText(fr, label, (6, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 3, cv2.LINE_AA)
            cv2.putText(fr, label, (6, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
            tiles.append(fr)
        cap.release()
        if len(tiles) < 12:
            print("skip", cid, "unreadable frames")
            skipped += 1
            continue
        h_ = min(t.shape[0] for t in tiles)
        rows = [np.hstack([t[:h_] for t in tiles[r * 4:r * 4 + 4]]) for r in range(3)]
        cv2.imwrite(str(out / f"{cid}.jpg"), np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 85])
        n += 1
    print(f"contact sheets written={n} skipped={skipped} -> {out}")


# -------------------------------------------------------------------- verify
def dhash(img):
    """64-bit dHash: 9x8 grayscale, horizontal neighbour compare."""
    import cv2, numpy as np
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    s = cv2.resize(g, (9, 8), interpolation=cv2.INTER_AREA)
    return int.from_bytes(np.packbits((s[:, 1:] > s[:, :-1]).ravel()).tobytes(), "big")


def hash_files(paths):
    import cv2
    from concurrent.futures import ThreadPoolExecutor

    def one(p):
        im = cv2.imread(str(p))
        return None if im is None else dhash(im)
    with ThreadPoolExecutor(8) as ex:  # cv2 releases the GIL
        hs = list(ex.map(one, paths))
    for p, h_ in zip(paths, hs):
        if h_ is None:
            print("WARN unreadable:", p)
    ok = [(h_, p.name) for h_, p in zip(hs, paths) if h_ is not None]
    return [h_ for h_, _ in ok], [n for _, n in ok]


def hash_video_frames(mp4, step, label):
    import cv2
    out, names = [], []
    cap = cv2.VideoCapture(str(mp4))
    i = 0
    while cap.grab():
        if i % step == 0:
            ok, fr = cap.retrieve()
            if ok:
                out.append(dhash(fr))
                names.append(f"{label}#{i}")
        i += 1
    cap.release()
    return out, names


def popcount64(x):
    import numpy as np
    return np.unpackbits(x.view(np.uint8).reshape(len(x), 8), axis=1).sum(1)


def cmd_verify(a):
    import numpy as np
    import pandas as pd
    log, fails = [], []

    def P(*x):
        s = " ".join(map(str, x))
        print(s)
        log.append(s)

    def check(name, ok, detail=""):
        P(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}")
        if not ok:
            fails.append(name)

    sp = json.loads((ROOT / "data" / "splits.json").read_text())
    rows = list(csv.DictReader(open(RAW / "figlib_index.csv", newline="")))
    seq_row = {r["seq"]: r for r in rows}
    site_split = {s: k for k, v in sp["sites"].items() for s in v}
    # 1 site sets disjoint; every item sits in its site's split
    ok = all(not set(sp["sites"][x]) & set(sp["sites"][y]) for x in SPLITS for y in SPLITS if x < y)
    for k in SPLITS:
        for q in sp["figlib"][k]:
            ok &= site_split[seq_row[q]["site"]] == k
    drows = []
    dp = ROOT / "data" / "distractors.csv"
    if dp.exists():
        drows = list(csv.DictReader(open(dp, newline="", encoding="utf-8")))
        for r in drows:
            ok &= site_split.get(r["site"]) == r["split"]
    else:
        P("NOTE: data/distractors.csv missing; distractor checks cover 0 clips")
    P("NOTE: AIFM not present/used; AIFM checks cover 0 images")
    check("1 site sets disjoint, items in their site's split", ok, f"(distractor clips checked: {len(drows)})")
    # 2 pyro cameras disjoint
    pc = sp["pyro_cameras"]
    check("2 pyro camera keys disjoint", all(not set(pc[x]) & set(pc[y]) for x in SPLITS for y in SPLITS if x < y),
          {k: len(v) for k, v in pc.items()})
    # 3 partners
    df = pd.concat([pd.read_parquet(p, columns=["partner"]) for p in sorted((RAW / "pyro").glob("*.parquet"))])
    partners = sorted(df["partner"].astype(str).unique())
    P("pyro partners:", partners)
    codes = {s.lower() for s in site_split}
    bad = [p for p in partners if p.lower() in codes or re.search(r"hpwren|alert|sdge|ucsd|cal ?fire", p, re.I)]
    check("3 no pyro partner is an HPWREN site/org", not bad, bad)

    # 4 fire-date exclusion
    def day(s):
        s = re.sub(r"\D", "", s)[:8]
        return dt.date(int(s[:4]), int(s[4:6]), int(s[6:8]))
    viol = [(r["clip_id"], fr["seq"]) for r in drows for fr in rows
            if fr["site"] == r["site"] and abs((day(fr["date"]) - day(r["date"])).days) <= 2]
    check("4 distractor clips outside +-2d of same-site FIgLib fires", not viol, viol)
    # 5 dHash leakage: train/val images vs every test image
    tv = sorted(p for s in ("train", "val") for p in (YOLO / s / "images").glob("*.jpg"))
    te = sorted((YOLO / "test" / "images").glob("*.jpg"))
    if not tv:
        check("5 dHash train/val vs test", False, "data/yolo missing; run build-yolo first")
    else:
        htv, ntv = hash_files(tv)
        hte, nte = hash_files(te)
        nfig = ndis = 0
        for q in sp["figlib"]["test"]:
            for mp4 in sorted((RAW / "figlib" / q).glob("*.mp4")):
                h_, n_ = hash_video_frames(mp4, 1, f"figlib:{q}")
                hte += h_
                nte += n_
                nfig += len(h_)
            jp = sorted((RAW / "figlib" / q).glob("*.jpg"))  # tgz-fallback sequences have jpgs, no mp4
            if jp:
                h_, n_ = hash_files(jp)
                hte += h_
                nte += n_
                nfig += len(h_)
        for r in drows:
            mp4 = RAW / "clips" / f"{r['clip_id']}.mp4"
            if r["split"] == "test" and r["tag"] not in EXCL_TAGS and mp4.exists():
                h_, n_ = hash_video_frames(mp4, 15, f"clip:{r['clip_id']}")
                hte += h_
                nte += n_
                ndis += len(h_)
        htv = np.array(htv, dtype=np.uint64)
        hte = np.array(hte, dtype=np.uint64)
        pairs = []
        for i in range(0, len(hte), 2000):
            ch = hte[i:i + 2000]
            for j in range(0, len(htv), 2000):
                m = htv[j:j + 2000]
                dist = popcount64((ch[:, None] ^ m[None, :]).reshape(-1)).reshape(len(ch), len(m))
                for a_, b_ in zip(*np.nonzero(dist <= 3)):
                    pairs.append((ntv[j + b_], nte[i + a_], int(dist[a_, b_])))
        check("5 dHash (<=3) train/val vs test", not pairs,
              f"(train/val={len(htv)} test={len(hte)}: pyro={len(te)} figlib frames={nfig} distractor frames={ndis}; pairs={len(pairs)})")
        for p in pairs:
            P("   PAIR", *p)
    # 6 counts
    P("6 counts per split:")
    for k in SPLITS:
        lab = [p.read_text().split() for p in (YOLO / k / "labels").glob("*.txt")]
        P(f"   {k}: sites={len(sp['sites'][k])} figlib_seqs={len(sp['figlib'][k])} pyro_cameras={len(pc[k])} "
          f"yolo_images={len(lab)} boxes={sum(len(l) // 5 for l in lab)} negatives={sum(not l for l in lab)} "
          f"distractor_clips={sum(r['split'] == k for r in drows)}")
    P("   figlib sequence dirs present on disk:", {k: sum((RAW / 'figlib' / q).is_dir() for q in sp["figlib"][k]) for k in SPLITS})
    P("RESULT:", "FAIL " + str(fails) if fails else "PASS")
    (ROOT / "runs").mkdir(exist_ok=True)
    (ROOT / "runs" / "verify.txt").write_text("\n".join(log) + "\n", encoding="utf-8")
    sys.exit(1 if fails else 0)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("split").set_defaults(fn=cmd_split)
    b = sub.add_parser("build-yolo")
    b.set_defaults(fn=cmd_build_yolo)
    b.add_argument("--hpwren-negatives", action="store_true")
    sub.add_parser("contact-sheets").set_defaults(fn=cmd_contact_sheets)
    sub.add_parser("verify").set_defaults(fn=cmd_verify)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
