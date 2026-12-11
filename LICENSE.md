# Licence notes

This file explains the licences that apply to this repository. It is not legal
advice; it is the plain-language summary a student needs when submitting work
that uses someone else's dataset and someone else's model.

## 1. The code in this repository

The source code written for this project (everything in `data/`, `train/`,
`eval/`, `app/`, `scripts/` and the notebooks) is released under the MIT
Licence:

> Permission is hereby granted, free of charge, to any person obtaining a copy of
> this software and associated documentation files (the "Software"), to deal in
> the Software without restriction, including without limitation the rights to
> use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of
> the Software, and to permit persons to whom the Software is furnished to do so,
> subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in all
> copies or substantial portions of the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
> IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
> FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
> AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
> LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
> OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
> SOFTWARE.

## 2. The dataset is not included and has its own licence

RDD2022 (the Road Damage Dataset behind the CRDDC2022 challenge) is **not** part
of this repository and is not redistributed with it. Download it yourself from
Kaggle and read the licence shown on the dataset page before you use it. The
dataset is published for research use and its terms are stricter than MIT:
check the exact wording on the Kaggle page and in the challenge paper before you
publish anything built on it, and cite it in your report.

Reference to cite:

> Arya, D., Maeda, H., Ghosh, S. K., Toshniwal, D., & Sekimoto, Y. (2022).
> RDD2022: A multi-national image dataset for automatic road damage detection.
> arXiv:2209.08538.

## 3. Ultralytics YOLO is licensed separately

The training and inference code in this repository calls the
[Ultralytics](https://github.com/ultralytics/ultralytics) package. Ultralytics
releases YOLOv8 under **AGPL-3.0**, and its pretrained checkpoints carry the
same licence. AGPL-3.0 is a strong copyleft licence: if you distribute a service
built on it, the source of that service has to be available under the same
terms. For a university project that is submitted as source code this is
usually fine, but if you ever want to turn this into a closed product, read the
Ultralytics licensing page and take advice first. This is exactly the kind of
detail an examiner may ask about, so it is written down rather than left
implicit.

## 4. What is in the repository, then

* Your code: MIT, as above.
* No dataset images: excluded by `.gitignore`, download them yourself.
* No trained weights: excluded by `.gitignore`, produced by your own training
  run on Kaggle or a GPU machine.
* No inspection records or uploaded images: the SQLite database is excluded.
