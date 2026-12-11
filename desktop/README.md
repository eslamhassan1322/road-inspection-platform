# Offline desktop application

A window on the laptop that opens the webcam, finds road damage in the live
picture, and draws the boxes with the class name and the confidence. No browser,
no server, no internet connection: the model file sits in `desktop/models/` and
everything runs on the machine.

It is the same detector and the same database as the web application. A session
saved here appears in the dashboard, the history, the reports and the open-defect
register, because it writes through `app/database.py` with the same schema.

---

## البدء السريع (بالعربي)

1. افتح فولدر `desktop`.
2. دوس دبل كليك على **`Setup (first time).bat`** — مرة واحدة بس، ومحتاج نت في المرة دي لوحدها.
3. بعد كده دبل كليك على **`Start Road Inspection.bat`**.
4. اختار `1` للكاميرا، أو `2` لفيديو، أو `3` لفولدر صور.
5. اكتب اسم الشارع (اختياري) واختار نوع الطريق.
6. الشباك هيفتح لوحده. دوس `Q` للخروج، و`S` لحفظ الفحص في قاعدة البيانات.

الموديل لازم يكون في `desktop/models/best.onnx`. لو مش موجود، الشباك هيقولك
إن اللي شغال هو موديل تجريبي (smoke) وبخط أحمر — ده معناه إن التطبيق شغال لكن
الموديل نفسه لسه مش متدرب.

---

## Start it on Windows

**Once**, before the first run:

```
Setup (first time).bat
```

It finds Python on the machine, or downloads a private copy from python.org if
there is none, then installs four packages (`numpy`, `opencv-python`,
`onnxruntime`, `pillow`). That step needs the internet. Nothing after it does.

Then, every time:

```
Start Road Inspection.bat
```

Double-click it. It asks three questions (what to look at, where, which kind of
road) and opens the window. There is no terminal command to remember.

**On macOS or Linux**, the same application runs from a terminal:

```bash
pip install -r desktop/requirements-desktop.txt
python desktop/run_desktop.py                 # webcam
python desktop/run_desktop.py --video road.mp4
```

## What you see

The status panel is part of the evidence, so it is always on screen:

| Line | What it tells you |
| --- | --- |
| `MODEL` | the exact file loaded, the runtime and the size it was exported at |
| `SOURCE` | webcam 0, a video file with its length, or `photos 3/12 name.jpg` |
| `FPS` | the measured frame rate and the measured inference time per frame |
| `FRAME` | frame number, detections in this frame, the two thresholds in force |
| `SEVERITY` | the rule's level and score, the priority score and the road-type multiplier |
| `LOCATION` | the place name stored with the record |
| `RECORDS` | how many records this session wrote, and whether anything is unsaved |
| `FOUND` | the best detection of each class so far in this session |

If the loaded model is a smoke checkpoint, a red bar says so in words:
`SMOKE CHECKPOINT - NOT A TRAINED MODEL`. That is deliberate: a one-epoch model
trained on a handful of synthetic images proves the pipeline, and must never be
mistaken for the trained model in front of a committee.

**No accuracy figure is ever shown.** The application has not measured one for the
loaded model, so it does not display one.

## Keys

| Key | Does |
| --- | --- |
| `C` | use the webcam |
| `V` | use a video file (cycles through `desktop/samples/videos/`) |
| `F` | use a folder of photos |
| `N` | next photo (folder mode) |
| `S` | save this session to the inspection database now |
| `P` or space | pause and resume |
| `R` | cycle road type: local, arterial, highway |
| `L` | cycle through locations already in the database |
| `1`-`9` | pick one of those locations directly |
| `H` | show or hide the help card |
| `Q` or `Esc` | quit (an unsaved session is saved first) |

The `Controls` window holds three sliders: confidence, IoU, and an FPS cap
(`0` means as fast as the machine allows). They apply immediately, without
reloading the model.

## Where the records go

Same SQLite file as the web application: `data/app/inspections.db` at the
repository root (or `data/app/inspections.db` next to the .exe if you build one).

* **A live camera or video session** becomes **one** record when you press `S` or
  quit, exactly like the web application's video page: the most confident
  detection of each class across the session, each keeping its frame number, and
  the severity of the worst frame. One pass along one road is one inspection.
* **A folder of photos** becomes one record per photo, all grouped into a
  *survey*, which is the project's name for one pass along one road.

Open the web application afterwards and the dashboard, the history, the reports
and the open-defect register show the desktop records with no extra step.

## The model

The application loads, in this order:

1. `--model <path>` if you gave one;
2. `desktop/models/best.onnx`;
3. any other `.onnx` in `desktop/models/`, `weights/` or `models/`;
4. a `.pt` checkpoint found by the web application's own search, if Ultralytics is
   installed.

To make `best.onnx` from a trained checkpoint:

```bash
python desktop/export_model.py weights/best.pt
```

That needs PyTorch and Ultralytics (the training requirements), so run it where
you trained, or on the Kaggle notebook. It exports, then **checks the export**:
it runs the `.pt` and the `.onnx` on the same real photo and prints how many boxes
agree. If they disagree it says `MISMATCH - do not ship this export`.

`--imgsz 320` exports a model roughly four times faster on a weak laptop, at some
cost in accuracy on thin cracks. 640 is the size this project trains at.

## Speed, measured rather than promised

Measured in the build environment, which is **one CPU core** with no GPU:

| Configuration | Result |
| --- | --- |
| `yolov8n` ONNX at 640, every frame | 108 ms per frame, 8.8 frames/s shown and analysed |
| same, `--detect-every 4` | 110 ms per inference, 18.1 frames/s shown, 4.8 analysed/s |
| same, on a 1280x720 30 fps video | the clip plays slower than real time, which is visible on screen |

A normal laptop has four to eight cores, so expect several times that. If the
window feels slow on the demo machine, in this order: add `--detect-every 3`, then
export the model at 320, then lower the confidence threshold's work by raising it.

`--detect-every N` analyses every Nth frame and keeps the previous boxes on the
frames in between; the panel then says `boxes reused, analysing 1/N` so nobody
mistakes a stale box for a fresh one.

## Command line

Every option, with `python desktop/run_desktop.py --help`:

```
--source camera|video|folder   --camera 0   --video PATH   --folder PATH
--model PATH   --imgsz 640   --conf 0.25   --iou 0.45
--width 1280 --height 720 --capture-fps 30 --display-width 1024
--fps 0                        # cap the analysis rate, 0 = unlimited
--detect-every 1               # analyse every Nth frame
--location "Ring Road"  --road-type local|arterial|highway
--db PATH  --store-images  --no-save  --no-autosave
--headless --frames 120        # measure without a window
--snapshot-dir DIR --snapshot-every 30
--probe-cameras                # which camera indices actually open
```

`--store-images` keeps the picture with the record so a PDF report can include it.
It is **off by default**, matching the project's documented decision not to retain
images unless asked.

## What was tested here, and what was not

Tested, with the commands in this folder:

* The ONNX decoder reproduces Ultralytics exactly: 391 of 391 boxes matched on a
  real photograph (`python desktop/export_model.py` prints this comparison, and
  `desktop/tests/test_onnx_parity.py` asserts it).
* Real photographs through the whole path, with real detections and a real
  measured frame rate (`--headless --frames 60`).
* A real 1280x720 H.264 video file decoded frame by frame, at a measured rate.
* A folder of photos: one record per photo inside a survey, read back with the
  project's own database readers, severity and priority included.
* The window itself, opened and captured as a screenshot on a virtual display.
* `python -m pytest desktop/tests -q` - 18 tests.

**Not tested here, because the build machine has neither:**

* A real webcam. The camera code path is exercised with a stand-in for OpenCV's
  capture object (`desktop/tests/test_sources.py`), which proves the open,
  configure and read path, not that a particular webcam works.
* Windows itself. Everything above ran on Linux. The `.bat` files are written for
  Windows but have not been executed on Windows.
* The `.exe` from `build_exe.bat`. PyInstaller cannot cross-compile, so that script
  has to run on Windows. Build it once at home, not on the morning of the demo.

## If something goes wrong

| What you see | What to do |
| --- | --- |
| `Camera 0 could not be opened` | Another app is using the camera, or Windows privacy settings block it. Press `V` for a video instead, or `--probe-cameras` to find the right index. |
| `No model file was found` | Put `best.onnx` in `desktop/models/`, or run `python desktop/export_model.py weights/best.pt`. |
| The window is slow | `--detect-every 3`, or export at `--imgsz 320`. |
| Nothing is detected on a real road | Check the red banner: if it says smoke checkpoint, the model is not trained yet. Otherwise lower the confidence slider. |
| Windows warns about the setup file | It is the official python.org installer being downloaded by `Setup (first time).bat`. |
| `python -m pytest desktop/tests` skips a test | The parity test needs a model in `desktop/models/` and a photo; the skip message says which is missing. |

## Files

```
desktop/
  Start Road Inspection.bat    double-click launcher (Windows)
  Setup (first time).bat       one-time package install (Windows)
  build_exe.bat                optional: build a standalone .exe (must run on Windows)
  run_desktop.py               the entry point and every command-line option
  export_model.py              best.pt -> best.onnx, then verifies the export
  requirements-desktop.txt     numpy, opencv-python, onnxruntime, pillow
  ripdesktop/
    app.py                     the window, the loop, the keys
    overlay.py                 boxes, status panel, help card (draws on a frame)
    onnx_backend.py            letterbox, decode, NMS: the ONNX detector
    torch_backend.py           the same interface for a .pt checkpoint
    models.py                  which model file to load, and how to label it
    sources.py                 webcam, video file, folder of photos
    session.py                 one session -> one inspection record
    config.py                  every default, in one place
  models/                      put best.onnx here (not committed: 12 MB binary)
  samples/                     optional clips and photos for the V and F keys
  tests/                       the tests listed above
```
