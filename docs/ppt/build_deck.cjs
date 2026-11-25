// Builds docs/ppt/Watchtower.pptx. Run from docs/ppt:
//   NODE_PATH=<folder with pptxgenjs> PPTX_SKILL=<pptx skill dir> node build_deck.cjs
const pptxgen = require("pptxgenjs");
const path = require("path");
const { applyTheme } = require(process.env.PPTX_SKILL + "/scripts/apply_theme.js");
const M = require("../../runs/eval/metrics.json");
const FA = M.false_alarms_per_hour, SEQ = M.figlib_sequence_level;

const THEME = {
  name: "Watchtower", headFontFace: "Cambria", bodyFontFace: "Calibri",
  colors: { dk1: "17211B", lt1: "FFFFFF", dk2: "24382C", lt2: "EDF2EE", accent1: "C4561E", accent2: "2F6B4A",
    accent3: "B3261E", accent4: "A9B4AD", accent5: "566259", accent6: "F3B27A", hlink: "2F6B4A", folHlink: "566259" },
};
const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE";
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
pres.title = "Watchtower";
const C = pres.SchemeColor;
const img = (f) => path.join(__dirname, "img", f);

pres.defineSlideMaster({ title: "Dark", background: { color: C.text2 }, objects: [
  { placeholder: { options: { name: "title", type: "title", x: 0.8, y: 2.0, w: 11.7, h: 1.4, fontSize: 54, bold: true, color: C.background1, valign: "middle", align: "left" }, text: "" } },
  { placeholder: { options: { name: "body", type: "body", x: 0.8, y: 3.5, w: 11.7, h: 2.0, fontSize: 22, color: C.accent6, valign: "top" }, text: "" } } ] });
pres.defineSlideMaster({ title: "Content", background: { color: C.background1 }, objects: [
  { placeholder: { options: { name: "title", type: "title", x: 0.6, y: 0.35, w: 12.1, h: 0.9, fontSize: 36, bold: true, color: C.text1, valign: "middle", align: "left", margin: 0 }, text: "" } },
  { text: { text: "Watchtower · wildfire smoke detection", options: { x: 0.6, y: 7.0, w: 6, h: 0.3, fontSize: 10, color: C.accent5, margin: 0 } } } ],
  slideNumber: { x: 12.1, y: 7.0, w: 0.6, h: 0.3, fontSize: 10, color: C.accent5, align: "right" } });

const T = (s, t, o) => s.addText(t, { isTextBox: true, margin: 0, fontSize: 16, color: C.text1, valign: "top", ...o });
const card = (s, x, y, w, h, n) => s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, rectRadius: 0.12, fill: { color: C.background2 }, line: { color: C.background2 }, objectName: n });
const num = (s, n, x, y) => {
  s.addShape(pres.shapes.OVAL, { x, y, w: 0.5, h: 0.5, fill: { color: C.accent1 }, line: { color: C.accent1 }, objectName: "num" + n });
  T(s, String(n), { x, y, w: 0.5, h: 0.5, bold: true, color: C.background1, align: "center", valign: "middle" });
};
const steps = (s, items, x, y, w, gap) => items.forEach(([h, b], i) => {
  num(s, i + 1, x, y + i * gap);
  T(s, h, { x: x + 0.7, y: y + i * gap - 0.02, w, h: 0.38, fontSize: 18, bold: true });
  T(s, b, { x: x + 0.7, y: y + i * gap + 0.38, w, h: gap - 0.45, fontSize: 15, color: C.accent5 });
});
const content = (t, sec) => { const s = pres.addSlide({ masterName: "Content", sectionTitle: sec }); s.addText(t, { placeholder: "title" }); return s; };
const cap = (s, t, x, y, w) => T(s, t, { x, y, w, h: 0.4, fontSize: 12, color: C.accent5, italic: true });
const stat = (s, v, l, x, y, w) => { card(s, x, y, w, 2.0, "stat " + v); T(s, v, { x: x + 0.2, y: y + 0.2, w: w - 0.4, h: 0.85, fontSize: 44, bold: true, color: C.accent1 }); T(s, l, { x: x + 0.2, y: y + 1.1, w: w - 0.4, h: 0.8, fontSize: 15, color: C.accent5 }); };
const axis = { catAxisLabelFontFace: "+mn-lt", valAxisLabelFontFace: "+mn-lt", catAxisLabelFontSize: 14, valAxisLabelFontSize: 12, catAxisLabelColor: C.accent5, valAxisLabelColor: C.accent5,
  dataLabelFontFace: "+mn-lt", dataLabelFontSize: 12, dataLabelColor: C.text1, showValue: true, valGridLine: { color: "E3E8E4", size: 0.5 }, catGridLine: { style: "none" } };

// 1
pres.addSection({ title: "What it is" });
let s = pres.addSlide({ masterName: "Dark", sectionTitle: "What it is" });
s.addText("Watchtower", { placeholder: "title" });
s.addText("Spotting wildfire smoke from fixed cameras, without crying wolf\nIshaan Sharma · Lovely Professional University", { placeholder: "body" });
s.addNotes("Watchtower watches a fixed outdoor camera, looks for wildfire smoke and raises an alarm only when the smoke persists.");
// 2
s = content("Smoke is easy to miss and easy to confuse", "What it is");
s.addImage({ path: img("alarm.jpg"), x: 0.6, y: 1.5, w: 6.6, h: 4.95, altText: "Mountain camera view with a tiny smoke plume marked by a red box" });
cap(s, "Real test frame (HPWREN). The red box is the smoke, 9 minutes after it was first visible", 0.6, 6.52, 6.6);
steps(s, [["First smoke is tiny", "A few dozen pixels on the horizon"], ["Many look-alikes", "Fog, low cloud, dust and sun glare"], ["Nobody can watch it all", "One person cannot follow hundreds of feeds"], ["False alarms kill trust", "Operators ignore a system that cries wolf"]], 7.7, 1.7, 4.3, 1.2);
s.addNotes("Our own output on a real HPWREN sequence. Point at the red box: that is all the detector has to work with.");
// 3
s = content("Two ideas: find smoke, then wait for proof", "What it is");
[["1. Find", "A neural network (YOLO11s) draws a box around anything that looks like smoke in each frame.", "Fast, but sometimes fooled"],
 ["2. Wait for proof", "A tracker follows each box over time. Only smoke that stays, in one place, raises an alarm.", "Patient, so false alarms drop"]].forEach(([h, b, f], i) => {
  const x = 0.6 + i * 6.2; card(s, x, 1.7, 5.9, 3.4, "idea" + i);
  T(s, h, { x: x + 0.4, y: 2.0, w: 5.1, h: 0.6, fontSize: 26, bold: true, color: C.accent1 });
  T(s, b, { x: x + 0.4, y: 2.8, w: 5.1, h: 1.3, fontSize: 18 });
  T(s, f, { x: x + 0.4, y: 4.3, w: 5.1, h: 0.4, fontSize: 16, bold: true, color: C.accent2 }); });
T(s, "Result on unseen cameras: 78% fewer false alarms than the detector on its own", { x: 0.6, y: 5.6, w: 12.1, h: 0.5, fontSize: 20, bold: true });
s.addNotes("The detector works per frame. The temporal filter adds memory. 60 false alarms became 13 over 240.8 hours.");
// 4
pres.addSection({ title: "How it works" });
s = content("From camera frame to alarm", "How it works");
[["Video", "RTSP or HTTP stream, webcam or file"], ["Detect", "YOLO11s, one class: smoke, 1024 px"], ["Track", "Link boxes that overlap over time"], ["Decide", "Age, persistence, size and drift rules"], ["Alert", "Banner, sound, snapshot and log"]].forEach(([h, b], i) => {
  const x = 0.6 + i * 2.5; card(s, x, 2.0, 2.1, 2.8, "step" + i); num(s, i + 1, x + 0.8, 2.25);
  T(s, h, { x: x + 0.15, y: 3.0, w: 1.8, h: 0.4, fontSize: 20, bold: true, align: "center" });
  T(s, b, { x: x + 0.15, y: 3.5, w: 1.8, h: 1.2, fontSize: 15, color: C.accent5, align: "center" });
  if (i < 4) s.addShape(pres.shapes.LINE, { x: x + 2.14, y: 3.4, w: 0.32, h: 0, line: { color: C.accent5, width: 2, endArrowType: "triangle" }, objectName: "arrow" + i }); });
T(s, "Detection takes 24 ms per frame on a laptop RTX 4060, about 41 frames per second before video decoding", { x: 0.6, y: 5.4, w: 12.1, h: 0.5, fontSize: 18, bold: true, color: C.accent2 });
s.addNotes("Median 24.4 ms, 95th percentile 36.7 ms, over 500 test frames. Built with Python, PyTorch, Ultralytics, OpenCV and FastAPI.");
// 5
s = content("An alarm must pass every check", "How it works");
const hd = (t) => ({ text: t, options: { bold: true, color: C.background1, fill: { color: C.text2 } } });
s.addTable([[hd("Check"), hd("Setting"), hd("Why")],
  ["Confident", "At least 0.5", "Drops weak guesses"], ["Old enough", "Seen for 3 minutes or more", "Drops one-frame mistakes"],
  ["Persistent", "In 67% of frames, at least 3 hits", "Drops flicker and glare"], ["Not too big", "At most 25% of the frame", "Drops fog and cloud banks"],
  ["Stays put", "Drift up to 5% of width per minute", "Drops moving clouds"], ["Not a repeat", "30-minute merge", "One event, one alarm"]],
  { x: 0.6, y: 1.6, w: 12.1, colW: [2.8, 4.9, 4.4], fontSize: 18, color: C.text1, border: { type: "solid", pt: 0.5, color: "D3DAD5" }, rowH: 0.6, margin: 0.1, valign: "middle" });
T(s, "Chosen by replaying 324 combinations on validation data only", { x: 0.6, y: 6.2, w: 12.1, h: 0.4, fontSize: 18, bold: true, color: C.accent2 });
s.addNotes("The target was at most 0.05 false alarms per hour on validation. No combination reached it, so the lowest rate, 0.09, was used as planned in advance.");
// 6
s = content("The operator console", "How it works");
s.addImage({ path: img("console.png"), x: 0.6, y: 1.45, w: 8.3, h: 5.11, altText: "Console showing one fire alarm and three quiet non-fire clips" });
cap(s, "Real run. Fire clip chosen because it alarms; other three drawn at random", 0.6, 6.6, 8.3);
steps(s, [["Green", "Raw detections"], ["Orange", "Being tracked"], ["Red", "Alarm raised"], ["Event log", "Time, confidence, snapshot"]], 9.3, 1.7, 2.7, 1.15);
s.addNotes("Fog, low cloud and glare clips stay quiet. The randomly drawn fire clip was missed, and the paper says so.");
// 7
pres.addSection({ title: "Results" });
s = content("Tested on cameras it had never seen", "Results");
s.addTable([[hd("Data"), hd("Training"), hd("Validation"), hd("Test")],
  ["Labelled smoke images (pyro-sdis)", "8,270", "2,078", "1,942"], ["Cameras", "142", "42", "29"], ["Fire sequences (FIgLib)", "none", "86", "133"], ["Non-fire clips (HPWREN)", "none", "none", "52 (154.7 h)"]],
  { x: 0.6, y: 1.6, w: 12.1, colW: [5.2, 2.3, 2.3, 2.3], fontSize: 18, color: C.text1, border: { type: "solid", pt: 0.5, color: "D3DAD5" }, rowH: 0.6, margin: 0.1, valign: "middle" });
steps(s, [["Split by camera and site, never at random", "No camera or site appears in two splits"], ["Near-duplicate check", "88 look-alike images removed from training and validation; 0 pairs left"]], 0.6, 5.0, 11, 0.95);
s.addNotes("The test set was run once, after parameters were fixed. Sources: Pyronear pyro-sdis, HPWREN FIgLib and camera archive.");
// 8
s = content("The filter cut false alarms by 78%", "Results");
const g = FA.by_tag_group, rows = [["Fog, low cloud", g["fog+low_cloud"]], ["Cloud", g.cloud], ["Clear, glare", g.other], ["Before ignition", FA.figlib_preignition], ["All", FA.overall_pooled]];
s.addChart(pres.charts.BAR, [{ name: "Detector only", labels: rows.map((r) => r[0]), values: rows.map((r) => r[1].no_temporal_filter.per_h) }, { name: "With temporal filter", labels: rows.map((r) => r[0]), values: rows.map((r) => r[1].filtered.per_h) }],
  { x: 0.6, y: 1.45, w: 8.3, h: 5.2, barDir: "col", barGapWidthPct: 60, chartColors: [C.accent4, C.accent1], dataLabelFormatCode: "0.00", dataLabelPosition: "outEnd", ...axis, valAxisLabelFormatCode: "0.00", showLegend: true, legendPos: "t", legendFontFace: "+mn-lt", legendFontSize: 14, showTitle: true, title: "False alarms per camera-hour", titleFontFace: "+mn-lt", titleFontSize: 14, titleColor: C.accent5 });
stat(s, "60 → 13", "false alarms in 240.8 h of footage", 9.3, 1.7, 3.4);
stat(s, "0.054 / h", "with filter (95% interval 0.029 to 0.092)", 9.3, 4.1, 3.4);
s.addNotes("Both bars use the same confidence threshold and the same 30-minute merging. About 1.3 false alarms per camera per day if that rate held around the clock.");
// 9
s = content("It catches under half of the fires so far", "Results");
s.addChart(pres.charts.BAR, [{ name: "Detected", labels: ["Within 10 min", "Within 20 min", "Any time (40 min)"], values: [SEQ.detected_le_10min.rate, SEQ.detected_le_20min.rate, SEQ.detected_any.rate] }],
  { x: 0.6, y: 1.45, w: 7.6, h: 5.2, barDir: "col", barGapWidthPct: 70, chartColors: [THEME.colors.accent2], dataLabelFormatCode: "0%", dataLabelPosition: "outEnd", ...axis, valAxisMinVal: 0, valAxisMaxVal: 1, valAxisLabelFormatCode: "0%", showLegend: false, showTitle: true, title: "Share of 133 test fires that raised an alarm", titleFontFace: "+mn-lt", titleFontSize: 14, titleColor: C.accent5 });
stat(s, "9.0 min", "median delay after first visible smoke, when it alarms", 8.7, 1.7, 4.0);
stat(s, "0.679", "mAP50 of the detector on 1,942 unseen images", 8.7, 4.1, 4.0);
s.addNotes("62 of 133, 95% interval 38% to 55%. Cautious settings trade detections for fewer false alarms, and the detector was trained on a different camera network.");
// 10
s = content("What holds it back, and what comes next", "Results");
[["Limits today", ["30-minute training (10 epochs of a planned 60)", "Trained on other cameras than it is tested on", "No haze, dust or night footage tested", "Test weather tags made by an AI, not rechecked", "No live camera or long run tested"]],
 ["Next steps", ["Train longer at higher resolution", "Add fog and cloud frames from the target cameras", "Tag the remaining clips, add haze and dust", "Retune for more detections", "Trial on a live camera"]]].forEach(([h, b], i) => {
  const x = 0.6 + i * 6.2; card(s, x, 1.6, 5.9, 4.9, h);
  T(s, h, { x: x + 0.4, y: 1.9, w: 5.1, h: 0.5, fontSize: 24, bold: true, color: i ? C.accent2 : C.accent1 });
  s.addText(b.map((t, k) => ({ text: t, options: { bullet: { indent: 18 }, breakLine: k < b.length - 1 } })), { isTextBox: true, x: x + 0.4, y: 2.6, w: 5.1, h: 3.6, fontSize: 18, color: C.text1, paraSpaceAfter: 10, valign: "top", margin: 0 }); });
s.addNotes("This is a working prototype, not a system ready to protect land.");
// 11
s = pres.addSlide({ masterName: "Dark", sectionTitle: "Results" });
s.addText("Patience beats panic", { placeholder: "title" });
s.addText("Waiting for proof removed 78% of false alarms.\nThe next job is catching more fires.\nData: HPWREN (hpwren.ucsd.edu) and Pyronear pyro-sdis", { placeholder: "body" });
s.addNotes("Close, then offer the live demo at http://127.0.0.1:8010.");

(async () => { await pres.writeFile({ fileName: path.join(__dirname, "Watchtower.pptx") }); await applyTheme(path.join(__dirname, "Watchtower.pptx"), THEME); console.log("ok"); })();
