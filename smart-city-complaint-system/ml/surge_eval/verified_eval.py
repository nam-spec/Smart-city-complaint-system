"""E5: detectors vs independently verified incidents (agency-confirmed duplicates), real test stream, no injection.
recall  = share of verified incidents (>= K complaints within 2 h) with an alarm of the same category within
          two H3 rings of the incident between its onset and 1 h after its last complaint
precision (lower bound) = share of alarm episodes that overlap a verified incident (any size >= 3)
Chance level: the same number of episodes placed at random active cells / times of the same category.
"""
import json, os, sys, time, numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_experiments as R
from surge_core import Grid, load_events, count_grid, hour_of_week, alarms_from_scores, episodes, BIN_MIN, BINS_PER_DAY

METHODS = ["proposed_mw", "proposed", "scan", "ewma", "cusum", "poisson_raw", "poisson_city", "count", "deployed"]
BUDGETS = ["10", "25", "50"]
meta = json.load(open(os.path.join(R.OUT, "meta.json")))
grid = Grid(os.path.join(R.CACHE, "h3_cell_table.csv"))
ev = load_events(R.DATA, os.path.join(R.CACHE, "h3_row_cells.txt"), grid, R.T0)
ev = ev[(ev["bin"] >= 0) & (ev["bin"] < R.N_BINS)]
how = hour_of_week(np.arange(R.N_BINS), R.T0)
active = np.zeros(grid.n, dtype=bool); active[ev[ev["bin"] < R.TRAIN_END]["ci"].unique()] = True
cats = meta["categories"]
inc = pd.read_csv(os.path.join(R.OUT, "verified_incidents.csv"))
off = R.SEG0 + R.TEST[0]
inc = inc[(inc.onset_bin >= off) & (inc.onset_bin < R.SEG0 + R.TEST[1])].copy()
inc["o"] = inc.onset_bin - off; inc["e"] = inc.end_bin - off
n_days = (R.TEST[1] - R.TEST[0]) / BINS_PER_DAY
rng = np.random.default_rng(3)
rows, det_rows = [], []
for meth in METHODS:
    t0 = time.time()
    eps_all = {b: [] for b in BUDGETS}; hits = {b: {} for b in BUDGETS}
    for cat in cats:
        sub = ev[ev["cat"] == cat]
        mod = R.CategoryModel(cat, count_grid(sub, grid.n, R.N_BINS), grid, how, active)
        St = R.part(mod.score(meth, mod.seg()), R.TEST)
        ic = inc[inc.cat == cat]
        for b in BUDGETS:
            thr = meta["thresholds"][meth][b]
            c, t = alarms_from_scores(St, thr)
            eps = episodes(c, t, grid)
            for e in eps:
                ok = ((ic.o <= e[2] + 12) & (ic.e >= e[1] - 12) &
                      ic.cell.map(lambda x: x in grid.ring2[e[0]])).any() if len(ic) else False
                eps_all[b].append((cat, e[0], e[1], ok))
            if len(c):
                for i, r in ic.iterrows():
                    m_ = (t >= r.o) & (t <= r.e + 12)
                    if m_.any():
                        cc, tt = c[m_], t[m_]
                        near = [k for k in range(len(cc)) if cc[k] in grid.ring2[r.cell]]
                        if near:
                            hits[b][i] = (tt[near[0]] - r.o + 1) * BIN_MIN
        del mod, St
    for b in BUDGETS:
        E = eps_all[b]
        # chance: same number of episodes, same categories, random active cell + random test time
        ch = []
        for cat, _, _, _ in E:
            ic = inc[inc.cat == cat]
            if not len(ic):
                ch.append(False); continue
            cell = int(rng.choice(np.nonzero(active)[0])); t_ = int(rng.integers(0, R.TEST[1] - R.TEST[0]))
            ch.append(bool(((ic.o <= t_ + 12) & (ic.e >= t_ - 12) & ic.cell.map(lambda x: x in grid.ring2[cell])).any()))
        for K in (3, 5, 8):
            sel = inc[inc.max_2h >= K]
            found = [i for i in sel.index if i in hits[b]]
            d = [hits[b][i] for i in found]
            rows.append({"method": meth, "budget": int(b), "K": K, "n_incidents": len(sel),
                         "recall": len(found) / max(len(sel), 1), "median_delay_min": float(np.median(d)) if d else np.nan,
                         "episodes_per_day": len(E) / n_days, "precision_lb": np.mean([e[3] for e in E]) if E else np.nan,
                         "chance_precision": np.mean(ch) if ch else np.nan})
        for i in inc.index:
            det_rows.append({"method": meth, "budget": int(b), "incident": i, "K": int(inc.loc[i, "max_2h"]),
                             "cat": inc.loc[i, "cat"], "detected": i in hits[b]})
    print(meth, f"{time.time()-t0:.0f}s", flush=True)
res = pd.DataFrame(rows); res.to_csv(os.path.join(R.OUT, "verified_eval.csv"), index=False)
pd.DataFrame(det_rows).to_csv(os.path.join(R.OUT, "verified_detections.csv"), index=False)
p = res[res.budget == 25].pivot(index="method", columns="K", values="recall").mul(100).round(1)
p["prec_lb"] = res[(res.budget == 25) & (res.K == 3)].set_index("method")["precision_lb"].mul(100).round(1)
p["chance"] = res[(res.budget == 25) & (res.K == 3)].set_index("method")["chance_precision"].mul(100).round(1)
p["delay_K5"] = res[(res.budget == 25) & (res.K == 5)].set_index("method")["median_delay_min"]
print(p.sort_values(5, ascending=False).to_string())
