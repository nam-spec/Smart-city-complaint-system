"""Run the unchanged UrbanPulse image pipeline on one folder (TEST_FOLDER), tagging outputs with TEST_TAG.
For every photo: CLIP zero-shot category (all class probabilities), trained AI-image probe score,
and the full forensic authenticity check (no complaint location given -> GPS check is tested separately).
Nothing is trained or tuned here. Output: camera_results.csv, camera_embeddings.npz
Run:  python -u paper_experiments/camera_photos/run_camera_photos.py   (from the ml folder)
Photos: folder in CAMERA_PHOTOS (default C:/handclicked photos)."""
import os, sys, json, time, csv
import numpy as np
ML = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ML)
import clip_verifier as cv
from fake_detector import analyze_authenticity
D = os.environ.get("TEST_FOLDER", "C:/Extra AI images")
TAG = os.environ.get("TEST_TAG", "new_ai")
OUT = os.path.dirname(os.path.abspath(__file__))
import hashlib
files, seen = [], set()
LIST = os.environ.get("TEST_LIST")
only = None
if LIST:
    import csv as _c
    only = {r["file"] for r in _c.DictReader(open(LIST, encoding="utf-8"))}
for f in sorted(os.listdir(D)):
    if not f.lower().endswith((".jpg", ".jpeg", ".png", ".webp")): continue
    if only is not None and f not in only: continue
    h = hashlib.md5(open(os.path.join(D, f), "rb").read()).hexdigest()
    if h in seen: print("skip exact duplicate:", f); continue
    seen.add(h); files.append(f)
print("photos:", len(files), "from", D, flush=True)
assert cv.is_available(), "CLIP model not available"
rows, embs, t0 = [], [], time.time()
for i, f in enumerate(files):
    p = os.path.join(D, f); r = {"file": f}
    try:
        img = cv._load_image(p)
        c = cv.classify_image(img); e = c.pop("_embedding"); embs.append(e)
        r.update(clip_category=c["category"], clip_conf=c["confidence"], non_civic=c["non_civic_probability"],
                 clip_top3=json.dumps(c["top_predictions"]), clip_probs=json.dumps({k: round(v, 5) for k, v in c["probabilities"].items()}))
        ai_p, thr = cv.ai_probe_probability(img)
        r.update(ai_probe_p=round(ai_p, 4) if ai_p is not None else "", ai_probe_thr=thr if thr is not None else "")
        a = analyze_authenticity(p, ai_probe=(ai_p, thr) if ai_p is not None else None)
        r.update(risk=a["risk_score"], verdict=a["verdict"], signals="|".join(s["code"] for s in a["signals"]),
                 signal_detail=json.dumps(a["signals"]), make=a["exif"].get("make", ""), model=a["exif"].get("model", ""),
                 gps=json.dumps(a["exif"].get("gps", "")), width=a["width"], height=a["height"])
    except Exception as ex:
        r["error"] = repr(ex)[:300]; embs.append(np.zeros(512, dtype=np.float32))
    rows.append(r)
    if (i + 1) % 10 == 0 or i + 1 == len(files):
        print(f"  {i + 1}/{len(files)}  ({time.time() - t0:.0f}s)", flush=True)
keys = ["file", "clip_category", "clip_conf", "non_civic", "clip_top3", "clip_probs", "ai_probe_p", "ai_probe_thr",
        "risk", "verdict", "signals", "signal_detail", "make", "model", "gps", "width", "height", "error"]
with open(os.path.join(OUT, f"{TAG}_results.csv"), "w", newline="", encoding="utf-8") as fh:
    w = csv.DictWriter(fh, fieldnames=keys); w.writeheader(); [w.writerow(r) for r in rows]
np.savez(os.path.join(OUT, f"{TAG}_embeddings.npz"), files=np.array(files), emb=np.vstack(embs))
from collections import Counter
print("verdicts:", Counter(r.get("verdict") for r in rows))
print("signals:", Counter(s for r in rows for s in (r.get("signals") or "").split("|") if s))
print("errors:", sum("error" in r for r in rows))
print("FOLDER TEST DONE")
