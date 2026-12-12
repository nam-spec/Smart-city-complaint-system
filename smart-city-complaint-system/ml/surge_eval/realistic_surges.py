"""E6: more realistic planted surges + alarm-budget sensitivity.
Shapes (15 complaints each, real test-period background):
  uniform30 : the original fast profile (30 min, uniform)          -- reference
  growing60 : rate rises linearly over 60 min (most reports late)
  moving60  : centre moves to a neighbouring cell every 20 min (3 cells along a path)
  delayed   : incident at t0, each report delayed by an exponential lag (mean 30 min, capped 3 h)
  spread_r2 : 30 min, reports scattered over the 19-cell radius-2 disc
Budgets: 10, 25, 50 alarm episodes per day (thresholds calibrated on 1-10 Mar, as before).
"""
import json, os, sys, numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_experiments as R
from surge_core import Grid, load_events, count_grid, hour_of_week, calibrate
meta = json.load(open(os.path.join(R.OUT, "meta.json"))); TH = meta["thresholds"]
grid = Grid(os.path.join(R.CACHE, "h3_cell_table.csv"))
ev = load_events(R.DATA, os.path.join(R.CACHE, "h3_row_cells.txt"), grid, R.T0)
ev = ev[(ev["bin"] >= 0) & (ev["bin"] < R.N_BINS)]
how = hour_of_week(np.arange(R.N_BINS), R.T0)
active = np.zeros(grid.n, dtype=bool); active[ev[ev["bin"] < R.TRAIN_END]["ci"].unique()] = True
cats = meta["categories"]
models = {c: R.CategoryModel(c, count_grid(ev[ev.cat == c], grid.n, R.N_BINS), grid, how, active) for c in cats}
act = {c: np.array([x for x in np.nonzero(np.bincount(ev[(ev.cat == c) & (ev.bin < R.TRAIN_END)]["ci"], minlength=grid.n) >= 3)[0]
                    if len(grid.ring1[x] - {x}) >= 3]) for c in cats}   # centres with >= 3 neighbours (moving surges need a path)
METHODS = ["proposed_mw", "mw_cusum", "proposed", "scan", "ewma", "cusum", "poisson_city", "count"]
BUD = ["10", "25", "50"]

def score(mod, meth, Xs):
    if meth == "mw_cusum":
        return np.maximum(mod.score("proposed_mw", Xs) / TH["proposed_mw"]["25"], mod.score("cusum", Xs) / TH["cusum"]["25"])
    return mod.score(meth, Xs)

TH["mw_cusum"] = {"25": 1.1942347065875252}
for b in ("10", "50"):
    cal = [R.part(score(models[c], "mw_cusum", models[c].seg()), R.CAL).copy() for c in cats]
    TH["mw_cusum"][b], _ = calibrate(cal, int(b), grid, R.CAL[1] - R.CAL[0]); del cal
print("mw_cusum thresholds", TH["mw_cusum"], flush=True)

def make(rng, cat, shape, m=15, n=8):
    out, starts = [], []
    lo, hi = R.TEST[0] + 12, R.TEST[1] - 48
    while len(starts) < n:
        t = int(rng.integers(lo, hi))
        if all(abs(t - s) > 144 for s in starts): starts.append(t)
    for t in starts:
        c0 = int(rng.choice(act[cat])); ring1 = sorted(grid.ring1[c0] - {c0})
        if shape == "uniform30":
            times = rng.integers(t, t + 6, m); cells = [c0 if rng.random() < .5 else int(rng.choice(ring1)) for _ in range(m)]
        elif shape == "growing60":
            times = t + np.floor(12 * np.sqrt(rng.random(m))).astype(int)        # density rises linearly
            cells = [c0 if rng.random() < .5 else int(rng.choice(ring1)) for _ in range(m)]
        elif shape == "moving60":
            c1 = int(rng.choice(ring1)); nxt = sorted(grid.ring1[c1] - {c1, c0}) or [c1]; c2 = int(rng.choice(nxt))
            path = [c0, c1, c2]; times = rng.integers(t, t + 12, m); cells = [path[min(int((x - t) // 4), 2)] for x in times]
        elif shape == "delayed":
            times = t + np.minimum(np.floor(rng.exponential(6, m)), 36).astype(int)
            cells = [c0 if rng.random() < .5 else int(rng.choice(ring1)) for _ in range(m)]
        elif shape == "spread_r2":
            r2 = sorted(grid.ring2[c0]); times = rng.integers(t, t + 6, m); cells = [int(rng.choice(r2)) for _ in range(m)]
        times = np.sort(times); times[0] = t
        out.append({"cat": cat, "centre": c0, "onset": t, "dur": int(times.max() - t + 1), "m": m,
                    "times": times.tolist(), "cells": cells})
    return out

rows = []
for shape in ["uniform30", "growing60", "moving60", "delayed", "spread_r2"]:
    for seed in (11, 22):
        rng = np.random.default_rng(seed * 7 + len(shape))
        for cat in cats:
            ss = make(rng, cat, shape)
            Xs = R.inject(models[cat].seg(), ss)
            for meth in METHODS:
                S = score(models[cat], meth, Xs)
                for b in BUD:
                    for s in ss:
                        hit, d = R.detect(S, TH[meth][b], s, grid)
                        rows.append({"shape": shape, "seed": seed, "cat": cat, "method": meth, "budget": int(b),
                                     "detected": hit, "delay": d})
    print(shape, "done", flush=True)
df = pd.DataFrame(rows); df.to_csv(os.path.join(R.OUT, "realistic_surges.csv"), index=False)
print(df[df.budget == 25].pivot_table(index="method", columns="shape", values="detected").mul(100).round(1).to_string())
print(df.pivot_table(index="method", columns="budget", values="detected").mul(100).round(1).to_string())
