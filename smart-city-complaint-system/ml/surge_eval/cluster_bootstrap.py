"""Dependence-aware uncertainty for the paired detector comparison.
Resamples whole (seed, category) clusters of injected surges (B=5000) and reports the
recall difference proposed_mw - comparator with a 95% percentile interval.
Usage: python cluster_bootstrap.py <results_dir> [budget]"""
import sys, os
import numpy as np, pandas as pd
d = sys.argv[1]; far = int(sys.argv[2]) if len(sys.argv) > 2 else 25
df = pd.read_csv(os.path.join(d, "injection_detections.csv"))
df = df[(df["far"] == far) & (df["m"].isin([10, 15]))]
piv = df.pivot_table(index=["surge_id", "seed", "cat"], columns="method", values="detected", aggfunc="first").reset_index()
piv["cl"] = piv["seed"].astype(str) + "-" + piv["cat"]
rng = np.random.default_rng(7)
rows = []
for comp in [c for c in ("scan", "ewma", "proposed", "cusum") if c in piv.columns]:
    x = piv["proposed_mw"].astype(float) - piv[comp].astype(float)
    g = pd.DataFrame({"cl": piv["cl"], "x": x}).groupby("cl")["x"].agg(["sum", "count"])
    s, n = g["sum"].values, g["count"].values
    bs = []
    for _ in range(5000):
        i = rng.integers(0, len(s), len(s))
        bs.append(s[i].sum() / n[i].sum())
    lo, hi = np.percentile(bs, [2.5, 97.5])
    rows.append({"comparator": comp, "n_surges": int(n.sum()), "n_clusters": len(s),
                 "diff_pp": round(100 * x.mean(), 1), "ci_lo": round(100 * lo, 1), "ci_hi": round(100 * hi, 1)})
out = pd.DataFrame(rows); print(out.to_string(index=False))
out.to_csv(os.path.join(d, "cluster_bootstrap.csv"), index=False)
