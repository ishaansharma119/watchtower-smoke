"""Architecture figure (also used in the deck)."""
from pathlib import Path
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch
H = Path(__file__).parent
fig, ax = plt.subplots(figsize=(7.2, 3.5)); ax.set_xlim(0, 100); ax.set_ylim(0, 50); ax.axis("off")
def box(x, y, w, h, t, c):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.4,rounding_size=1.2", fc=c, ec="#3b4a40", lw=1))
    ax.text(x + w / 2, y + h / 2, t, ha="center", va="center", fontsize=7.6, color="#17211b", linespacing=1.35)
def arr(a, b): ax.annotate("", b, a, arrowprops=dict(arrowstyle="-|>", color="#3b4a40", lw=1.3))
box(1, 30, 19, 15, "Video source\nRTSP / HTTP stream\nwebcam, file", "#e6ece8")
box(27, 30, 20, 15, "YOLO11s detector\none class: smoke\ninput 1024 px", "#f7d9b8")
box(54, 30, 20, 15, "Tracker\nIoU matching of\nboxes over time", "#f7d9b8")
box(81, 30, 18, 15, "Alarm rules\nage, hit ratio,\narea, drift", "#f3b7a6")
box(81, 4, 18, 15, "Event\ncooldown merge,\nsnapshot, log", "#f3b7a6")
box(54, 4, 20, 15, "FastAPI server\nevents API,\nMJPEG stream", "#e6ece8")
box(27, 4, 20, 15, "Operator console\nlive view, banner,\nsound, event log", "#e6ece8")
for x, y in ((20.8, 26), (47.8, 53), (74.8, 80)): arr((x, 37.5), (y + .3, 37.5))
arr((90, 29), (90, 20)); arr((80, 11.5), (75, 11.5)); arr((53, 11.5), (48, 11.5))
fig.savefig(H / "fig1-architecture.png", dpi=250, bbox_inches="tight")
