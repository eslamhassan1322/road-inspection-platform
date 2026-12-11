# Sample media for the demo

The viva room may have a camera that will not open, or light that makes the
picture useless. `V` (video) and `F` (photos) are the fallbacks, and they look for
files here.

```
desktop/samples/videos/   the V key cycles through the clips in this folder
desktop/samples/images/   the F key opens a folder of photos (pass --folder to use another)
```

Put your own recordings here before the demo:

* `desktop/samples/videos/road.mp4` - a 10-30 second clip filmed from the car or
  from the street. MP4 (H.264) is the safest format; OpenCV reads it everywhere.
* `desktop/samples/images/` - 10-20 photos of one road, which the app analyses one
  by one and stores as a survey.

Nothing in this folder is committed: the clips are yours, and a video of a road is
data rather than source code.
