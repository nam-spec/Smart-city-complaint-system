# AI-image detector results

Images: 65 AI (chatgpt, gemini, other; stripped 15), 1529 real. Threshold = 98th percentile of genuine training scores.

| test | method | precision | recall | F1 | FPR | AUC |
|---|---|---|---|---|---|---|
| unseen generator: chatgpt | metadata/forensic gate (fake_detector) | 3.9 | 100.0 | 7.4 | 70.6 | 0.996 |
| unseen generator: chatgpt | CLIP zero-shot 'AI render' (current AI_VISUAL) | 0.0 | 0.0 | 0 | 0.9 | 0.137 |
| unseen generator: chatgpt | current full gate (forensic + zero-shot) | 3.8 | 100.0 | 7.4 | 71.2 | 0.996 |
| unseen generator: chatgpt | CLIP linear probe (new) | 75.0 | 46.2 | 57.1 | 0.4 | 0.962 |
| unseen generator: chatgpt | full gate + probe (proposed) | 3.8 | 100.0 | 7.4 | 71.2 | 0.998 |
| unseen generator: gemini | metadata/forensic gate (fake_detector) | 4.1 | 45.2 | 7.6 | 70.6 | 0.521 |
| unseen generator: gemini | CLIP zero-shot 'AI render' (current AI_VISUAL) | 0.0 | 0.0 | 0 | 0.9 | 0.33 |
| unseen generator: gemini | current full gate (forensic + zero-shot) | 4.1 | 45.2 | 7.5 | 71.2 | 0.52 |
| unseen generator: gemini | CLIP linear probe (new) | 78.6 | 71.0 | 74.6 | 1.3 | 0.986 |
| unseen generator: gemini | full gate + probe (proposed) | 7.1 | 80.6 | 13.0 | 71.7 | 0.813 |
| unseen generator: other | metadata/forensic gate (fake_detector) | 0.0 | 0.0 | 0 | 70.6 | 0.108 |
| unseen generator: other | CLIP zero-shot 'AI render' (current AI_VISUAL) | 0.0 | 0.0 | 0 | 0.9 | 0.669 |
| unseen generator: other | current full gate (forensic + zero-shot) | 0.0 | 0.0 | 0 | 71.2 | 0.107 |
| unseen generator: other | CLIP linear probe (new) | 16.7 | 16.7 | 16.7 | 1.1 | 0.759 |
| unseen generator: other | full gate + probe (proposed) | 0.3 | 16.7 | 0.6 | 71.5 | 0.26 |
| WhatsApp-stripped AI images | metadata/forensic gate (fake_detector) | 0.0 | 0.0 | 0 | 70.6 | 0.13 |
| WhatsApp-stripped AI images | CLIP zero-shot 'AI render' (current AI_VISUAL) | 0.0 | 0.0 | 0 | 0.9 | 0.442 |
| WhatsApp-stripped AI images | current full gate (forensic + zero-shot) | 0.0 | 0.0 | 0 | 71.2 | 0.129 |
| WhatsApp-stripped AI images | CLIP linear probe (new) | 76.5 | 86.7 | 81.2 | 0.9 | 0.993 |
| WhatsApp-stripped AI images | full gate + probe (proposed) | 3.8 | 86.7 | 7.3 | 71.5 | 0.845 |
| all generators seen in training | metadata/forensic gate (fake_detector) | 1.5 | 38.5 | 2.9 | 70.6 | 0.453 |
| all generators seen in training | CLIP zero-shot 'AI render' (current AI_VISUAL) | 0.0 | 0.0 | 0 | 0.9 | 0.269 |
| all generators seen in training | current full gate (forensic + zero-shot) | 1.5 | 38.5 | 2.9 | 71.2 | 0.452 |
| all generators seen in training | CLIP linear probe (new) | 76.5 | 100.0 | 86.7 | 0.9 | 0.998 |
| all generators seen in training | full gate + probe (proposed) | 3.8 | 100.0 | 7.3 | 71.5 | 0.97 |
