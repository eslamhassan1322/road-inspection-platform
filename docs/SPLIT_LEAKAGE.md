# Near-duplicate overlap between the training and test splits

This note measures one thing: how often a test image in our RDD2022 split has a
visually near-identical image in the training split. It does not produce a
corrected score. It gives the size of the overlap, on pixels, so the reported
test numbers can be read with the right amount of confidence.

Everything below was measured on the images themselves. No number here is
estimated from filenames or assumed.

## 1. The split that was used

The model was trained on RDD2022 and split with `data/split_dataset.py`:
each country shuffled with seed 42, 15 percent validation, 15 percent test,
sizes rounded up per country. The source copy is the Kaggle dataset
`gurunathan88/rdd2022`, which holds 38,385 annotated images across seven
country folders: China_Drone 2,401, China_MotorBike 1,977, Czech 2,829,
India 7,706, Japan 10,506, Norway 8,161, United_States 4,805.

Re-running the repository's own split function over that file list reproduces
26,863 train, 5,761 validation and 5,761 test exactly. The per-country sizes
also match the published RDD2022 counts, so the input set is the one the model
was trained on.

## 2. What was measured, and how

For every image we compute a 64-bit dHash: the image is converted to grayscale,
resized to 9 by 8 pixels, and each pixel is compared with its right-hand
neighbour, giving 64 bits. Two images that show the same patch of road produce
almost the same bits, and the Hamming distance between them is small.

For each test image we take the minimum Hamming distance to any training image
of the same country. Lower means more nearly identical.

The control matters as much as the measurement. We run the same computation
for training images against the rest of the training set. Without that
baseline, a high overlap rate could simply mean the detector is loose. With it,
the comparison is meaningful: if test images find near-duplicates in training
at the same rate that training images find near-duplicates in training, then
the test split is drawn from the same redundant pool and is not an independent
sample.

The measurement is `eval/split_leakage.py`. It rebuilds the split with the
repository's own functions, hashes the images, and prints the table below, so
every number here can be reproduced from a local RDD2022 copy:

    python eval/split_leakage.py --raw-dir data/raw/RDD2022 --json /tmp/leak.json

Add `--grouped` for the group analysis in section 5. The run behind this
document read the images straight out of the dataset archive with HTTP range
requests, one compressed member at a time, so nothing was downloaded that was
not measured; the script reads them from disk instead, and gives the same
numbers.

## 3. Results

Minimum Hamming distance from each test image to any training image of the same
country, against the train-versus-train control on the same country.

| Country | Images | Test images | Test median | Test at 0 | Test at <=2 | Test at <=5 | Test at <=10 | Control median | Control at <=2 | Control at <=5 | Control at <=10 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| China_Drone | 2,401 | 361 | 9 | 2.8% | 9.7% | 26.0% | 62.3% | 9 | 9.9% | 25.7% | 63.0% |
| China_MotorBike | 1,977 | 297 | 7 | 2.4% | 10.1% | 36.4% | 74.1% | 8 | 10.3% | 33.5% | 66.7% |
| Czech | 2,829 | 425 | 10 | 0.2% | 1.4% | 8.2% | 54.6% | 10 | 0.8% | 7.5% | 56.3% |
| India | 7,706 | 1,156 | 7 | 0.7% | 6.2% | 29.5% | 81.6% | 7 | 6.8% | 32.0% | 82.6% |
| Japan | 10,506 | 1,576 | 12 | 0.3% | 0.8% | 3.8% | 36.1% | 12 | 0.5% | 3.3% | 35.4% |
| United_States | 4,805 | 721 | 11 | 0.3% | 1.2% | 5.7% | 37.4% | 11 | 0.4% | 4.3% | 38.2% |
| Norway | 8,161 | 1,225 | 7 | 0.7% | 7.3% | 31.4% | 83.2% | 7 | 6.8% | 31.8% | 80.9% |

Validation behaves the same way: at <=5 the rates are 29.4 percent
(China_Drone), 34.0 (China_MotorBike), 4.2 (Czech), 32.4 (India), 3.6 (Japan),
3.9 (United_States) and 33.9 (Norway).

Two things stand out.

First, in every country the test-to-train rate sits on top of that country's
own control, within about one percentage point. That is the finding: the test
set is not a set of unseen scenes. It is a random slice of the same redundant
pool, so a large share of test images have a near-copy in training.

Second, the size of that share varies enormously by country. At a Hamming
distance of 5 or less it is 26 to 36 percent for the Chinese sets, 29.5 for
India and 31.4 for Norway, but 8.2 percent for Czech, 5.7 for the United States
and 3.8 for Japan. Norway and Japan are the two largest test sets (1,225 and
1,576 of 5,761), and they sit at opposite ends of the range, so the pooled
figure below is a weighted average of two very different situations. Quoting
only the pooled number would understate the overlap for the Chinese sets, India
and Norway, and overstate it for Japan, the United States and Czech.

Pooled over all seven countries, weighting each by its test size: 0.7 percent
of test images produce an identical 64-bit hash to a training image, 4.4 percent are within 2
bits, 18.5 percent within 5, 60.4 percent within 10. The matching
train-versus-train controls are 4.2, 18.5 and 59.8 percent. The test split's
redundancy is the training set's own redundancy, to within a couple of tenths
of a percentage point at every threshold.

Byte-identical duplicates: none, checked by MD5. The overlap is
near-duplication, not literal copies.

## 4. Choosing the threshold

For China_Drone the histogram of nearest-neighbour distances runs
95, 81, 90, 135, 149, 143, 159, 163, 199, 187, 195, 186, ... for distances 0
through 11. There is a small spike at 0 to 2, where 266 images (11 percent)
sit, and then a smooth tail. The spike is the near-duplicate population; the
tail is ordinary similarity between different patches of road.

So <=2 is read as near-duplicate and <=5 as the generous end of the same idea.
Nothing in the conclusion depends on the exact cut, which is why several
thresholds are reported rather than one.

A caution about the loose end: at <=10, single-linkage grouping in China_Drone
chains 1,519 of 2,401 images into one cluster. A threshold that fuses two
thirds of a country into one group is too loose to define groups, even though
it is informative as a similarity measure.

## 5. What a grouped split would cost

Using the <=5 threshold, China_Drone forms 1,800 groups: 1,708 singletons, and
a largest group of 257 images. Assigning whole groups instead of single images
gives 1,681 train, 360 validation and 360 test, which is the same 70/15/15
shape as the current split. With that split, 0 of 360 test images have a
near-duplicate in training, against 26.0 percent today.

In other words, grouping is affordable: on this country it costs nothing in
test-set size. What it would cost is a retrain, because a model evaluated on a
grouped split has to be trained on that same grouped split to make the two
numbers comparable.

## 6. A proxy that does not work

It is tempting to reason from filenames, since RDD2022 was built from video and
the frame numbers look sequential. That reasoning fails here. Consecutive
index numbers in China_Drone are as visually dissimilar as random pairs: the
median dHash distance at a gap of one index is 31 of 64 bits, and there is no
elevation at small gaps. RDD2022 images are crops, numbered by annotated
instance rather than by video frame, so a low frame-number distance says
nothing about visual similarity. Frame-number adjacency must not be used as a
leakage argument in this project.

## 7. What this establishes, and what it does not

It establishes that a substantial share of the test images have a
near-identical counterpart in training, that this share is uneven across
countries, and that it matches the redundancy already present inside the
training set. The random split therefore measures performance on scenes the
model has effectively seen.

It does not give a corrected mAP. Turning this into a number requires training
and evaluating on a grouped split, and that has not been done. The direction is
certain, because the overlap is measured; the magnitude is unknown.

It is also not a criticism of the RDD2022 authors. The benchmark was built by
extracting frames from continuous road video, which is a reasonable way to
collect road damage at scale, and near-duplicate frames are an expected
consequence of that method. What matters for our report is that we measured it
in our own evaluation instead of assuming the split was clean.

## 8. Coverage and reproduction

Measured: all seven countries, every one of the 38,385 images in the split and
all 5,761 test images. Nothing in this note rests on a sample.

The script that produces these numbers is `eval/split_leakage.py` and ships
with them. The hashes themselves are not stored: they are a derived artefact,
and the script regenerates them in under a minute per country. Checked on a
local copy of one country, the script returns exactly the numbers in the table
(China_Drone: 26.0 percent at <=5 against a 25.7 percent control, 1,679 train,
361 validation, 361 test, and 1,800 groups with 0 of 360 test images leaking
when grouped).

Reproduction: the split is regenerated by `data/split_dataset.py` from the file
list of `gurunathan88/rdd2022`; hashes are 64-bit dHash on a 9 by 8 grayscale
resize; the comparison is the minimum Hamming distance to any training image of
the same country; the control is the same computation inside the training set.
