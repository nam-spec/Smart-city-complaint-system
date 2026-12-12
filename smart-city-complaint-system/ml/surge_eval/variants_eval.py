"""Pre-registered variants, selected on CALIBRATION-period verified incidents (1-10 Mar), reported once on test.
  mw4      : multi-scale with a 3-h window added (10/30/60/180 min), Bonferroni log10(4)
  mw_cusum : max of multi-scale and CUSUM, each divided by its own 25/day calibration threshold
Also re-checks planted-surge recall (seed 11) so a variant cannot trade away sudden-surge detection.
"""
import json, os, sys, time, numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_experiments as R
from surge_core import (Grid, load_events, count_grid, hour_of_week, alarms_from_scores, episodes, calibrate,
                        BIN_MIN, BINS_PER_DAY)
meta = json.load(open(os.path.join(R.OUT, "meta.json"))); T25 = meta["thresholds"]
grid = Grid(os.path.join(R.CACHE, "h3_cell_table.csv"))
ev = load_events(R.DATA, os.path.join(R.CACHE, "h3_row_cells.txt"), grid, R.T0)
ev = ev[(ev["bin"] >= 0) & (ev["bin"] < R.N_BINS)]
how = hour_of_week(np.arange(R.N_BINS), R.T0)
active = np.zeros(grid.n, dtype=bool); active[ev[ev["bin"] < R.TRAIN_END]["ci"].unique()] = True
cats = meta["categories"]
inc_all = pd.read_csv(os.path.join(R.OUT, "verified_incidents.csv"))

def score(mod, meth, Xs):
    if meth == "mw4":
        S = np.maximum.reduce([mod.poisson(Xs, w=w)[0] for w in (2, 6, 12, 36)])
        return np.maximum(S - np.log10(4), 0)
    if meth == "mw_cusum":
        return np.maximum(mod.score("proposed_mw", Xs) / T25["proposed_mw"]["25"],
                          mod.score("cusum", Xs) / T25["cusum"]["25"])
    return mod.score(meth, Xs)

models = {}
for cat in cats:
    sub = ev[ev["cat"] == cat]; models[cat] = R.CategoryModel(cat, count_grid(sub, grid.n, R.N_BINS), grid, how, active)
active_cells = {c: np.nonzero(np.bincount(ev[(ev.cat == c) & (ev.bin < R.TRAIN_END)]["ci"], minlength=grid.n) >= 3)[0] for c in cats}

def recall(meth, thr, rng_, K=5):
    off = R.SEG0 + rng_[0]
    inc = inc_all[(inc_all.onset_bin >= off) & (inc_all.onset_bin < R.SEG0 + rng_[1]) & (inc_all.max_2h >= K)]
    hit = 0; delays = []
    for cat in cats:
        ic = inc[inc.cat == cat]
        if not len(ic): continue
        St = R.part(score(models[cat], meth, models[cat].seg()), rng_)
        c, t = alarms_from_scores(St, thr)
        for _, r in ic.iterrows():
            o, e = r.onset_bin - off, r.end_bin - off
            m_ = (t >= o) & (t <= e + 12)
            near = [k for k in np.nonzero(m_)[0] if c[k] in grid.ring2[r.cell]]
            if near: hit += 1; delays.append((t[near[0]] - o + 1) * BIN_MIN)
    return hit / max(len(inc), 1), len(inc), (np.median(delays) if delays else np.nan)

out = []
thr = {}
for meth in ["proposed_mw", "cusum", "mw4", "mw_cusum"]:
    if meth in T25: thr[meth] = T25[meth]["25"]
    else:
        cal = [R.part(score(models[c], meth, models[c].seg()), R.CAL).copy() for c in cats]
        thr[meth], _ = calibrate(cal, 25, grid, R.CAL[1] - R.CAL[0]); del cal
    rc, nc, _ = recall(meth, thr[meth], R.CAL)
    rt, nt, dt = recall(meth, thr[meth], R.TEST)
    # planted-surge check (seed 11): fast m=10, fast m=15, slow m=15
    inj = {}
    for prof, dur, m_int in (("fast", 6, 10), ("fast", 6, 15), ("slow", 24, 15)):
        rng = np.random.default_rng(11 * 1000 + m_int * 10 + dur)
        surges = R.make_surges(rng, cats, grid, active_cells, m_int, dur)
        hits = []
        for cat in cats:
            ss = [s for s in surges if s["cat"] == cat]
            S = score(models[cat], meth, R.inject(models[cat].seg(), ss))
            hits += [R.detect(S, thr[meth], s, grid)[0] for s in ss]
        inj[f"{prof}{m_int}"] = round(100 * np.mean(hits), 1)
    out.append({"method": meth, "thr25": thr[meth], "cal_recall_K5": round(100 * rc, 1), "n_cal": nc,
                "test_recall_K5": round(100 * rt, 1), "n_test": nt, "test_delay_min": dt, **inj})
    print(out[-1], flush=True)
pd.DataFrame(out).to_csv(os.path.join(R.OUT, "variants_eval.csv"), index=False)
