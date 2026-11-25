"""Builds the Watchtower IEEE paper (docs/paper/Watchtower-IEEE-paper.docx) from the user's IEEE template.
Formatting is copied from the template's own paragraphs and tables; only the text is new.
  python docs/paper/build_paper.py "C:/Users/flash/Downloads/RESERCH PAPER IEEE CLEAN FORMATTED.docx"
"""
import copy
import sys
from pathlib import Path

import docx
from docx.enum.text import WD_COLOR_INDEX
from docx.shared import Inches
from docx.text.paragraph import Paragraph

HERE = Path(__file__).parent
ROOT = HERE.parent.parent
TEMPLATE = sys.argv[1] if len(sys.argv) > 1 else r"C:\Users\flash\Downloads\RESERCH PAPER IEEE CLEAN FORMATTED.docx"
OUT = HERE / "Watchtower-IEEE-paper.docx"

d = docx.Document(TEMPLATE)
P = d.paragraphs
body = d.element.body
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

# ---- prototypes (taken before the old body is removed) ----------------------------------------
proto = {
    "section": copy.deepcopy(P[37]._p),      # numbered I., II., ...
    "sub": copy.deepcopy(P[54]._p),          # A. italic subsection
    "body": copy.deepcopy(P[38]._p),
    "figcap": copy.deepcopy(P[81]._p),
    "tabcap": copy.deepcopy(P[71]._p),
    "image": copy.deepcopy(P[80]._p),
    "eq": copy.deepcopy(P[91]._p),
    "refhead": copy.deepcopy(P[155]._p),
    "ref": copy.deepcopy(P[156]._p),
    "table3": copy.deepcopy(d.tables[1]._tbl),
    "algo": copy.deepcopy(d.tables[4]._tbl),
}


def set_text(p_el, text, highlight=False):
    """Keep paragraph properties and the first run's formatting; replace all text."""
    runs = p_el.findall(f"{W}r")
    for r in runs[1:]:
        p_el.remove(r)
    for x in list(p_el):
        if x.tag not in (f"{W}pPr", f"{W}r"):
            p_el.remove(x)  # hyperlinks, bookmarks, proofErr
    if not runs:
        p_el.append(copy.deepcopy(proto["body"].find(f"{W}r")))
    r = Paragraph(p_el, d._body).runs[0]
    for x in list(r._r):
        if x.tag != f"{W}rPr":
            r._r.remove(x)
    r.text = text
    if highlight:
        r.font.highlight_color = WD_COLOR_INDEX.YELLOW
    return r


# ---- title and authors --------------------------------------------------------------------------
set_text(P[0]._p, "Watchtower: Wildfire Smoke Detection from Fixed Cameras with a Temporal False-Alarm Filter")
# the template puts the title in a 2-column section, which cuts it off; make that section one column
cols = body[1].xpath(".//w:sectPr/w:cols")[0]
cols.set(f"{W}num", "1")
ind = P[0]._p.pPr.find(f"{W}ind")  # template's negative indents only made sense for the 2-column hack
ind.set(f"{W}left", "0")
ind.set(f"{W}right", "0")

authors = [
    ("Ishaan Sharma", "B.Tech CSE", "Lovely Professional University", "Phagwara, India", "ishaan.sharma119@gmail.com"),
] + [("", "", "", "", "")] * 5  # co-author slots left empty
# template order on the page: 1st, 4th, 2nd, 5th, 3rd, 6th
slots = {0: 2, 3: 7, 1: 11, 4: 16, 2: 20, 5: 25}
for a, start in slots.items():
    name, dept, org, city, mail = authors[a]
    ph = False
    set_text(P[start]._p, name, ph)
    set_text(P[start + 1]._p, dept + "\n" + org if dept else "", ph)  # always 2 lines so the 3 columns stay level
    set_text(P[start + 2]._p, city, ph)
    set_text(P[start + 3]._p, mail, ph)

# ---- abstract and index terms (keep the bold-italic label runs) ---------------------------------
ABSTRACT = (
    "Fixed cameras can show the first smoke of a wildfire, but fog, cloud and glare resemble smoke and cause false alarms. This paper presents Watchtower, which combines a one-class YOLO11s smoke detector with a temporal filter that alarms only when a detection persists, stays in place and covers a limited area. Training and test data are separated by camera and site, and near-duplicate images are removed with a perceptual-hash check. Alarm parameters are chosen on validation data and the test set is run once. On 1,942 images from unseen cameras the detector reached a mean average precision of 0.679 at an overlap of 0.5. On 133 fire sequences from unseen sites the system alarmed on 46.6%, with a median delay of 9.0 minutes after first visible smoke. Over 240.8 hours of non-fire footage the filter reduced false alarms from 0.249 to 0.054 per camera-hour, a reduction of 78%. Detection took 24.4 ms per frame on a laptop GPU. Training was limited to 30 minutes; the detection rate is too low for operational use, and haze, dust and night footage were not evaluated."
)
ab = P[33]
for r in ab.runs[3:]:
    r._r.getparent().remove(r._r)
ab.runs[2].text = ABSTRACT
it = P[35]
for r in it.runs[4:]:
    r._r.getparent().remove(r._r)
it.runs[0].text = "Keywords"
it.runs[1].text = it.runs[2].text = ""
it.runs[3].text = "—wildfire smoke detection, object detection, false alarm reduction, temporal filtering, data leakage, early warning"

# ---- remove the old body after the index terms, keep the final section properties ---------------
els = list(body)
start = els.index(P[35]._p) + 1
final_sect = els[-1]
for el in els[start:-1]:
    if el.xpath(".//w:sectPr") and el is not final_sect:
        # a paragraph carrying a section break after the abstract: keep the break, empty the text
        for r in el.findall(f"{W}r"):
            el.remove(r)
        continue
    body.remove(el)
anchor = final_sect


def add(el):
    anchor.addprevious(el)
    return el


def para(kind, text):
    el = copy.deepcopy(proto[kind])
    set_text(el, text)
    return add(el)


def section(t):
    el = para("section", t)
    keep_next(el)  # never leave a heading alone at the foot of a column
    return el


def sub(t):
    el = para("sub", t)
    keep_next(el)
    return el


def bp(t):
    return para("body", t)


def eq(t):
    return para("eq", t)


def figure(path, caption, width=3.3):
    el = add(copy.deepcopy(proto["image"]))
    for r in el.findall(f"{W}r"):
        el.remove(r)
    pf = Paragraph(el, d._body)
    pf.paragraph_format.line_spacing = 1.0  # Normal style uses exact line height, which clips the picture
    pf.paragraph_format.first_line_indent = 0
    pf.paragraph_format.space_before = docx.shared.Pt(4)
    pf.add_run().add_picture(str(path), width=Inches(width))
    keep_next(el)
    para("figcap", caption)


def keep_next(p_el):
    ppr = p_el.find(f"{W}pPr")
    if ppr is None:
        ppr = p_el.makeelement(f"{W}pPr", {})
        p_el.insert(0, ppr)
    if ppr.find(f"{W}keepNext") is None:
        ppr.insert(0, ppr.makeelement(f"{W}keepNext", {}))


def table(caption, rows):
    cap = para("tabcap", caption)
    keep_next(cap)
    Paragraph(cap, d._body).paragraph_format.keep_together = True  # a 2-line caption must not split across columns
    t = copy.deepcopy(proto["table3"])
    trs = t.findall(f"{W}tr")
    head, row = trs[0], trs[1]
    for tr in trs:
        t.remove(tr)
    for i, cells in enumerate(rows):
        tr = copy.deepcopy(head if i == 0 else row)
        tcs = tr.findall(f"{W}tc")
        for tc, text in zip(tcs, cells):
            ps = tc.findall(f"{W}p")
            for extra in ps[1:]:
                tc.remove(extra)
            set_text(ps[0], text)
        t.append(tr)
    for tr in t.findall(f"{W}tr")[:-1]:  # keep the table in one column
        for p in tr.iter(f"{W}p"):
            keep_next(p)
    add(t)


def algorithm(lines):
    t = copy.deepcopy(proto["algo"])
    trs = t.findall(f"{W}tr")
    first, mid = trs[0], trs[3]
    for tr in trs:
        t.remove(tr)
    for i, text in enumerate(lines):
        tr = copy.deepcopy(first if i == 0 else mid)
        tc = tr.find(f"{W}tc")
        ps = tc.findall(f"{W}p")
        for extra in ps[1:]:
            tc.remove(extra)
        set_text(ps[0], text)
        t.append(tr)
    for tr in t.findall(f"{W}tr")[:-1]:  # keep the algorithm box in one column
        for p in tr.iter(f"{W}p"):
            keep_next(p)
    add(t)


# =================================================================================================
section("Introduction")
bp("Wildfires are easiest to contain in their first minutes. Networks of fixed cameras on towers and mountain tops, such as HPWREN [2], give a wide view of fire-prone land, and reviews of wildfire science list early detection and monitoring among the uses of machine learning [1]. A person cannot watch hundreds of feeds, so automatic detection of the first smoke is attractive.")
bp("Two problems make it hard. The first smoke is small, often a few dozen pixels of a distant plume. And many harmless things look like it: fog, low cloud, dust, haze and sun glare. A detector that answers for each image alone raises an alarm every time it is fooled once, and an operator who receives many false alarms stops trusting the system.")
bp("A second concern is how such systems are evaluated. Images from one camera are highly correlated, so a random split of images places near copies of training images in the test set. This form of leakage is a known cause of overoptimistic results in machine-learning studies [3].")
bp("This paper describes Watchtower, a smoke detection system that combines a one-class object detector with a temporal filter, and evaluates it on cameras and sites held out from training. The main contributions are:")
for t in ("A detector and tracker pipeline whose alarm rules are mostly expressed as durations and ratios, so the same rules can be applied to time-lapse and live video.",
          "An evaluation protocol with site and camera disjoint splits, an automated near-duplicate check, and tuning on validation data only.",
          "Measured results for detection rate, delay and false alarms per camera-hour on fog, cloud, glare and clear footage, including the results that fell short.",
          "A local operator console that shows detections, tracks and alarms for streams, webcams and files."):
    b = Paragraph(bp("•\t" + t), d._body).paragraph_format
    b.left_indent, b.first_line_indent = Inches(0.25), Inches(-0.15)
    b.tab_stops.add_tab_stop(Inches(0.25))

section("Literature Review")
sub("A. Vision-Based Smoke Detection")
bp("Barmpoutis et al. review optical systems for early forest fire detection, from ground cameras to satellites [4]. Muhammad et al. applied convolutional networks to fire detection in surveillance video [5]. Govil et al. built a wildfire detection system on remote camera images [6]. Dewangan et al. introduced the FIgLib dataset of fire ignition sequences and the SmokeyNet model, which uses more than one frame of a sequence [7].")
sub("B. Object Detection and Tracking")
bp("YOLO formulates detection as a single pass over the image [8]; YOLO11 is a recent implementation [9], usually started from weights trained on COCO [10]. Tracking by detection links boxes over time. SORT associates boxes by overlap and motion [11], and ByteTrack also uses low-confidence boxes [12]. Because a plume seen from a fixed camera stays near its source, this work uses overlap alone.")
sub("C. Research Gap")
bp("An operator needs to know how long the system takes to alarm and how often it alarms wrongly in weather that resembles smoke. Per-image accuracy answers neither question. Table I compares the main options.")
table("TABLE I. Comparison of Approaches", [
    ("Approach", "Strength", "Limitation"),
    ("Human watching feeds", "Judgement and context", "Cannot watch many feeds at once"),
    ("Single-image detector", "Simple and fast", "One mistake is one alarm"),
    ("Multi-frame networks [7]", "Learn motion of smoke", "Need labelled sequences to train"),
    ("Watchtower (this work)", "Detector plus explicit time rules", "Rules delay alarms and miss weak plumes"),
])

section("Methodology")
bp("Fig. 1 shows the system. Each frame passes through the detector; boxes are linked into tracks; a track that satisfies the alarm rules opens an event, which is shown on the operator console and logged. The evaluation code and the console use the same tracker code.")
figure(HERE / "fig1-architecture.png", "Fig. 1. Watchtower architecture")
sub("A. Data")
bp("The detector is trained on pyro-sdis [13], 12,378 camera images of which 10,744 contain labelled smoke. Images are divided by camera, not at random. Time behaviour is measured on FIgLib [7], whose sequences cover about 40 minutes before and after the first visible smoke at roughly one frame per minute. FIgLib has no boxes and is not used to train the detector. Non-fire footage comes from the HPWREN camera archive [14], on days more than two days away from any FIgLib fire at the same site. Table II gives the sizes.")
table("TABLE II. Data Used", [
    ("Split", "Detector images (cameras)", "FIgLib sequences (sites)"),
    ("Training", "8,270 (142)", "none"),
    ("Validation", "2,078 (42)", "86 (6)"),
    ("Test", "1,942 (29)", "133 (16)"),
])
bp("The test non-fire set has 52 clips of about three hours (154.7 h in total): 11 fog or low cloud, 18 cloud, and 23 clear or glare. They were tagged by an AI model that viewed a contact sheet of 12 frames per clip; these are not ground-truth weather records. Ten night clips were excluded. No haze or dust clip was found in the tagged portion.")
sub("B. Leakage Control")
bp("FIgLib sites are disjoint between splits and detector cameras are disjoint between splits. In addition, a 64-bit difference hash is computed for every training and validation image and compared with the hash of every test image, test sequence frame and sampled test clip frame (13,232 in total). A pair is suspicious when its Hamming distance is at most 3:")
eq("d_H(h_a, h_b) = popcount(h_a ⊕ h_b) ≤ 3    (1)")
bp("The first run found 804 pairs. The 88 training and validation images involved were removed, the test set was left untouched, and the check then found no pairs.")
sub("C. Detector")
bp("YOLO11s (9.4 million parameters) with COCO weights was fine-tuned for one class, smoke, at 832 pixels input size, batch size 12, cosine learning-rate schedule and no vertical flips. Training was limited to 30 minutes, which allowed 10 epochs. Detection runs at 1024 pixels.")
sub("D. Temporal Filter")
bp("Detections with confidence at least c are matched greedily to live tracks by intersection over union of at least 0.10; the rest start new tracks. Let W be the look-back window, H the detections of a track inside it, and F the frames processed since the track began, also inside it. A track raises an alarm when all the following hold:")
eq("|H| ≥ 3,   |H| ≥ r |F|,   t − t_first ≥ T    (2)")
eq("mean area of H ≤ a,   horizontal drift of H ≤ v    (3)")
bp("Area is a fraction of the frame and drift is in frame widths per minute. The area rule is meant to reject cloud and fog banks that cover much of the frame, and the drift rule to reject moving clouds. Alarms within 30 minutes of the start of an event are merged into it.")
algorithm([
    "Algorithm 1: Watchtower processing of one frame",
    "Input: frame at time t, live tracks, parameters c, W, T, r, a, v",
    "Output: new events",
    "1. Detect smoke boxes; keep those with confidence at least c.",
    "2. Match boxes to live tracks by overlap, highest first.",
    "3. Start a track for every unmatched box; drop tracks without a hit for 15 min.",
    "4. For every track hit now that has not alarmed: test (2) and (3).",
    "5. If they hold, mark the track; open an event unless one opened in the last 30 min.",
])
sub("E. Parameter Selection")
bp("A grid of 324 combinations was replayed on validation data only: 86 sequences and 55.6 h of pre-ignition footage. The plan, written before the run, was to maximize the detection rate subject to at most 0.05 false alarms per hour, and to fall back to the lowest false alarm rate otherwise. No combination met the limit, so the fallback applied. It selected c = 0.5, W = 600 s, T = 180 s, r = 0.67, a = 0.25 and v = 0.05, with 0.090 false alarms per hour (5 events) and 52.3% of sequences detected within 30 minutes on validation data. Validation contained no non-fire clips, because those had not been tagged.")
sub("F. Metrics")
bp("A sequence is detected when an alarm occurs at or after the first visible smoke; the delay is the time to that alarm. False alarms per hour are events divided by hours of non-fire footage. Frame metrics count a frame as positive from the first visible smoke onward. Rates have Wilson intervals [15] and event counts have Poisson intervals [16]. The test set was run once, after the parameters were fixed.")

section("Implementation")
bp("The system is written in Python with PyTorch, Ultralytics and OpenCV. A FastAPI server runs on the local machine, accepts RTSP and HTTP streams, webcams and files, and sends annotated video and events to a single-page console. Each source has its own tracker and all share one model. The console shows raw detections, tracks and alarmed tracks in different colours, an alert banner, an optional sound and an event log with snapshots. Fig. 2 shows it with one fire sequence and three non-fire clips. The server accepts local connections only, limits upload type and size, and hides stream passwords.")
figure(ROOT / "docs" / "ppt" / "img" / "console.png", "Fig. 2. Operator console. The fire sequence (top left) was chosen because it alarms; the three non-fire clips were drawn at random")

section("Experimental Results")
bp("All experiments ran on a laptop with an NVIDIA RTX 4060 GPU. Values come from the project's evaluation scripts.")
sub("A. Detector on Held-Out Cameras")
bp("Table III gives the detector result on 1,942 test images from 29 cameras not used for training. The image-level operating point uses the frame threshold chosen on validation data, 0.05, which is the lowest value in the search.")
table("TABLE III. Detector on pyro-sdis Test Images", [
    ("Measure", "Value", "Note"),
    ("mAP at IoU 0.5", "0.679", "1,942 images"),
    ("mAP at IoU 0.5 to 0.95", "0.379", "1,942 images"),
    ("Image precision / recall", "0.918 / 0.966", "Threshold 0.05"),
    ("Image F1", "0.941", "88% of images have smoke"),
])
bp("Because 88% of these images contain smoke, calling every image smoke would already give F1 0.939. The image-level figures therefore say little; the mAP is the informative result.")
sub("B. Frame Level on FIgLib")
bp("On 10,664 FIgLib test frames the same threshold gives precision 0.657, recall 0.755 and F1 0.703. About half the frames are positive, so calling every frame smoke would give F1 0.671. The single-frame detector is only slightly better than that trivial rule on this unseen camera network, which is consistent with a gap between the training and test domains.")
sub("C. Detection and Delay")
bp("Table IV and Fig. 3 give the sequence results with the temporal filter. Fewer than half of the fires raised an alarm within the recorded time. When an alarm was raised, the median delay was 9.0 minutes.")
table("TABLE IV. Sequence Detection on FIgLib Test (133 Sequences)", [
    ("Measure", "Result", "95% interval"),
    ("Detected at any time", "62 (46.6%)", "38.4% to 55.1%"),
    ("Detected within 10 min", "34 (25.6%)", "18.9% to 33.6%"),
    ("Detected within 20 min", "56 (42.1%)", "34.1% to 50.6%"),
    ("Delay, median / 90th percentile", "9.0 / 20.0 min", "62 detections"),
    ("False alarm before ignition", "6 (4.5%)", "2.1% to 9.5%"),
])
figure(HERE / "fig-detection.png", "Fig. 3. Share of 133 test sequences alarmed against time since first visible smoke", 3.0)
sub("D. False Alarms")
bp("Table V and Fig. 4 compare the filter with a detector that alarms on any detection of at least the same confidence and with the same 30-minute merging. Over 240.8 h of non-fire footage, the filter reduced false alarms from 60 to 13, from 0.249 to 0.054 per camera-hour, a reduction of 78%. That is about 1.3 per camera per day if the rate held around the clock. Six of the seven alarms on non-fire clips came from clear or glare footage.")
table("TABLE V. False Alarms per Camera-Hour on Test Footage", [
    ("Footage", "Detector only", "With filter (95% interval)"),
    ("Fog, low cloud (32.8 h)", "0.183", "0.030 (0.000 to 0.170)"),
    ("Cloud (53.7 h)", "0.223", "0.000 (0.000 to 0.069)"),
    ("Clear, glare (68.2 h)", "0.308", "0.088 (0.032 to 0.191)"),
    ("Before ignition (86.1 h)", "0.244", "0.070 (0.025 to 0.152)"),
    ("All (240.8 h)", "0.249", "0.054 (0.029 to 0.092)"),
])
figure(HERE / "fig-falsealarms.png", "Fig. 4. False alarms with and without the temporal filter", 3.1)
sub("E. Processing Time and System Test")
bp("Detection took 24.4 ms per frame at the median and 36.7 ms at the 95th percentile over 500 test frames, excluding video decoding. For a system test, one fire sequence and three non-fire clips were drawn at random before their results were known. In the console the three non-fire clips raised no alarm, and the fire sequence was missed: its highest confidence after ignition was 0.48, below the threshold of 0.5. That sequence is one of the two test sequences with irregular frame order described in Section VI. A second fire sequence, chosen from those known to alarm, raised its alarm 9 minutes after first visible smoke with mean confidence 0.62, in agreement with the evaluation.")

section("Discussion and Limitations")
bp("The time rules clearly suppress false alarms, but the conservative settings also cost detections, and a detector trained briefly on other camera networks transfers only partly to this one. The result is a working prototype, not a system ready to protect land.")
bp("Training lasted 30 minutes although 60 epochs were planned, and the planned HPWREN non-fire training images were not used. Non-fire clips cover August to November 2026 only, so the main fog season is missing, and they are the alphabetically first part of the test clips. No haze, dust or night footage was evaluated, and the AI tags were not independently rechecked. FIgLib has no boxes, so an alarm from an unrelated object after ignition counts as a detection. Two test sequences and one validation sequence contain roughly twice the usual frames with repeated offsets; without the two test sequences the result is 62 of 131 detected. One further test sequence could not be downloaded. RTSP cameras, the webcam path and long continuous runs were not tested with the trained model.")

section("Conclusion and Future Work")
bp("Watchtower combines a one-class smoke detector with simple time rules and measures it on unseen cameras and sites. The rules cut false alarms by 78% on 240.8 h of footage. The system alarmed on 46.6% of 133 test fires with a median delay of 9.0 minutes, which is not enough for operational use. Next steps are longer training at higher resolution, non-fire training images from the target network, tagging of the remaining clips including haze and dust, and a trial on live cameras.")

para("refhead", "References")
REFS = [
    "P. Jain, S. C. P. Coogan, S. G. Subramanian, M. Crowley, S. Taylor, and M. D. Flannigan, “A review of machine learning applications in wildfire science and management,” Environmental Reviews, vol. 28, no. 4, pp. 478–505, 2020.",
    "HPWREN, “High Performance Wireless Research and Education Network,” University of California San Diego. [Online]. Available: https://www.hpwren.ucsd.edu",
    "S. Kapoor and A. Narayanan, “Leakage and the reproducibility crisis in machine-learning-based science,” Patterns, vol. 4, no. 9, p. 100804, 2023.",
    "P. Barmpoutis, P. Papaioannou, K. Dimitropoulos, and N. Grammalidis, “A review on early forest fire detection systems using optical remote sensing,” Sensors, vol. 20, no. 22, p. 6442, 2020.",
    "K. Muhammad, J. Ahmad, I. Mehmood, S. Rho, and S. W. Baik, “Convolutional neural networks based fire detection in surveillance videos,” IEEE Access, vol. 6, pp. 18174–18183, 2018.",
    "K. Govil, M. L. Welch, J. T. Ball, and C. R. Pennypacker, “Preliminary results from a wildfire detection system using deep learning on remote camera images,” Remote Sensing, vol. 12, no. 1, p. 166, 2020.",
    "A. Dewangan et al., “FIgLib & SmokeyNet: Dataset and deep learning model for real-time wildland fire smoke detection,” Remote Sensing, vol. 14, no. 4, p. 1007, 2022.",
    "J. Redmon, S. Divvala, R. Girshick, and A. Farhadi, “You only look once: Unified, real-time object detection,” in Proc. IEEE Conf. Computer Vision and Pattern Recognition (CVPR), 2016, pp. 779–788.",
    "G. Jocher and J. Qiu, “Ultralytics YOLO11,” version 11.0.0, 2024. [Online]. Available: https://github.com/ultralytics/ultralytics",
    "T.-Y. Lin et al., “Microsoft COCO: Common objects in context,” in Proc. European Conf. Computer Vision (ECCV), 2014, pp. 740–755.",
    "A. Bewley, Z. Ge, L. Ott, F. Ramos, and B. Upcroft, “Simple online and realtime tracking,” in Proc. IEEE Int. Conf. Image Processing (ICIP), 2016, pp. 3464–3468.",
    "Y. Zhang et al., “ByteTrack: Multi-object tracking by associating every detection box,” in Proc. European Conf. Computer Vision (ECCV), 2022.",
    "Pyronear, “pyro-sdis dataset,” Hugging Face. [Online]. Available: https://huggingface.co/datasets/pyronear/pyro-sdis",
    "HPWREN, “HPWREN camera image archive,” University of California San Diego. [Online]. Available: https://cdn.hpwren.ucsd.edu",
    "E. B. Wilson, “Probable inference, the law of succession, and statistical inference,” Journal of the American Statistical Association, vol. 22, no. 158, pp. 209–212, 1927.",
    "F. Garwood, “Fiducial limits for the Poisson distribution,” Biometrika, vol. 28, no. 3/4, pp. 437–442, 1936.",
]

for i, r in enumerate(REFS, 1):
    para("ref", f"[{i}] {r}")

# ---- tables fit the column (template tables are wider than it) -----------------------------------
for tb in body.findall(f"{W}tbl"):
    g = tb.find(f"{W}tblGrid").findall(f"{W}gridCol")
    f = [.34, .33, .33] if len(g) == 3 else [1 / len(g)] * len(g)
    for x in tb.xpath("./w:tblPr/w:tblInd | ./w:tblPr/w:tblpPr | ./w:tblPr/w:tblW"):
        x.getparent().remove(x)
    st = tb.find(f"{W}tblPr").find(f"{W}tblStyle")
    tw = tb.makeelement(f"{W}tblW", {f"{W}w": "4780", f"{W}type": "dxa"})
    st.addnext(tw) if st is not None else tb.find(f"{W}tblPr").insert(0, tw)
    for c, q in zip(g, f):
        c.set(f"{W}w", str(int(4780 * q)))
    for tr in tb.findall(f"{W}tr"):
        for tc, q in zip(tr.findall(f"{W}tc"), f):
            w = tc.find(f"{W}tcPr/{W}tcW")
            if w is not None:
                w.set(f"{W}w", str(int(4780 * q))); w.set(f"{W}type", "dxa")

# ---- match the reference IEEE paper (ICCCNT 2023): A4, bold title, centred headings, plain captions -----------
for sec in d.sections:
    sec.page_width, sec.page_height = docx.shared.Mm(210), docx.shared.Mm(297)
    sec.top_margin, sec.bottom_margin = docx.shared.Mm(19), docx.shared.Mm(25)
    sec.left_margin = sec.right_margin = docx.shared.Mm(15.5)
for r in d.paragraphs[0].runs:
    r.bold = True
CENTER = docx.enum.text.WD_ALIGN_PARAGRAPH.CENTER
num_ids = set()
for p in d.paragraphs:
    t = p.text
    if p._p.xpath("./w:pPr/w:numPr") and p.style.name == "List Paragraph":  # I., II. section headings
        p.alignment = CENTER
        p.paragraph_format.left_indent = p.paragraph_format.first_line_indent = 0
        num_ids.add(p._p.xpath("./w:pPr/w:numPr/w:numId/@w:val")[0])
    elif t.startswith("TABLE "):
        p.alignment = CENTER
        for r in p.runs:
            r.italic, r.font.small_caps, r.font.size = False, True, docx.shared.Pt(8)
    elif t.startswith("Fig. ") and p.alignment == CENTER:
        for r in p.runs:
            r.italic, r.font.size = False, docx.shared.Pt(8)
# a single space after "I." instead of a tab, so the centred heading reads "I. INTRODUCTION"
numbering = d.part.numbering_part.element
for nid in num_ids:
    aid = numbering.xpath(f"./w:num[@w:numId='{nid}']/w:abstractNumId/@w:val")[0]
    lvl = numbering.xpath(f"./w:abstractNum[@w:abstractNumId='{aid}']/w:lvl[@w:ilvl='0']")[0]
    for x in lvl.findall(f"{W}suff"):
        lvl.remove(x)
    lvl.find(f"{W}lvlText").addnext(lvl.makeelement(f"{W}suff", {f"{W}val": "space"}))

d.save(OUT)
print("wrote", OUT)
