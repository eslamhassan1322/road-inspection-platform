# The audit, item by item

This answers "RoadVision AI audit 2" item by item, for the fifteen items it lists as the
remaining work: Phase 1 is items 13 to 21 and Phase 2 is items 22 to 27.

The status words are this project's own, defined in `docs/ROADMAP.md`: **Not Started**,
**In Progress**, **Implemented**, **Tested**, **Verified**. **Nothing here is Verified**,
because Verified means confirmed on the real device or with real field data, and this
project has neither yet: no phone has run the capture path and no survey of Egyptian roads
has been driven with it.

The commit column is the commit that carries the work. The repository's history begins
with `e811ec2`, which imports the delivered application (129 files, 18,679 lines), so
every feature that shipped before this work is proved by that commit rather than by a
feature commit of its own.

| Item | Status | Commit | What exists |
| --- | --- | --- | --- |
| 13. GPS accuracy, timestamp and device capture | In Progress | `3c0ac9c` | `gps_accuracy_m` and `gps_fixed_at` are columns; EXIF accuracy and fix time are read; a pasted coordinate is parsed with its provenance; a device fix arrives through the API. The browser geolocation button the item also asks for is deliberately not built, and is limitation 9 in `docs/ACADEMIC.md`. |
| 14. Store the quality warning on the record | Tested | `25f6afa` | `quality_status` and `quality_json` are stored on the inspection, so a record can say its own photo was blurred instead of the warning dying with the page. |
| 15. Map filters | Tested | `3c0ac9c` | Severity, class, district and period filters on the map, and filled markers for a recorded accuracy against hollow for none. |
| 16. Frame score, survey score, coverage warning | Tested | `0fc3470` | `frame_score`, `survey_score` and `score_road` with the coverage rule, a provisional label below three inspections on two days, and a page that teaches that one photo cannot score a road. |
| 17. The five defect statuses with GPS proximity matching | Tested | `b0afb7e` | One row per defect with an anchor that never moves, visits that record whether the system or a person matched them, the five statuses, an append-only history SQLite refuses to rewrite, and an automatic match only within the sum of the two recorded accuracies. |
| 18. Risk intelligence | Tested | `e811ec2`, `2301e02` | The alerts table with its four statuses, the page with status counts, filter, change flow and history, and advisory wording that never claims accident prediction. The two pieces this row used to list as missing now exist: a **ranking page** (`app/risk.py`, `app/risk_page.py`) ordering segments by the highest stored priority score, then by how many records sit at or above 60, then by open alerts, then by name, with the record behind each position named and a stated rule for every tie; and a **safety-report export** as a PDF for the whole ranking or one segment, with the caveat as the first thing on the page. No per-kilometre figure, deliberately. `tests/test_risk.py`. |
| 19. Confidence categories | Tested | `b0afb7e`, `f36e648` | Every detection carries High, Medium or Low in the table, the CSV, the PDF and the API, with a sentence saying it is not a risk score. The two open parts are closed: a **review state** now sits beside the band as a queue hint (`app/review_state.py`) naming which of three stated conditions fired - Low band, a photo that failed the quality gate, or a class the model cannot support - and changing nothing else; and the band **thresholds are configuration** (`app/settings.py`) with the shipped 0.70 and 0.45 as defaults, edited only behind `settings.manage`, recorded in an append-only history with the name of whoever changed them, stamped on every record so an old band keeps its terms, and announced by a banner on every page that shows a band. There is still no calibrated probability per detection, and the row says so. |
| 20. Human-in-the-loop review | Tested | `e811ec2` | Confirm, reject, reclass, rebox, note, approve and confirm-repair, with the model's rows never edited and every decision appended to an audit trail with a name. |
| 21. Video tracking | Tested | `25f6afa` | Association across frames so one pothole is one track, stored in `video_tracks`. Tested on a generated clip; how it holds on real handheld footage is explicitly not measured (limitation 7). |
| 22. Backup and restore | Tested | `e1186a5`, `4a903ab` | A dated copy taken with SQLite's online backup API and verified by opening it, written automatically before an additive schema change; restore needs a typed confirmation and copies the file it replaces first. |
| 23. Read-only API | Tested | `e1186a5` | FastAPI with key scopes and generated documentation at `/docs`. It also carries one write endpoint, `POST /api/v1/analyze`, which the audit said to defer until roles exist; it stamps the key's label in `created_by` and `docs/API.md` says plainly that this is not a permission model. |
| 7. Model and dataset versioning | Tested | `6edf216` | Every inspection carries the checkpoint, model, dataset and application version. `versions.compare` now enforces the rule that results from different versions are never compared silently: the before-and-after comparison, the road trends chart and the road condition ranking each raise a banner naming the fields that differ. |
| 24. Authentication and five roles | Tested | `31aee27` | A user store with PBKDF2-hashed passwords, an append-only access log, the five roles with the permissions the specification names, and a permission on every page - a page with no mapping is refused. The public demonstration keeps working as a labelled demo identity that cannot reach the administrative pages, with `RIP_DEMO_READ_ONLY=1` for a read-only deployment. Each role was signed in through the real application and its forbidden page was refused. `docs/AUTH.md` lists what is still missing: no reset flow, no lockout, no session expiry, no per-record ownership, and the API keeps its own scopes. |
| 25. Analytics consolidation | Tested | `79a72ab` | One Analytics page carries the numbers the four other pages computed: totals, defects by class and by severity, road condition bands and the ranking with its provisional flag, the geography, maintenance priority, the places that keep coming back, this month against last month, and activity by month, source and person. `app/analytics.py` owns no formula, so a figure cannot disagree with the page it came from. |
| 26. Privacy controls | Tested, one part missing | `COMMIT` | `docs/PRIVACY.md` is the written retention policy: what is stored, where, for how long, and what it does not protect. Face blurring is implemented (`app/privacy.py`): YuNet at 0.85, measured on 3,563 real Egyptian road photos so that it does not blur road surface, and the stored record says what happened to its photo. Photos have a 90-day retention window enforced by a command and by the Backup and sync page. **Licence plate blurring is not implemented**, because there is no plate detector and no annotated plate data, and a heuristic would look like it worked. |
| 27. Database and sync | Tested, no transport | `4a903ab`, `5ccaaab`, `209600b` | A version 2 bundle that carries inspections, detections, tracks, reviews, detection decisions, the defect register with visits and events, alerts with their history, surveys, roads, segments and tombstones. The merge is a set union per identity: nothing is overwritten, a disagreement is recorded as a conflict with both versions for a person to resolve, a deletion travels as a tombstone, and the result does not depend on the order bundles arrive. The Backup and sync page shows runs, peers and conflicts, resolves one to a chosen version with a note, and Review, Defect register and Risk alerts carry contested badges; a contested record stays out of the training export. **Still not done: there is no transport** - a bundle is a file a person moves. |

Tally: **10 Tested** (14, 15, 16, 17, 20, 21, 22, 23, and the alert and confidence pieces
inside the two In Progress items), **5 In Progress** (13, 18, 19, 27, and 25 if its pieces
are counted), **3 Not Started** (24, 25, 26), **0 Verified**.

## Traffic, and the accident question

The audit never uses the word "traffic" in its 24 pages. There is **no traffic data of any
kind in this project**: no speed, no volume, no vehicle counts, no road class from an
external source, no live feed, and no column or endpoint that carries one.

The one traffic-shaped thing is the road-type multiplier in `app/severity.py`: priority =
severity × multiplier, with **local 1.00, arterial 1.25, highway 1.50**. Its reason
strings talk about exposure in words ("low speeds and light traffic", "higher speeds and
heavier traffic"), which is where a memory of "traffic" in this project comes from. It is
an **assumption, not a measurement**: the code says so, limitation 5 in
`docs/ACADEMIC.md` says so, and the road type is a field the inspector picks per record.

Everything else points the other way on purpose. The About page says "it does not predict
accidents, and it does not model traffic". The alerts page says it measures no traffic
volume and no collision risk. Those sentences were written so that nobody reads a defect
count as a crash risk.

If the question is "does this predict accidents", the answer is no, and the project says
so on the pages that could be misread.
