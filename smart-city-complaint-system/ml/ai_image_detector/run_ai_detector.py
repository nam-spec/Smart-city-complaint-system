"""AI-generated image detector for UrbanPulse (fix #4), CLIP linear probe (UnivFD-style, Ojha et al. CVPR 2023).

Run from the ml folder on the machine that runs app.py (needs torch + transformers, like clip_verifier.py):
    python ai_image_detector/run_ai_detector.py              # all real images
    python ai_image_detector/run_ai_detector.py --max-real 1500   # faster: sample 1500 real images
    python ai_image_detector/run_ai_detector.py --images "C:/Users/Suraj/Downloads/images"   # images elsewhere

Expected folders (under ml/data/new_eval/images/, or the folder given with --images):
    ai/<tool name>/...     AI-generated civic photos, saved exactly as downloaded (one folder per generator)
    ai_stripped/...        AI photos sent through WhatsApp / screenshotted (metadata removed)
    real/qr4change/...     QR4Change Pune civic photos (any sub-folders)
    real/own/...           your own unedited phone photos (optional)

What it does
  1. Every image is also "laundered" (longest side <= 1280 px, re-saved as JPEG quality 75, metadata dropped), the
     same thing WhatsApp does. The probe is trained and tested on laundered images of BOTH classes, so it cannot
     cheat by noticing PNG vs JPEG or hidden tags.
  2. Features = the CLIP ViT-B/32 image embedding the app already computes. Classifier = logistic regression.
  3. Tests:  (A) leave-one-generator-out: train without one tool, test on that tool (generalisation to an unseen
             generator);  (B) stripped set: images whose metadata was really removed by WhatsApp (their originals
             are excluded from training using perceptual hashes).
  4. Baselines on the same test images: metadata/forensic gate (fake_detector), CLIP zero-shot "AI render" rule
     (the current AI_VISUAL signal), and the gate with the probe added.
  5. Writes ai_image_detector/results/{features.npz, ai_detector_results.csv, summary.md} and model/ai_probe.json.
"""
import argparse
import io
import json
import os
import random
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ML = os.path.dirname(HERE)
sys.path.insert(0, ML)
# Images live outside the Git repo (about 6 GB). Set URBANPULSE_IMAGES to override.
IMG_ROOT = os.environ.get("URBANPULSE_IMAGES") or next(
    (p for p in ("C:/images of Major project/urbanpulse_images", os.path.join(ML, "data", "new_eval", "images")) if os.path.isdir(p)),
    "C:/images of Major project/urbanpulse_images")
OUT = os.path.join(HERE, "results")
EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
TARGET_FPR = 0.02          # threshold chosen so ~2% of genuine (training) photos are flagged


def list_from_manifest(path):
    """CSV with columns path,kind,group (path relative to IMG_ROOT; kind = ai | ai_stripped | real)."""
    import csv
    items = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            p = os.path.join(IMG_ROOT, *r["path"].split("/"))
            if os.path.isfile(p):
                items.append({"path": p, "kind": r["kind"], "group": r["group"], "label": 0 if r["kind"] == "real" else 1})
            else:
                print("  missing:", r["path"])
    return items


def list_images():
    items = []
    for kind in ("ai", "ai_stripped", "real"):
        base = os.path.join(IMG_ROOT, kind)
        if not os.path.isdir(base):
            continue
        for root, _, files in os.walk(base):
            for f in files:
                if os.path.splitext(f)[1].lower() in EXTS:
                    rel = os.path.relpath(root, base).split(os.sep)
                    group = "stripped" if kind == "ai_stripped" else (rel[0] if rel[0] != "." else kind)
                    items.append({"path": os.path.join(root, f), "kind": kind, "group": group,
                                  "label": 0 if kind == "real" else 1})
    return items


def launder(img):
    from PIL import Image
    im = img.convert("RGB")
    s = 1280 / max(im.size)
    if s < 1:
        im = im.resize((round(im.size[0] * s), round(im.size[1] * s)), Image.BICUBIC)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=75)
    buf.seek(0)
    return Image.open(buf).convert("RGB")


def extract(items):
    import torch
    from PIL import Image
    import clip_verifier as cv
    import fake_detector as fd
    model, proc = cv.get_clip_model()
    if model is None:
        sys.exit("CLIP could not be loaded - run this where app.py works.")
    feats_o, feats_l, zs_l, meta_risk, meta_ai, phash, keep = [], [], [], [], [], [], []
    t0 = time.time()
    for i, it in enumerate(items):
        try:
            img = Image.open(it["path"])
            img.load()
            rgb = img.convert("RGB")
            lau = launder(rgb)
            with torch.no_grad():
                e = model.get_image_features(**proc(images=[rgb, lau], return_tensors="pt"))
            e = (e / e.norm(dim=-1, keepdim=True)).numpy()
            fa = fd.analyze_authenticity(it["path"])                       # original file, as uploaded
            feats_o.append(e[0]); feats_l.append(e[1])
            zs_l.append(cv.ai_generated_probability(e[1]))
            meta_risk.append(fa["risk_score"])
            meta_ai.append(any(s["code"] == "AI_METADATA" for s in fa["signals"]))
            phash.append(fa.get("phash") or fd.perceptual_hash(rgb))
            keep.append(it)
        except Exception as ex:                                             # unreadable file: skip, but say so
            print(f"  skipped {it['path']}: {ex}")
        if (i + 1) % 100 == 0:
            print(f"  {i + 1}/{len(items)} images ({time.time() - t0:.0f}s)", flush=True)
    return keep, dict(emb_orig=np.array(feats_o), emb_laun=np.array(feats_l), zs=np.array(zs_l, dtype=float),
                      meta_risk=np.array(meta_risk), meta_ai=np.array(meta_ai), phash=np.array(phash))


def metrics(y, score, thr):
    from sklearn.metrics import roc_auc_score
    pred = score >= thr
    tp = int((pred & (y == 1)).sum()); fp = int((pred & (y == 0)).sum())
    fn = int((~pred & (y == 1)).sum()); tn = int((~pred & (y == 0)).sum())
    P = tp / (tp + fp) if tp + fp else 0.0
    R = tp / (tp + fn) if tp + fn else 0.0
    auc = roc_auc_score(y, score) if len(set(y)) == 2 and len(set(np.round(score, 6))) > 1 else float("nan")
    return dict(precision=round(100 * P, 1), recall=round(100 * R, 1),
                f1=round(100 * (2 * P * R / (P + R) if P + R else 0), 1),
                fpr=round(100 * fp / (fp + tn) if fp + tn else 0, 1), auc=round(auc, 3), tp=tp, fp=fp, fn=fn, tn=tn)


def fit(X, y):
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import cross_val_predict
    clf = LogisticRegression(C=1.0, max_iter=2000, class_weight="balanced")
    oof = cross_val_predict(clf, X, y, cv=5, method="predict_proba")[:, 1]
    thr = float(np.quantile(oof[y == 0], 1 - TARGET_FPR))                # ~2% false flags on genuine photos
    clf.fit(X, y)
    return clf, thr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-real", type=int, default=0)
    ap.add_argument("--images", default=None, help="folder that contains ai/, ai_stripped/ and real/")
    ap.add_argument("--reuse", action="store_true", help="reuse results/features.npz")
    ap.add_argument("--manifest", default=None, help="CSV path,kind,group listing the images to use (paths relative to --images)")
    a = ap.parse_args()
    global IMG_ROOT
    if a.images:
        IMG_ROOT = os.path.abspath(a.images)
    if not os.path.isdir(IMG_ROOT):
        sys.exit(f"Image folder not found: {IMG_ROOT}")
    print("Reading images from", IMG_ROOT)
    os.makedirs(OUT, exist_ok=True)
    import fake_detector as fd

    fpath = os.path.join(OUT, "features.npz")
    if a.reuse and os.path.exists(fpath):
        z = np.load(fpath, allow_pickle=True)
        items = list(z["items"]); F = {k: z[k] for k in z.files if k != "items"}
    else:
        items = list_from_manifest(a.manifest) if a.manifest else list_images()
        real = [i for i in items if i["label"] == 0]
        if a.max_real and len(real) > a.max_real:
            random.Random(0).shuffle(real)
            items = [i for i in items if i["label"] == 1] + real[:a.max_real]
        tools = sorted({i["group"] for i in items if i["kind"] == "ai"})
        print(f"images: {sum(i['label'] == 1 for i in items)} AI ({tools}, stripped: "
              f"{sum(i['kind'] == 'ai_stripped' for i in items)}), {sum(i['label'] == 0 for i in items)} real")
        if not tools or not any(i["label"] == 0 for i in items):
            sys.exit(f"Need AI images in {IMG_ROOT}/ai/<tool>/ and real images in {IMG_ROOT}/real/")
        items, F = extract(items)
        np.savez(fpath, items=np.array(items, dtype=object), **F)

    y = np.array([i["label"] for i in items]); kind = np.array([i["kind"] for i in items])
    group = np.array([i["group"] for i in items]); X = F["emb_laun"]
    rng = np.random.default_rng(0)
    real_idx = np.nonzero(y == 0)[0]
    test_real = np.zeros(len(y), bool)
    for g in np.unique(group[real_idx]):                                  # 30% of each real source held out
        gi = real_idx[group[real_idx] == g]
        test_real[rng.choice(gi, size=max(1, int(0.3 * len(gi))), replace=False)] = True
    train_real = (y == 0) & ~test_real
    # originals of the WhatsApp-stripped images: near-identical perceptual hash -> never in training for test B
    strip = kind == "ai_stripped"
    orig_of_strip = np.zeros(len(y), bool)
    for i in np.nonzero(kind == "ai")[0]:
        for j in np.nonzero(strip)[0]:
            if fd.hamming_hex(str(F["phash"][i]), str(F["phash"][j])) <= 10:
                orig_of_strip[i] = True
                break

    def baselines(test, name, probe, thr):
        yt = y[test]
        gate_before = F["meta_risk"][test]
        zs = np.nan_to_num(F["zs"][test], nan=0.0)
        zs_w = np.where(zs >= 0.7, np.minimum(0.40, (zs - 0.7) / 0.3 * 0.40 + 0.15), 0.0)   # deployed AI_VISUAL rule
        full_before = 1 - (1 - gate_before) * (1 - zs_w)
        probe_w = np.where(probe >= thr, 0.6, 0.0)
        full_after = 1 - (1 - full_before) * (1 - probe_w)
        rows = []
        for meth, s, t in [("metadata/forensic gate (fake_detector)", gate_before, 0.30),
                           ("CLIP zero-shot 'AI render' (current AI_VISUAL)", zs, 0.70),
                           ("current full gate (forensic + zero-shot)", full_before, 0.30),
                           ("CLIP linear probe (new)", probe, thr),
                           ("full gate + probe (proposed)", full_after, 0.30)]:
            rows.append({"test": name, "method": meth, "n_ai": int(yt.sum()), "n_real": int((yt == 0).sum()), **metrics(yt, s, t)})
        return rows

    results = []
    tools = sorted(set(group[kind == "ai"]))
    # (A) leave-one-generator-out
    for g in tools:
        tr = train_real | ((kind == "ai") & (group != g))
        te = test_real | ((kind == "ai") & (group == g))
        clf, thr = fit(X[tr], y[tr])
        results += baselines(te, f"unseen generator: {g}", clf.predict_proba(X[te])[:, 1], thr)
    # (B) metadata really stripped (WhatsApp), originals excluded from training
    if strip.any():
        tr = train_real | ((kind == "ai") & ~orig_of_strip)
        te = test_real | strip
        clf, thr = fit(X[tr], y[tr])
        results += baselines(te, "WhatsApp-stripped AI images", clf.predict_proba(X[te])[:, 1], thr)
    # (C) all generators seen (held-out real + 30% of each generator)
    ai_te = np.zeros(len(y), bool)
    for g in tools:
        gi = np.nonzero((kind == "ai") & (group == g))[0]
        ai_te[rng.choice(gi, size=max(1, int(0.3 * len(gi))), replace=False)] = True
    tr = train_real | ((kind == "ai") & ~ai_te)
    te = test_real | ai_te
    clf, thr = fit(X[tr], y[tr])
    results += baselines(te, "all generators seen in training", clf.predict_proba(X[te])[:, 1], thr)

    import csv
    with open(os.path.join(OUT, "ai_detector_results.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(results[0].keys())); w.writeheader(); w.writerows(results)
    lines = ["# AI-image detector results", "", f"Images: {int(y.sum())} AI ({', '.join(tools)}; stripped {int(strip.sum())}), "
             f"{int((y == 0).sum())} real. Threshold = {100 * (1 - TARGET_FPR):.0f}th percentile of genuine training scores.", "",
             "| test | method | precision | recall | F1 | FPR | AUC |", "|---|---|---|---|---|---|---|"]
    lines += [f"| {r['test']} | {r['method']} | {r['precision']} | {r['recall']} | {r['f1']} | {r['fpr']} | {r['auc']} |" for r in results]
    open(os.path.join(OUT, "summary.md"), "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))

    # final probe on everything, for the app (veracity.py can load it as the AI_VISUAL signal)
    clf, thr = fit(X, y)
    os.makedirs(os.path.join(ML, "model"), exist_ok=True)
    json.dump({"model": "openai/clip-vit-base-patch32", "features": "L2-normalised CLIP image embedding of the laundered image",
               "coef": clf.coef_[0].tolist(), "intercept": float(clf.intercept_[0]), "threshold": thr,
               "n_ai": int(y.sum()), "n_real": int((y == 0).sum()), "tools": tools},
              open(os.path.join(ML, "model", "ai_probe.json"), "w"))
    print(f"\nSaved model/ai_probe.json (threshold {thr:.3f}). Send ai_image_detector/results/summary.md and "
          f"ai_detector_results.csv back to Claude.")


if __name__ == "__main__":
    main()
