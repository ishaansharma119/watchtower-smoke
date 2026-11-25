"""Move train/val images that `prep.py verify` paired with a test image (dHash<=3) to data/quarantine. Test is never touched."""
import re
from pathlib import Path
R = Path(__file__).resolve().parent.parent
names = {m[1] for m in re.finditer(r"^\s+PAIR (\S+\.jpg) ", (R / "runs/verify.txt").read_text(encoding="utf-8"), re.M)}
n = {}
for s in ("train", "val"):
    for nm in names:
        for kind, f in (("images", nm), ("labels", Path(nm).stem + ".txt")):
            p = R / "data/yolo" / s / kind / f
            if p.exists():
                q = R / "data/quarantine" / s / kind
                q.mkdir(parents=True, exist_ok=True)
                p.replace(q / f)
                n[s, kind] = n.get((s, kind), 0) + 1
print("paired train/val images:", len(names), "moved:", n)
for c in (R / "data/yolo").rglob("*.cache"):
    c.unlink()
