# Dataset quality: what was measured

`data/quality_gate.py` is the gate; this file records the runs that were actually made,
with the numbers they printed. The method and the reasoning are in `docs/ACADEMIC.md`
section 13j; the floors are limitation 12 there.

```
python data/quality_gate.py --dataset data/egypt_yolo --mapping "D00=D00+D10+D20,D40=D40" --out data/reports/egypt
python data/quality_gate.py --dataset data/yolo --out data/reports/rdd
```

Each run writes `report.json`, `report.md` and `contact_sheet.jpg`. The gate exits 1 when
a check rejects, so a pipeline can stop on it. It never writes to the dataset.

The mapping in the first command is the export's provenance, not a guess: the prepared
export's D00 boxes come from the source set's single `Crack` class, which the evaluation
rule treats as a hit for any of D00, D10 or D20.

## Egyptian export: 1,349 images, 3,131 boxes

Built by `data/prepare_egyptian_yolo.py` from the pinned zip (sha256 `692dbb60...`).
Verdict: **warn**.

| | |
| --- | --- |
| Splits | train 1,093, val 117, test 139 |
| Instances | D40 1,589, D00 1,542 |
| Imbalance (majority / minority) | 1.03 |
| Resolution | short side 640 to 640 px, median 640, 0 below the floor |
| Invalid boxes | 0 |
| Images with no label file | 0 |
| One box annotated twice | 0 |
| Boxes over 60% of the frame | 1 |
| Byte-identical pairs | 0 |
| Pictures saved twice | 0 |
| Near-duplicate pairs across splits | 0 |
| Near-duplicate clusters | 10 (largest 5 images, 2% of the set in some cluster) |
| Hash matches disproved by the correlation | 20 near, 1 identical hash |
| Classes with no ground truth |  |
| Instances under the union rule | 1,542 (49% of all boxes) |

**Duplicates: none, and that answer took two stages to reach.** The first version of the
check compared 64-bit difference hashes only, and reported `IMG_3998-1-_MOV-0261` and
`IMG_3998-1-_MOV-0265` in `test` as the same picture saved twice. They are four frames
apart in one video: the camera was stationary, so at 8x8 the two frames hash identically.
At full resolution they are not the same picture - mean absolute pixel difference 13.7 of
255, maximum 200 - and the 32x32 correlation puts them at 0.95, below the 0.98 the gate
requires before it calls anything a duplicate. So the gate was wrong, the rule now
confirms every candidate including an identical hash, and both frames stay. Nothing was
deleted from the dataset. The build script applies the same rule (`drop_identical_frames`
in `data/prepare_egyptian_yolo.py`, tested in `tests/test_egyptian_prepare.py`) and dropped
nothing.

The same stage disproved 20 near-hash pairs, including the 7 cross-split
pairs the hash alone reported on the first pass. The cross-split count that matters is
0: the split by source video holds up.

**The two facts that limit how the set may be used** are also numbers here: D10 and D20
have no ground truth at all, and 1,542 boxes
(49%) come from one source class that the evaluation rule spreads over
three model classes. Any Egyptian recall figure has to say both.

## Synthetic RDD-shaped export: 21 images, 39 boxes

Built by `data/make_synthetic.py` and `data/build_dataset.py`: four classes
(D10 11, D00 16, D40 7, D20 5), three splits,
240 px images. Verdict: **warn**, with every split and every class
below the instance floor and every image below the 640 px floor. That is the correct
answer for a smoke set: it is for testing the code, and the gate says it is too small and
too low-resolution to measure anything.

## The gate on a deliberately broken copy

A gate that never rejects anything proves nothing, so a copy of the Egyptian export was
broken on purpose: 76 images across three splits, with one file copied into a second
split, one box moved outside its image, one class id set to 7, and one label file
deleted. The gate rejected it, exit status 1, with these six reasons:

```
- split 'test' has 1 image with a label file and no boxes (3.9%), above 2%
- split 'val' is imbalanced: majority class has 30 instances, minority 1 (30.0x), above the floor of 8.0x
- 1 pair of byte-identical images (1 group); the same file twice inflates every count and can straddle a split
- 1 invalid box (outside the image, zero size, too thin, or unparseable); a trainer either drops these silently or learns a wrong box
- 1 box uses a class id outside this dataset's class list (['D00', 'D10', 'D20', 'D40'])
- 1 image (1.3%) has no label file at all; a trainer treats them as background, which teaches the model that real damage is not damage
```

The invalid-box and out-of-range findings also carry the file name in `report.json`, so
the fix is a list rather than an investigation.

## What the gate did not check

- **Whether a box sits on real damage.** The gate writes a seeded sample of 24 images and
  a contact sheet with the boxes drawn. On the Egyptian export that sheet was rendered and
  looked at: the boxes sat on cracks and potholes. That is one look at 24 of 1,349 images,
  not a measured label error rate. **Label noise is not quantified.**
- **Whether the floors are the right floors.** They are this project's own, and nothing
  here compares them with an external standard.
- **RDD2022 itself.** The real download is not in this repository, so the gate has not run
  on it. The synthetic set is not a substitute: its numbers say nothing about RDD2022.
