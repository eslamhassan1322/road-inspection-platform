# TASK_STATE

Updated after every major stage. Newest entry first.

## Between two passes: what changed, and what nobody looked at (2026-12-13)

The pass view says what one pass found and where. `app/progress.py` answers the question the
along-road work exists for: two passes on one segment, what is still open, what is new, and which
stretches were never looked at.

A **pass** is the records on one segment from one survey when they carry a survey id, and otherwise
the records from one day. The page prints which grouping it used, so the reader is never guessing
which records were driven together.

The three lists reuse the defect register rather than inventing a second matching rule: **still
open** is a defect with a visit from both passes, **new** has a visit only from the second, and
**not seen again** has a visit only from the first. Not seen again is labelled **Potentially
Repaired: not seen again, which is not a repair**, and a confirmed repair is reported as confirmed
only because the register already holds one with its evidence. A test asserts the word "fixed"
never appears in that reading.

**Only placed records are evidence.** A record that could not be placed on the segment - off the
road by more than its accuracy and the segment's tolerance justify - is still part of its pass, but
its defects say nothing about where along the segment they are. Counting them inflated both "new"
and "not seen again" at once, so the three lists use placed records only, and the records that
could not be placed are listed at the end of the section with their coordinates and the reason. The
page also states the matching rule: two sightings are the same defect only when the register
matched them within the sum of their recorded accuracies, or a person linked them.

The **strip** has three states, each with its own colour and its length printed: covered on both
passes, covered on the first pass only, and no placed record on either. Coverage is the width a
record's own accuracy plus the segment's stated tolerance justify, around each placed record - not
the distance between records. Two records 400 m apart therefore leave a gap between them, which is
what they should leave, and a test pins that a mid-gap position reads as a gap rather than being
snapped to a neighbour. Nothing interpolates.

**Verified.** 507 tests pass, 1 skipped (9 new in `tests/test_progress.py`: grouping by survey and
by day, a defect on both passes, one only on the second, one only on the first with its reading,
two sightings beyond the combined accuracies staying two defects, the three-state strip summing to
the segment length, a mid-gap position reading as a gap, the window rule, and refusing to compare a
pass with itself). Read in a browser on the seeded data: `Grouped by day and day. 791 m of
segment, 26 m with a placed record on at least one pass, 765 m with none`, with 1 still open, 2 new
and 1 not seen again, and the strip's legend printing `covered on both passes: 26 m` and `no placed
record on either: 765 m`.

The demo seed gained a second, earlier pass on the northbound segment so this view has something
real to show: one defect seen on both passes, one seen only on the first, two new.

## Privacy coverage: every surface a photo reaches (2026-12-13)

The 90-day photo window was true of one surface and described as if it were true of the system.
It is now a table in `docs/PRIVACY.md`, section 2a, with the same list in
`privacy.retention_policy()["surfaces_reached"]` so the code and the document cannot drift.

Reached by `python -m app.privacy retention --apply`: the live database's `inspection_images`
(older than the window, or `--days 0` for all), and - since this audit - a photo whose record was
deleted, which is reported as its own reason. That case cannot arise normally, because
`inspection_images.inspection_id` cascades, so it is there for a database written with foreign
keys off.

Not reached, each named rather than implied: a second database file (the desktop app's `--db`
path, an API installation elsewhere) unless the command is given the same path; database copies
in `data/app/backups/`, which the backup prune only bounds to the newest 30; a sync bundle
exported with `include_images=True`; the report PDF, which carries the annotated image; and a YOLO
labelling export, which is a dataset on disk.

One real fix came out of the audit: the **JSON export carried the photo bytes** as a Python repr
of the JPEG, because the record dicts hold the images and the export dumped them. It now carries
`images_included: false`, `has_original_image`, `has_annotated_image` and a sentence saying where
the photos live. A test asserts no image bytes survive in the file.

The same question was asked of the sync bundle, which carries photos by design when
`include_images=True`. It declared `includes_images` at the top, which is not enough because a
recipient opens a record rather than a manifest, so each record carrying a photo now carries an
`images_note` naming the base64 copies, saying they are the copies this application stored, and
saying that no retention rule reaches them once the file leaves the machine. `docs/PRIVACY.md`
section 2b records the JSON defect and its fix by commit, rather than reading as though the
document were always right.

**Verified.** 494 tests pass, 1 skipped (5 new: the cascade deleting photos with their record, the
orphan branch, the reason recorded per photo, retention leaving the record's facts alone, the
policy naming every surface, and the JSON export carrying no bytes).

## A reproducible demo seed, and every seeded row says so (2026-12-13)

`python -m app.demo_seed` writes the demonstration dataset: one road, two segments with geometry
and stated tolerances, three inspections (one placed, one unplaceable with its reason, one on the
other segment), their detections, and an alert moved to Under Review. It is deterministic, so the
same command produces the same database and the screenshots stay reproducible.

Every row it writes carries the seed name in its own row, in a new additive `seeded` column on
inspections, detections, alerts, roads and road_segments. That is the point: a seeded priority or
a seeded coordinate must not be able to pass as a measured one after it leaves this machine, and a
settings row listing a seed run would vanish the moment somebody exported a CSV.

Two refusals, both about not destroying real work: it will not touch a database that already holds
rows unless `--replace` is passed, and it will not touch rows seeded by a **different** seed name
even with `--replace` unless `--force-other-seed` is passed too. `--replace` deletes only rows
carrying a seed name, so a real inspection in the same file survives it. The seed also uses its own
road name, "Demo Ring Road", so it cannot collide with a road somebody typed.

The History page prints the count, not a hint: "3 of the 11 inspection(s) on this page are seeded
demo rows, not measured inspections (seed: demo-2026-12-13)", and an opened seeded record says so
above its details.

**Verified.** 488 tests pass, 1 skipped (6 new in `tests/test_demo_seed.py`: every row marked, the
same command producing the same records, the refusal without `--replace`, `--replace` keeping a
real record, the refusal on a different seed name and the override with the second flag, and the
counts). Run against the working database: `roads 1, segments 2, inspections 3, alerts 1` with
`inspections: 3 seeded of 11`, and a second run refused. The banner was read in the browser.

## A browser fix, judged before it becomes a coordinate (2026-12-13)

The audit's item 13 listed the browser geolocation button as a deliberate omission. It exists
now, as a static component (`components/geolocation/index.html`, plain JavaScript, no build step,
no network) that hands the fix back to `app/geolocation.py`.

The rule is a refusal, not a convenience: a fix with no reported accuracy is refused because it
cannot be judged; a fix wider than the selected segment's **stated tolerance** is refused with
both numbers in the sentence ("Accuracy +/-120 m is wider than this segment's 8 m tolerance");
and a fix with no segment selected is accepted but marked as **not judged against any
tolerance**, so it never reads like one that passed. Nothing is written until a person presses
"Use this fix", and the browser's own accuracy and timestamp are stored unrounded.

What the record keeps: `gps_source='device'`, the coordinate, `gps_accuracy_m`, `gps_fixed_at`,
and `gps_judged_against` ("segment 2, tolerance 8 m", or NULL when nothing judged it).

When the component is missing, `geolocation.available()` is false and the page prints the reason
instead of drawing a button that would do nothing; the typed and pasted paths are untouched.

**Verified.** 482 tests pass, 1 skipped (9 new in `tests/test_geolocation.py`: no accuracy, wider
than the tolerance, the boundary at exactly the tolerance, no segment, a segment with no stated
tolerance, a browser error, the fields stored verbatim, what was judged, and a missing
component). In a real browser with a granted fix of +/-120 m: with no segment the page showed the
fix, the accuracy and the "not judged" sentence with Use and Discard; with the 8 m segment
selected it showed the refusal and no way to use the fix. Screenshots inspected.

**Verified in a browser with the component removed.** The directory was moved away, the app
started without it, and the New inspection page said "The browser fix button is unavailable
because the location component is not installed on this server. Typing or pasting a coordinate
below works exactly as it always has." No iframe and no dead button; a typed coordinate still
produced "This record will carry: 30.050000, 31.060000, typed by the inspector, accuracy not
recorded, fix time not recorded", and the paste box still read a coordinate.

## Confidence categories: a queue hint, and thresholds that are settings (2026-12-13)

The audit's item 19 was open on two points: no "Needs review" category, and the band thresholds
were constants. Both are closed, and neither touches the review flow.

**The band is untouched.** High, Medium and Low still say only how sure the detector was about a
box, and the sentence saying it is not a risk score is still beside them.

**A review state sits beside it** (`app/review_state.py`). It is a queue hint, and it names which
of three stated conditions fired rather than saying "needs review" and stopping: the confidence
band is Low, the photo failed the quality gate the project already applies, or the class is one
the trained model cannot support (the Egyptian export measured D10 and D20 as unsupported; the
list is a setting so it can follow the model). It changes no band, no severity and no priority,
and the rule is deliberately closed: a fourth condition gets written down here first.

**The thresholds are settings** (`app/settings.py`). The shipped 0.70 and 0.45 are the defaults;
they are edited on the Threshold trade-off page behind `settings.manage`, and every change is
appended to `settings_events` with the name of the person who made it - the same append-only
shape as the defect history, with triggers that refuse an update or a delete. Every record stamps
`bands_json`, so a band computed at 0.60 is still read at 0.60 after the installation moves to
0.70, and the report says which thresholds it used. Every page that shows a band carries the
banner when they are not the shipped ones.

**Verified.** 473 tests pass, 1 skipped (9 new in `tests/test_band_settings.py`: defaults, the
name requirement, the range and ordering refusals, the append-only trigger, the band at other
thresholds, each review-state condition and the combination, the promise that the review state
moves nothing, the per-record stamp, and the CSV carrying each record's thresholds). In a
browser: the History page shows the banner and the two new columns, with a D10 at 62% reading
**High** because the record was stamped at 0.60/0.40, and the Threshold trade-off page shows the
current values, the editor and the history with both changes against "Eslam".

**The detection table, fixed.** Nine columns in a half-width column clipped the box coordinates and
cut the reason to "its class", which are the two things that table exists to show. It is now full
width and drawn inside a container that scrolls sideways, with confidence and band in one cell and
the review state with its reason in another. Checked at 1500 px, where every column is visible, and
at 980 px, where the reasons read in full and the box columns are reached by scrolling.

**Not demonstrated.** The band thresholds are drawn as vertical lines on the same axes as the
measured curve, but this checkout has no `eval/results/threshold_sweep.json`, so there is no
curve to draw them on yet.

## Demo data in the local database

`data/app/inspections.db` is gitignored and is what the screenshots are taken against. Some of
its rows were seeded rather than produced by an inspection, and the seeded ones say so:

* records 7 and 8 on the southbound segment carry `source_name` "southbound.jpg" and the
  severity reason "seeded for the ranking page". They share one coordinate on purpose, which is
  why both project to 385.2 m along the segment; three distinct fixes on the same segment give
  96.3 m, 385.2 m and 742.1 m, so the projection separates them;
* the priorities on the older records were not typed in: they were computed with
  `app.severity.priority` from each record's own severity score and road type, the same rule the
  application applies at save.

Nothing here reaches the repository. If a database is ever shipped, these rows have to be
labelled inside the file, not only in this note.

## Risk ranking: which stretch comes first (2026-12-13)

The audit's item 18 was In Progress because two pieces were missing: a ranking page and a
safety-report export. Both exist now.

`app/risk.py` orders segments by the highest `priority_score` already stored on their records,
then by how many of those records sit at or above 60, then by open alerts, then by name. It
computes no new score: every number it uses is printed, and each row names the record that
justifies its position. A record with no stored priority counts as **unscored**, never as
zero. Ties are the place a ranking quietly becomes arbitrary, so each row says which rule
kept it above the next one, and a full tie says the name decided it.

There is deliberately no defects-per-kilometre figure. Dividing by length would be a new
formula, and it would let a 300 m segment outrank a 5 km one on arithmetic rather than
evidence; length and measured length are printed beside the ranking as facts instead.

The page carries the caveat in its own box above the first number, and the PDF carries it as
the first thing on the page, because a report headed "priority" leaves the building and gets
read as a safety judgement otherwise. `safety_report_pdf` writes the ranking or one segment,
uncompressed so what it says can be read back in a test.

**Verified.** 464 tests pass, 1 skipped (10 new in `tests/test_risk.py`, including the three
tie cases). The page was driven in headless Chrome and inspected, and both PDFs were rendered
and read as pages.

## One set of rules across three applications (2026-12-13)

Section 8 asks for consistent severity, priority, condition-index and status rules across web,
Windows and Android, and for shared test vectors run across the applications.

`configs/shared_vectors.json` is that file: six cases, each a frame size plus boxes, with the
expected severity score and level, area ratio, priority on all three road types, the highest
confidence band, and the Road Condition Index frame score. The cases are chosen to hit the
parts of the rule that are easy to get wrong - an empty frame, one small crack, one large
pothole, three classes mixed, six boxes that saturate the count component, and a
low-confidence pothole where the confidence floor decides the level.

`tests/test_shared_vectors.py` holds each application to it:

* **Web** is the reference, and the test asserts it reproduces the committed file, so a change
  to the rule fails unless the vectors are regenerated on purpose.
* **Windows** imports the same modules, so there is nothing to drift; a test asserts the
  import is still there, which is what stops somebody copying the rule into the desktop app.
* **Android** re-implements the rule in Java, so a test parses the Java constants, the
  `levelFor` thresholds and the `classRisk` map and requires them to equal the Python values.

**What is not claimed:** the Java is never executed. There is no Android test runner and no
device here, so the Android claim is "the constants and thresholds are identical", not "the
phone produces these numbers". `docs/ANDROID_CONSISTENCY.md` says so, and names what would
close it: a JVM test loading `Severity.java` against the same JSON. It also records that the
Road Condition Index does not exist on Android at all, so that field is checked on web and
desktop only.

## Performance: what one CPU core actually does (2026-12-13)

Section 9 asks for CPU and GPU inference time, mean and p95 latency, end-to-end video FPS
including decoding, peak RAM, model size and TFLite latency, with the hardware always named.
`eval/performance.py` measures the ones this machine can measure and reports the rest as
absent with the reason.

On this container - Linux 7.3.4 x86_64, 1 CPU core, CPU only, torch 2.14.1+cpu,
ultralytics 8.4.236 - at the application's 640 px: mean **228.2 ms**,
median 224.6 ms, p95 **249.5 ms**, 4.38 image/s over
20 real Egyptian photos; **4.28 fps end to end** on video with
decoding included; peak RAM **522.4 MB**; checkpoint 21.5 MB.

GPU latency and TFLite latency are **not measured**: no GPU, and no TFLite runtime installed.
`docs/PERFORMANCE.md` says so in those words rather than estimating either, and keeps the
real-device gap open.

## Robustness: what a degraded photo does to the model (2026-12-13)

Section 9 asks for controlled robustness testing - brightness, gaussian blur, motion blur,
JPEG compression, downscaling and upscaling, small rotations - with the result reported per
condition. `eval/robustness.py` does it: each condition is applied to the same images with
the same untouched labels, and Ultralytics' own val scores each variant, so a change in the
number is the model's tolerance and nothing else.

Measured on the Egyptian export (30 test images per condition, 320 px, CPU only), mAP@0.5:

| Condition | mAP@0.5 | Change |
| --- | --- | --- |
| clean | 0.0426 | - |
| brightness x0.5 | 0.0225 | -47% |
| brightness x1.6 | 0.0369 | -13% |
| gaussian blur, radius 2 | 0.0274 | -36% |
| motion blur, 15 px | 0.0223 | -48% |
| JPEG quality 30 | 0.0401 | -6% |
| downscale to half and back | 0.0614 | +44% |
| upscale 1.5 and back | 0.0500 | +17% |
| rotation 5 degrees | 0.0092 | -78% |

The direction is the interesting part: dark, motion blur and a small rotation are what this
checkpoint cannot tolerate, while JPEG compression at quality 30 costs almost nothing. The
downscale result is a small-subset artefact and `docs/ROBUSTNESS.md` says so rather than
recommending it: 30 images is a direction, not a measurement, and the absolute numbers are
low because the model is weak on Egyptian roads (`docs/EGYPTIAN_DOMAIN_SHIFT.md`), not
because of the transformations.

`docs/ROBUSTNESS.md` is the generated report plus what the test does not say. The JSON is
committed at `eval/results/robustness.json` so the table can be regenerated rather than
trusted.

## Along the road: where on a segment a record sits (2026-12-13)

The last piece of Phase 1 that is mine: continuous GPS tracking along a segment. A segment
had a start and an end and nothing else, so "where along the road" was only ever a straight
line between two fixes, and on a bend that line is short by up to a fifth.

**What exists now.**
* `segment_points`: a segment's geometry is an ordered list of points. Two points is a
  straight chord between the ends a person typed; more points is a path, and the projection
  walks the legs. The projection function took a list of points from the first line of code,
  so the chord is the degenerate case rather than a second code path.
* `geo.project_onto_path` returns distance along the path and perpendicular offset, and it
  refuses more than it places: no coordinate, no recorded accuracy, fewer than two points, a
  segment with **no stated tolerance**, or an offset larger than the fix's accuracy plus that
  tolerance. A refused record is never clamped to the nearest end, because that would put it
  somewhere it was not seen.
* `road_segments.tolerance_m`: the width a person states for the road. It is required for
  placement, deliberately: the path points are a definition and cannot supply an accuracy, so
  a tolerance inferred from the fix would let a poor fix widen the road until it fit.
* `inspections.along_m` and `offset_m`, written on every save when the projection is trusted,
  NULL when it is not. The coordinate itself is never moved.
* The roads page gains a geometry editor (paste `lat, lon` per line, tolerance beside it) and
  a pass view: the records in along-road order with the segment's own sentence - "3 points,
  1067 m - a path; tolerance 8 m" or "2 points, 963 m - a straight line between two points" -
  and the unplaced records listed separately with their reasons, so gaps stay gaps.

**The migration.** Existing two-endpoint segments become their own two points, in order, with
no coordinate invented. A segment whose endpoints are missing or invalid is kept with no
geometry, and segments without a stated tolerance are named rather than given one. Run
against a database with four segments: `2 segment(s) now have a two-point path`, and the
other two kept and named; a record saved afterwards placed at 481.5 m along with 0 offset.

**Two things it now also does, both added facts.** The Road Condition Index gains a "length
measured" column beside the inspection count: the stretch between the first and the last
placed record on each segment, over the segment's length, with unplaced records counted as
gaps. It is computed in `rci.measured_length` and deliberately kept out of the score, because
a road looked at over 40 m and a road looked at over 4 km would otherwise be scored as if the
evidence were the same. One placed record measures 0 m, and the caption says why.

`python -m app.backfill_along` fills in positions for records saved before placement existed
and writes `backfilled_at` on every row it touches, so a position worked out months later
cannot pass as one recorded at capture. Rows the projection refuses are listed with their
reasons and left alone.

**Records that predate it.** A record saved before this existed has no stored position, and
calling it "off the road" would be a claim nothing supports. The pass view projects it from its
stored coordinate and says how many it did that for, without rewriting the row.

**Verified.** 434 tests pass, 1 skipped (23 new in `tests/test_along_road.py`): the
projection against hand-computed values on a path with a bend, every refusal, the migration
on a legacy database, and the pass view's ordering and gaps. The roads page was driven in
headless Chrome with three seeded records placed and four refused, and the screenshot shows
the sentence and the gap table.

## Never compare across versions silently (2026-12-13)

Section 7 of the specification asks that every inspection preserve the model and dataset
version, and that results from different model versions are never compared without
identifying the difference. The stamps were already on every record (`app/versions.py`,
commit 6eb0196). The rule was not enforced anywhere: the before-and-after comparison, the
road trends page and the road condition ranking would happily compare a record made by one
checkpoint with a record made by another and say nothing.

`versions.compare` now returns the difference in a sentence a person can read, naming only
the fields that actually differ - checkpoint, model version, dataset version, application
version - with the number of records behind each. Two records that are both `unversioned`
agree, and are treated as comparable, because that agreement is honest.

It is shown **where the comparison is read**, not in a provenance panel:

* the before-and-after section on the inspection page, above the link action, as an error
  banner when the two records came from different versions;
* the road trends page, above the chart, when the history spans more than one version;
* the road condition page, above the ranking, when `database.version_fingerprints` finds
  more than one set of stamps in the database - because a ranking that mixes models ranks
  models as well as roads.

10 new tests: the warning names both checkpoints and only the fields that differ, two
unversioned records are comparable, an unversioned record against a versioned one is not,
the fingerprint query counts records per combination, and a road history carries the stamps
a trend needs. Verified headlessly: a road seeded with two checkpoints raises the banner and
prints "checkpoint best.pt@11111111 (1 record(s)); checkpoint best.pt@22222222 (1 record(s))".

## Accounts and the five roles (2026-12-13)

The audit's last item, and the largest. `app/auth.py`: a user store, PBKDF2-HMAC-SHA256
password hashing (240,000 iterations, per-user salt, constant-time compare, parameters
stored with the hash), an append-only access log that SQLite refuses to rewrite, the five
roles from the 12 December specification, and one permission per page.

**The gate, not the menu.** The sidebar only offers the pages a role may open, and the same
check runs again before routing, because a navigation list is a convenience. A page with
**no** permission mapping is **refused**, and a test fails if the application grows a page
that `PAGE_PERMISSIONS` does not know about - the failure mode that matters is a page added
later with no gate.

**The public demonstration had to keep working.** A login wall in front of the deployed app
would break the thing the project is demonstrated with, so while the user store is empty
the application runs as one labelled identity, `demo (no accounts configured)`, holding the
Inspector role: it can inspect and read, and the administrative pages are refused. The
state is printed in the sidebar, not only in the docs, so a deployment cannot be mistaken
for a secured one. `RIP_DEMO_READ_ONLY=1` turns the same mode read-only for a public
deployment that should never accept a write. As soon as one account exists the mode flips
to accounts and nothing is reachable without a role.

**Walked, not just asserted.** Each of the five roles was signed in through the real
application with `streamlit.testing`, and the pages offered differ per role as they should:
Administrator 20, Inspector 15, Engineer 12, Supervisor 11, Viewer 9. Each role's forbidden
page was then refused with a message naming the permission and the role - Backup and sync
for the Inspector, New inspection for the Engineer, Review for the Supervisor, New
inspection for the Viewer - which is the negative case a permission table alone would not
catch.

**Still missing, and in `docs/AUTH.md`:** no password reset, no lockout or rate limiting, no
session expiry, no per-record ownership, and the API keeps its own two scopes rather than
using these users.

## Privacy controls: a written policy, and blurring that leaves the road alone (2026-12-13)

The audit's privacy item. Two halves, and only one of them was about code.

**The written retention policy** is `docs/PRIVACY.md`: what is stored and where, how long
each thing lives, who can see it today, and - the part that makes it worth reading - what
is **not** protected. No encryption at rest, no logins yet, no audit log of reads, no
plate blurring. The numbers in it are the numbers `app/privacy.py` uses, and a test fails
if the document and the module disagree about the window.

**The controls it describes are enforced, not just written:**

* A stored photo has a **90-day life**. `python -m app.privacy retention --days 90
  --apply` deletes the photos past it and keeps every record, and the Backup and sync page
  offers the same action. It does not fire on its own: nothing here runs in the background,
  so an automatic deletion would be a surprise, and the command prints what it will remove
  before it removes it.
* **Face blurring**, off by default, on the copies that are stored only. Detection runs on
  the photo as it was taken, so blurring can never change what the model found. The record
  carries `privacy_json`: whether the photo was blurred, how many faces were found, at what
  threshold, which regions were pixelated - or that the detector was unavailable, or that
  no face was found. It never claims a blur that did not happen.

**The threshold is the interesting number.** YuNet at 0.85 was chosen from a sweep on the
project's own Egyptian road set, because the requirement is that the road itself is never
blurred: at 0.60 it fired on 7 of 300 road photos, at 0.85 on 0 of 300 while still finding
every face in three test portraits. Over all 3,563 photos at 0.85 it fired once, and that
detection is a real face - a woman at the edge of a frame, cropped and inspected by eye.
The model is 232 KB, committed at `app/models/` with its MIT licence and SHA-256, so
blurring works offline and on the deployment.

The property that matters is tested rather than asserted: `blur_regions` copies every pixel
outside the face boxes through unchanged, and the test compares them byte for byte.

**What is not there, and says so:** licence plate blurring. No plate detector in this
environment, no annotated plate data, and a brightness-and-shape heuristic would blur lane
markings and miss a plate at an angle - it would look like it worked. `docs/PRIVACY.md`
names what would make it real.

## Two-way sync: merge facts, never fields (2026-12-13)

The audit's item 27, taken as the owner's pick #2 and split in two. This is part (a): the
identity work, the bundle, the merge engine and its tests. Part (b) - the Backup and sync
page, peers, run history and the contested badges - is not started, deliberately.

**What was wrong.** Sync was one-way and additive. A bundle carried inspections,
detections and tracks; reviews, alert history, surveys, roads, segments and the defect
register did not travel at all. A second machine therefore could not hold the same picture,
and there was no rule at all for what happens when two machines both changed something.
Worse, an import rebuilt the defect register locally, so the same pothole got a second
identity on the second machine.

**The rule now.** A merge merges sets of facts, never fields:

* **Identity.** Stored uids for rows a person can edit (inspections, defects, roads,
  segments, surveys, alerts; the database fills one with a trigger if a code path forgets).
  Content identity for rows written once and never edited (detections, reviews, detection
  decisions, alert and defect events, visits, tracks) - `app/identity.py`. A detection gets
  its content uid at birth, which is what lets a review recorded on one machine point at the
  same detection on another.
* **Nothing is overwritten.** A row that arrives for a uid already present never replaces
  the local row. Different content becomes a row in `sync_conflicts` with both versions and
  a flag in `sync_contested`.
* **Deletion travels as a tombstone.** `delete_inspection` still deletes the row and keeps
  the file small; the tombstone stops the record being imported back. A tombstone may only
  name a record or a definition - never a review, an event or a visit, because those are
  history.
* **Defect identity across machines is proposed, not merged.** Two defects with the same
  class whose anchors are within the sum of their recorded accuracies get a proposal; a
  person confirms or declines. Merging by proximity automatically would undo the rule the
  register exists to enforce.
* **The clock does not order facts.** Timestamps are displayed and order one machine's own
  history; they never decide between machines. Each device keeps a monotonic sequence.
* **A contested decision is not a label.** `database.training_export` leaves contested
  detections out and its manifest names how many were withheld and why.

**A real bug the merge found.** `save_inspection` joined `severity_reasons` with " | " even
when the value was already the joined string a bundle carries, so every imported record had
its reasons spread over their own characters ("a |   | r | e | a | s | o | n"). Fixed, and
rows already stored that way are repaired when the database opens, because the damage is
exactly reversible.

**Verified.** 395 tests pass on main, 1 skipped (23 new in `tests/test_sync_v2.py`, 7 in `tests/test_sync_ui.py`), including commutativity
(A then B equals B then A), tombstone suppression, the three contested states, and the
training export's withheld count. All 20 Streamlit pages render with 0 exceptions on a
seeded database after the schema change.

**The import button was clicked through in a browser**, not only tested in-process: the app
was started with `streamlit run`, driven in headless Chrome, a real version 2 bundle from a
second database was uploaded, checked and imported, and the page reported `Imported 1
record(s); 0 were already here; 0 conflict(s) recorded; 0 suppressed as deleted; 0
rejected.` The database then held both machines' records. That run found a real bug: the
import set its success message and then called `st.rerun()`, which discarded the message, so
the database changed and the screen said nothing. The result is now kept in session state
and shown on the next run.

**Part (b), the page work.** The Backup and sync page now shows this machine and the
machines it has imported from, the import history with its counts, and a conflicts section
that renders each conflict with the subject in words (the record and its location, the
defect and its class, the detection and its box), the two versions field by field with the
differing fields only, and a resolve control that requires a name and a note. For a
defect-identity proposal the action is merge or not, and a merge moves the visits, marks
the absorbed row `merged_into_id`, and writes an event naming the person on both rows.
`defects.merge_defects` refuses a merge without a name, without a note, of the same defect,
or across two classes. Contested subjects are badged on Review (a count and a sentence
saying they are out of the training export), on Defect register (a Sync column), and on
Risk alerts. `app/sync_report.py` builds the display rows; `tests/test_sync_ui.py` covers
them.

**Still not done.** No transport - a bundle is still a file a person moves. No automatic
merging of defects, surveys or roads: every merge is a person's.
## The analytics page: the numbers in one place (2026-12-13)

The audit's analytics item. The complaint was never that the numbers were wrong: it was
that they were scattered. Totals lived on the dashboard, direction on the road trends
page, geography on the map, ranking on the road condition index, and answering "how is
the network doing" meant opening four pages and holding four answers in your head.

**What exists now.** `app/analytics.py` gathers them and adds no formula of its own.
Totals and confidence bins come from `database.summary`, road scores from
`rci.score_road` over the same per-road rows the road condition page uses, geography
from `database.district_counts` and `database.geo_summary`, the work queues from the
alert and defect registers. `app/analytics_page.py` draws them and the sidebar gains one
entry, **Analytics**, beside the dashboard. Nothing was removed: the four pages that had
the numbers keep them, and the page links to each for the deeper view.

**The honesty rules the page keeps**, each with a test behind it:

* An empty database reports zeros and empty lists. No demonstration figure is shown
  while the tables are empty.
* A month with no inspection is **absent** from the series, not zero. Filling it would
  draw a trend line through a period nobody inspected.
* Severity grades an inspection, not a box, so "defects by severity" counts the
  detections recorded by inspections at each level, and the page says so. A level with
  no records is listed with zeros rather than dropped.
* An unscored priority is counted separately from a priority of zero, because zero is a
  real answer from the rule and "no score" is not.
* A road score from one visit keeps the **provisional** flag `rci` computes; the
  analytics page cannot promote a single photo to a road condition.
* "This month against last month" compares two real months. When there is only one
  month, it says so instead of estimating the other.

**Evidence.** 17 tests in `tests/test_analytics.py` assert every figure against a
hand-counted seed of three inspections, not against another query. The whole suite is
327 passed. The page was driven headlessly through `streamlit.testing` with the real app
(0 exceptions, 20 pages in the sidebar) and inspected in a browser against a 44-record
seeded database, where two defects were found by looking at it: a zero-anchored y axis
that flattened the condition trend, and a raw timestamp column.

## The dataset quality gate: numbers about the data (2026-12-13)

The audit's dataset-quality item, taken as the project owner's pick #1. The question it
answers is "how do you know your data is any good", and the answer has to be numbers
rather than a checklist.

**What was wrong.** The pipeline verified images and labels and printed a class
distribution, and that was the whole answer. Nothing measured the majority-to-minority
ratio, the resolution actually handed to the model, whether the same frame appeared twice
or in two splits, whether boxes were valid, or which of the model's four classes the
dataset could speak to at all.

**What it is now.** `data/quality_gate.py`, one command over any YOLO dataset (both the
standard `images/<split>` layout and this project's `<split>/images` one):

* class balance per split and per class, the imbalance ratio, images with an empty label
  file, and classes with no ground truth;
* resolution: short side min/median/max, distinct sizes, share below the floor;
* duplicates in two stages - a 64-bit difference hash proposes candidate pairs, a 32x32
  correlation confirms them - separating byte-identical files, the same picture saved
  twice, and near duplicates within a split (expected for video frames) from near
  duplicates *across* splits (leakage, rejected). The confirmation is required for every
  candidate, including an identical hash: two frames of a stationary camera hash alike and
  are not duplicates;
* label geometry and pairing: boxes outside the image, zero-size and sub-threshold boxes,
  class ids outside the list, unparseable lines, one box annotated twice, whole-frame
  boxes, images without a label file, label files without an image;
* class mapping against D00/D10/D20/D40, including how many instances come from a source
  class that maps onto more than one model class, which is the union rule that has to be
  printed beside every Egyptian number;
* a fixed, seeded human sample and a contact sheet with the boxes drawn, because whether
  a box sits on damage is not a machine check, and the report says that step is owed.

Every check carries a severity, the report lists what the gate would reject and why, and
the command exits non-zero when a check rejects, so it can gate a script. It reads only:
`tests/test_quality_gate.py` asserts that no file in the dataset changes.

**Run on the Egyptian export** (1,349 images, 3,131 boxes): verdict warn. No invalid
boxes, no missing labels, imbalance 1.03, resolution uniformly 640x640, no cross-split
near duplicates, and **no duplicates at all**. The first version of the check did report
one: `IMG_3998-1-_MOV-0261` and `IMG_3998-1-_MOV-0265`, four frames apart in one video,
hash identically because the camera was stationary. Their 32x32 correlation is 0.95 and
their mean absolute pixel difference is 13.7 of 255, so they are two frames, not one
picture twice - the gate was wrong and the fix was to require the correlation for an
identical hash too. Both frames stay, and the build script now drops a frame only when the
correlation confirms it (`tests/test_egyptian_prepare.py`).
D10 and D20 have no ground truth, which the report states instead of leaving a reader to
assume four classes were measured.

**Run on the synthetic RDD-shaped export** (21 images, 39 boxes, four classes): warn, with
every split and every class under the instance floor, which is exactly what a smoke set
should say.

**The floors** are this project's own: 30 images per split, 20 instances per class, 8:1
imbalance, 640 px short side, and the label geometry limits. They are recorded as
limitation 12 in `docs/ACADEMIC.md` and printed in every report.

**Not measured:** whether the floors are the right ones, and whether the labels are
correct. The gate cannot tell a box on a pothole from a box on a shadow; that is what the
human sample is for, and on this dataset it has not been done yet.

## Frame, survey and road: what a score is made of (2026-12-13)

The audit's Road Condition Index item, taken from the shortlist the project owner
approved (option A: the frame-versus-survey distinction and the coverage warning).

**What was wrong.** The index averaged every inspection of a road into one 0-100 number
and presented it as that road's condition. Two things followed. One photo of one pothole
produced a "road score" that looked no different on screen from a score built out of a
year of visits. And nothing on the page said how much evidence stood behind a number, so
a provisional figure could be quoted as though it were a measured condition.

**What it is now.** The arithmetic is unchanged - the same four weighted components, the
same bands, the same score for the same input. `tests/test_rci_levels.py` pins two exact
values produced before this change (99.4 for a clean record, 31.2 for a damaged one) so
that any future edit to the formula fails a test instead of quietly redefining a number
someone may already have quoted. What is new is the label and the evidence behind it:

* three levels, one arithmetic: `frame_score` for one photo, `survey_score` for one pass
  along a road, `score_road` for every inspection of that road. Each returns `level`,
  `level_label`, `coverage`, `provisional` and `label`.
* `coverage()` counts the inspections, the distinct days, the span in days and the
  surveys they belong to, and names what is missing when there is not enough.
* a road score is **provisional** until it has `MIN_INSPECTIONS_FOR_ROAD = 3` inspections
  on `MIN_DISTINCT_DAYS = 2` different days. Both numbers are this project's own and
  nothing validates them; `docs/ACADEMIC.md` limitation 12 says so.
* the page carries a warning naming how many road scores are provisional and why, adds
  `score type` and `evidence` columns to the ranking table, and a section that puts one
  road's frame, survey and road scores side by side so the difference is visible rather
  than asserted.

**Deliberate behaviour change, named.** A score that was called "road score" is now
called "provisional road score" when fewer than 3 inspections on 2 days stand behind it.
The number itself did not move, and no stored score is rewritten: the label is derived at
read time from the inspections. Anyone who quoted a number quoted the same number; what
they did not have was the evidence count, which is now printed next to it.

**Not measured.** Whether 3 inspections on 2 days is the right threshold. It is a
defensible minimum for one developer's project, not a validated one: nothing here
measures how many visits a road needs before its index predicts a surveyor's rating.


## The defect register: is this the same pothole? (2026-12-13)

The audit's item 17, with item 19 riding along. This change touches more than any
before it, so the four rules the project owner set are quoted here and tested below.

**What was wrong.** The register was one row per (location text, class). Two potholes of
the same class on one street were one row; a record with no location added nothing; and
"how long has this been open" was answerable while "is this the same pothole I saw in
November" was not. When a linked later inspection stopped detecting a class, the row was
marked resolved - which reads as "somebody fixed it", and nobody had.

**What it is now.** `app/defects.py` and three additive tables:

* `defect_register`: one row per defect, with a random identity, an anchor coordinate
  from the first sighting, the current status, and the evidence behind a repair.
* `defect_visits`: one row per time a defect was seen, with `match_kind` =
  first-sighting, automatic or manual, the distance, and the name of the person when a
  person made the call.
* `defect_events`: every status change, append-only, enforced by two SQLite triggers -
  an UPDATE or a DELETE on that table is refused by the database, not by a convention.

**The four rules, and where each one lives:**

1. *The proximity rule never creates or moves a coordinate.* The anchor is written at the
   first sighting and no code path updates it; `tests/test_defects.py` checks it after
   four sightings.
2. *No trustworthy fix, no automatic match.* A match needs the distance to be within the
   sum of the two recorded accuracies (`geo.allowed_match_distance_m`), with no floor and
   no default. Without a coordinate or an accuracy the system refuses and writes down
   why; it then proposes the near misses within 200 m and a person decides, which is
   recorded as `manual` with their name.
3. *Status history is append-only, and a repair needs evidence.* `confirm_repair` refuses
   an empty evidence string and an empty note, stores both, and the trigger makes the
   history unrewritable.
4. *Not seen again is not repaired.* `link_inspection` now sets **Potentially Repaired**
   and says so on screen; the dashboard and the page use the five statuses and never the
   word "resolved" for this.

**The migration.** The old `defects` table is copied into the new register once (old
"open" seen once becomes New, seen again becomes Existing, old "resolved" becomes
Confirmed Repaired because only a person could resolve in the old model), and then kept
under the name `defects_legacy`. Nothing is dropped. Old rows have no coordinates, so
they have no anchor and the page says so rather than inventing one.

**Item 19.** Every detection now carries a confidence band - High 70% and above, Medium
45 to 70%, Low below 45% - in the result table, the CSV, the PDF and the API, with the
thresholds printed and a sentence saying it is not a risk score, not a probability and
not a priority. What it is not is a calibrated probability, and `docs/ROADMAP.md` says
that in those words.

**Behaviour changes, deliberately, and the tests that moved:** a record with no location
now registers its defect; `link_inspection` returns `not_seen_classes` instead of
`resolved_classes`; `confirm_repair` takes a defect id, a note and evidence. The three
tests that encoded the old behaviour were rewritten with the reason in their docstrings.

Measured here, Linux, CPU only:

* `python -m pytest tests -q` - **260 passed**, 3 warnings, about 8 s (was 230).
* Two sightings 11 m apart with 8 m accuracies: one defect, status Existing, two visits,
  the second marked `automatic` with its distance.
* Two sightings 44 m apart with 8 m accuracies: two defects, and the reason recorded on
  the new one says the nearest is 44 m away, further than the 16 m those accuracies
  justify.
* A sighting with no accuracy, and one with no coordinate: neither matches, each says why.
* Two candidates both inside the justified distance: no match, reason "will not choose".
* A manual link: the visit records the person's name, the duplicate row is merged and
  leaves the counts, and the merge is on that row's history with the person's name.
* `UPDATE defect_events` and `DELETE FROM defect_events` both raise from SQLite.
* A confirmed repair with empty evidence raises; with evidence it stores the evidence.
* A legacy-shaped database: both rows migrate with the mapped statuses, `defects_legacy`
  still holds both, and a second `init_db` changes nothing.
* The Defect register page driven headlessly on a seeded database: 19 pages, 0
  exceptions, counts read New 1 and Existing 1 from three inspections.

Not done: no calibrated probability per detection (the band is the detector's own
confidence in words), and the matching rule is a distance test rather than a measurement
of identity - both are stated in `docs/ACADEMIC.md`.

## Coordinates you can judge, and a map you can filter (2026-12-13)

A coordinate with no accuracy beside it cannot be judged, and the map could not be
filtered at all. Both are the audit's Phase 1 remainder, items 13 and 15.

**The fix.** `inspections` gains two additive columns, `gps_accuracy_m` and
`gps_fixed_at`. They are filled from the photo's own EXIF block when the camera
recorded them (GPSHPositioningError and the GPS date and time stamps), from a caller
that sends them, or left NULL. NULL is the honest value for "nobody recorded this",
and it is never replaced by a guess: a fix of unknown quality is not a fix of zero
metres, and the API refuses an accuracy of 0 or a negative one for that reason.

`app/geo.py` now reads the whole GPS block rather than only the numbers, so a phone
photo can supply its accuracy and the exact time it was taken, and it can read a
coordinate pasted from a Maps link - recorded as typed by a person, because a link
carries no accuracy of its own.

**The map.** Filters for severity, class, district and period, applied to the same
query the history page uses. A record whose fix has a recorded accuracy is drawn as a
filled marker; one without is drawn as a hollow marker of the same colour, and the new
table says "not recorded" rather than leaving a blank that reads as fine. The metric
row counts the judged fixes instead of districts, so the first number a person sees is
how many coordinates can actually be trusted. The GeoJSON export follows the filter.

**Everywhere the record goes.** The result page, the printed PDF and the API response
all carry the same one-line description: coordinate, source, accuracy with its band,
and fix time.

Measured here, Linux, CPU only:

* `python -m pytest tests -q` - **230 passed**, 3 warnings, about 7 s (was 190).
* A real JPEG written with a real EXIF GPS block (30 deg 2' 44" N, 31 deg 14' 8" E,
  accuracy 8.5 m, 01:22:33 UTC) reads back as 30.045556, 31.235556, 8.5 m and
  `2026-12-13T01:22:33Z`. A date without a time gives a coordinate and no fix time
  rather than midnight. A camera that recorded no accuracy gives None.
* The map page, driven headlessly on a seeded database: 2 positioned records, metrics
  read "Fixes with an accuracy 1", the four filters render, the hollow/filled caption
  is on the page, 0 exceptions.
* The printed PDF carries `30.050000, 31.240000, from the device, accuracy 6.0 m,
  precise, fixed at 2026-12-13T01:00:00Z`.

Not done, and said so in the interface: there is no live browser geolocation button.
The two hand-rolled Streamlit components already in this repository do not render in
this Streamlit version (the live camera and the canvas annotator, both recorded in the
testing report), so a geolocation component would be a third feature that cannot be
verified here. A device fix can be recorded through the API, which is what an Android
client would use. `docs/ACADEMIC.md` lists this as a limitation.

## A backup page, and a bundle that moves records between machines (2026-12-13)

**The page.** `app/backup_page.py` puts the backup actions where he can reach them
without a terminal: the database's size and row counts, "take a backup", the list of
copies with a verify button and a download button, a restore that needs the word
RESTORE typed into a box, and a retention control. The download button is there for
a reason: a backup that only exists on the laptop that failed is not a backup.

**The bundle.** `app/sync.py` moves records between machines. The desktop application
is built for a laptop with no network, so its records have to reach the main database
later, and copying the whole file stops being an option once both sides have records.
A bundle is JSON: records, their detections, their tracked defects, optionally their
images.

The one design decision that matters: **identity is a random `record_uid` on every
record**, not the local row id, because every database starts counting at 1. Import
only ever adds. A record already present is skipped, never updated and never deleted,
so a merge cannot silently change a result somebody reviewed - `tests/test_sync.py`
proves that by editing a record after the first import and importing again.

A repaired record does not arrive looking like open damage: `status` and `resolved_at`
travel. The id of the inspection that resolved it does not, because it is a row id from
the other machine.

Schema change: one additive column, `inspections.record_uid`, backfilled once for
existing rows, with a unique index. The old database is copied before either happens.

Measured here, Linux, CPU only:

* `python -m pytest tests -q` - **190 passed**, 3 warnings, about 6 s (was 178).
* Export two records from one database, import into an empty one: 2 added, same
  `record_uid`, different local ids, the video's tracked defect intact.
* Import the same bundle again: 0 added, 2 already present. Import after editing the
  target record: the edit survives.
* A bundle with one record missing its severity: 1 added, 1 rejected with the reason.
* A dry run reports 1 would be added and writes nothing.
* The Backup and sync page, driven headlessly: "Take a backup" wrote and verified
  `inspections-20261213T015343Z.db` (100 KB) on disk, "Build a bundle" produced a
  download, 0 exceptions.

Not done, and named in the README and `docs/ROADMAP.md`: reviews and their audit
trail, alerts, surveys, roads and segments do not travel in a bundle, and there is no
two-way sync or conflict handling.

## Video defects are tracked, and a photo's quality travels with its record (2026-12-13)

**Video tracking.** Before this, a clip kept the most confident box of each class
across the whole clip. Two potholes of the same class therefore became one detection,
and a crack visible for a single frame counted the same as one visible for the whole
clip. `app/tracking.py` now follows each box from frame to frame: greedy intersection
over union within the same class, a track confirmed after two frames, dropped after
two consecutive misses, and two fragments of the same defect that never appear
together merged at the end. A clip reports N distinct defects with the frames each
was seen in, plus a count of detections too brief to count. Tracks are stored in a
new additive table, `video_tracks`, keyed to the inspection.

The association lives in its own module with no dependency beyond the standard
library, so it is testable without a model or a video. Ultralytics' own trackers
(BoT-SORT, ByteTrack) are stronger on crowded scenes; they were not used because
they run inside the model's streaming predictor and cannot be unit-tested, and
because a 150-line tracker that can be explained line by line is worth more here
than a black box.

**Quality on the record.** The blur, brightness, glare and resolution check ran on
screen and its verdict was thrown away when the page closed. It is now measured in
`app/pipeline.py` (or passed in when the page already measured it) and stored in two
additive columns, `quality_status` and `quality_json`, so a record and its report can
say the photo was blurred.

Schema change: one new table and two additive columns. No existing row changes
meaning, nothing is dropped, and `database.init_db` copies the old database before
applying either.

Measured here, Linux, CPU only:

* `python -m pytest tests -q` - **178 passed**, 3 warnings, about 6 s (was 151).
* A generated 3-second clip (45 frames at 15 fps, sampled at 2 fps, cap 20) through
  `VideoSession` with a fixed synthetic detection: 6 frames analysed, **1 distinct
  defect** spanning frames 0 to 40, stored as one `video_tracks` row and read back.
* Two same-class potholes in one clip: **2 defects**, each with 3 frames seen. One
  pothole across 20 frames: **1 defect**, not 20. A one-frame detection: reported as
  1 brief detection and not stored.
* A blurred 200x150 photo: record `quality_status: flagged`, problems `blur` and
  `small`, sharpness 0.0. An 800x600 noise image: `usable`, short side 600.

Not measured: how well the association holds on real handheld road video with two
nearby potholes. That needs footage, and `docs/ACADEMIC.md` says so in the
limitations. The video page itself was not driven in a browser after this change -
the summary and the storage were exercised directly.

## REST API, and a backup before any schema change (2026-12-13)

Two things landed together, because the second protects the first.

**The API.** `api/` is a FastAPI application over the same engine the pages use.
`POST /api/v1/analyze` runs the trained checkpoint on an uploaded image and stores
the inspection; the read endpoints list and fetch records, serve the stored JPEGs,
build the same JSON, CSV and PDF reports the web app builds, and return the
dashboard aggregates, the open-defect register and surveys. Access is a set of API
keys with `read` and `write` scopes, and the key's label is written into
`created_by` on every record it creates. With no key configured the API refuses to
start unless `RIP_ALLOW_ANONYMOUS=1` is set on purpose. Generated documentation is
at `/docs`. Details and the honest limits are in `docs/API.md`.

There are still **no user accounts and no roles**. That is the audit's main
objection to a write API, and the answer here is attribution plus scopes, not a
permission model that does not exist.

**The extraction.** `run_inspection` and `image_to_jpeg` moved out of
`app/streamlit_app.py` into `app/pipeline.py`. The page calls `main()` as soon as
it is imported, so nothing else could reuse that path without starting a Streamlit
session - and a second copy of it would have been the start of two engines that
disagree. The page now imports the function back; a test reads the page's source
and fails if it ever defines its own copy again.

**The backup.** `app/backup.py` takes a dated copy with SQLite's own online backup
API (never a file copy of an open database), opens the copy and counts its rows
before trusting it, and keeps the file it replaces when a restore happens.
`database.init_db` now writes one automatically before an additive schema change
touches an existing database, and never for a fresh one. CLI:
`python -m app.backup list | verify | restore | prune`.

Schema change: one additive column, `inspections.created_by`. No existing row
changes meaning and nothing is dropped.

Measured here, on this machine (Linux, CPU only, no GPU):

* `python -m pytest tests -q` - **151 passed**, 3 warnings, about 6 s (was 106).
* Live server check, `uvicorn --factory api.main:create_app`: `/health` ok,
  `/docs` 200, `/api/v1/model` reported `best.pt@288b620a`, sha256 `288b620ae443...`,
  classes D00/D10/D20/D40, and the committed metrics (0.5682 / 0.2838).
* One real photo through HTTP (1920x1440, Wikimedia pothole image): 1 detection,
  D40 at 0.338, severity Low 23.0, priority 34.5 on `highway`, record stored with
  `created_by: inspector`, PDF report 3,413 bytes starting `%PDF-1.4`. About 1.2 s
  for the request once the model was warm.
* No key on a read endpoint: `401`.

Not tested: Windows, a real deployment behind a proxy, concurrent writers, and any
multi-user behaviour - there are no users. The API has no rate limiting and no
CORS.

## Desktop app runs the trained weights (2026-12-12)

The Windows live-camera application was written before training finished, and it
resolved its model ONNX-first: any `desktop/models/*.onnx` (a smoke export, say)
outranked the trained `weights/best.pt`, and every file was reported as
`model loaded` whether it was the trained model or a placeholder.

What changed:

* the default is `weights/best.pt` (yolov8s on RDD2022, 22,520,938 bytes, sha256
  `288b620ae443...`). `--model <path>` still overrides it, and an ONNX export is
  used ahead of it only when PyTorch is absent from the running Python, which is
  the Windows setup path;
* the loaded file's size and sha256 are checked against the fingerprint recorded
  in `desktop/ripdesktop/models.py`; an ONNX export is checked against the record
  `desktop/export_model.py` now writes beside it (`best.onnx.json`, with the
  source checkpoint's sha256);
* the verdict is a `CHECK` line on every frame plus a banner: red for a smoke
  checkpoint, orange for a real file that is not the trained model, nothing when
  the trained model is loaded. The same verdict goes into the `model_weights`
  column of every record, so a row written by a placeholder cannot later be read
  as a result from the trained model;
* `desktop/tests/test_model_identity.py` (15 tests) holds that behaviour.

Measured on a Linux box with one CPU core and no GPU, not on Windows: the trained
checkpoint loads, detects real potholes on a real photo and a real clip, and runs
at about 4.6 frames/s on 640x360 video through PyTorch (195 ms per frame) and 3.4
frames/s through the ONNX export (298 ms). The webcam path itself is still
unproven: there is no camera here.

## Where this stands

**Stage: 8 of 9 - integration and testing, complete for everything that can run
without a GPU.** The application runs, every page renders, the image path, the
camera-snapshot path, the database, the reports and the dashboard were exercised
with real code on a synthetic dataset and a real (tiny) YOLO checkpoint.

### What was built here, and what was not

* There was **no existing project** to inspect or preserve. This repository is
  new: it was created empty and every file in it was written for this task.
* **No training was run in this environment.** It has no GPU, so a real
  fine-tuning run cannot happen here. Nothing in this repository claims a
  training result, a metric or a log line that was not produced by code you can
  re-run yourself.
* The **weights are absent by design**. `runs/` is gitignored. The app detects
  this and reports inference as unavailable instead of inventing boxes.

## Done in the feature round (all three exercised in the browser)

1. **Road-type weighting.** Local / arterial / highway, multipliers 1.00 / 1.25 /
   1.50, producing a *priority* score kept separate from the severity label.
   Stored per inspection and shown on the result and in history.
2. **Open-defect age.** A defect register keyed by (location, class) with
   first-seen, last-seen, severity and priority; a dashboard list of open defects
   oldest first with the days each has been open, computed in SQL.
3. **Before and after.** A result with a location offers earlier inspections at
   that road; linking two records shows them side by side and resolves the classes
   the newer frame no longer contains. The rule is printed in the UI and in
   `docs/ACADEMIC.md`.

## Camera and video: what works and what does not

| Page | State |
| --- | --- |
| Camera snapshot | **Works.** Streamlit's own camera widget captures a frame, the normal inspection path runs on it, and the record is stored. Verified in a browser with a synthetic camera device. |
| Video (optional) | **Works.** A clip produces **one** inspection record for the whole clip: the most confident detection of each class across the sampled frames, each labelled with its frame number, and the severity of the worst frame. Progress bar, Stop button, and limits on size, length and analysed frames. Verified in a browser with a real 4-second clip. |
| Live camera (optional) | **Does not work in this Streamlit version.** The page, the component and the getUserMedia wiring are complete, but the component iframe never renders its content, so Start cannot be pressed. Hidden from the navigation behind `LIVE_CAMERA_ENABLED = False`. |

## Labelling page (rebuilt, working)

The labelling page was first drawn on an HTML canvas inside a custom Streamlit
component. That canvas loaded but its iframe rendered at zero height, so nothing
could be drawn. It has been **rebuilt with Streamlit's own widgets** in
`app/labelling_page.py` and is now in the navigation
(`LABELLING_PAGE_ENABLED = True`).

How it works: the photo is drawn inside a Plotly figure whose axes are the
photo's pixel coordinates, so dragging a rectangle on the photo returns the box
in pixels. A second route types the four pixel numbers directly, which is the
fallback if a browser will not drag. Boxes are stored as fractions of the image
size, so the label is still correct on the full-size photo.

Verified in a browser on 2026-12-11: dragged one box on a photo, switched class
to D40, added a second box through the form, saved, and the page advanced with
the message `Saved 2 box(es) to egypt_train_0000.txt`. The written file was read
back by Ultralytics' own label loader (`verify_image_label`): 2 instances,
classes 0 and 3, image shape 240x320, no error. The typed box came back at exactly
the pixels entered (60,120)-(200,200).

No keyboard shortcuts in this version: plain Streamlit widgets cannot receive key
presses. The buttons on the right of the page are the workflow.

The old canvas component (`app/components/annotator/`) is kept for reference and
is no longer used.

Also built: `eval/egyptian_eval.py`, which evaluates the trained model on the
labelled Egyptian set and writes a comparison table against the RDD result. It
ran end to end on three labelled synthetic images and produced real numbers; the
model behind them is the one-epoch smoke checkpoint, so the numbers mean nothing.

## Built in the last round (survey mode, threshold view, model card)

4. **Arabic and English UI.** Done and verified in the browser: `app/i18n.py`, a
   language selector in the sidebar, and an RTL stylesheet. Coverage is
   deliberately partial - chart axis titles, expander labels, longer paragraphs
   and the documentation stay English - and a missing translation falls back to
   English rather than showing a key.

5. **Survey mode** (`page_survey` in `app/streamlit_app.py`, storage in
   `app/database.py`). A survey is one pass along one road: a name, a location and
   a road type, then several photos analysed in one press. Every photo keeps its
   own inspection record, report reference and defect-register entry; the survey
   only groups them. The summary (photos, defects, worst severity, top priority,
   defects per class, photos per severity, the worst photo) is computed from the
   stored rows by `database.survey_summary`, so it cannot drift from the records,
   and the CSV download is built from the same rows that are on screen.
   Verified in the browser: three photos analysed into survey #1, three
   inspections linked with positions 1-3, summary computed from them.

6. **Threshold trade-off view** (`app/threshold_page.py`, data from
   `eval/threshold_sweep.py`). Precision, recall and F1 against the confidence
   threshold, the threshold in use marked on the chart, every measured point in a
   table, and a plain statement when the best measured F1 sits at a different
   threshold. The page prints the weights, dataset and split that produced the
   curve, and says the sweep has not been run when the file is missing.
   One defect found and fixed while building it: calling `val()` once per
   threshold does not measure the threshold, because Ultralytics reports mean
   precision and recall at the point where F1 peaks. The script now validates once
   and reads the measured precision-recall curve at each threshold, and the page
   reports mAP separately because mAP does not depend on the threshold.

7. **Model card** (`app/model_card_page.py`, builder `eval/model_card.py`,
   committed copy `docs/MODEL_CARD.md`). Generated from the run artifacts -
   training arguments, dataset report, evaluation metrics, threshold sweep,
   Egyptian evaluation - so the page and the file cannot disagree. Any section
   whose source file is missing is written as **Not measured**, which is what the
   dataset report, the RDD evaluation and the Egyptian transfer sections say in
   this checkout until those runs exist.

8. **Offline desktop application** (`desktop/`). Delivered as a separate Windows
   app: webcam, video or a folder of photos, boxes drawn in a local window, saved
   through the same `app/database.py`. Merged unchanged; its own suite is
   `pytest desktop/tests`. Not run here: this machine is Linux with no display and
   no ONNX model, so the window itself was never opened. Its modules import, its
   tests pass, and its `.pt` path runs through the detector that was fixed for the
   channel swap.


## Status against docs/ROADMAP.md

The roadmap is the working specification. This table is the honest status of each
item as of the last commit; the rule is that a feature is not done because code
exists for it.

| Phase | Item | Status | Evidence |
| --- | --- | --- | --- |
| 0 | Channel-order fix | Tested | `tests/test_inference_channels.py`; browser run matched a direct library call exactly |
| 0 | Desktop merged | Tested | `pytest desktop/tests` 17 passed, 1 skipped; window never opened here |
| 0 | Web application | Verified | Every page opened in a browser, screenshots in the testing report |
| 0 | Real training and evaluation | In Progress | The Kaggle run's YOLOv8s checkpoint is committed at `weights/best.pt` (22,520,938 bytes, sha256 `288b620a...`), its own artifacts are committed at `runs/rdd2022_yolov8s_30ep/`, and its test-split evaluation (precision 0.6182, recall 0.5368, F1 0.5746, mAP@0.5 0.5682) is summarised in `eval/results/metrics.json`. Missing: a re-measurement of that checkpoint inside this repository |
| 0 | Android verified, PT/TFLite parity | Not Started | Android lives with another agent; no TFLite export |
| 1 | GPS and GIS | Tested | Map, density grid, districts, GeoJSON, provenance table; unit tests for parsing, validation, grid and export |
| 1 | Road Condition Index | Tested | `tests/test_rci.py`; page browser-tested |
| 1 | Image quality assessment | Tested | `tests/test_quality.py`; browser test showed the blur warning with its measured numbers |
| 1 | Historical monitoring | Tested | Road trends page: condition over time, new / persisting / not detected per class, with no repair claim; `tests/test_trends.py` |
| 1 | Human-in-the-loop review | Tested | Review page with confirm / reject / correct class / adjust box / note / approve record / confirm repair; append-only audit trail; `tests/test_reviews.py` |
| 1 | Egyptian experiments A and B | In Progress | Labelling and Egyptian evaluation exist; the experiments do not |
| 1 | Risk alerts | Tested | Register, four statuses, append-only history, `tests/test_alerts.py` |
| 2 | Backup and restore | Tested | `tests/test_backup.py`: verified copy, restore that keeps the file it replaces, prune, and an automatic pre-migration copy proven on an old-shaped database |
| 2 | REST API | Tested | `tests/test_api.py`: auth and scopes, fail-closed config, upload limits, coordinate rules, stored record and attribution, three report formats, empty-database reads; plus a live uvicorn run recorded above |
| 1 | Video tracking | Tested | `tests/test_tracking.py` and `tests/test_video_tracks.py`; a generated clip run end to end; real footage **not measured** |
| 1 | Photo quality on the record | Tested | `quality_status` and `quality_json` on the inspection row, measured in `app/pipeline.py`; flagged and usable both covered |
| 2 | Backup and restore page | Tested | `app/backup_page.py` in the navigation; backup, verify, download, typed-confirmation restore, retention; exercised headlessly |
| 2 | Bundle sync (one-way) | Tested | `app/sync.py`, `tests/test_sync.py` (12 tests): identity by `record_uid`, adds only, dry run, rejects a foreign file. Not done: two-way sync, conflict handling, reviews/alerts/surveys/roads |
| 1 | GPS accuracy and fix time | Tested | Two additive columns, EXIF accuracy and GPS timestamp read from the photo, API fields, `fix` line on the result page, in the PDF and in the API response. `tests/test_gps_fix.py`, including a real JPEG round trip |
| 1 | Map filters | Tested | Severity, class, district and period on `geo_points`; the map draws judged fixes filled and unjudged ones hollow; GeoJSON export follows the filter. No live browser geolocation button |
| 1 | Defect identity and five statuses | Tested | `app/defects.py`, three additive tables, append-only history enforced by triggers, evidence required for a repair, `tests/test_defects.py` |
| 1 | Confidence categories | Tested | `severity.confidence_band`, shown in the table, CSV, PDF and API with the "not a risk score" sentence; `tests/test_confidence_band.py`. A calibrated probability is **not** done |
| 1 | Uncertainty | Partly done | The band is the detector's confidence in words; per-detection calibrated uncertainty is still Not Started |

## Stage log

### Stage 8 - Integration and testing (done)
- Ran the full chain on a synthetic RDD2022-shaped dataset: 21 images, 3
  countries, 39 boxes, converted and split 9/6/6.
- Trained one epoch of `yolov8n` on CPU at 320 px to prove the training path,
  then evaluated it. **The numbers from that run are meaningless and are not
  recorded here or anywhere else in the repository.** They exist only to show
  that the pipeline executes.
- 104 unit tests pass (`python -m pytest tests -q`), plus the desktop suite (`python -m pytest desktop/tests -q`: 17 passed, 1 skipped).
- Drove the running application in a real browser: dashboard, upload, invalid
  file, result, history, reports, about, camera snapshot. Screenshots were
  inspected, and two visual defects were found and fixed (an invisible button
  label caused by an over-broad colour rule, and a stray toolbar icon).
- Camera snapshot verified end to end in the browser with a synthetic camera
  device: capture, detect, score, store.
- Live camera page renders and its component loads, but **it was not verified
  with a real camera in this environment** - the frame loop needs a physical
  device. See `docs/TESTING_REPORT.md`.

### Stage 7 - Database and reporting (done)
- SQLite schema for inspections, detections and optional stored images;
  created on demand; foreign keys on; records survive a restart (tested).
- CSV, JSON and PDF reports built from stored records only.
- Optional opt-in image storage so a PDF can contain its pictures without
  breaking the "no permanent image storage" aim by default.

### Stage 6 - Web application (done)
- Dashboard, New inspection, Camera snapshot, Live camera (optional),
  Video (optional), History, Reports, About.
- Dashboard figures are SQL aggregates; empty database shows zeros.
- Severity badges show a word as well as a colour; every chart has a table
  alternative; every image has alt text generated from its own detections.

### Stage 5 - Severity (done)
- `app/severity.py`: documented rule over category, area, confidence, count,
  with two floor rules and generic recommendations. Three levels: Low, Medium,
  High. Explicitly not a certified assessment.

### Stage 4 - Inference (done)
- `app/inference.py` with an honest failure mode (`ModelUnavailable`), optional
  per-call thresholds, and class names read from the checkpoint.
- Video sampling in `app/video.py`, kept separate because it is an optional
  extra beyond the approved objectives.

### Stage 3 - Model development (partly done)
- Training script, configs, smoke mode: built and executed on CPU for one epoch.
- **Real fine-tuning: done on Kaggle, not in this repository.** The run's checkpoint is committed at `weights/best.pt`, and the run's own `args.yaml`, `results.csv` and `run_log.json` are committed at `runs/rdd2022_yolov8s_30ep/`: 30 epochs completed, best epoch 30, Tesla T4, 329.4 minutes.

### Stage 2 - Dataset preparation (done)
- Verify, convert, per-country three-way split, `data.yaml`, class distribution
  report. Executed on synthetic data and unit tested.

### Stage 1 - Project audit (done)
- Environment: Python 3.10, CPU only, no GPU, no existing project files.

## What is left for you

1. ~~Download RDD2022 and build the dataset; run the training on Kaggle.~~ Done:
   the run trained for 30 epochs on a Tesla T4 and every file it produced is
   committed at `runs/rdd2022_yolov8s_30ep/`, with its checkpoint at
   `weights/best.pt` and its own test-split evaluation in
   `eval/results/metrics.json`.
2. Run `python eval/evaluate.py` on the test split with that checkpoint, so the
   accuracy is measured in this repository and not only reported by the run.
3. Try the live camera on your own machine and record the real frame rate.
4. Justify video analysis to the committee, or remove the page.
