"""Independently verified incidents from NYC 311 agency closure notes.

A complaint is 'agency-confirmed duplicate' when the responding agency closed it as a duplicate of a
condition already reported (resolution text contains 'duplicate'). The agency decides this, not our
detector. A verified incident = one location (tax lot BBL, else street address), one category, a chain
of complaints with gaps <= 6 h, at least one agency-confirmed duplicate, and >= K complaints in its
densest 2-hour span (a burst a surge detector could, in principle, see).
Writes: cache/ev_labels.parquet-like csv (row-aligned dup flags) and results/verified_incidents.csv
"""
import os, sys, numpy as np, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_experiments as R
from surge_core import Grid, load_events, BIN_MIN

grid = Grid(os.path.join(R.CACHE, "h3_cell_table.csv"))
ev = load_events(R.DATA, os.path.join(R.CACHE, "h3_row_cells.txt"), grid, R.T0)
ev = ev[(ev["bin"] >= 0) & (ev["bin"] < R.N_BINS)]
raw = pd.read_csv(os.path.join(R.HERE, "..", "data", "slim311_q1_2022.csv.gz"), dtype=str, keep_default_na=False)
raw["timestamp"] = pd.to_datetime(raw["created"], format="%m/%d/%Y %I:%M:%S %p", errors="coerce")
cc = pd.read_csv(R.DATA, usecols=["text", "category", "lat", "lon", "timestamp"], dtype=str, keep_default_na=False)
cc["timestamp"] = pd.to_datetime(cc["timestamp"], errors="coerce")
for d, a, b in ((cc, "category", "text"), (raw, "problem", "detail")):
    d["k"] = d["timestamp"].astype(str) + "|" + d["lat"] + "|" + d["lon"] + "|" + d[a] + "|" + d[b]
    d["occ"] = d.groupby("k").cumcount()
raw = raw.drop_duplicates(["k", "occ"])
m = cc.reset_index().merge(raw[["k", "occ", "key", "agency", "address", "bbl", "res"]], on=["k", "occ"], how="left")
print("matched rows:", m["key"].notna().mean().round(4), "of", len(cc))
m = m.set_index("index")
ev = ev.join(m[["key", "agency", "address", "bbl", "res"]])
ev["dup"] = ev["res"].fillna("").str.contains("duplicate", case=False)
ev["loc"] = np.where(ev["bbl"].fillna("").str.len() >= 10, "B" + ev["bbl"].fillna(""), "A" + ev["address"].fillna("").str.upper())
ev.loc[ev["loc"].isin(["A", "B"]), "loc"] = ""
print("dup-labelled complaints:", int(ev["dup"].sum()), "| by cat:", ev[ev.dup]["cat"].value_counts().to_dict())
ev[["key", "dup", "loc"]].to_csv(os.path.join(R.CACHE, "ev_labels.csv"))

rows = []
g = ev[(ev["loc"] != "") & (ev["cat"] != "other")].sort_values("timestamp")
for (cat, loc), d in g.groupby(["cat", "loc"], sort=False):
    if not d["dup"].any() or len(d) < 3:
        continue
    b = d["bin"].values
    chain = np.concatenate([[0], np.cumsum(np.diff(b) > 72)])     # gap > 6 h starts a new incident
    for _, dd in d.groupby(chain):
        if len(dd) < 3 or not dd["dup"].any():
            continue
        bb = dd["bin"].values
        dense = max(np.searchsorted(bb, x + 24, side="left") - i for i, x in enumerate(bb))   # most in 2 h
        rows.append({"cat": cat, "loc": loc, "onset_bin": int(bb[0]), "end_bin": int(bb[-1]),
                     "n": len(dd), "n_dup": int(dd["dup"].sum()), "max_2h": int(dense),
                     "cell": int(dd["ci"].mode().iloc[0]), "agency": dd["agency"].mode().iloc[0],
                     "start": dd["timestamp"].iloc[0], "top_descriptor": dd["text"].mode().iloc[0]})
inc = pd.DataFrame(rows)
inc.to_csv(os.path.join(R.OUT, "verified_incidents.csv"), index=False)
test = inc[(inc.onset_bin >= R.SEG0 + R.TEST[0]) & (inc.onset_bin < R.SEG0 + R.TEST[1])]
print("incidents total", len(inc), "| in test period", len(test))
for k in (3, 5, 8):
    t = test[test.max_2h >= k]
    print(f"test incidents with >= {k} in 2h: {len(t)}", t["cat"].value_counts().to_dict())
