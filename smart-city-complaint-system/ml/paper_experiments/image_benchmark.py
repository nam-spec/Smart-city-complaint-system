"""Controlled forensic benchmark for the credibility gate (fake_detector.py).
Base images: natural photographs bundled with scikit-image (+ tiles of the large ones).
Each base image is turned into genuine variants and manipulated variants; we report per-attack
detection rate, the false-flag rate on genuine variants and perceptual-hash re-use detection."""
import io, os, sys, itertools, time
from datetime import datetime, timedelta
import numpy as np, pandas as pd
from PIL import Image, PngImagePlugin
import skimage.data as d
ML = sys.argv[1]; OUT = sys.argv[2]
sys.path.insert(0, ML)
from fake_detector import analyze_authenticity, hamming_hex, perceptual_hash

rng = np.random.default_rng(0)
NOW = datetime(2026, 10, 30, 12, 0)
LAT, LNG = 19.0760, 72.8777

def to_rgb(a):
    a = np.asarray(a)
    if a.ndim == 2: a = np.stack([a] * 3, -1)
    if a.shape[2] == 4: a = a[:, :, :3]
    if a.dtype != np.uint8: a = a.astype(float); a = (255 * (a - a.min()) / (np.ptp(a) + 1e-9)).astype(np.uint8)
    return Image.fromarray(a)

bases = []
for n in ['astronaut','coffee','chelsea','rocket','camera','coins','moon','horse','hubble_deep_field',
          'immunohistochemistry','retina','cat','brick','grass','gravel']:
    im = to_rgb(getattr(d, n)())
    if n in ('retina', 'hubble_deep_field'):
        w, h = im.size
        for i in range(3):
            for j in range(3):
                bases.append((f"{n}_{i}{j}", im.crop((i * w // 3, j * h // 3, (i + 1) * w // 3, (j + 1) * h // 3))))
    else:
        bases.append((n, im))
bases = [(n, im.resize((1200, int(1200 * im.size[1] / im.size[0])), Image.LANCZOS)) for n, im in bases]

def exif(make=True, sw=None, taken=None, gps=None):
    ex = Image.Exif()
    if make: ex[271], ex[272] = "samsung", "SM-A525F"
    if sw: ex[305] = sw
    if taken:
        ex[306] = taken.strftime("%Y:%m:%d %H:%M:%S"); ex.get_ifd(0x8769)[36867] = ex[306]
    if gps:
        def dms(v):
            v = abs(v); dd = int(v); m = int((v - dd) * 60); return (dd, m, round(((v - dd) * 60 - m) * 60, 4))
        g = ex.get_ifd(0x8825); g[1], g[2], g[3], g[4] = "N", dms(gps[0]), "E", dms(gps[1])
    return ex

def jpeg(im, q=88, **kw):
    b = io.BytesIO(); im.save(b, "JPEG", quality=q, **kw); return b.getvalue()

def png(im, info=None):
    b = io.BytesIO(); im.save(b, "PNG", pnginfo=info); return b.getvalue()

def recent(): return NOW - timedelta(hours=int(rng.integers(1, 48)))

def variants(name, im, other):
    v = {}
    v["genuine_camera"] = ("genuine", jpeg(im, 88, exif=exif(taken=recent(), gps=(LAT + 0.002, LNG))))
    v["genuine_whatsapp"] = ("genuine", jpeg(im.resize((im.size[0] * 2 // 3, im.size[1] * 2 // 3)), 72))
    v["genuine_no_exif_png"] = ("genuine", png(im))
    info = PngImagePlugin.PngInfo(); info.add_text("parameters", "photo of a pothole, photorealistic\nSteps: 30")
    v["ai_sd_metadata"] = ("fake", png(im, info))
    xmp = b'<x:xmpmeta><rdf:Description Iptc4xmpExt:DigitalSourceType="trainedAlgorithmicMedia" c2pa="1"/></x:xmpmeta>'
    v["ai_c2pa_xmp"] = ("fake", jpeg(im, 90, xmp=xmp))
    v["ai_metadata_stripped"] = ("fake", jpeg(Image.open(io.BytesIO(v["ai_sd_metadata"][1])).convert("RGB"), 85))
    v["edited_photoshop"] = ("fake", jpeg(im, 88, exif=exif(sw="Adobe Photoshop 25.0 (Windows)", taken=recent())))
    canvas = Image.new("RGB", (1080, 2340), (245, 245, 245)); t = im.copy(); t.thumbnail((1080, 1400)); canvas.paste(t, (0, 400))
    v["screenshot_png"] = ("fake", png(canvas))
    v["screenshot_whatsapp_jpeg"] = ("fake", jpeg(canvas.resize((738, 1599)), 75))
    bg = Image.open(io.BytesIO(jpeg(im, 55))).convert("RGB")
    patch = other.resize((360, 270)); x, y = int(rng.integers(100, bg.size[0] - 460)), int(rng.integers(100, bg.size[1] - 370))
    bg.paste(patch, (x, y))
    v["spliced"] = ("fake", jpeg(bg, 95, exif=exif(taken=recent())))
    v["old_photo_2y"] = ("fake", jpeg(im, 88, exif=exif(taken=NOW - timedelta(days=760))))
    v["gps_mismatch_50km"] = ("fake", jpeg(im, 88, exif=exif(taken=recent(), gps=(18.52, 73.85))))
    v["old_and_far"] = ("fake", jpeg(im, 88, exif=exif(taken=NOW - timedelta(days=760), gps=(18.52, 73.85))))
    return v

rows = []
t0 = time.time(); n_calls = 0
for i, (name, im) in enumerate(bases):
    other = bases[(i + 7) % len(bases)][1]
    for vname, (label, data) in variants(name, im, other).items():
        r = analyze_authenticity(io.BytesIO(data), latitude=LAT, longitude=LNG, now=NOW); n_calls += 1
        rows.append({"base": name, "variant": vname, "label": label, "verdict": r["verdict"],
                     "risk": r["risk_score"], "signals": "|".join(s["code"] for s in r["signals"])})
ms = (time.time() - t0) / n_calls * 1000
df = pd.DataFrame(rows)
df.to_csv(os.path.join(OUT, "forensic_benchmark_raw.csv"), index=False)
df["flagged"] = df["verdict"] != "AUTHENTIC"
summ = df.groupby(["variant", "label"]).agg(n=("flagged", "size"), flagged_pct=("flagged", lambda x: 100 * x.mean()),
        likely_fake_pct=("verdict", lambda x: 100 * (x == "LIKELY_FAKE").mean()), mean_risk=("risk", "mean")).reset_index()
summ.to_csv(os.path.join(OUT, "forensic_benchmark_summary.csv"), index=False)
print(summ.round(2).to_string()); print(f"mean analysis time {ms:.1f} ms/image")

# perceptual-hash re-use detection
def tr(im, kind):
    w, h = im.size
    if kind == "resize_50": return im.resize((w // 2, h // 2))
    if kind == "jpeg_q40": return Image.open(io.BytesIO(jpeg(im, 40))).convert("RGB")
    if kind == "crop_10pct": return im.crop((int(w * .05), int(h * .05), int(w * .95), int(h * .95)))
    if kind == "brightness_+20": return Image.fromarray(np.clip(np.asarray(im).astype(int) + 20, 0, 255).astype(np.uint8))
    if kind == "whatsapp_chain": return Image.open(io.BytesIO(jpeg(im.resize((w * 2 // 3, h * 2 // 3)), 70))).convert("RGB")
    if kind == "screenshot_of_photo":
        c = Image.new("RGB", (w + 80, h + 300), (250, 250, 250)); c.paste(im, (40, 150)); return c
    if kind == "rotate_5deg": return im.rotate(5, expand=False)
    if kind == "mirror": return im.transpose(Image.FLIP_LEFT_RIGHT)
hashes = {n: perceptual_hash(im) for n, im in bases}
prow = []
for kind in ["resize_50", "jpeg_q40", "whatsapp_chain", "brightness_+20", "crop_10pct", "screenshot_of_photo", "rotate_5deg", "mirror"]:
    ds = [hamming_hex(hashes[n], perceptual_hash(tr(im, kind))) for n, im in bases]
    prow.append({"transform": kind, "n": len(ds), "median_distance": float(np.median(ds)),
                 "detected_pct(<=6)": 100 * np.mean(np.array(ds) <= 6)})
distinct = [hamming_hex(hashes[a], hashes[b]) for a, b in itertools.combinations(hashes, 2)]
prow.append({"transform": "DISTINCT images (false match)", "n": len(distinct), "median_distance": float(np.median(distinct)),
             "detected_pct(<=6)": 100 * np.mean(np.array(distinct) <= 6)})
ph = pd.DataFrame(prow); ph.to_csv(os.path.join(OUT, "phash_reuse.csv"), index=False)
print(ph.round(2).to_string())
