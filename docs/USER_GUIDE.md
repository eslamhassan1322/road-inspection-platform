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

## Live camera (optional)

Press **Start camera** and the app annotates frames as they arrive, roughly one
per second on a laptop CPU. Not video rate, and the page says so. Live frames are
not stored. An addition beyond the approved objectives: be ready to justify it.

## Video (optional)

Choose a video, set the frames per second to sample and the maximum frames, then
press **Analyse video**. Each analysed frame becomes its own inspection record
tagged with its frame number, and the worst frame is shown with a summary table.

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
