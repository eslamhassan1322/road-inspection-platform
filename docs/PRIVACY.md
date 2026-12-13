# Privacy and retention

What this platform stores, where it lives, how long it is kept, and what it does not
protect. Written to be read by somebody deciding whether to put their own road photos
into it, so it says what is missing as plainly as what is there.

This document describes the code. Where the two disagree, the code is what happens and
this file is a bug: `app/privacy.py` holds the retention rules and the face blurring, and
`tests/test_privacy.py` asserts that the numbers below are the numbers it uses.

## 1. What is stored

| What | Where | When |
| --- | --- | --- |
| An inspection record: the classes found, their confidences and boxes, the severity level and score, the road type and priority, the location text, district, coordinates if any, the time, and the model and dataset version stamps | the SQLite file at `data/app/inspections.db` | every inspection |
| A compressed copy of the photo and of the annotated photo | the same file, in `inspection_images` | **only** when the inspector ticks **Keep this image with the record**, which is off by default |
| The face-blurring outcome, if blurring was asked for | the record's `privacy_json` column | only when the box was ticked |
| Human review decisions: who confirmed, rejected or corrected a detection, when, and the before and after values | `reviews` and `detection_reviews` | whenever somebody reviews |
| Database copies | `data/app/backups/` | before a schema change, and whenever **Take a backup** is pressed |
| API keys | the environment variable `RIP_API_KEYS`, never the repository | when the API is started |

Nothing is sent anywhere. There is no analytics service, no telemetry, no crash
reporting, and no third-party call at run time. Streamlit's own usage statistics are
switched off in `.streamlit/config.toml`.

## 2. How long it is kept

**Stored photos: 90 days.** `python -m app.privacy retention --days 90 --apply` deletes
every stored photo older than the window, and the same action is on the **Backup and
sync** page. Deleting a photo keeps its record: the classes, confidences, severity,
position and time stay, and only the picture goes. The record is the inspection history;
the photo is the part with a lifetime.

This is **not automatic**. Nothing in this application runs in the background, so a
retention rule that fired on its own would be a surprise deletion. The command is the
control, it prints what it will remove before it removes anything, and it does nothing
without `--apply`.

**Inspection records: no expiry.** They are deleted when a person deletes them: one
record from the History page, or everything from `database.clear_history()`. A record
that expired on its own would quietly change the dashboard, the trends and the road
condition index, which is the opposite of what this project is for.

**Backups: the newest 30.** Older copies are dropped by the prune on the Backup and sync
page. A backup contains whatever the live database contained when it was taken, including
photos, so the photo window does not reach into copies taken before it.

**Exports are yours.** A CSV, PDF or bundle you export leaves this application, and
nothing here can delete or recall it.

### 2a. Every surface a photo can reach, and whether the retention rule reaches it

The word "retention" is only worth what it covers, so this is the whole list. "Reached" means
`python -m app.privacy retention --apply` deletes the photo; it never means "eventually, by
something else".

| Surface | Holds a photo | Reached by the retention command | If not, what limits it |
| --- | --- | --- | --- |
| The live database, `inspection_images` | yes, when the inspector ticks **Keep this image** | **yes**, when the photo is older than the window, and immediately with `--days 0` | nothing else; the command is the control and nothing runs on a timer |
| A photo whose record was deleted | only in a database written by a tool with foreign keys off | **yes**, reported as `the record it belonged to was deleted` | normally impossible: `inspection_images.inspection_id` cascades, so deleting a record deletes its photos |
| A second database file, such as the desktop app's `--db` path or an API installation pointed elsewhere | yes | **only if the command is given the same `--db`** | named limit: the default path is `data/app/inspections.db`, and the command cannot know about a file it was not told about |
| Database copies in `data/app/backups/` | yes, whatever the live file held when the copy was taken | **no** | the backup prune keeps the newest 30; a copy taken before a photo expired holds that photo until the copy is dropped |
| A sync bundle exported with `include_images=True` | yes, base64 in the bundle | **no** | the bundle records `includes_images: true`; once it leaves, nothing here can recall it. Export without images unless they are needed |
| The report PDF | the annotated image, when one is stored | **no** | it is a document somebody downloaded; it says on its face that images are not kept in the database |
| The CSV export | no | not applicable | carries numbers only |
| The JSON export | **no**, since this audit | not applicable | it used to carry a Python repr of the JPEG bytes, which was a defect: see 2b. It now carries `images_included: false`, `has_original_image`, `has_annotated_image`, and a sentence saying where the photos actually live |
| A YOLO labelling export, `data/yolo/images/` | yes, copies of the photos | **no** | it is a training set a person asked for; deleting it is a filesystem action, not something this application does |

### 2b. A defect this document found in itself

Until 2026-12-13 the **JSON export carried the stored photos**. The export dumped the record dicts
as they came from the database, those dicts hold `original_jpeg` and `annotated_jpeg`, and
`json.dumps(..., default=str)` turned the JPEG bytes into a Python repr: unreadable, enormous, and
a photograph inside a file somebody had asked for as numbers. Nothing on the page said so, and the
retention rule could not reach it once the file was downloaded.

Fixed in `7b5dd42`. The export now strips both image fields, sets `images_included: false`, states
`has_original_image` and `has_annotated_image` per record, and says in the file where the photos
actually live. `tests/test_reports.py` asserts that no image bytes survive anywhere in the export.

The same question was asked of the **sync bundle**, which can carry photos by design
(`include_images=True`). It already declared `includes_images` at the top, which is not enough: a
recipient opens a record, not a manifest. Each record that carries a photo now carries an
`images_note` saying it holds base64 JPEG copies, that they are the copies this application
stored (blurred if blurring was asked for), and that no retention rule reaches them once the file
leaves the machine. A bundle exported without images says `This bundle carries no photos.`

Two things follow, and they are the honest reading of the section above: the 90-day window is
true of **this application's live database**, and everything else in the list is either the
user's own export or a copy that outlives the window. `python -m app.privacy retention --days 0
--apply` followed by `python -m app.backup prune --keep 0` is the closest this application can
come to a clean sweep, and even then an exported bundle, PDF or dataset is out of reach.

## 3. Who can see it

Inside the application: five roles, one permission per page, and a page with no
permission is refused (`docs/AUTH.md`). A Viewer sees the dashboards, the reports and the
history; an Inspector can also run inspections; an Engineer can also review detections; a
Supervisor can also approve reports and move maintenance priorities; an Administrator can
also manage users and settings. Sign-ins, failures and role changes are appended to
`auth_events`, which SQLite refuses to rewrite.

Outside the application: whoever can read the file. **There is still no encryption at
rest**, so a copy of `data/app/inspections.db` is readable by anybody who takes it, roles or
no roles, and disk encryption on the machine is the control that covers that.

What does exist:

* The API is a separate surface with two scopes, `read` and `write`, keys compared in
  constant time, and a fail-closed start: with no key configured and no explicit
  anonymous override, the server refuses to start rather than serving openly. Every
  record written over HTTP carries the label of the key that wrote it.
* Human review decisions are attributed by name and kept in an append-only trail; SQLite
  refuses to rewrite that history (`tests/test_defects.py` asserts it).
* Photos are opt-in per inspection, so the default record carries no image at all.

What does **not** exist, and is not claimed:

* No encryption at rest. The SQLite file is plain bytes; anybody who can copy it can read
  it. Disk encryption on the machine is the control that covers this, not this
  application.
* No per-record ownership: a Viewer sees every record in the database, because there is
  one organisation and one database. Separating tenants is not built.
* No key rotation, no rate limiting, and no audit log of reads. The audit trail records
  decisions about detections, not who opened which page.
* On the deployed demonstration, the database is a file inside the hosting container. It
  is a demonstration store, not a system of record: do not treat an inspection entered
  there as kept.

## 4. Face blurring

Off by default. When the inspector ticks **Blur faces in the stored copies**, the copies
that are stored with the record are pixelated where a face was found. Three things follow
from how it is built:

* **Detection runs on the photo as it was taken.** The model's result cannot be affected
  by blurring, because blurring happens after detection, on the copy that goes to disk.
* **The road is not touched.** Only the face boxes are pixelated; every pixel outside
  them is copied through unchanged, and a test asserts the outside pixels are
  byte-identical before and after. A face box is widened by 15% first, because a
  pixelation that stops exactly at the detector's box leaves a readable outline.
* **The record says what happened.** `privacy_json` carries the detector, the threshold,
  how many faces were found, and the regions blurred. When the detector is unavailable
  the record says `unavailable`; when no face was found it says `no_face_found`. It never
  claims a photo was blurred when it was not.

The detector is YuNet, a 232 KB model committed at
`app/models/face_detection_yunet_2023mar.onnx` (MIT licence, provenance and SHA-256 in
`app/models/README.md`), run through OpenCV's `FaceDetectorYN`. It is committed rather
than downloaded so that blurring works offline and on the deployed application.

**The threshold is 0.85, and it was measured rather than chosen.** On the project's own
Egyptian road set (3,563 real photos of Egyptian roads), swept against three test
portraits:

| Threshold | Road photos where it fired (300 sampled) | Real faces found |
| --- | --- | --- |
| 0.60 | 7 | 1, 1, 2 |
| 0.75 | 1 | 1, 1, 2 |
| **0.85** | **0** | **1, 1, 2** |
| 0.90 | 0 | 1, 1, 2 |
| 0.95 | 0 | 0, 0, 0 |

At 0.85 the detector never fired on a road photo in the sweep, and still found every real
face. Run over all 3,563 photos at 0.85 it fired **once**, and that detection is a real
face: a woman visible at the edge of a frame, cropped and inspected by eye. 0.95 is where
it stops finding real faces, so the chosen value has room above it but not a lot.

Two limits worth knowing: it is a frontal-face detector, so a face turned away or tiny in
the frame can be missed; and it was checked against three portraits and 3,563 road photos,
not against a broad portrait corpus, because this project has no such corpus and will not
claim results it did not measure.

## 5. Licence plate blurring: not implemented

The specification asks for it. It is not here, and it is not faked.

Why not: there is no plate detector in this environment, the project has no annotated
plate data to train or check one, and a brightness-and-shape heuristic would blur chrome,
lane markings and shadows on a road while missing a plate at an angle. That failure mode
is the worst kind for a privacy control: it looks like it worked, and the number that
would tell you it did not is the one nobody measures.

What would make it real: a plate detector with a published precision and recall measured
on a sample of the actual imagery, a threshold chosen the way the face threshold above was
chosen, and the same pixel-identical-outside-the-box test. Until then, the control that
actually limits plate exposure in this project is the retention rule: photos are opt-in,
and the ones that are kept have a 90-day life.

## 6. What to do if you want your data gone

1. `python -m app.privacy retention --days 0 --apply` deletes every stored photo now.
2. Delete the records you want gone from the History page, or clear the history.
3. `python -m app.backup prune --keep 0` removes the database copies. A copy taken before
   you deleted something still contains it, so this step matters.
4. Anything you exported (CSV, PDF, bundle) is outside this application's reach.

## 7. Accounts and roles

Section 3 above is the current state: five roles, a permission per page, an append-only
access log, and an open demonstration mode while no account exists. What that does not
change is retention: how long a thing is kept is a separate question from who may see it,
and the answer to the first is still the 90-day photo window and the records that have no
expiry.
