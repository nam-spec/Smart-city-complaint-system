"""E7b: cost of gate false flags at the MEASURED false-flag rates (fix #5).
f = 0.009  CLIP probe alone on genuine photos (measured, 1,529 photos)
f = 0.106  fixed authenticity checks on genuine photos
f = 0.133  authenticity checks + probe (the proposed gate)
Genuine fast surges of 15 complaints; recall of the single-window, multi-scale and hybrid detectors at 25/day."""
import json, os, sys
import numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_experiments as R
from surge_core import Grid, load_events, count_grid, hour_of_week
meta = json.load(open(os.path.join(R.OUT, "meta.json"))); TH = meta["thresholds"]
T_MWC = 1.1942347065875252
grid = Grid(os.path.join(R.CACHE, "h3_cell_table.csv"))
ev = load_events(R.DATA, os.path.join(R.CACHE, "h3_row_cells.txt"), grid, R.T0)
ev = ev[(ev["bin"] >= 0) & (ev["bin"] < R.N_BINS)]
how = hour_of_week(np.arange(R.N_BINS), R.T0)
active = np.zeros(grid.n, dtype=bool); active[ev[ev["bin"] < R.TRAIN_END]["ci"].unique()] = True
cats = meta["categories"]
models = {c: R.CategoryModel(c, count_grid(ev[ev.cat == c], grid.n, R.N_BINS), grid, how, active) for c in cats}
act = {c: np.nonzero(np.bincount(ev[(ev.cat == c) & (ev.bin < R.TRAIN_END)]["ci"], minlength=grid.n) >= 3)[0] for c in cats}
rows = []
for f in [0.0, 0.009, 0.106, 0.133]:
    for seed in (99, 100):
        rng = np.random.default_rng(seed)
        surges = R.make_surges(rng, cats, grid, act, 15, R.PROFILES["fast"])
        for cat in cats:
            mod = models[cat]
            keep = [dict(s) for s in surges if s["cat"] == cat]
            for s in keep:
                mask = rng.random(len(s["times"])) >= f
                s["times"] = [t for t, k in zip(s["times"], mask) if k]
                s["cells"] = [c for c, k in zip(s["cells"], mask) if k]
            Xs = mod.seg()
            Xs = rng.binomial(Xs.astype(np.int64), 1 - f).astype(np.float32) if f > 0 else Xs
            Xs = R.inject(Xs, keep)
            S1 = mod.score("proposed", Xs); Smw = mod.score("proposed_mw", Xs)
            Shy = np.maximum(Smw / TH["proposed_mw"]["25"], mod.score("cusum", Xs) / TH["cusum"]["25"])
            for s in keep:
                rows.append({"gate_fp_rate": f, "seed": seed, "cat": cat,
                             "single_window": R.detect(S1, TH["proposed"]["25"], s, grid)[0],
                             "multi_scale": R.detect(Smw, TH["proposed_mw"]["25"], s, grid)[0],
                             "hybrid": R.detect(Shy, T_MWC, s, grid)[0]})
    print("f", f, "done", flush=True)
df = pd.DataFrame(rows); df.to_csv(os.path.join(R.OUT, "measured_gate_collateral.csv"), index=False)
print(df.groupby("gate_fp_rate")[["single_window", "multi_scale", "hybrid"]].mean().mul(100).round(1).to_string())
