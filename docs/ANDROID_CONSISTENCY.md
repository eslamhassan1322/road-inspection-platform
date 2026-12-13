# One set of rules across web, Windows and Android

The specification asks for consistent defect classes, detection interpretation, severity
rules, priority calculations, Road Condition Index rules and inspection statuses across the
applications, and for **shared test vectors** - one file of inputs with expected outputs, run
across the applications - so they cannot drift apart.

## The shared vectors

`configs/shared_vectors.json`: six cases, each a frame size plus a list of boxes, with the
expected severity score and level, area ratio, priority on all three road types, the highest
confidence band, and the Road Condition Index frame score and band.

The cases are chosen to hit the parts of the rule that are easy to get wrong: an empty frame
(no damage is a real result, not a placeholder), one small crack, one large pothole, three
classes mixed, six boxes that saturate the count component, and a low-confidence pothole
where the confidence floor decides the level.

`tests/test_shared_vectors.py` runs every vector through `app/severity.py` and `app/rci.py`
and requires an exact match on every field.

## How each application is covered

| Application | How it is held to the vectors |
| --- | --- |
| Web (Streamlit) | It *is* the reference: `app/severity.py` and `app/rci.py` compute the expected values, and the test asserts they reproduce the committed file, so a change to the rule fails unless the vectors are regenerated deliberately |
| Windows desktop | It imports the same modules (`desktop/ripdesktop/app.py`, `session.py`), so there is one implementation and nothing to drift. A test asserts the import is still there, which is what stops somebody copying the rule into the desktop app later |
| Android | It re-implements the rule by hand in Java (`android/src/.../Severity.java`). A test parses the Java constants, the `levelFor` thresholds and the `classRisk` map and requires them to equal the Python values |

## What is not verified, and is not claimed

**The Java is never executed.** There is no Android test runner in this repository and no
Android device, so the Android claim is exactly "the constants and the level thresholds are
identical to the Python rule", not "the phone produces these numbers for these vectors".

To close that gap properly you need a JVM test that loads `Severity.java`, feeds it the six
cases and compares against the same JSON. That is a small piece of work with a build tool the
project does not currently have, and it is named here rather than approximated with a claim.

Two further gaps in the same area:

* **The Road Condition Index does not exist on Android at all**, so the `rci_frame_score` field
  of each vector is checked on web and desktop only. Adding the index to the phone is a feature,
  not a test.
* **Inspection statuses** (New, Existing, Under Review, Potentially Repaired, Confirmed
  Repaired) are implemented on web and desktop through `app/defects.py`; the Android app stores
  inspections locally and does not carry the register, so there is nothing to compare yet.

## Why this shape

A shared vectors file is only useful if something fails when the implementations disagree. On
web and desktop the single import makes disagreement impossible; on Android the constant check
makes the most likely drift - somebody editing one number in one file - fail loudly. The part
that cannot be checked from here is whether the Java formula still computes what the constants
imply, and that is written down rather than hidden.
