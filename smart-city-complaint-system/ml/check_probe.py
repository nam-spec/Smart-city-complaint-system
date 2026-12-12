"""Smoke test of the trained AI-image probe inside the app's photo check (real CLIP). Run from the ml folder."""
import csv, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import veracity
# Images live outside the Git repo (about 6 GB). Set URBANPULSE_IMAGES to override.
R = os.environ.get("URBANPULSE_IMAGES", "C:/images of Major project/urbanpulse_images")
rows = list(csv.DictReader(open(os.path.join(R, "manifest.csv"), encoding="utf-8")))
pick = []
for kind, group, n in (("ai_stripped", "stripped", 3), ("ai", "gemini", 2), ("ai", "chatgpt", 2),
                       ("real", "qr4change", 3), ("real", "whatsapp", 2), ("real", "own_camera", 1)):
    pick += [r for r in rows if r["kind"] == kind and r["group"] == group][:n]
for r in pick:
    v = veracity.assess_complaint_image(os.path.join(R, r["path"]), text_category="road", english_text="road problem")
    codes = [s["code"] for s in v["fake_signals"]]
    print(f"{r['kind']:11s} {r['group']:10s} p_ai={v.get('ai_generated_probability')} AI_VISUAL={'AI_VISUAL' in codes} "
          f"status={v['veracity_status']:13s} signals={codes}")
print("SMOKE DONE")
