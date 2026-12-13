# Models used by the application's privacy controls

## `face_detection_yunet_2023mar.onnx`

The face detector behind the optional face blurring (`app/privacy.py`). It is committed
here, at 232 KB, because blurring has to work offline and on the deployed application:
a detector that has to be downloaded at run time is a detector that is missing exactly
when someone needs it.

| | |
| --- | --- |
| Model | YuNet, `face_detection_yunet_2023mar.onnx` |
| Source | https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet |
| Downloaded | 2026-12-13, unmodified |
| SHA-256 | `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4` |
| Licence | MIT for the files in that model directory; the OpenCV Zoo repository overall is Apache 2.0 |
| Citation | Wu, Peng and Yu, "YuNet: A Tiny Millisecond-Level Face Detector", Machine Intelligence Research 20(5), 2023 |

Nothing else in this project uses it. Removing the file disables face blurring and
nothing else: `app/privacy.py` reports the feature unavailable and the application keeps
working, storing photos unblurred.

Verify the committed bytes with:

```bash
sha256sum app/models/face_detection_yunet_2023mar.onnx
```
