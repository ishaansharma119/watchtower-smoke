import csv, json, os, datetime, collections
T = {
"ch-s-mobo-c_20261016_Q4":("cloud","thin cirrus/altocumulus wisps over clear sky"),
"dwpgm-n-mobo-c_20260917_Q2":("night","dark pre-dawn; overcast deck with sunrise glow on horizon; last frame twilight"),
"dwpgm-s-mobo-c_20260901_Q2":("night","dark 10/12 frames; marine-layer low cloud over coastal lights visible; dawn at end"),
"dwpgm-w-mobo-c_20260901_Q6":("glare","clear sky, sun in frame/lens glare; tower in view"),
"dwpgm-w-mobo-c_20260902_Q6":("glare","clear sky, sun in frame/lens glare; tower in view"),
"dwpgm-w-mobo-c_20260927_Q6":("cloud","broken cumulus/altocumulus; some glare"),
"dwpgm-w-mobo-c_20261015_Q5":("clear","clear blue sky, slight horizon brightening; no cloud"),
"dwpgm-w-mobo-c_20261017_Q6":("cloud","broken cloud, sunset glare in last frames"),
"dwpgm-w-mobo-c_20261113_Q3":("cloud","stormy broken/overcast cloud, rainbow at 06:49, grey rain-shaft-like curtains over valley, low cloud/fog engulfs camera last 2 frames; could also be rain or low_cloud (unsure dominant)"),
"hp-e-mobo-c_20261002_Q6":("clear","clear sky, shadows lengthening to dusk"),
"hp-e-mobo-c_20261011_Q4":("fog","camera inside dense fog/cloud nearly all frames, brief break at 10:21"),
"hp-e-mobo-c_20261014_Q6":("clear","clear sky, dusk glow at end"),
"hp-n-mobo-c_20261013_Q5":("clear","clear sky; thin distant low cloud/haze band on far horizon"),
"hp-s-mobo-c_20261001_Q4":("clear","clear sky"),
"hp-w-mobo-c_20260910_Q6":("glare","strong sun glare late frames; some cumulus early"),
"hp-w-mobo-c_20260924_Q6":("cloud","cumulus clouds throughout, sun glare from 16:38; mixed cloud/glare"),
"marconi-n-mobo-c_20261114_Q3":("low_cloud","low cloud/fog sweeping over ridge 06:33-07:05, then low overcast stratus; fog+low_cloud"),
"marconi-w-mobo-c_20260826_Q2":("night","night with moon/moonset and city glow; dawn last 2 frames"),
"marconi-w-mobo-c_20260826_Q6":("glare","hazy bright sky with sun glare; thin cirrus"),
"marconi-w-mobo-c_20260924_Q2":("night","night with moon; low cloud sea in valley; twilight at end"),
"marconi-w-mobo-c_20261010_Q3":("cloud","overcast altostratus after dark first 2 frames"),
"marconi-w-mobo-c_20261018_Q6":("glare","sun glare then sunset; scattered small clouds"),
"marconi-w-mobo-c_20261103_Q2":("night","night city glow; dawn pink sky last 3 frames"),
"marion-n-mobo-c_20261031_Q4":("cloud","altocumulus/cirrostratus layers, partly blue"),
"mp-n-mobo-c_20261008_Q4":("clear","clear sky, few small cumulus late; slight distant haze"),
"mp-n-mobo-c_20261105_Q4":("clear","clear sky, few small clouds on horizon early"),
"mp-n-mobo-m_20261023_Q4":("low_cloud","monochrome cam; hazy fog/low cloud early then breaking to cumulus and valley cloud"),
"mp-n-mobo-m_20261103_Q5":("cloud","monochrome cam; thin cirrus streaks and horizon haze band; nearly clear"),
"pi-e-mobo-c_20261011_Q4":("fog","camera inside uniform dense fog all frames"),
"pi-e-mobo-c_20261104_Q4":("clear","clear sky, sun glare first 2 frames, one small cloud"),
"pi-e-mobo-c_20261113_Q5":("low_cloud","cumulus then low cloud/fog descending and engulfing camera"),
"pi-s-mobo-c_20261020_Q5":("cloud","altocumulus deck, broken"),
"pi-s-mobo-c_20261104_Q6":("clear","mostly clear dusk, thin cirrus early, sun glare right edge, last 2 frames dark; small fog patch in valley last frames"),
"pi-s-mobo-c_20261110_Q5":("clear","clear sky, sun glare in last 3 frames"),
"pi-s-mobo-m_20261021_Q4":("cloud","monochrome cam; cumulus clouds"),
"pi-w-mobo-c_20260825_Q6":("glare","sun in frame, hazy horizon"),
"pi-w-mobo-c_20260828_Q6":("glare","sun in frame, hazy horizon"),
"pi-w-mobo-c_20261011_Q6":("fog","camera inside dense fog all frames"),
"pi-w-mobo-c_20261019_Q6":("glare","sun in frame to sunset, hazy horizon"),
"pi-w-mobo-c_20261027_Q5":("clear","clear sky, sun glare last 2 frames"),
"pi-w-mobo-c_20261116_Q5":("low_cloud","storm clouds, fog on mountain, clearing to cumulus at end"),
"sdsc-e-mobo-c_20260907_Q2":("night","night, city lights/rooftop lit; thin cloud; dawn last 2 frames"),
"starr-n-mobo-c_20260901_Q3":("fog","low valley fog bank lit by sunrise 06:33-07:05 then clear; horizontal layer, no rising column seen (moderate confidence)"),
"starr-n-mobo-m_20261113_Q2":("night","monochrome cam; dark pre-dawn with storm cloud/fog engulfing camera mid-clip; dawn last 2 frames"),
"tdlln-n-mobo-c_20260906_Q3":("cloud","overcast stratocumulus over coast; dusk first frame"),
"tdlln-n-mobo-c_20261113_Q4":("cloud","cumulus clouds, blue sky"),
"tdlln-s-mobo-c_20261023_Q5":("cloud","cumulus then overcast"),
"vo-e-mobo-c_20261027_Q4":("clear","clear sky, sun glare early"),
"vo-e-mobo-m_20261007_Q5":("cloud","monochrome cam; scattered cumulus"),
"vo-e-mobo-m_20261113_Q6":("fog","monochrome cam; in fog, last 2 frames dark (dusk)"),
"vo-n-mobo-c_20261017_Q5":("cloud","broken stratocumulus/altocumulus"),
"vo-w-mobo-c_20260927_Q6":("cloud","layered overcast with gaps, sun breaks"),
"vo-w-mobo-c_20261020_Q6":("cloud","cumulus with sunset glare late"),
"vo-w-mobo-c_20261102_Q4":("clear","clear blue sky"),
"wilson-e-mobo-c_20261023_Q3":("low_cloud","dawn; marine cloud sea in valley, white billowing upslope cloud rising from valley last 4 frames; consistent with cloud (white, merges with cloud sea), not smoke, but worth second look"),
"wilson-e-mobo-c_20261105_Q2":("night","night with moon, cirrus lit by city glow; twilight last 3 frames"),
"wilson-s-mobo-c_20261021_Q5":("cloud","stormy overcast with low cloud patches in valley; haze/drizzle at end"),
"wilson-w-mobo-c_20260829_Q6":("glare","hazy layered horizon with sun glare"),
"wilson-w-mobo-c_20261012_Q4":("fog","camera inside dense fog all frames"),
"wilson-w-mobo-c_20261016_Q2":("night","night, city lights"),
"wilson-w-mobo-c_20261023_Q2":("night","night with moon; first 4 frames inside fog, then clearing to city lights"),
"wilson-w-mobo-c_20261026_Q6":("glare","sun glare to sunset, clear"),
}
sp = json.load(open("data/splits.json"))["sites"]
site2split = {s:k for k,v in sp.items() for s in v}
F = "clip_id url site cam date q split tag notes labeler labeled_at".split()
p = "data/distractors.csv"
rows = list(csv.DictReader(open(p, newline="", encoding="utf-8"))) if os.path.exists(p) else []
have = {r["clip_id"] for r in rows}
now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
sheets = sorted(f[:-4] for f in os.listdir("data/raw/sheets") if f.endswith(".jpg"))
miss = [c for c in sheets if c not in T and c not in have]
assert not [c for c in T if c not in sheets], "tag for missing sheet"
for c in sheets:
    if c in have or c not in T: continue
    cam, d, q = c.rsplit("_", 2)
    site = cam.split("-")[0]
    rows.append(dict(clip_id=c, url=f"https://cdn.hpwren.ucsd.edu/hpwren-cameras/{cam}/{d[:4]}/{d}/{q}.mp4",
      site=site, cam=cam, date=d, q=q[1:], split=site2split[site], tag=T[c][0], notes=T[c][1],
      labeler="claude-sonnet-5-5 (AI visual tag)", labeled_at=now))
with open(p, "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, F); w.writeheader(); w.writerows(rows)
print("untagged sheets:", miss)
cnt = collections.Counter((r["split"], r["tag"]) for r in rows)
for k in sorted(cnt): print(k, cnt[k])
print(len(rows))
