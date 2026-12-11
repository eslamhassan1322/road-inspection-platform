# Trained weights go here

Drop the `best.pt` from the Kaggle training run into this folder:

```
weights/best.pt
```

The application finds it by itself, in this order:

1. `runs/train/road_damage/weights/best.pt` (what `train/train_yolo.py` writes locally)
2. `weights/best.pt` (this folder, the drop-in path for a downloaded Kaggle run)
3. `models/best.pt`
4. the newest `runs/**/weights/best.pt` from any other training run
5. `runs/smoke/smoke_run/weights/best.pt`, used only when nothing else exists, and the sidebar says so

No code change is needed for any of these. Weight files are not committed: they are large binaries and this repository is code.
