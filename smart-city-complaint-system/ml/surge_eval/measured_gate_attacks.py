"""E7: fake-flood attacks with the MEASURED credibility-gate recall (fix #5).
Gate recall on WhatsApp-forwarded AI photos = 86.7% (13/15, Wilson 95% CI 62.1-96.3%), measured with the
CLIP linear probe; the bounds are also run. Same attack strategies as adaptive_attacks.py.

Adaptive fake-flood attacks (extension of E3).

An attacker who knows the detector can (a) burst all fakes in one cell, (b) spread them over the
19-cell 2-ring to dilute the neighbourhood count, or (c) drip them slowly (60 / 120 min) to stay
under a short-window test. We measure attack success against the single-window (10 min) and the
multi-scale (10/30/60 min) detectors at the budget-calibrated threshold (25 alarms/day), with and
without the credibility gate.
Run after run_experiments.py (uses results/meta.json thresholds).  Writes results/adaptive_attacks.csv
"""
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_experiments as R  # noqa: E402
from surge_core import Grid, count_grid, hour_of_week, load_events, poisson_score, window_sum  # noqa: E402

N_ATTACKS = int(os.environ.get("N_ATTACKS", "40"))


def main():
    meta = json.load(open(os.path.join(R.OUT, "meta.json")))
    thr = {m: meta["thresholds"][m]["25"] for m in ("proposed", "proposed_mw")}
    grid = Grid(os.path.join(R.CACHE, "h3_cell_table.csv"))
    ev = load_events(R.DATA, os.path.join(R.CACHE, "h3_row_cells.txt"), grid, R.T0)
    ev = ev[(ev["bin"] >= 0) & (ev["bin"] < R.N_BINS)]
    how = hour_of_week(np.arange(R.N_BINS), R.T0)
    active = np.zeros(grid.n, dtype=bool)
    # training-only eligible-cell mask (no calibration/test information leaks into the baseline)
    active[ev[ev["bin"] < R.TRAIN_END]["ci"].unique()] = True
    cats = [c for c in ev["cat"].value_counts().index if c != "other"]
    A1 = grid.A[1]
    rows = []
    rng = np.random.default_rng(2024)
    strategies = {"burst_10min": (0, 2), "spread_ring2_10min": (2, 2), "drip_60min": (0, 12), "drip_120min": (0, 24)}
    for cat in cats:
        sub = ev[ev["cat"] == cat]
        X = count_grid(sub, grid.n, R.N_BINS)
        mod = R.CategoryModel(cat, X, grid, how, active)
        cnt = np.bincount(sub[sub["bin"] < R.TRAIN_END]["ci"], minlength=grid.n)
        centres = np.nonzero(cnt >= 3)[0]
        E1full = mod.E1["eb"]
        Xs = mod.seg()
        for strat, (radius, dur) in strategies.items():
            for m_fake in (10, 15, 25):
                for gate in (0.0, 0.621, 0.867, 0.963):
                    for _ in range(N_ATTACKS):
                        t = int(rng.integers(R.TEST[0] + 24, R.TEST[1] - dur - 4))
                        c = int(rng.choice(centres))
                        cells = [c] if radius == 0 else sorted(grid.ring2[c])
                        kept = int(rng.binomial(m_fake, 1 - gate))
                        lo, hi = t - 12, t + dur + 3
                        Y = Xs[:, lo:hi].copy()
                        for tt, cc in zip(rng.integers(t, t + dur, size=kept), rng.choice(cells, size=kept)):
                            Y[cc, tt - lo] += 1
                        E1 = E1full[:, lo:hi]
                        DY, DE = np.asarray(A1 @ Y), np.asarray(A1 @ E1)
                        scores = {}
                        for w in (2, 6, 12):
                            N = window_sum(DY, w)[:, 12:]
                            E = np.maximum(window_sum(DE, w)[:, 12:], 1e-4)
                            scores[w] = poisson_score(N, E)
                        s10 = scores[2]
                        smw = np.maximum(np.maximum.reduce([scores[2], scores[6], scores[12]]) - np.log10(3), 0)
                        ring = sorted(grid.ring2[c])
                        rows.append({"cat": cat, "strategy": strat, "m_fake": m_fake, "gate_recall": gate,
                                     "success_10min": bool((s10[ring] >= thr["proposed"]).any()),
                                     "success_multiscale": bool((smw[ring] >= thr["proposed_mw"]).any())})
        print(cat, "done", flush=True)
    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(R.OUT, "measured_gate_attacks.csv"), index=False)
    print(df.groupby(["strategy", "m_fake", "gate_recall"])[["success_10min", "success_multiscale"]]
          .mean().mul(100).round(1).to_string())


if __name__ == "__main__":
    main()
