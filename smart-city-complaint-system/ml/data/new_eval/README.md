# Evaluation data (not stored in Git)

| What | Where | Size |
|---|---|---|
| AI-generated + genuine civic photos (1,594 used) | `C:/images of Major project/urbanpulse_images` (outside the repo) | ~6 GB |
| List of the images used and their labels | `manifest.csv` (this folder; columns `path, kind, group`, paths relative to the image folder) | small |
| NYC 311 Q1 2022 slim extract | `slim311_q1_2022.csv.gz` (ignored; rebuild from NYC Open Data `erm2-nwe9`) | 50 MB |

Image sources: AI images made with ChatGPT, Gemini and others (`sccp photos`), WhatsApp-forwarded AI images (`ai strip`),
team photos (`hand clicked photos`) and 1,500 photos sampled (seed 42) from the public
"Urban Civic Issues Image Dataset – Potholes and Garbage" (Pune).

To re-run the AI-image detector, keep the images in the folder above, or set
`URBANPULSE_IMAGES` to wherever they are, then run `ml/run_ai_detector.bat`.
