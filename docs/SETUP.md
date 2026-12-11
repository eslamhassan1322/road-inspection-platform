# Setup instructions

## 1. What you need

- A computer with Python 3.10 or newer, Windows, Linux or macOS.
- About 2 GB of free disk for the environment, and space for the dataset if you
  convert it locally.
- For training only: a GPU. The free Kaggle T4 (16 GB) is enough and is what the
  configs are tuned for.
- For the camera pages: a webcam, and the app opened at `http://localhost:8501`
  (browsers only allow camera access on `localhost` or HTTPS).

## 2. Get the code

```bash
git clone https://github.com/eslamhassan1322/road-inspection-platform.git
cd road-inspection-platform
```

## 3. Create an environment

```bash
python -m venv .venv
```

Activate it: Windows `.venv\Scripts\activate`, Linux/macOS `source .venv/bin/activate`.

## 4. Install the dependencies

CPU only (the application and the smoke test):

```bash
pip install -r requirements.txt
```

With a GPU, install the CUDA build of PyTorch first from
<https://pytorch.org/get-started/locally/>, then `pip install -r requirements.txt`.

Check it worked:

```bash
python -c "import torch, ultralytics, streamlit; print(torch.__version__, ultralytics.__version__, streamlit.__version__)"
```

## 5. Prove the pipeline before touching real data

```bash
bash scripts/smoke_test.sh
```

Builds a fake dataset, converts it, trains one tiny epoch on the CPU, evaluates
it and prints the report paths. A couple of minutes, and it proves the wiring.
**The numbers it prints mean nothing**: they come from drawings of rectangles.

## 6. The real dataset

1. Download RDD2022 from Kaggle, choosing a copy that still has the original
   Pascal VOC `.xml` files. A copy already converted to YOLO cannot be converted
   again.
2. Unpack it so the country folders sit under one folder, e.g.
   `data/raw/RDD2022/Japan/...`.
3. Convert:

```bash
python data/build_dataset.py --raw-dir data/raw/RDD2022 --out-dir data/yolo
```

Expect a printed summary, then `data/yolo/data.yaml` and
`data/yolo/dataset_report.md`.

## 7. Train

On Kaggle: new notebook, GPU accelerator on, repository uploaded or cloned, then

```bash
python train/train_yolo.py --config configs/kaggle.yaml
```

The same command works on your own GPU machine. The run folder is printed at the
end and `runs/latest_run.json` points at it.

## 8. Evaluate

```bash
python eval/evaluate.py --weights runs/train/road_damage/weights/best.pt \
    --data data/yolo/data.yaml --split test --out-dir eval/results
```

## 9. Run the application

```bash
streamlit run app/streamlit_app.py
```

Open <http://localhost:8501>.

## 10. Every command in one place

```bash
pip install -r requirements.txt
python data/build_dataset.py --raw-dir data/raw/RDD2022 --out-dir data/yolo
python train/train_yolo.py --config configs/kaggle.yaml
python eval/evaluate.py --weights runs/train/road_damage/weights/best.pt --data data/yolo/data.yaml --split test
streamlit run app/streamlit_app.py
python -m pytest tests -q
bash scripts/smoke_test.sh
```
