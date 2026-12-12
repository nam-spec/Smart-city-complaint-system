"""Final AI-image evaluation (fix #4), using the CLIP features computed on the laptop (features.npz) and the
forensic signals re-scored with the fixed fake_detector (rescore.jsonl).

Methods compared on identical test images:
  forensic gate, original      : as deployed before the IPTC fix, all signals (meta_risk from features.npz)
  forensic gate, fixed          : IPTC/XMP 'photoshop' false positive removed, all signals
  authenticity checks, fixed    : fixed, without the complaint-context checks (photo age, GPS distance), which
                                  judge whether a photo fits a complaint, not whether it is real
  CLIP zero-shot 'AI render'    : the current AI_VISUAL rule
  CLIP linear probe (new)       : logistic regression on CLIP embeddings of WhatsApp-like laundered images
  authenticity checks + probe   : noisy-OR of the fixed authenticity checks and the probe (weight 0.6 when it fires)
Protocols: (A) leave-one-generator-out, (B) WhatsApp-stripped AI images (originals excluded), (C) all generators.
"""
import csv, json, math, os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_ai_detector as R
import fake_detector as fd

z = np.load("features.npz", allow_pickle=True)
items = list(z["items"])
rel = [it["path"].replace("\\", "/").split("/images/", 1)[1] for it in items]
sig = {json.loads(l)["path"]: json.loads(l)["signals"] for l in open("rescore.jsonl")}
CONTEXT = {"STALE_PHOTO", "GPS_MISMATCH"}
nor = lambda ws: 1 - math.prod(1 - w for w in ws)
full_fixed = np.array([nor(sig[p].values()) for p in rel])
auth_fixed = np.array([nor(w for k, w in sig[p].items() if k not in CONTEXT) for p in rel])
old = z["meta_risk"]; zs = np.nan_to_num(z["zs"], nan=0.0); X = z["emb_laun"]; ph = z["phash"]
y = np.array([it["label"] for it in items]); kind = np.array([it["kind"] for it in items])
group = np.array([it["group"] for it in items])

def wilson(k, n, zc=1.96):
    if n == 0: return (float("nan"),) * 2
    p = k / n; d = 1 + zc ** 2 / n; c = p + zc ** 2 / (2 * n); h = zc * math.sqrt(p * (1 - p) / n + zc ** 2 / (4 * n * n))
    return round(100 * (c - h) / d, 1), round(100 * (c + h) / d, 1)

# identical splits to run_ai_detector.py
rng = np.random.default_rng(0)
real_idx = np.nonzero(y == 0)[0]
test_real = np.zeros(len(y), bool)
for g in np.unique(group[real_idx]):
    gi = real_idx[group[real_idx] == g]
    test_real[rng.choice(gi, size=max(1, int(0.3 * len(gi))), replace=False)] = True
train_real = (y == 0) & ~test_real
strip = kind == "ai_stripped"
orig_of_strip = np.zeros(len(y), bool)
for i in np.nonzero(kind == "ai")[0]:
    for j in np.nonzero(strip)[0]:
        if fd.hamming_hex(str(ph[i]), str(ph[j])) <= 10:
            orig_of_strip[i] = True; break

rows = []
def evaluate(te, name, probe, thr):
    yt = y[te]
    zs_w = np.where(zs[te] >= 0.7, np.minimum(0.40, (zs[te] - 0.7) / 0.3 * 0.40 + 0.15), 0.0)
    combo = 1 - (1 - auth_fixed[te]) * (1 - np.where(probe >= thr, 0.6, 0.0))
    for meth, s, t in [("forensic gate, original", old[te], 0.30),
                       ("forensic gate, fixed", full_fixed[te], 0.30),
                       ("authenticity checks, fixed", auth_fixed[te], 0.30),
                       ("CLIP zero-shot 'AI render'", zs[te], 0.70),
                       ("CLIP linear probe (new)", probe, thr),
                       ("authenticity checks + probe (proposed)", combo, 0.30)]:
        m = R.metrics(yt, s, t)
        lo, hi = wilson(m["tp"], m["tp"] + m["fn"])
        rows.append({"test": name, "method": meth, "n_ai": int(yt.sum()), "n_real": int((yt == 0).sum()),
                     **m, "recall_ci": f"{lo}-{hi}"})

tools = sorted(set(group[kind == "ai"]))
for g in tools:
    tr = train_real | ((kind == "ai") & (group != g)); te = test_real | ((kind == "ai") & (group == g))
    clf, thr = R.fit(X[tr], y[tr]); evaluate(te, f"unseen generator: {g}", clf.predict_proba(X[te])[:, 1], thr)
tr = train_real | ((kind == "ai") & ~orig_of_strip); te = test_real | strip
clf, thr = R.fit(X[tr], y[tr]); evaluate(te, "WhatsApp-stripped AI", clf.predict_proba(X[te])[:, 1], thr)
ai_te = np.zeros(len(y), bool)
for g in tools:
    gi = np.nonzero((kind == "ai") & (group == g))[0]
    ai_te[rng.choice(gi, size=max(1, int(0.3 * len(gi))), replace=False)] = True
tr = train_real | ((kind == "ai") & ~ai_te); te = test_real | ai_te
clf, thr = R.fit(X[tr], y[tr]); evaluate(te, "all generators seen", clf.predict_proba(X[te])[:, 1], thr)

with open("final_ai_results.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
print(f"{'test':26s} {'method':40s} {'P':>6} {'R':>6} {'R 95%CI':>11} {'F1':>6} {'FPR':>5} {'AUC':>6}")
for r in rows:
    print(f"{r['test']:26s} {r['method']:40s} {r['precision']:6} {r['recall']:6} {r['recall_ci']:>11} {r['f1']:6} {r['fpr']:5} {r['auc']:6}")
# false flags on genuine photos by source and signal
print("\nFalse-flag rate on ALL genuine photos (threshold 0.3), by source:")
for g in np.unique(group[y == 0]):
    s = (y == 0) & (group == g)
    print(f"  {g:12s} n={s.sum():4d}  original {100*(old[s]>=.3).mean():5.1f}%  fixed {100*(full_fixed[s]>=.3).mean():5.1f}%  authenticity-only {100*(auth_fixed[s]>=.3).mean():5.1f}%")
s = y == 0
print(f"  {'ALL':12s} n={s.sum():4d}  original {100*(old[s]>=.3).mean():5.1f}%  fixed {100*(full_fixed[s]>=.3).mean():5.1f}%  authenticity-only {100*(auth_fixed[s]>=.3).mean():5.1f}%")
import collections
c = collections.Counter(k for p, l in zip(rel, y) if l == 0 for k in sig[p])
print("  signals firing on genuine photos (fixed):", dict(c.most_common()))
