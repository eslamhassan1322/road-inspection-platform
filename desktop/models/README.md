# Put the exported model here

`best.onnx` is what the desktop application loads. Make it from the trained
checkpoint:

```bash
python desktop/export_model.py weights/best.pt
```

The script exports the model and then checks it: it runs the `.pt` and the `.onnx`
on the same real photo and prints how many boxes agree. If they disagree it says
`MISMATCH - do not ship this export` and you should not use the file.

Model files are **not committed**: they are 12 MB binaries, and a model is the
output of a training run rather than source code.

`smoke.onnx` in this folder, when it exists, is a one-epoch checkpoint trained on a
handful of synthetic images. The application detects it by name and shows a red
`SMOKE CHECKPOINT - NOT A TRAINED MODEL` bar. Its detections are a wiring check,
not a result.
