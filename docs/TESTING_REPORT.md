# Testing report

What was actually executed, in what environment, and what it proved. Anything
not listed here was not tested, and is named at the end.

Environment: Linux container, Python 3.10.12, 1 vCPU, 2 GB RAM, **no GPU**.
Versions used: torch 2.14.1+cpu, ultralytics 8.4.234, streamlit 1.65.0,
reportlab 3.6.8, opencv 5.1.0.

## 1. Unit tests - 504 passed, 1 skipped

```
python -m pytest tests -q
504 passed, 1 skipped, 3 warnings in 18.8s
```

The count grows with the suite: 106 of these were the web application's tests before the
API and backup work, and the rest are listed in the tables below.

| File | What it pins down |
| --- | --- |
| `tests/test_conversion.py` | Centre/size arithmetic against hand-computed values; edge clipping; degenerate boxes dropped and counted; unknown classes reported; alias labels normalised. |
| `tests/test_split.py` | Every country in every split; same seed reproduces the split; different seed changes it; no image lost or duplicated; a country too small to split keeps its images in training. |
| `tests/test_severity.py` | No detections is Low with a reason; a confident pothole cannot be Low; a larger area scores higher; the level is always one of the three documented names. |
| `tests/test_database.py` | Save and read back; history survives a new connection (a restart); images stored only when supplied; filters and severity ordering; case-insensitive location grouping; summary counts come from rows; deleting removes detections. |
| `tests/test_reports.py` | CSV header and one row per detection; records with no detections still exported; JSON round trip; PDF is a real PDF, with and without an image. |
| `tests/test_priority.py` | The three road-type multipliers; priority is severity times the multiplier; the cap at 100; an unknown road type falls back to local. |
| `tests/test_database.py` (added) | Location key normalisation; priority and road type stored; the defect register records open defects and counts them; an inspection with no location adds nothing; linking resolves a class the newer frame no longer finds and keeps a class it still finds; the earlier record is marked resolved only when nothing remains; the location picker lists a normalised duplicate once. |
| `tests/test_inference.py` | Missing weights report unavailable with a reason; prediction raises instead of returning an invented result. |
| `tests/test_api.py` | Authentication and scopes, the fail-closed configuration, upload type and size limits, the coordinate rules, the stored record and its `created_by` attribution, all three report formats, and the read endpoints on an empty database. Two of these run the real checkpoint. |
| `tests/test_pipeline.py` | The single image-to-record path: a record is stored and returned, images are kept only on request, no detections is a real Low result, a coordinate is stored with its source, and the page does not define its own copy of the function. |
| `tests/test_backup.py` | A copy is verified by opening it, two copies in one second do not collide, restore needs confirmation and keeps the file it replaces, a bad copy is refused before the live database is touched, prune keeps the newest, and an additive schema change copies the old database first. |

## 2. Data pipeline on a synthetic dataset

```
python data/make_synthetic.py --out-dir /tmp/rdd_synthetic --images-per-country 6
python data/build_dataset.py --raw-dir /tmp/rdd_synthetic/RDD2022 --out-dir /tmp/rdd_yolo --val-fraction 0.2 --test-fraction 0.2
```

Result: 21 images across 3 countries, 39 boxes, 0 problems found; split 9 train /
6 val / 6 test with all three countries in every part; `data.yaml` written with
`nc: 4` and the four class codes; a label line verified by hand
(`3 0.417187 0.589583 0.140625 0.095833` for a D40 box).

This proves the conversion, the split and the manifest. It says nothing about
model quality: the images are drawings of rectangles.

## 3. Training path

```
python train/train_yolo.py --config configs/smoke.yaml --data /tmp/rdd_yolo/data.yaml --smoke
```

Completed one epoch on CPU at 320 px in under two minutes, wrote
`runs/smoke/smoke_run/weights/best.pt`, `last.pt`, `results.csv` and the training
plots, and pointed `runs/latest_run.json` at the run. The metrics printed by that
run are meaningless and are deliberately not quoted anywhere in this repository.

## 4. Evaluation path

```
python eval/evaluate.py --weights runs/smoke/smoke_run/weights/best.pt --data /tmp/rdd_yolo/data.yaml --split val --imgsz 320 --device cpu --out-dir /tmp/eval_out
```

Wrote `metrics.json`, `metrics_table.md`, `confusion_matrix.png`,
`confusion_matrix_normalized.png`, `BoxPR_curve.png`, `BoxF1_curve.png`,
`BoxP_curve.png` and `BoxR_curve.png`, and printed the overall and per-class
tables. The per-class table lists only the classes present in the evaluated
split, which is correct behaviour and worth knowing when reading your own run.

## 5. Application, driven in a real browser

The application was started with `streamlit run app/streamlit_app.py` and driven
with a headless Chromium. Screenshots were inspected, not just captured.

| Check | Result |
| --- | --- |
| App starts and serves | HTTP 200, no traceback in the log |
| Dashboard with an empty database | Renders, shows zeros and an explanation instead of fake data |
| Invalid file (text renamed `.jpg`) | Rejected with "This file could not be read as an image..." and no analysis attempted |
| Valid image, real weights (smoke checkpoint) | Detections produced by the model, annotated image drawn, severity badge with reasons, record saved, reference number shown |
| History | Record listed with reference, location, severity and defect count; detail view opens |
| Dashboard after records exist | Figures and charts populated from the database |
| Reports | CSV, JSON and single-record PDF buttons present and generating files |
| About | Model status, commands, limitations, accessibility statement |
| Camera snapshot | Captured a frame from a synthetic browser camera, ran detection, saved the record |

Two visual defects were found by inspecting the screenshots and fixed:

1. Primary button labels were invisible: a CSS rule set text colour on every
   Streamlit element, which made white-on-dark labels dark-on-dark. The rule now
   sets only the font.
2. A stray icon name rendered as text over the sidebar, because Streamlit's icon
   font could not load. The built-in toolbar is now hidden.

## 5a. Feature round: road type, open-defect age, before and after

Driven in the browser against a fresh database, with the smoke checkpoint:

| Check | Observed |
| --- | --- |
| Road type on the inspection page | Three choices with their multipliers shown ("Local street (x1.00)", "Arterial road (x1.25)", "Highway (x1.50)") |
| Priority on the result | "Priority score" and "Road type ... (x1.50)" rows present under the severity badge |
| Second inspection at the same road | Typed "ring  road, MAADI" against the earlier "Ring Road, Maadi"; both stored under one location key, so the earlier record was offered for comparison |
| Before and after section | Present, with the earlier record selectable |
| Link action | Button ran; outcome message: "Still present: D00, D10, D20, D40. Detected again in this inspection, so the defect stays open with a newer last-seen date." |
| Dashboard open defects | "Open defects, oldest first" section present with the register table |

The smoke checkpoint detects all four classes in every frame, so the browser run
could not produce a *resolved* outcome; the resolution rule itself is covered by
two unit tests that assert a class is resolved and the earlier record is marked
resolved only when nothing remains.

The location picker renders and is fed by the same query the dashboard uses
(`database.list_locations`, unit tested). Its dropdown was not captured in a
screenshot, so treat "the previous location appears in the list" as tested at the
data layer and unconfirmed visually.

## 5b. Later round: labelling page and Egyptian evaluation

| Check | Observed |
| --- | --- |
| Labelling file layer | Unit tested: write a label, read it back, coordinates survive; empty label kept; progress counts labelled vs unlabelled; `data.yaml` written for the set |
| Labelling drawing surface, canvas version | **Failed**: the component iframe loaded but stayed zero-height, so the canvas never appeared. This version was replaced, not shipped |
| Labelling page, widget version | **Works.** Browser test on 2026-12-11: dragged one box on a photo, switched the class to D40, added a second box through the coordinate form, pressed Save and next. The page advanced with `Saved 2 box(es) to egypt_train_0000.txt` and the counters moved from 0 to 1 labelled |
| Labelling file format | The written label was read back by Ultralytics' own loader (`verify_image_label`): 2 instances, classes 0 and 3, image shape 240x320, no error message. The typed box returned at exactly the pixels entered (60,120)-(200,200) |
| Egyptian evaluation | Ran end to end on three labelled synthetic images with the smoke checkpoint: wrote `egyptian_metrics.json` and a comparison table with the RDD result, including the change per metric. The numbers are real but come from a one-epoch model on fake data |
| Arabic interface | Verified: switched the sidebar selector to العربية in the browser. Navigation, page heading, metric labels, model panel and dashboard section headings render in Arabic; the computed layout direction of the main container is `rtl`; switching back to English restores it. Chart axis titles and some body text stay English by design |

## 5c. Camera and video, re-tested after the rework

| Check | Observed |
| --- | --- |
| Video, one record per clip | Uploaded a real 4-second clip (640x480, 10 fps, made with ffmpeg). Clicked Analyse video: progress ran, then "Stored one record for this clip: RIP-20261211-00005, 5 frame(s) analysed". The history gained exactly **one** row with `source_type = video`, holding the per-class best detections and the worst frame's severity, not one row per frame |
| Video guards | File size limit (200 MB) checked before the session starts; clip length limit (180 s) checked in `VideoSession`; hard cap on analysed frames; progress bar between chunks; a Stop button that keeps what has been analysed |
| Camera snapshot | Take Photo with a synthetic browser camera, then Inspect this frame: record saved as `camera_snapshot.jpg` with its own severity and priority. Verified twice |
| Live camera | **Failed.** The component iframe loads but never renders its content, so the Start button cannot be reached; the page is now hidden behind `LIVE_CAMERA_ENABLED = False` instead of being shown as an empty panel |

One real bug was found and fixed by this round: writing `st.session_state["video_location"]`
after the widget with that key existed raised a Streamlit error and aborted the
page. The stored copy now uses its own key.

## 5c. Video tracking, quality on the record, and the API (2026-12-13)

Run on the same container, with the trained checkpoint committed in `weights/`.

| Check | Result |
| --- | --- |
| Unit tests | `python -m pytest tests -q` - 504 passed, 1 skipped, 3 warnings, 18.8 s (count on main after the sync, privacy and along-road rounds; the skip needs an exported ONNX model) |
| Streamlit renders after the pipeline refactor | Headless AppTest on `app/streamlit_app.py`: dashboard and the New inspection page both ran with **0 exceptions**, the Road image uploader present, sidebar navigation intact |
| Video tracking, two potholes in one clip | 2 distinct defects, each seen in 3 frames, first and last frame recorded |
| Video tracking, one pothole across 20 frames | 1 distinct defect, 20 frames seen - not 20 defects |
| Video tracking, one-frame detection | Reported as 1 brief detection, not counted as a defect and not stored |
| Video tracking, end to end on a generated clip | 45-frame 15 fps clip sampled at 2 fps: 6 frames analysed, 1 tracked defect spanning frames 0-40, stored in `video_tracks` and read back |
| Quality verdict stored | Blurred 200x150 photo: `quality_status: flagged`, problems `blur` and `small`. 800x600 noise image: `usable` |
| API, live under uvicorn | `/health` ok, `/docs` 200, `/api/v1/model` reported `best.pt@288b620a` with classes D00/D10/D20/D40 and the committed metrics |
| API, a real photo | 1920x1440 pothole photo over HTTP: D40 at 0.338, severity Low 23.0, priority 34.5 on highway, record stored with `created_by: inspector`, PDF 3,413 bytes |
| API, no key | 401 on a read endpoint |
| Backup page, take a copy | "Take a backup" wrote and verified `inspections-20261213T015343Z.db` (100 KB) on disk, 0 exceptions |
| Backup page, export | "Build a bundle" produced a download button for 0 records on an empty database, 0 exceptions |
| Bundle sync | 12 unit tests: import adds, a second import adds nothing, an edited record is not overwritten, a dry run writes nothing, a foreign file is refused |
| EXIF accuracy and fix time | A real JPEG written with a real GPS block reads back as 30.045556, 31.235556, accuracy 8.5 m, fix time 2026-12-13T01:22:33Z. A date without a time gives no fix time; a camera with no accuracy gives None |
| Map page with filters | Driven headlessly on a seeded database: 2 positioned records, "Fixes with an accuracy 1", the four filters render, the filled/hollow caption present, 0 exceptions |
| Defect register, matching | 18 unit tests in `tests/test_defects.py`: the anchor never moves, 11 m matches at 8 m accuracies, 44 m does not, no accuracy and no coordinate both refuse, two justified candidates are not chosen between, a manual link records the person, `UPDATE`/`DELETE` on the history are refused by SQLite, a confirmed repair needs evidence, and the legacy table migrates and is kept |
| Defect register page | Driven headlessly on a seeded database: 19 pages, 0 exceptions, counts New 1 and Existing 1 from three inspections |
| Confidence bands | 12 unit tests in `tests/test_confidence_band.py`: the thresholds, the CSV column, the PDF, and the "not a risk score" note |
| PDF carries the fix | The printed report reads `30.050000, 31.240000, from the device, accuracy 6.0 m, precise, fixed at 2026-12-13T01:00:00Z` |
| Score levels, unit tests | 15 tests in `tests/test_rci_levels.py`: two exact pre-change scores are pinned (99.4 and 31.2) so the formula cannot drift, a frame score equals the road score over the same single record, coverage counts inspections/days/span/surveys, 1 photo and 2 inspections and 3-on-one-day all stay provisional, 3 on 2 days is a road score, a malformed timestamp does not invent a day, the three labels are distinct, and the teaching sentence contains no apology |
| Along-road positioning, unit tests | 23 tests in `tests/test_along_road.py`: path length is the sum of the legs; a chord across a right-angled bend is `hypot(leg1, leg2)`, more than a fifth short; a fix on the first leg and one past the bend are placed by distance along; a fix off the road is refused rather than clamped; no coordinate, no accuracy, no geometry, no stated tolerance each refuse with their own reason; a stated tolerance widens what counts as on the road; the migration turns two-endpoint segments into two points, keeps and names the ones it cannot, and runs once; a saved record is placed and its coordinate never moves; the pass view orders by `along_m` and lists the unplaced records with their reasons |
| Between two passes | 9 tests in `tests/test_progress.py`: grouping by survey when a survey id exists and by day otherwise; a defect seen on both passes counted once as still open; one only on the second as new; one only on the first labelled Potentially Repaired with the words "not a repair" and no "fixed" anywhere; two sightings beyond the combined accuracies staying two defects rather than one; the strip having three states and summing to the segment length; a position in the middle of a gap reading as a gap; a record covering only its own window rather than the stretch to the next; and comparing a pass with itself refused. In a browser on the seeded data: `791 m of segment, 26 m with a placed record on at least one pass, 765 m with none`, 1 still open, 2 new, 1 not seen again, and the strip legend printing `covered on both passes: 26 m` / `no placed record on either: 765 m`. Screenshot inspected |
| The sync bundle, photos inside it | 1 test in `tests/test_sync_v2.py`: a bundle exported with `include_images=True` declares `includes_images: true`, carries an `images_note` at the top saying the photos are base64 inside the records, and each record holding one carries its own note saying the copies are the stored ones (blurred if blurring was asked for) and that no retention rule reaches them once the file leaves; a bundle without images says `This bundle carries no photos.` and carries no per-record note |
| Privacy coverage | 5 new tests in `tests/test_privacy.py` and `tests/test_reports.py`: deleting a record deletes its photos through the cascade; a photo whose record is gone is found and removed, with the reason recorded; the reason names the window when the photo is merely old; retention leaves the record and its severity intact; the policy names every surface a photo can reach; and the JSON export carries no image bytes, only the flags saying an image exists. The audit itself is the table in `docs/PRIVACY.md` section 2a, one row per surface, with the reach of the command stated for each |
| The demo seed | 6 tests in `tests/test_demo_seed.py`: every row written carries the seed name and the name survives in the row itself; the same command on two fresh databases produces identical records; a database holding a record refuses the seed without `--replace`; `--replace` removes the seeded rows and keeps the real one; a different seed name is refused even with `--replace` and goes ahead only with `--force-other-seed`; the counts report 3 seeded of 4. Run for real: `roads 1, segments 2, inspections 3, alerts 1`, `inspections: 3 seeded of 11`, second run refused. In the browser the History page printed `3 of the 11 inspection(s) on this page are seeded demo rows` |
| Band thresholds as settings, unit tests | 9 tests in `tests/test_band_settings.py`: the shipped defaults and an empty notice; a change stored with a name and appended to a history the database refuses to update; a change with no name refused; thresholds that cannot band anything refused (Medium above High, equal, out of range); a band computed at other thresholds, and its label; each review-state condition alone and all three together, with the reason named; the promise that the review state moves no band and no stored field; the per-record stamp, including a record saved without one keeping NULL; and the CSV carrying the thresholds each record used |
| The detection table at two widths | The nine-column grid clipped the box coordinates and cut the reason to "its class" on the record view. The table is now drawn inside a container that scrolls sideways, with the confidence and its band in one cell and the review state with its reason in another. At 1500 px every column is visible, including `Box (x1, y1, x2, y2)` = `10, 10, 60, 60` and `Area of frame` = `2.00%`; at 980 px the reasons read in full (`needs review: class not supported`, `needs review: band is Low`) and the box columns are reached by scrolling the container. Both screenshots inspected |
| Band thresholds, in a browser | Signed in as administrator with the installation set to 0.60/0.40: the History page shows the banner naming the thresholds, and the detection table carries the `Review` and `Why` columns, with a D10 at 62% reading **High** because that record was stamped at 0.60/0.40 rather than the shipped 0.70. The Threshold trade-off page shows the current values with the not-the-defaults warning, the editor (0.60, 0.40, D10,D20, changed by the signed-in name) and the change history listing both changes against "Eslam". Screenshots inspected |
| Risk ranking, unit tests | 10 tests in `tests/test_risk.py`: the segment with the highest priority record ranks first; a tie on the highest score is broken by the count at or above 60 and the row says so; a tie on both is broken by open alerts; a resolved alert is not counted; a full tie is broken by name and says so, and ranking the same data twice gives the same order; an unscored record is not counted as zero; a segment with no record ranks last and reads `not scored`; the ranking PDF carries the caveat and the rows, and is written uncompressed so its text can be read back; a segment report lists its records most urgent first and names the unscored one; the threshold is a round ten the project already uses |
| Risk ranking, in a browser | Signed in as administrator, opened the page: the caveat box at the top, `Segments, worst first` with rank 1 Southbound (`highest priority 100`, `2` at or above 60, `1` open alert, `791 m`) above rank 2 Northbound (`35`, `0`, `0`, `1067 m`), the evidence table naming `RIP-20261213-00007` and the rule that kept each row above the next, and one segment's records at `100` and `65` with `385.2 m` along. Screenshot inspected. Both PDFs rendered and read as pages: title, the caveat in a highlighted box first, the rule, the table, the generated line |
| Along-road backfill | 4 tests: a record with no stored position is filled and marked `backfilled_at`, its coordinate is unchanged, and a second run has nothing to do; a record the projection refuses is left alone with its reason and no marker; the pass view shows the marker and no longer counts it as worked out on the fly. Run against the demo database: `considered 6, placed 1 (192.6 m along, 0.0 m off), skipped 1 with no segment, refused 4` with each refusal's distance |
| The measured-length fact | 5 tests: the span between the first and last placed record over the segment length; unplaced records counted as gaps; one placed record measuring `0 m of 1000 m (one placed point)`; no geometry claiming no length; and the score and its coverage identical with and without positions, which is the guarantee that the fact cannot move the index. In a browser the index table shows `0 m of 1067 m (one placed point), 4 records not placed` beside `6 photos on 2 days`. Screenshot inspected |
| Along-road positioning, a record saved before it existed | 2 tests: a record with no stored position is projected from its stored coordinate for the view and counted in `computed_now`, and its row is not rewritten; one that is genuinely off the road is listed unplaced with the distance (`222 m from the road, more than the 5 m the accuracies justify`) rather than a generic reason. In a browser, one seeded record with its position cleared appeared in the pass table at `192.6 m` with the caption `1 of those positions were worked out from the stored coordinate as this page loaded`. Screenshot inspected |
| Along-road positioning, in a browser | Seeded a segment with three points and 8 m tolerance, four placed records and four that could not be placed. The roads page showed `3 points, 1067 m - a path; tolerance 8 m`, the pass table with `at (m) 192.6`, and `Not placed (4)` with the reason column. Screenshot inspected |
| Two-way sync, unit tests | 23 tests in `tests/test_sync_v2.py`: a bundle carries reviews, detection decisions, defects with visits and events, alerts with history, surveys, roads and segments; the merge is the same in either order (A then B equals B then A); a content difference is recorded as a conflict and the local row stays; a tombstone deletes on the other machine and an older bundle cannot resurrect a deleted record; a tombstone naming history is refused; divergent review decisions keep both audit rows and flag the detection; divergent defect statuses keep both events; two machines naming one pothole is proposed, not merged, and two potholes further apart than their accuracies are not proposed; a contested detection is withheld from the training export with the count and the reason; resolving a conflict clears the flag and records who and why; a version 1 bundle still imports and builds the register |
| Two-way sync, pages | After the schema change (four sync tables, uids on four tables, a uid on detections), all 20 Streamlit pages were driven headlessly on a seeded database: **0 exceptions** |
| Two-way sync, the import button in a browser | Started the app with `streamlit run app/streamlit_app.py`, opened it in headless Chrome with Playwright, clicked **Backup and sync**, uploaded a real version 2 bundle exported from a second database (1 record, 1 review, 1 defect, device `407c8118`), clicked **Check this bundle** and then **Import 1 record(s)**. Preview said: `Would add 1 record(s); 0 already present; 0 conflict(s); 0 suppressed as deleted; 0 rejected.` After the import: `Imported 1 record(s); 0 were already here; 0 conflict(s) recorded; 0 suppressed as deleted; 0 rejected.` The database then held both records (`Server Road` from this machine and `Laptop Road` from the bundle). Screenshot: `docs/` run notes below |
| Two-way sync, conflicts in a browser | Seeded two machines with two conflicts (one record edited on both sides, one detection reviewed differently). Opened the app in headless Chrome: the Backup and sync page showed `2 conflict(s) waiting` with the subject in words, the two versions field by field and only the differing fields; filled in a name and a note and clicked **Keep this machine's version**; the page then said `1 conflict(s) waiting` and the stored conflict reads `resolved_by Eslam, kept this machine's version`. The Review page showed `Contested 1` and the sentence that the detection is left out of the training export; Defect register and Risk alerts opened with 0 exceptions |
| The bug the browser found | The import set its success message and then called `st.rerun()`, which threw the message away before anyone could read it: the database changed and the screen said nothing. The result is now kept in session state and rendered on the run after the import. Verified by the same click-through, which shows the message above |
| The severity_reasons bug | An import used to spread one reason over its characters; the test asserts the stored value is `a reason | another reason` after a round trip, and a second test opens a database holding the corrupted value and asserts it is repaired to `a reason` |
| Dataset quality gate, unit tests | 29 tests in `tests/test_quality_gate.py` plus 3 in `tests/test_egyptian_prepare.py`: a clean four-class set passes and a 30-per-split 640 px set passes on the shipped floors; a class with no ground truth is named; a 20:1 split is rejected; an empty label file, a missing label file, a box outside the image, a zero-width box, an out-of-range class id and an unparseable line are each rejected with the file named; a box annotated twice is a warning; small images are a warning; byte-identical files, the same picture saved twice, and a duplicate across splits are rejected while two different roads are not; the union rule counts instances; a mapping naming nothing in the dataset is a configuration error; the report is deterministic, the human sample is a fixed set, and the dataset is byte-for-byte unchanged after a run |
| Dataset quality gate, on the Egyptian export | `python data/quality_gate.py --dataset /tmp/egypt_yolo --mapping "D00=D00+D10+D20,D40=D40"`: 1,349 images, 3,131 boxes, **verdict warn**, 0 invalid boxes, 0 missing label files, imbalance 1.03, resolution 640 px throughout, **0 duplicates** (0 byte-identical, 0 saved twice, 0 near-duplicate pairs across splits), 20 hash-only pairs and 1 same-scene pair disproved by the 32x32 correlation, D10/D20 unsupported, 1,542 boxes under the union rule. Report and contact sheet at `docs/DATASET_QUALITY.md` |
| The duplicate false positive | Two frames of one stationary camera (`IMG_3998-1-_MOV-0261` and `-0265`) hash identically at 8x8. Measured: 32x32 correlation 0.95, mean absolute pixel difference 13.7 of 255, max 200 - two frames, not a duplicate. Pinned by two tests that force the hash to match and vary only the correlation: 0.40 is reported as a same-scene pair and raises no finding, 0.999 is reported as a duplicate |
| Dataset quality gate, on the synthetic export | 21 images, 39 boxes, four classes, verdict **warn**: every split and class under the instance floor, every image under the 640 px floor |
| Score levels, headless page | Driven headlessly on a seeded database (one road with 1 photo, one with 3 photos on 2 days): 19 pages, **0 exceptions**; the page printed `1 of 2 road scores are provisional` with the reason, the ranking table carried `score type` = `provisional road score` / `road score` and `evidence` = `1 photo on 1 day` / `3 photos on 2 days`, and the levels section put `road score: every inspection of that road` (91.0) next to `frame score: one photo (inspection 1)` (91.0) |

Not tested: the video page in a browser (its summary and storage were exercised
directly), real road footage, Windows, and any multi-user behaviour.

## 5d. The Analytics page (2026-12-13)

| Check | Result |
| --- | --- |
| Unit tests | `python -m pytest tests -q` - **327 passed**, 3 warnings, 8.9 s (310 before this round) |
| Analytics figures, `tests/test_analytics.py` | 17 tests over a hand-counted seed of three inspections on two roads across two months: totals (3 inspections, 4 defects, 1 High), defects by class (one each of D00, D10, D20, D40), defects by severity (High 2, Medium 1, Low 1, summing to the 4 stored boxes), the month series in order with November and December only, the month-on-month deltas (+1 inspection, +2 defects, +46.0 mean severity), priority (2 scored, 1 unscored, mean 75.0, buckets 1 in 50-75 and 1 in 75-100), condition (2 roads scored, both provisional, band counts summing to the roads scored), geography (1 positioned, 2 without), the hotspot ordering, and a malformed timestamp producing no month |
| Empty database | `overview()` on a fresh database returns `empty: True`, zero totals, empty lists, no comparison, and defects by severity still lists all three levels with zeros |
| The real application, headless | `streamlit.testing.v1.AppTest` on `app/streamlit_app.py` with the seeded database: 20 pages in the sidebar, **Analytics** among them, 0 exceptions on the initial run and 0 after switching to the page. Metrics read Inspections 44, Defects 122, Mean severity 44.1, Roads scored 5, Open defects 89 |
| The page, in a browser | Chromium, 1500 px wide, against a 44-record seeded database; the whole page was scrolled and every screenshot inspected. All nine sections render: headline metrics, month comparison with deltas, defects by class and severity, road condition with its ranking, geography with the district table, maintenance priority, the hotspot table, activity by month, source and person, and the provenance expander |
| Two defects found by looking at it | The condition trend used a zero-anchored y axis, so a series that sits between 68 and 76 drew as a flat line; it is now an explicit 0-100 domain with the points shown. The hotspot and activity tables printed raw ISO timestamps and a raw `GROUP_CONCAT` level list; both are trimmed for reading |

What this round did **not** do: it adds no new number, so there is nothing here about
model quality, and the road scores it displays inherit every limitation the index
already carries (they are project-defined, and provisional until a road has inspections
on more than one day).

## 5e. Privacy controls (2026-12-13)

| Check | Result |
| --- | --- |
| Unit tests | `python -m pytest tests -q` - **363 passed, 1 skipped**, 3 warnings (327 before this round) |
| The property that matters, `tests/test_privacy.py` | Pixels outside the face boxes are byte-identical before and after blurring, asserted on two boxes over a textured image; the box contents collapse to at most `blocks x blocks` distinct colours; a box at the frame edge is clipped rather than dropped; a degenerate box is skipped rather than pasted |
| The honest failure paths | A blank frame reports `no_face_found` and comes back unchanged; with the model file missing the module reports `unavailable` with the reason and blurs nothing; a record made without blurring carries `privacy_json: null` |
| The detector and its threshold | `python -m app.privacy check` reports available, threshold 0.85, model `face_detection_yunet_2023mar.onnx`. The threshold sweep is recorded in `app/privacy.py` and `docs/PRIVACY.md`: on 300 sampled Egyptian road photos it fired 7 times at 0.60, once at 0.75, **0 times at 0.85 and 0.90**, while finding all three real faces at 0.85 and none at 0.95 |
| The full Egyptian set | 3,563 real road photos at 0.85: **1** detection, and it is a real face (a woman at the edge of a frame). Cropped and inspected by eye |
| Blurring, looked at | `bus.jpg` (two pedestrians and a bus on a road): both faces pixelated, the road, the bus, the buildings and the other pedestrians untouched. `lena.jpg`: the face destroyed, the hat, hair and background untouched. Both rendered side by side and inspected |
| Retention | A 400-day-old photo is deleted and its record, detection count and position survive; a fresh photo is kept; a record that never had a photo is untouched; a run with nothing to delete reports 0 |
| The written policy | `docs/PRIVACY.md` exists, names the 90-day window, the 0.85 threshold and the missing plate blurring, and a test fails if the document and the module drift apart |

## 5f. Accounts and the five roles (2026-12-13)

| Check | Result |
| --- | --- |
| Unit tests | `python -m pytest tests -q` - **388 passed, 1 skipped**, 3 warnings (363 before this round) |
| Passwords, `tests/test_auth.py` | The plaintext never appears in the stored value; the same password hashes differently every time; a wrong password and five kinds of broken hash all fail without raising; a password under 8 characters is refused; a wrong password and a missing user produce the **same** message and the missing-user path still spends the hashing time |
| Users | Create, authenticate, duplicate username refused, a role outside the five refused, a disabled account refused with its own reason, a role change takes effect and is logged, deletion removes access |
| The matrix | Each role asserted permission by permission against the specification's own words, plus: an unknown role holds nothing, every role has a matrix entry, and every permission it names exists |
| The gate | A page with no mapping is refused; all 21 routable pages are mapped (the test fails if the application grows an unmapped page); a Viewer is refused New inspection, Camera snapshot, Review, Risk alerts and Backup and sync; an Administrator is allowed every mapped page; `allowed_pages` keeps the order and drops the refused |
| Open demonstration mode | The mode is `demo` with an empty store, the demo identity is labelled, it can open New inspection, and it is refused Backup and sync and Threshold trade-off with a message that names the reason. `RIP_DEMO_READ_ONLY=1` refuses New inspection and leaves Dashboard open, and does not restrict a real account |
| The access log | Sign-ins and failed sign-ins are both recorded, and SQLite refuses to `UPDATE` or `DELETE` an `auth_events` row |
| Each role, through the real application | Signed in with `streamlit.testing` against the real app, one account per role: pages offered Administrator 20, Inspector 15, Engineer 12, Supervisor 11, Viewer 9. Each role's forbidden page was refused with the permission and the role named in the message |
| The command line | `python -m app.auth create` and `list` work; the list shows the five seeded accounts with their roles |

## 5g. Comparing records across versions (2026-12-13)

| Check | Result |
| --- | --- |
| Unit tests | `python -m pytest tests -q` - **398 passed, 1 skipped** (388 before this round) |
| The rule, `tests/test_versions.py` | Two records from one checkpoint are comparable and carry no warning; two checkpoints are not comparable and the warning names both; only the field that differs is named (an agreeing checkpoint is not dragged into the message); two `unversioned` records agree; `unversioned` against a versioned record does not |
| The database side | `database.version_fingerprints` counts records per version combination (2 and 3 for two seeded checkpoints) and returns nothing on an empty database; `road_history` carries the four stamps, so a trend can compare them |
| Where it is read | Driven headlessly: a road seeded with two checkpoints, opened on the Road trends page, raises "This history spans more than one model or application version" and prints "checkpoint best.pt@11111111 (1 record(s)); checkpoint best.pt@22222222 (1 record(s))". The same banner sits above the before-and-after comparison and above the road condition ranking |

## 5h. Robustness harness (2026-12-13)

| Check | Result |
| --- | --- |
| The harness | `eval/robustness.py`, nine conditions, each keeping the frame size so the ground-truth boxes stay valid; labels copied unchanged; Ultralytics val per variant; results appended to `eval/results/robustness.json` and rendered into `docs/ROBUSTNESS.md` |
| The run | 30 test images per condition from the Egyptian export, 320 px, CPU, on `weights/best.pt` (the trained checkpoint): clean 0.0426, brightness x0.5 0.0225, brightness x1.6 0.0369, gaussian radius 2 0.0274, motion 15 px 0.0223, JPEG q30 0.0401, downscale half 0.0614, upscale 1.5 0.0500, rotation 5 degrees 0.0092 (mAP@0.5) |
| What it is not | 30 images is a direction, not a measurement; the downscale result above clean is a subset artefact and is reported as one; the absolute numbers are low because the checkpoint is weak on Egyptian roads, not because of the transformations; inference at 320 px on CPU is not the application's setting. All of this is in `docs/ROBUSTNESS.md` |

## 5i. Performance measurement (2026-12-13)

| Check | Result |
| --- | --- |
| The harness | `eval/performance.py`: per-image latency after warm-up, median and 95th percentile, the preprocess/inference/post-process split, end-to-end video FPS with decoding, peak RAM from the process high-water mark, model size, and a TFLite check that reports absent rather than estimating |
| The run | 20 real Egyptian test photos at 640 px on 1 CPU core, on `weights/best.pt`: mean 228.2 ms, median 224.6 ms, **p95 249.5 ms**, 4.38 image/s. Video: 4.28 fps end to end over 40 frames. Peak RAM 522.4 MB, checkpoint 21.5 MB |
| Hardware line | Linux 7.3.4 x86_64, 1 core, torch 2.14.1+cpu, CUDA False, ultralytics 8.4.236 |
| Not measured | GPU latency (no GPU) and TFLite latency (no TFLite runtime installed); both named in `docs/PERFORMANCE.md` rather than estimated |

## 5j. Shared test vectors across the applications (2026-12-13)

| Check | Result |
| --- | --- |
| The vectors | `configs/shared_vectors.json`, six cases: empty frame, one small crack, one large pothole, three classes mixed, six boxes saturating the count, low-confidence pothole. Each carries the expected severity score and level, area ratio, priority on local/arterial/highway, highest confidence band, and the RCI frame score and band |
| Web | Every vector reproduced exactly by `app/severity.py` and `app/rci.py` (6 parametrized tests) |
| Windows | A test asserts `desktop/ripdesktop/app.py` and `session.py` still import `app.severity` rather than copying the rule |
| Android | The Java constants, `levelFor` thresholds and `classRisk` map parsed out of `Severity.java` and compared with the Python values: all equal |
| Not verified | The Java is never executed - no Android test runner and no device - so the claim is "identical constants and thresholds", not "the phone produces these numbers". `docs/ANDROID_CONSISTENCY.md` records that, and that the RCI does not exist on Android |

## 6. What was NOT verified

State these honestly if you are asked.

- **Real training and real accuracy.** No GPU here, so no fine-tuning on RDD2022
  and therefore no accuracy figure. Everything about model quality comes from
  your Kaggle run.
- **Live camera with a physical camera.** The page renders, the component loads,
  and the "Start camera" button is wired to `getUserMedia`, but the frame loop
  was not exercised with a real device. Record the real frame rate yourself; do
  not quote a number for it.
- **Video analysis with a real road video.** The sampling code is unit-reachable
  and the page renders, but no real video was analysed here.
- **Windows and macOS.** Everything ran on Linux. The code avoids
  platform-specific paths, but the application was not started on Windows.
- **The live camera component.** It does not render here; see 5c. The labelling page no longer uses a component and was verified in a browser.
- **Keyboard shortcuts on the labelling page.** There are none: plain Streamlit widgets cannot receive key presses, so the page uses buttons instead.
- **Video with a real road video.** Tested with a synthetic clip built from two still images; the sampling and aggregation logic ran, but no real road footage was analysed.
- **The Arabic interface beyond what is listed in 5b**: chart axis titles, expander labels and longer paragraphs remain English.
- **Accessibility with a screen reader.** The alt text, table alternatives,
  contrast choices and keyboard order are implemented and were reviewed, but no
  screen reader pass (NVDA, VoiceOver) was run.

## 5d. Defect found and fixed after delivery: red and blue were swapped

**What was wrong.** `app/inference.py` converted the Pillow image to a numpy array
with `np.asarray(image.convert("RGB"))` and passed that array to Ultralytics.
Ultralytics documents that a numpy input is treated as OpenCV-ordered BGR and that
a Pillow input is converted from RGB. So every photo the app analysed reached the
model with its red and blue channels swapped. Boxes still appeared, which is why
nothing looked broken; the confidences and the class scores were wrong.

**How it was found.** Another agent compared the same checkpoint fed a Pillow image
directly against the app's own output on the same photo and reported different
confidences with the same boxes.

**The fix.** `DamageDetector.predict` now passes the Pillow image itself to
`model.predict`, converting the mode to RGB first. Verified here:

| Path | Top four confidences on the same photo |
| --- | --- |
| App before the fix (numpy array), 320 px | 0.962, 0.952, 0.948, 0.946 (230 detections) |
| App after the fix (Pillow image), 320 px | 0.961, 0.950, 0.946, 0.945 (233 detections) |
| Ultralytics called directly with the same Pillow image, 320 px | 0.961, 0.950, 0.946, 0.945 (233 detections) |
| App after the fix, 640 px (the interface default) | 0.974, 0.971, 0.968, 0.967 (486 detections) |
| Ultralytics called directly, same image, 640 px | 0.974, 0.971, 0.968, 0.967 (486 detections) |
| Old numpy path, 640 px | 0.978, 0.971, 0.968, 0.967 (484 detections) |

The rows that match exactly are the point: the app now produces what the library
produces, with nothing in between. The 640 px row was also reproduced through the
browser: a saved inspection in the app's own database holds 486 detections with
those same top four confidences.

**Honest note on the size of the difference.** On this synthetic test image, which
is almost greyscale, swapping red and blue barely moves the numbers. The defect is
real because the library documents the order it expects, and on a colour photo it
shifts confidences and class scores further than it does here.

**Regression test.** `tests/test_inference_channels.py` records the object the
detector hands to the model and fails if it is ever a numpy array again, plus a
test that the pixels arriving at the model are the pixels in the photo. The old
code fails the first test immediately.

**Second effect.** The desktop application loads `.pt` checkpoints through the same
`DamageDetector`, so it had the same swap and is fixed by the same change. Its ONNX
backend was already correct.

## 5e. Survey mode, threshold view, model card, desktop merge

| Check | Observed |
| --- | --- |
| Survey mode, end to end | Browser test: created "El Haram street, northbound" at a typed location, added three photos, pressed Analyse. Page reported "Analysed 3 photo(s) into survey #1", 3 photos, 1528 defects, worst severity 82.6. The database holds three inspections (RIP-20261211-00007/8/9) linked to survey 1 with positions 1-3. The counts come from the smoke checkpoint on synthetic images, so they prove the grouping and the summary arithmetic, not the model |
| Survey summary source | Unit tested against records written through `save_inspection`: only the survey's own inspections are counted, per-class and per-severity counts match, the worst photo is the highest severity score, and an unnamed survey is refused |
| Threshold page, real data | Browser test with a sweep produced by `eval/threshold_sweep.py`: the chart draws, the page prints which weights and dataset produced it, and it warns that the best measured F1 (0.0575 at confidence 0.05) sits at a different threshold than the one in use (0.25). The sweep file behind that session is **not committed**, so this row cannot say which checkpoint produced it, and 0.0575 is not a figure for `weights/best.pt` until the sweep is re-run on it |
| Threshold sweep correctness | A first version called `val()` once per threshold and returned identical precision and recall for every threshold after the first, because Ultralytics reports mean precision and recall at the F1 peak. Rewritten to validate once and read the measured precision-recall curve at each threshold; the values now differ per threshold, and mAP is reported once because it does not depend on the threshold |
| Model card generation | `python eval/model_card.py` writes `docs/MODEL_CARD.md` from the artifacts. It reads the committed run at `runs/rdd2022_yolov8s_30ep/` (`args.yaml`, `run_log.json`) and `eval/results/metrics.json`, and prints 30 of 30 epochs completed, best epoch 30 by mAP@0.5:0.95, overall precision 0.6182, recall 0.5368, F1 0.5746, mAP@0.5 0.5682 and the per-class P/R/F1/mAP rows, with the evaluation protocol (confidence 0.001, IoU 0.6) stated. If a smoke `args.yaml` is ever the only one it can find, it labels those values as the smoke run's and says they are not the shipped model's settings. Sections whose source file is missing read **Not measured** |
| Interface | One design system in `app/styles.py` (colour, type, spacing and radius tokens, one stylesheet, and the shared header, empty-state, brand and navigation-label components), a grouped sidebar with the app name, language switch and sign-out fixed above a navigation list that scrolls inside its own box, and the same page header on every page via `app/ui.py`. Streamlit's menu, deploy button, toolbar, status widget and footer are hidden. Verified by screenshotting all 20 pages in a real browser before and after the change at 1440x900, and re-shooting the five pages a demonstration uses (Dashboard, Defect register, Risk ranking, New inspection, Camera snapshot) after the final round of fixes. `tests/test_styles.py` covers the components, not the pixels. |
| Model card honesty | Unit tested: missing sources produce "Not measured" sections, and a metrics file that exists is reproduced with its values, including a per-class row |
| Desktop application | Merged unchanged from the delivered zip (27 files). Its own suite: 17 passed, 1 skipped (the skip needs an exported `desktop/models/best.onnx`). Not run here: no display and no ONNX model, so the window was never opened |
| Test collection after the merge | Both test folders are packages named `tests`, so a bare `pytest` could not import either suite. Added `pytest.ini` with importlib import mode and `testpaths = tests`; the desktop suite runs explicitly with `pytest desktop/tests` |

