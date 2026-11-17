"""Dataset prep. Subcommands are added by later tasks; only `split` lives here for now."""
import argparse, csv, hashlib, json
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


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("split").set_defaults(fn=cmd_split)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
