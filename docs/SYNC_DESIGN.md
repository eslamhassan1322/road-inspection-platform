# Two-way sync: the design, and why it is defensible

The desktop application runs on a laptop with no network. Its records have to reach the
main database later, and the laptop keeps working afterwards, so records have to travel in
both directions. This document explains the rule the merge follows, why it is
order-independent, why the wall clock is not allowed to decide anything, and what a person
sees when two machines disagree.

The code is `app/sync.py` (bundle and merge) and `app/identity.py` (identity). The tables
are in `app/database.py`.

## What convergence means here

Two databases have converged when they hold **the same set of facts**, not when they hold
identical bytes. Every fact in this project has an identity, so "the same fact" is
decidable without a clock and without a coordinator:

- the same inspection is the inspection with the same `record_uid`;
- the same defect is the defect with the same `defect_uid`;
- the same review is the review with the same reviewer, action and timestamp on the same
  record;
- the same detection is the detection with the same box on the same record.

A merge that runs twice, or runs in the other direction, therefore reaches the same set.
It does not promise that two machines will hold the same *rows* in the same order, or that
local row ids will agree - they never will, because every database counts from one.

Convergence is tested rather than asserted: `tests/test_sync_v2.py` imports A then B into
one database and B then A into another, and checks that the record and defect identities
are the same set in both.

## Why the merge is order-independent

The merge is a **set union per identity**, with one exception that is written down rather
than resolved: a fact that disagrees with a fact already present. Three properties give
order-independence:

1. **Nothing is overwritten.** A row that arrives for a uid that is already here never
   replaces the local row. So the second arrival cannot change what the first one left.
2. **Conflicts accumulate, they do not compete.** A disagreement is written to
   `sync_conflicts` with both versions. Two disagreements produce two conflict rows, in
   either order.
3. **Append-only history is deduplicated by content.** A review, an alert event, a defect
   event or a visit is recognised by what it says, so the same fact arriving twice is one
   row. Because those rows can never be edited (two tables enforce that with SQLite
   triggers), their content is a sound key.

The one place order could matter is a derived value: a defect's status, which is the last
event in its history. The merge handles it by recomputing from the union of events, and by
refusing to pick when the two machines' latest events share a timestamp - that becomes a
conflict instead of a coin flip (see below).

## Why the wall clock does not order facts

Timestamps in this project are recorded by the machine that did the work, and a laptop's
clock can be wrong, can be in another timezone, and can move backwards. Ordering facts by
a value that can be wrong is how a merge silently loses the newer edit.

So the clock is used for two things only: it is *displayed* (a person wants to know when
something happened), and it orders events *within one machine's own history*, where the
same clock produced all of them. It never decides between two machines.

What decides between machines:

- **Identity** decides whether two rows are the same fact.
- **A conflict** is recorded when two machines hold different content for one identity,
  and a person decides. That is a decision with a name attached, not a guess.
- For display order across machines, each device keeps a monotonic sequence
  (`device.seq`), incremented on every export. That gives a stable order of arrival that
  does not depend on anyone's clock.

The consequence is deliberate: a sync can leave a database in a state where two versions
of one fact exist side by side, flagged, until somebody resolves it. That is slower than
last-writer-wins and it is the reason a merge cannot quietly rewrite a reviewed result.

## Identity: two kinds, and why

- **Stored uid** for rows a person can edit: inspections (`record_uid`), defects
  (`defect_uid`), roads, road segments, surveys, alerts. Their content changes, so their
  identity cannot be their content. The value is random, written once, never updated, and
  a trigger fills it if a code path forgets.
- **Content identity** for rows that are written once and never edited: detections,
  reviews, detection decisions, alert events, defect events, defect visits, video tracks.
  The content cannot change, so it *is* the identity: `app/identity.py` hashes the fields
  that make the fact what it is. Two machines compute the same key with no coordination.

A detection's key includes its position in the record, because one photo can carry two
identical boxes and a detector that found the same box twice found two detections.

## Deletion

A delete is still a delete: the row goes, and the database file stays small. What is added
is a **tombstone** - a row in `sync_tombstones` saying that this uid is dead. The tombstone
travels like any other fact, so:

- an import that carries a tombstone for a row this machine still has deletes it;
- an import that carries a *record* whose uid has a tombstone here refuses it, and counts
  it as suppressed.

A tombstone may only ever name a record or a definition (`inspections`, `surveys`, `roads`,
`road_segments`, `alerts`). A review, an event or a visit is history: deleting one would
rewrite the past, and the merge refuses a tombstone that tries.

## The three contested states, as a person sees them

A conflict is written to `sync_conflicts`, and its subject is flagged in `sync_contested`.
The subject stays flagged until a person resolves it, and resolving writes who, which side
they chose, and what they said.

**1. Two decisions about one detection.** One machine confirms a detection, the other
rejects it. Both audit rows are kept, because two people really did two things. The
detection is flagged contested, and **it is left out of the training export** until it is
resolved - a contested decision is not a label. The export manifest names the count and
the reason (`database.training_export`), so nobody has to guess why the number is smaller
than the confirmed total. In the interface this is a badge on the Review page and a row in
the conflicts table with both decisions side by side.

**2. Two statuses for one defect.** One machine says Under Review, the other says
Potentially Repaired. Both events stay in `defect_events`, which is append-only and
enforced by SQLite triggers. If one event is later than the other, the later one is the
status and the disagreement is recorded; if they share the recorded second, the merge does
not choose - the register keeps its status and the defect is flagged contested. The
register shows both events with the name of whoever moved it.

**3. Two names for one pothole.** Each machine builds its own defect for the same physical
pothole, so a merged database can hold two defects with two uids. They are **never merged
automatically**. The import proposes a merge when the two anchors are within the sum of
their recorded accuracies - the same evidence rule the register itself uses, with no floor
and no default - and a person confirms or declines. A proposal is not a disagreement, so
it does not flag either defect contested. Confirming writes `merged_into_id`, an
append-only event, and the person's name.

## What travels

| Table | Identity | Carried |
| --- | --- | --- |
| `inspections` | `record_uid` | yes, with `survey_uid`, `segment_uid` and `linked_record_uid` instead of local ids |
| `detections` | content | yes, with the record |
| `video_tracks` | record + track ref | yes, with the record |
| `reviews` | content | yes |
| `detection_reviews` | the detection | yes |
| `defect_register` | `defect_uid` | yes, with its visits and events |
| `defect_visits`, `defect_events` | content | yes, with the defect |
| `alerts`, `alert_events` | uid / content | yes |
| `surveys`, `roads`, `road_segments` | uid | yes |
| `sync_tombstones` | uid | yes |

Images travel only when the caller asks (`include_images=True`): they are large, and most
records do not keep them.

## What this deliberately does not do

- **No field-level merge.** Two versions of one fact never produce a merged third version.
- **No last-writer-wins, and no clock-based resolution.**
- **No automatic identity merging** for defects, surveys, roads or segments. A proposal is
  not a decision.
- **No transport.** A bundle is a file a person moves. "Two-way" means both directions of
  the same format with the rules above, not a network service.
- **No sync of the review trail's deletions**, because there are none: the trail is
  append-only.

## How to run and check it

```
python - <<'PY'
from app import sync
bundle = sync.export_bundle(db_path="laptop.db")
open("bundle.json", "wb").write(sync.bundle_to_bytes(bundle))
report = sync.import_bundle(open("bundle.json", "rb").read(), db_path="server.db", dry_run=True)
print(report)
PY
```

A dry run writes nothing and reports what would happen: added, already present, conflicts,
suppressed, rejected, and a per-table breakdown. The Backup and sync page exposes the same
calls, and `sync_runs` records every import with its counts.
