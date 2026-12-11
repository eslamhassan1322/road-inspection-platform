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
| Real training on Kaggle | In Progress | Training pipeline, configs and notebook are in the repository and were exercised on synthetic data. The real run has not produced weights yet, so no real metric exists anywhere in the project. |
| Real evaluation on the RDD2022 test split | Not Started | `eval/evaluate.py` works and has run on synthetic data. It has not run on real weights. |
| Real weights in every app | In Progress | The application loads a dropped-in `weights/best.pt` with no code change and says so when it falls back to the smoke checkpoint. The real checkpoint does not exist yet. |
| Channel-order fix (BGR/RGB) | Tested | Fixed in `app/inference.py`; regression test `tests/test_inference_channels.py` fails on the old code. Verified in the browser: the saved record matches a direct library call. |
| Desktop application merged | Tested | `desktop/` merged unchanged, its own suite passes (17 passed, 1 skipped for a missing ONNX model). The window was never opened here: no display, no ONNX model. |
| Public repository | Implemented | The repository exists and is pushed. Its visibility is the owner's decision, not an agent's. |
| Web application verified | Verified | Every page was opened in a real browser with real records; screenshots are in `docs/TESTING_REPORT.md`. |
| Android application verified | Not Started | The Android app lives with another agent and has not been merged into this repository yet. |
| PT/TFLite export consistency | Not Started | `desktop/export_model.py` exports ONNX and its parity test skips without a model. No TFLite export and no parity evidence exist. |

## Phase 1 - Road intelligence

| Item | Status | Where it stands |
| --- | --- | --- |
| GPS and GIS | Tested | Coordinates from photo EXIF or typed by a person, stored with provenance (`exif`, `manual`, `device`). Map page with severity colours, defect density grid, district counts, GeoJSON export. Records without coordinates are counted, never placed. |
| Road segments and GPS tracking | In Progress | Roads and segments exist with a stable identity: a road name is normalised, segments carry an optional start and end, and inspections attach to a segment (`tests/test_roads.py`). Continuous GPS tracking along a segment is Not Started. |
| Road Condition Index | Tested | 0-100 per road, four weighted components, bands as specified. Documented as a project-defined index, not an engineering standard. |
| Image quality assessment | Tested | Blur, brightness, glare and resolution checked before inference, with the thresholds printed on the page and in `app/quality.py`. The warning does not block the analysis. |
| Historical monitoring | Tested | Road trends page: condition over time, and new / persisting / not detected in the latest inspection per class, with no repair claim anywhere. `tests/test_trends.py`. Road segments are still typed strings, which is the next item. |
| Human-in-the-loop review | Tested | Review page: confirm, reject, correct the class, adjust the box, note, approve the record, confirm a repair. Decisions live in `detection_reviews`, every one appends to an append-only `reviews` audit trail, the model's rows are never modified, and only explicitly confirmed detections appear in a training export. `tests/test_reviews.py`. |
| Egyptian dataset management, experiments A and B | In Progress | The labelling page writes YOLO labels and the Egyptian evaluation mode exists. Experiment A and B definitions and results do not. |
| Road safety risk alerts with statuses | Tested | Risk alerts page: alerts raised by a person from suggested high-severity records, four statuses (Pending, Under Review, Action Required, Resolved), append-only status history with the name of whoever moved it, and a nameless change refused. The page states that an alert is a maintenance priority and not a prediction of accidents. `tests/test_alerts.py`. |
| Confidence and uncertainty management | Not Started | A confidence threshold and a measured trade-off curve exist. Per-detection uncertainty reporting does not. |
| Video tracking and duplicate detection | Not Started | A clip currently produces one record per class across the clip, which is not the same as tracking a defect across frames. |
| Dataset quality validation | In Progress | The data pipeline verifies images and labels and reports class distribution. A full quality gate is not written. |
| Backup and offline sync | Not Started | SQLite only. No backup path and no sync. |

## Phase 2 - Platform

FastAPI REST API; five roles (Administrator, Inspector, Engineer, Supervisor,
Viewer); advanced analytics; privacy including face and number-plate blurring;
database improvements. All Not Started.

## Phase 3 - Scale

Advanced explainability, Arabic/English/French/Spanish, large-scale deployment,
external integrations. All Not Started.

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
