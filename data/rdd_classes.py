"""RDD2022 class definitions, shared by every stage of the pipeline.

RDD2022 (the Road Damage Dataset behind the CRDDC2022 challenge) labels four
damage types with short codes. We keep those codes as the class names instead
of inventing friendlier ones, for two reasons:

1. Every number we report (metrics JSON, markdown table, README) then uses the
   same vocabulary as the dataset and the challenge paper, so an examiner can
   compare our results with the published ones without translating first.
2. The Pascal VOC XML files that ship with the dataset already use the codes,
   so conversion is a straight lookup instead of a guess.

If a later release of the dataset adds a class, add it to CLASS_CODES and give
it a description in CLASS_NAMES. Nothing else needs to change.
"""

# Order matters. This list fixes the integer class ids that appear in the YOLO
# label files and in data.yaml. Never reorder it once a model has been trained:
# the saved weights remember the ids they were trained with.
CLASS_CODES = ["D00", "D10", "D20", "D40"]

CLASS_NAMES = {
    "D00": "Longitudinal crack",
    "D10": "Transverse crack",
    "D20": "Alligator crack",
    "D40": "Pothole",
}

# Alternative spellings found in different releases and in hand-edited files.
# We normalise before looking a code up so one sloppy annotation does not throw
# away a whole image.
_ALIASES = {
    "D0": "D00",
    "D1": "D10",
    "D2": "D20",
    "D4": "D40",
    "POTHOLE": "D40",
}


def normalise_code(raw):
    """Return the canonical class code for a label found in an XML file.

    Returns None when the label is not a class we know about, so the caller can
    report it instead of silently dropping the box.
    """
    if raw is None:
        return None
    text = str(raw).strip().upper()
    text = _ALIASES.get(text, text)
    return text if text in CLASS_NAMES else None


def code_to_id(code):
    """Class code (``"D40"``) to the integer id used in YOLO label files."""
    return CLASS_CODES.index(code)


def id_to_code(class_id):
    """Integer id back to the class code."""
    return CLASS_CODES[int(class_id)]


def describe(code):
    """Human readable name, for example ``"Pothole"`` for ``"D40"``."""
    return CLASS_NAMES.get(code, code)


def num_classes():
    """How many classes this project detects."""
    return len(CLASS_CODES)


def names_mapping():
    """``{0: "D00", 1: "D10", ...}`` in the shape Ultralytics expects."""
    return {index: code for index, code in enumerate(CLASS_CODES)}
