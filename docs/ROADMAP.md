# Roadmap

This is the working specification for the project, set by the project owner. Every
agent working in this repository reads this file first. Where the roadmap and a
message disagree, the message is newer and wins, but the rule set at the bottom of
this file always applies.

## How to read the status column

A feature is **not** done because code exists for it. Each item carries one status:

| Status | Meaning |
| --- | --- |
| Not Started | Nothing in the repository yet. |
| In Progress | Some code exists and does not yet meet the criteria below. |
| Implemented | The code exists and the feature runs end to end. No test evidence yet. |
| Tested | Automated tests exist and pass, and the feature was exercised in the application. |
| Verified | Tested, **and** confirmed on the real device or with the real data it is meant for. |

For each item the criteria are: working code, automated tests, actual test results,
updated documentation, known limitations written down, and a working demonstration.
Status lives in `TASK_STATE.md`; this file carries the plan.

## Phase 0 - Foundation and model validation

| Item | Status | Where it stands |
| --- | --- | --- |
| Real training on Kaggle | Tested | The run trained a real YOLOv8s at 640 px for 30 epochs, an explicit override of the config's 60 because 60 would have run at or past Kaggle's 12-hour session cap, and every artifact it produced is committed at `runs/rdd2022_yolov8s_30ep/`: `args.yaml`, `results.csv` (30 rows), `run_log.json`, the curves, both confusion matrices, the dataset report it saw, and `eval/metrics.json` with `eval/metrics_table.md`. Its checkpoint is `weights/best.pt` (22,520,938 bytes, sha256 `288b620a…`). The model card reads those files and prints 30 of 30 epochs completed, best epoch 30 by mAP@0.5:0.95, and the test-split precision, recall, F1 and mAP. |
| Real evaluation on the RDD2022 test split | Not Started | The run evaluated its own checkpoint on the test split and that result is committed, as `runs/rdd2022_yolov8s_30ep/eval/metrics.json` and as the summary in `eval/results/metrics.json`: precision 0.6182, recall 0.5368, F1 0.5746, mAP@0.5 0.5682, mAP@0.5:0.95 0.2838, at confidence 0.001 and IoU 0.6. Those are the run's own numbers and are not re-measured in this repository. Re-running `eval/evaluate.py` here, on that checkpoint and that split, is what remains. |
| Real weights in every app | In Progress | The trained checkpoint exists at `weights/best.pt` and the applications load it: the web app prefers `runs/train/road_damage/weights/best.pt` and otherwise uses `weights/best.pt`, and the desktop app reads the file's size and sha256 and prints `TRAINED` only when they match the fingerprint in `desktop/ripdesktop/models.py`. The smoke checkpoint is used only when no trained file is present, and the sidebar says so when it falls back. Not done: the Android app is not in this repository, and no ONNX or TFLite export of the trained checkpoint has been produced here. |
| Channel-order fix (BGR/RGB) | Tested | Fixed in `app/inference.py`; regression test `tests/test_inference_channels.py` fails on the old code. Verified in the browser: the saved record matches a direct library call. |
| Desktop application merged | Tested | `desktop/` merged unchanged, its own suite passes (17 passed, 1 skipped for a missing ONNX model). The window was never opened here: no display, no ONNX model. |
| Public repository | Implemented | The repository exists and is pushed. Its visibility is the owner's decision, not an agent's. |
| Web application verified | Verified | Every page was opened in a real browser with real records; screenshots are in `docs/TESTING_REPORT.md`. |
| Android application verified | Not Started | The Android app lives with another agent and has not been merged into this repository yet. |
| PT/TFLite export consistency | Not Started | `desktop/export_model.py` exports ONNX and its parity test skips without a model. No TFLite export and no parity evidence exist. |

## Phase 1 - Road intelligence

| Item | Status | Where it stands |
| --- | --- | --- |
| GPS and GIS | Tested, with the browser button built | Coordinates from photo EXIF, a typed value or a pasted Maps link, stored with provenance (`exif`, `manual`, `device`), plus the horizontal accuracy in metres and the fix time when the source recorded them - both left NULL when it did not. Map page with severity colours, defect density grid, district counts, GeoJSON export, and filters for severity, class, district and period. A record with a recorded accuracy is drawn filled, one without is drawn hollow. Records without coordinates are counted, never placed. |
| Road segments and GPS tracking | Tested | Roads and segments carry a stable identity, and a segment now has a **path**: an ordered list of points (`segment_points`), two points being a straight chord and more being a real road. Every record saved against a segment is projected onto that path - distance along it and offset from it - and stored as `along_m`/`offset_m`, or left NULL with a reason when the projection refuses: no coordinate, no recorded accuracy, no geometry, no **stated tolerance** on the segment, or an offset beyond the accuracies justify. A tolerance is a width a person states, never inferred. The roads page edits the geometry and shows a pass view whose caption says the order is a projection, not a driven path. The Road Condition Index prints a length measured beside the inspection count, kept out of the score; `python -m app.backfill_along` fills positions for older records and marks every row it touches with `backfilled_at`. A **between two passes** view joins two passes on one segment: what is still open, what is new, and what was not seen again (labelled Potentially Repaired, never repaired), plus a three-state strip showing the stretch covered on both passes, on the first only, and on neither, measured from each placed record's own accuracy plus the segment tolerance and never interpolated. `tests/test_along_road.py`, `tests/test_progress.py`. |
| Road Condition Index | Tested | 0-100 per road, four weighted components, bands as specified, documented as a project-defined index and not an engineering standard. The same formula now reports three levels - frame (one photo), survey (one pass), road (every inspection) - and a road score is labelled provisional until it has 3 inspections on 2 different days, with the evidence count printed beside the number. The number itself is unchanged for any given set of records. `tests/test_rci_levels.py`. |
| Image quality assessment | Tested | Blur, brightness, glare and resolution checked before inference, with the thresholds printed on the page and in `app/quality.py`. The warning does not block the analysis, and since 2026-12-13 the verdict and the measured numbers are stored on the record (`quality_status`, `quality_json`), so a record can say its own photo was blurred instead of the warning dying with the page. |
| Historical monitoring | Tested | Road trends page: condition over time, and new / persisting / not detected in the latest inspection per class, with no repair claim anywhere. `tests/test_trends.py`. Road segments are still typed strings, which is the next item. |
| Defect identity, five statuses and matching between visits | Tested | `app/defects.py`: one row per defect with an anchor coordinate that never moves, visits that record whether the system or a person made the match, five statuses, and a status history the database refuses to update or delete. An automatic match requires the distance to be within the sum of the two recorded accuracies; otherwise the system proposes and a person decides. A proposal is now a thing a person can answer: the Defect register lists the undecided pairs with the measured distance, the distance the accuracies justify, both accuracies, the candidate's status and first-seen date, and one row per pair rather than one per direction. "Same defect" merges through the existing merge path and records the decision with a name; "different defects" records the refusal; either way the pair is never proposed again, and the decisions live in an append-only `defect_proposal_decisions` table the database refuses to update or delete. Each visit also shows the confidence band and review state of the detection behind it, and the line above the status actions states the newest evidence, so no status decision is taken without the strength of its evidence on screen. A defect not seen again is Potentially Repaired; Confirmed Repaired needs evidence. `tests/test_defects.py`. The rule's limits are stated in `docs/ACADEMIC.md`. |
| Human-in-the-loop review | Tested | Review page: confirm, reject, correct the class, adjust the box, note, approve the record, confirm a repair. Decisions live in `detection_reviews`, every one appends to an append-only `reviews` audit trail, the model's rows are never modified, and only explicitly confirmed detections appear in a training export. `tests/test_reviews.py`. |
| Egyptian dataset management, experiments A and B | In Progress | The labelling page writes YOLO labels and the Egyptian evaluation mode exists. Experiment A and B definitions and results do not. |
| Road safety risk alerts with statuses | Tested | Risk alerts page: alerts raised by a person from suggested high-severity records, four statuses (Pending, Under Review, Action Required, Resolved), append-only status history with the name of whoever moved it, and a nameless change refused. The page states that an alert is a maintenance priority and not a prediction of accidents. The **risk ranking** page orders segments by the highest priority score their own records already carry, then by how many records sit at or above 60, then by open alerts, then by name, naming the record behind each position and printing the same caveat on the page and in a printable PDF for the whole ranking or one segment. There is no per-kilometre figure, deliberately: it would be a new formula and would let a short segment outrank a long one on arithmetic rather than evidence. `tests/test_alerts.py`, `tests/test_risk.py`. |
| Confidence and uncertainty management | Tested | A confidence threshold and a measured trade-off curve exist, and every detection now carries a band - High 70% and above, Medium 45 to 70%, Low below 45% - in the result table, the CSV, the PDF and the API, with a sentence beside it saying it is not a risk score. The band thresholds are now **settings** (`app/settings.py`) with the shipped 0.70 and 0.45 as defaults, changed only behind `settings.manage` on the Threshold trade-off page, appended to an append-only history with the name of whoever changed them, and stamped on every record (`bands_json`) so a stored band is always read with the thresholds it was computed under. A **review state** sits beside the band as a queue hint, naming which of three stated conditions fired: Low band, a photo that failed the quality gate, or a class the model cannot support. It changes no band, severity or priority. What is still **not** done is a calibrated probability per detection: the band is the detector's confidence in words, not a measured chance that the damage is real. `tests/test_confidence_band.py`, `tests/test_band_settings.py`. |
| Video tracking and duplicate detection | Tested | `app/tracking.py` follows each box from frame to frame (greedy IoU within a class, confirmed after two frames, dropped after two misses, fragments merged), so a clip reports N distinct defects with a first and last frame instead of the best box of each class. Tracks are stored in `video_tracks`. `tests/test_tracking.py`, `tests/test_video_tracks.py`. Verified on a generated clip through `VideoSession`, not on real road video: the association quality on real footage is **not measured**. |
| Dataset quality validation | Tested | `data/quality_gate.py` scores a YOLO dataset and applies a floor to each number: class balance and imbalance ratio, resolution, near-duplicate clusters within and across splits (hash proposed, 32x32 correlation confirmed), label geometry and pairing, and how the dataset's classes line up with D00/D10/D20/D40 including the union rule. It names the files it would reject and writes a seeded human sample plus a contact sheet, because whether a box sits on damage is not a machine check. Run on the Egyptian export: 1,349 images, 3,131 boxes, no duplicates, D10/D20 unsupported. `tests/test_quality_gate.py`; the floors are limitation 12 in `docs/ACADEMIC.md`. |
| Backup and offline sync | Tested | Backup, restore and prune are done (`app/backup.py`, the Backup and sync page). Sync is the bundle below. |

## Phase 2 - Platform

| Item | Status | Where it stands |
| --- | --- | --- |
| Backup and restore | Tested | `app/backup.py`: a dated copy taken with SQLite's own online backup API, verified by opening it and counting rows, and written automatically before an additive schema change. `python -m app.backup list/verify/restore/prune`, and the **Backup and sync** page for the same actions with a download button and a typed RESTORE confirmation. Restore needs `confirm=True` and copies the file it replaces first. `tests/test_backup.py`; the page was exercised in the headless AppTest run. |
| Read-only API | Tested | `api/`: FastAPI over the same queries, key-based with `read`/`write` scopes, generated documentation at `/docs`. Read endpoints for inspections, reports, images, summary, defects and surveys. `tests/test_api.py`. |
| Write API | Tested, with attribution only | `POST /api/v1/analyze` stores an inspection and stamps the API key's label in `created_by`. This is not a permission model: there are no users and no roles, and docs/API.md says so. |
| Five roles (Administrator, Inspector, Engineer, Supervisor, Viewer) | Tested | `app/auth.py` with a user store, PBKDF2 password hashing, an append-only access log, the five roles and a permission per page, `python -m app.auth create` to make the first account, and an open demonstration mode that cannot reach the administrative pages. 25 tests, and each role signed in through the real application. `docs/AUTH.md` carries the matrix and the gaps. `31aee27` |
| Cross-platform consistency | Tested, with a named gap | `configs/shared_vectors.json` holds six vectors (severity, priority, confidence band, RCI frame score); web reproduces them exactly, Windows imports the same modules, and a test requires Android's Java constants and thresholds to equal the Python ones. The Java is never executed here, so that part is a constant check, not a device result (`docs/ANDROID_CONSISTENCY.md`). `83c4590` |
| Performance testing | Tested | `eval/performance.py` measures mean and p95 latency, the per-stage split, end-to-end video FPS with decoding, peak RAM and model size, and names the hardware. On one CPU core at 640 px: mean 228.2 ms, p95 249.5 ms, 4.38 image/s, peak RAM 522.4 MB. GPU and TFLite latency are reported as not measured. `bf9a72b` |
| Robustness testing | Tested | `eval/robustness.py`: nine controlled conditions (brightness both ways, gaussian and motion blur, JPEG q30, downscale and upscale, 5-degree rotation) scored against the same untouched labels on the Egyptian export. Results in `docs/ROBUSTNESS.md` and `eval/results/robustness.json`. A 30-image subset, CPU, 320 px: a direction, not a field result, and the document says so. `364831c` |
| Advanced analytics | Tested | `app/analytics.py` and the Analytics page gather totals, defects by class and severity, road condition, geography, maintenance priority, the places that keep coming back and inspection activity in one place, each from the module that already owns it. 17 tests assert the figures against a hand-counted seed; the page was driven headlessly and inspected in a browser. `commit 79a72ab`. |
| Privacy: face and number-plate blurring | In Progress | Face blurring is implemented and measured: YuNet at a threshold of 0.85 that fired on 0 of 300 sampled Egyptian road photos and found every real face, with a test asserting the pixels outside the boxes are byte-identical. The written retention policy is `docs/PRIVACY.md`, and a 90-day photo window is enforced by `python -m app.privacy retention --apply`. **Licence plate blurring is not implemented**: no plate detector and no annotated plate data, so a heuristic would fail silently. `d20acf7` |
| Database improvements and offline sync | Tested, no transport | SQLite only, one file, one process. `app/sync.py` moves records between machines as a JSON bundle (version 2) that carries inspections, detections, tracks, reviews, detection decisions, the defect register with its visits and events, alerts with their history, surveys, roads, segments and tombstones. The merge is a set union per identity: nothing is overwritten, a disagreement is recorded as a conflict for a person to resolve, a deletion travels as a tombstone, and the result does not depend on the order bundles arrive. Defect identity across machines is proposed, never merged. `tests/test_sync_v2.py`, `docs/SYNC_DESIGN.md`. The Backup and sync page also shows the runs, the peers and every conflict with both versions side by side, and resolves one to a chosen version with a note; Review, Defect register and Risk alerts carry contested badges, and a contested record stays out of the training export until it is resolved (part b, `209600b`, `94afce3`). Still not done: there is no transport - a bundle is still a file a person moves. |

## Phase 3 - Scale

Advanced explainability, Arabic/English/French/Spanish, large-scale deployment,
external integrations. All Not Started.

## Known gaps, chosen deliberately

- **A rejected detection does not close its defect.** The register has five statuses
  and none of them is "not a defect": a rejection is recorded per detection, in the
  review flow's append-only trail with a name on it, and the defect row it created
  keeps its status. Adding a sixth status would touch the status list, the meaning
  map, the database triggers, the open-defect counts, the risk ranking and every test
  that counts five, all of which are green, in a week where the product is not in
  front of a real user yet. It is a wart, knowingly kept, to be added later with a
  migration rather than by breaking five surfaces for a label.

## Rules that always apply

1. Never rebuild from scratch, and never remove working functionality to make room
   for a new one.
2. Never fabricate a metric, a log line, a detection or a coordinate.
3. Never invent GPS. A coordinate is stored only from a photo's EXIF block, a person
   typing it, or a device fix; otherwise the field stays empty.
4. Never call a feature complete because code exists. Use the status table.
5. Never break offline behaviour: the desktop application must keep working with no
   network, and the web application must not require one to analyse a local photo.
6. No destructive migrations. Schema changes are additive, and existing rows keep
   working.
7. No accident-causation claims. Defects are not crashes, and this project does not
   predict crashes.
8. Keep the workload manageable for one developer.
9. Do not start a phase before the previous phase passes its acceptance criteria.

## Where the truth lives

- `TASK_STATE.md` - what is built, what is not, and the honest status of each item.
- `docs/TESTING_REPORT.md` - what was actually tested, with the observed result.
- `docs/MODEL_CARD.md` - generated from the run artifacts; anything unmeasured says
  **Not measured**.
