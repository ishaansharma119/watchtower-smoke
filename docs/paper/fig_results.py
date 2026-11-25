"""Result figures, drawn from metrics.json / results.csv / the test cache. Nothing is typed in by hand."""
import csv, json, sys
from pathlib import Path
H = Path(__file__).parent; R = H.parent.parent; sys.path.insert(0, str(R))
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
import evaluate as e
from pipeline import Params
plt.rcParams.update({"font.size": 9, "axes.spines.top": False, "axes.spines.right": False})
sm = e.summarize(e.load_cache("test"), Params.from_json(e.PARAMS), e.load_tags()); n = len(sm["seqs"])
fig, ax = plt.subplots(figsize=(3.5, 2.3)); x = list(range(0, 41))
ax.step(x, [100 * e.det_within(sm, m) / n for m in x], where="post", color="#C4561E", lw=2)
ax.set(xlabel="Minutes after first visible smoke", ylabel="Sequences alarmed (%)", ylim=(0, 100), xlim=(0, 40)); ax.grid(axis="y", color="#e3e3e3")
fig.savefig(H / "fig-detection.png", dpi=250, bbox_inches="tight")
m = json.load(open(R / "runs/eval/metrics.json"))["false_alarms_per_hour"]; g = m["by_tag_group"]
rows = [("Fog, low cloud", g["fog+low_cloud"]), ("Cloud", g["cloud"]), ("Clear, glare", g["other"]), ("Before ignition", m["figlib_preignition"]), ("All", m["overall_pooled"])]
fig, ax = plt.subplots(figsize=(3.5, 2.4))
for i, (k, v) in enumerate(rows):
    for off, key, c in ((.19, "no_temporal_filter", "#A9B4AD"), (-.19, "filtered", "#C4561E")):
        q = v[key]; ax.barh(-i + off, q["per_h"], .36, color=c); ax.text(q["per_h"] + .006, -i + off, f"{q['per_h']:.2f}", va="center", fontsize=8)
ax.set_yticks([-i for i in range(len(rows))], [r[0] for r in rows]); ax.set(xlabel="False alarms per camera-hour", xlim=(0, .37))
ax.barh(0, 0, color="#A9B4AD", label="Detector only"); ax.barh(0, 0, color="#C4561E", label="With temporal filter")
ax.legend(loc="lower center", bbox_to_anchor=(.4, 1), ncol=2, frameon=False, fontsize=8)
fig.savefig(H / "fig-falsealarms.png", dpi=250, bbox_inches="tight")
