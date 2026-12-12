# Trained weights go here

The trained model is `weights/best.pt`: yolov8s fine-tuned on RDD2022 at 640 px,
classes in the order D00, D10, D20, D40. `VERSION` names the training run it came
from.

```
weights/best.pt
22520938 bytes
sha256 288b620ae44335e0a5b40bdcce9dfb966bb4a56a0950a7c4a156121e19ca7ea4
```

Those three numbers are the model's identity, and the desktop application checks
them: it reads the file's size and sha256 and prints `TRAINED` only when they match
the fingerprint recorded in `desktop/ripdesktop/models.py`. Any other file still
runs, but it is labelled `NOT THE TRAINED MODEL` on screen and in the record it
writes. If `best.pt` is replaced by a new training run, update that constant in the
same commit, or the app will correctly report the new file as unverified.

The web application finds its weights by itself, in this order:

1. `runs/train/road_damage/weights/best.pt` (what `train/train_yolo.py` writes locally)
2. `weights/best.pt` (this folder, the drop-in path for a downloaded Kaggle run)
3. `models/best.pt`
4. the newest `runs/**/weights/best.pt` from any other training run
5. `runs/smoke/smoke_run/weights/best.pt`, used only when nothing else exists, and the sidebar says so

No code change is needed for any of these. Weight files are not committed: they are
large binaries and this repository is code. `best.pt` is the one exception that was
committed on purpose, so the desktop application has the trained model to run.
