# Exported models live here

The trained checkpoint the application runs by default is `weights/best.pt` at the
top of the repository. This folder is for the ONNX export of it, which the
application uses when PyTorch is not installed in the Python that runs the app
(that is the Windows setup: `onnxruntime` is 12 MB, PyTorch is about 2 GB).

Make the export from the trained checkpoint:

```bash
python desktop/export_model.py weights/best.pt
```

The script writes `best.onnx` here, plus `best.onnx.json` recording which
checkpoint the export came from and its sha256. The application reads that record:
an export it can trace back to `weights/best.pt` is shown as the trained model, an
export with no record is shown as `NOT THE TRAINED MODEL`. Then it checks the
export by running the `.pt` and the `.onnx` on the same real photo and printing how
many boxes agree. If they disagree it says `MISMATCH - do not ship this export`.

Model files are **not committed**: they are 12 MB binaries, and a model is the
output of a training run rather than source code.

`smoke.onnx` in this folder, when it exists, is a one-epoch checkpoint trained on a
handful of synthetic images. The application detects it by name and shows a red
`SMOKE CHECKPOINT - NOT A TRAINED MODEL` bar. Its detections are a wiring check,
not a result.
