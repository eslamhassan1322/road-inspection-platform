"""Step 3 of the data pipeline: split the images into training and validation.

Why split inside each country instead of one shuffle over everything:

RDD2022 is collected from six countries (Japan, India, Czech Republic, Norway,
United States and China). A single global shuffle can hand a country only one
or two validation images by luck, and then the validation score mostly measures
one country. Splitting each country separately guarantees every country is
represented on both sides, which is what we actually want to report on.

The random seed is fixed so the split is reproducible: run the pipeline twice
and you get the same validation set, which means two runs of the model are
comparable. Changing the seed changes the split, and that is the only thing it
changes.
"""

from __future__ import annotations

import math
import random
from collections import defaultdict


def split_by_country(records, val_fraction=0.2, seed=42):
    """Split records into ``{"train": [...], "val": [...]}``.

    ``records`` is a list of dicts that each contain a ``country`` key, as
    returned by ``data.verify_rdd2022.collect_pairs``.

    Rules, in order:

    * Shuffle each country's images with the given seed.
    * Give at least one image to validation when a country has two or more.
    * Never leave a country with an empty training set.
    * Aim for ``val_fraction`` of each country, rounded up, so small countries
      still get a usable validation set.
    """
    if not 0.0 < val_fraction < 1.0:
        raise ValueError("val_fraction must be between 0 and 1")

    by_country = defaultdict(list)
    for record in records:
        by_country[record["country"]].append(record)

    rng = random.Random(seed)
    split = {"train": [], "val": []}

    for country in sorted(by_country):
        items = list(by_country[country])
        rng.shuffle(items)

        if len(items) == 1:
            # A single image cannot be both; keep it for training and let the
            # report show the country has no validation image.
            split["train"].extend(items)
            continue

        val_count = max(1, math.ceil(len(items) * val_fraction))
        val_count = min(val_count, len(items) - 1)  # keep at least one for training
        split["val"].extend(items[:val_count])
        split["train"].extend(items[val_count:])

    return split


def summarise_split(split):
    """Count images per country in each part, for the report."""
    summary = {}
    for part, records in split.items():
        counts = defaultdict(int)
        for record in records:
            counts[record["country"]] += 1
        summary[part] = dict(sorted(counts.items()))
    return summary
