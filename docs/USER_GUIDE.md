# User guide

For the person using the application, not the person installing it.

## Before you start

The application needs trained weights to analyse anything. If none are present,
the inspection pages say **Model inference is unavailable** and their buttons
stay disabled. That is deliberate: a result without a model would be invented.
The dashboard, history and reports still work, because they read stored records.

## Dashboard

- Four figures: inspections, detected defects, High-severity inspections and the
  average severity score, all counted from the database. A new installation
  shows zeros.
- **Damage category distribution** and **Severity distribution** charts, each
  with a "View this chart as a table" expander holding the same numbers as text.
- **Inspections over time** for the last fourteen days.
- **Recent inspections** and **Locations to prioritise**, the second sorted by
  how many High-severity records a location has.

## Analytics

The one page to open when the question is "how is the network doing" rather than
"what does this photo show". It gathers, from the database as it is now:

- the totals, defects by class and defects by severity;
- road condition: how many roads fall in each band, the worst ten with their
  evidence, and the mean frame score of the photos taken each month;
- the geography: how many inspections carry a position, how many do not, and
  defects per district;
- maintenance priority: the stored scores, how they are distributed, and a split
  by road type;
- the places that keep coming back, this month against last month, and inspection
  activity by month, by source and by person.

Two limits are printed on the page rather than left to be found: severity grades an
inspection, not an individual box, so "defects by severity" counts the detections
recorded by inspections at each level; and a road score from a single visit stays
marked provisional. Every figure is computed when the page opens, so nothing here
can be stale behind a record you deleted.

## New inspection

1. Choose a road image (JPEG, PNG, BMP or WebP, up to 25 MB). Wrong type, corrupt
   file or too small all produce a message that says what to do.
2. Give a **road location**: type a new one or pick a previous one from the list.
   Used to group repeated reports of the same place. Matching ignores case and
   extra spaces; nothing is geocoded.
3. Decide whether to **keep the image with the record**. Off by default; when it
   is off the record stores the detections but not the picture.
4. Choose the **road type**: local street, arterial road or highway. This does not
   change the severity, which describes the damage. It multiplies severity into a
   **priority score**, because the same defect matters more where vehicles are
   faster. The multipliers are shown next to each choice.
5. Press **Run AI inspection**.
5. Read the result: annotated image with labelled boxes, a severity badge with its
   reasons, the detection table, and the suggested next step.
6. Read the priority score and road type next to the severity badge.
7. Download the PDF, CSV or JSON under the result.

### Before and after

Under a result with a location, a **Before and after** section lists earlier
inspections at the same road. Choose one and press **Link these two and check
whether the defect is still there**. The two records appear side by side with
their detections, and the app reports what happened: classes the new inspection
no longer detects are marked resolved, classes it still detects stay open. The
rule is printed in the interface so it is never a guess.

The result is saved to the history automatically with a reference number
(`RIP-YYYYMMDD-NNNNN`).

## Camera snapshot

Same flow with the webcam. Allow camera access when asked, take the photo, press
**Inspect this frame**. The frame is held in memory and is not uploaded anywhere.

## Survey mode

Use this when you have several photos of the same road and want one answer, not
five.

1. Pick **Create a new survey** and give it a name, a location and a road type, or
   pick an existing survey to add more photos to it.
2. Add the photos and press **Analyse N photo(s)**.
3. Read the summary: photos analysed, defects found, worst severity, top
   priority, defects per class, photos per severity, and the worst photo.
   **Download the survey as CSV** saves the same table.

Every photo is still its own inspection with its own report reference, and every
defect still goes into the open-defect register. The survey only groups them, so
nothing is lost if a survey is deleted.

## Labelling the Egyptian set

This is how the project measures whether an RDD-trained model transfers to
Egyptian roads. Point the page at a set folder, add road photos, then:

- pick the class of the box you are about to add;
- drag a rectangle on the photo, or type the four pixel numbers;
- press **Save and next**. Each saved photo writes a `.txt` beside it in YOLO
  format, and the page also writes `classes.txt` and a `data.yaml` for the set.

**Check the file: draw the saved boxes back onto the photo** reads the `.txt` from
disk and draws it, so a wrong label is visible immediately. There are no keyboard
shortcuts in this version; the buttons are the workflow.

## Threshold trade-off

Shows what the confidence threshold in the sidebar costs: precision, recall and F1
measured at each threshold, with the threshold in use marked. The curve comes from
`eval/results/threshold_sweep.json`, produced by `eval/threshold_sweep.py`. If that
file does not exist, the page says so instead of drawing a curve, and it always
prints which weights and dataset produced the numbers it shows.

## Model card

One page: what the model is for, what it was trained on, what it measured, how the
threshold behaves, and what it must not be used for. It is generated from the run
artifacts each time it opens, and anything never measured is printed as **Not
measured** rather than left out. The committed copy is `docs/MODEL_CARD.md`.

## Video (optional)

Choose a clip, set the frames per second to sample and the maximum frames, then
press **Analyse video**. The clip produces **one** inspection record, not one per
frame: the most confident detection of each class across the sampled frames, each
labelled with its frame number, and the severity of the worst frame. Progress is
shown and **Stop** cancels; there are limits on file size, clip length and analysed
frames.

## Desktop application (offline)

A separate window for a laptop with no internet, in `desktop/`. Double-click
`desktop/Start Road Inspection.bat` on Windows, or run
`python desktop/run_desktop.py` elsewhere. It uses the same detector and the same
database, so a session saved there appears in History and Reports here. Full
instructions, in English and Arabic, are in `desktop/README.md`.

## History

- Filter by severity, damage category or text (location or file name), and order
  by newest or worst first.
- Open a record for its metadata, reasons, detection table, images if it kept
  any, and downloads.
- Deleting asks for a confirmation tick and cannot be undone.

## Reports

- **All records (CSV)**: one row per detection, ready for a spreadsheet.
- **All records (JSON)**: everything, for re-analysis.
- **Single inspection PDF**: the printable record. Images appear only when that
  record kept them; otherwise the PDF holds the detection table and a note.

## About

Model status, the commands for each stage, the limitations, the accessibility
statement and the privacy note.

## Reading the results

- A **detection** is one box: a class code, a confidence and a position.
- **Confidence** is how sure the model is about that box. Raising the threshold in
  the sidebar shows fewer, more certain boxes.
- **Severity** is a Low/Medium/High indicator from a documented rule over the
  detected boxes. Not an engineering assessment.
- **Location prioritisation** groups records by the text you typed. It ranks; it
  does not predict.
