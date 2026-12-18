import sys, os, math, random, csv
ML = os.path.expanduser("~/mnt/smart project major/Smart-city-complaint-system/smart-city-complaint-system/ml")
sys.path.insert(0, ML)
import fake_detector as fd
fd.error_level_analysis = lambda img, **k: (0.0, {"reason": "skipped for GPS test"})   # only the GPS signal is tested here
D = os.path.expanduser("~/mnt/handclicked photos")
rng = random.Random(42)
def offset(lat, lon, km, bearing):
    R = 6371.0; d = km / R; b = math.radians(bearing); la = math.radians(lat); lo = math.radians(lon)
    la2 = math.asin(math.sin(la)*math.cos(d) + math.cos(la)*math.sin(d)*math.cos(b))
    lo2 = lo + math.atan2(math.sin(b)*math.sin(d)*math.cos(la), math.cos(d) - math.sin(la)*math.sin(la2))
    return math.degrees(la2), math.degrees(lo2)
files = sorted(os.listdir(D)); out = []; coords = {}
for f in files:
    from PIL import Image
    ex = fd._exif(Image.open(os.path.join(D, f)))
    g = ex.get("gps")
    if g and not any(math.isnan(x) for x in g): coords[f] = g
print("photos:", len(files), "| usable GPS:", len(coords), "| GPS check impossible (no/empty GPS):", len(files) - len(coords), flush=True)
claims = []
for f, (la, lo) in coords.items():
    for km in (0.0, 0.05, 0.2, 0.5, 0.9):
        claims.append((f, "correct", km, *offset(la, lo, km, rng.uniform(0, 360))))
    for km in (1.5, 2, 5, 10, 20):
        claims.append((f, "wrong", km, *offset(la, lo, km, rng.uniform(0, 360))))
others = list(coords)
for f in coords:   # realistic re-use: photo submitted with another photo's location (different spot in the same city)
    o = rng.choice([x for x in others if fd._haversine_km(coords[x], coords[f]) > 1.0] or [f])
    claims.append((f, "wrong_other_photo", round(fd._haversine_km(coords[o], coords[f]), 2), *coords[o]))
for i, (f, kind, km, la, lo) in enumerate(claims):
    a = fd.analyze_authenticity(os.path.join(D, f), latitude=la, longitude=lo)
    g = [s for s in a["signals"] if s["code"] == "GPS_MISMATCH"]
    out.append({"file": f, "claim": kind, "offset_km": km, "gps_flag": bool(g), "gps_weight": g[0]["weight"] if g else 0,
                "verdict": a["verdict"], "risk": a["risk_score"], "other_signals": "|".join(s["code"] for s in a["signals"] if s["code"] != "GPS_MISMATCH")})
    if (i + 1) % 200 == 0: print(i + 1, "claims", flush=True)
with open("gps_test_results.csv", "w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(out[0])); w.writeheader(); [w.writerow(r) for r in out]
from collections import defaultdict
agg = defaultdict(lambda: [0, 0, 0])
for r in out:
    k = (r["claim"], r["offset_km"] if r["claim"] != "wrong_other_photo" else "other"); agg[k][0] += 1; agg[k][1] += r["gps_flag"]; agg[k][2] += r["verdict"] != "AUTHENTIC"
for k in sorted(agg, key=lambda k: (k[0], str(k[1]))): print(k, "n=%d flagged=%d not_authentic=%d" % tuple(agg[k]))
d = [r["offset_km"] for r in out if r["claim"] == "wrong_other_photo"]; print("other-photo distance km: min %.1f median %.1f max %.1f" % (min(d), sorted(d)[len(d)//2], max(d)))
