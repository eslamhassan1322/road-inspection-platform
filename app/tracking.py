"""Associate detections across frames so that one defect is one track.

Why this exists: a clip of one pothole at one frame per second produces that same
pothole in twenty frames. The two ways of counting it were both wrong. Counting
every detection says twenty defects. Keeping only the most confident box of each
class - what the video page did before this module - says one defect per class, so
two separate potholes of the same class collapsed into one, and a crack that
appeared for a single frame counted as much as one seen for the whole clip.

What this module does: it follows each detection from frame to frame, so a clip
reports *N distinct defects* with the frames each was seen in, and it can say how
many detections were too brief to count.

How it matches: greedy intersection-over-union within the same class. A detection
joins an existing track when the two boxes overlap enough, the best overlap is
claimed first, and a track survives a couple of missed frames because a detector
blinks on a wet patch. A track is confirmed after ``min_hits`` frames and dropped
after ``max_missed`` consecutive misses. Two fragments of the same defect that
never appear in the same frame are merged at the end.

Why not Ultralytics' trackers: BoT-SORT and ByteTrack are stronger on crowded
scenes, but they run inside the model's own streaming predictor, so they cannot be
tested without a checkpoint and a video, and their state is global to the process.
This is about 150 lines, deterministic, and can be explained line by line in a
viva - which matters more here than a few points of association quality.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Defaults, chosen for road video sampled at about one frame per second. They are
# parameters rather than constants because a denser sample needs a smaller
# max_missed to behave the same way.
DEFAULT_IOU_THRESHOLD = 0.30
DEFAULT_MAX_MISSED = 2
DEFAULT_MIN_HITS = 2


def iou(first, second) -> float:
    """Intersection over union of two boxes, each with x1, y1, x2, y2.

    Works on anything with those four attributes: an ``app.inference.Detection``, a
    ``FrameBox``, or a plain dict-like object. Returns 0.0 when they do not touch,
    and never raises on a degenerate box.
    """
    left = max(float(first.x1), float(second.x1))
    top = max(float(first.y1), float(second.y1))
    right = min(float(first.x2), float(second.x2))
    bottom = min(float(first.y2), float(second.y2))
    width = right - left
    height = bottom - top
    if width <= 0 or height <= 0:
        return 0.0
    intersection = width * height
    area_first = max(0.0, float(first.x2) - float(first.x1)) * max(0.0, float(first.y2) - float(first.y1))
    area_second = max(0.0, float(second.x2) - float(second.x1)) * max(0.0, float(second.y2) - float(second.y1))
    union = area_first + area_second - intersection
    if union <= 0:
        return 0.0
    return intersection / union


@dataclass(frozen=True)
class FrameBox:
    """One detection of a track in one frame."""

    frame_index: int
    confidence: float
    x1: float
    y1: float
    x2: float
    y2: float

    @property
    def area(self) -> float:
        return max(0.0, self.x2 - self.x1) * max(0.0, self.y2 - self.y1)


@dataclass
class Track:
    """One defect followed through the frames it appears in."""

    track_id: int
    class_code: str
    class_name: str
    boxes: list[FrameBox] = field(default_factory=list)
    misses: int = 0

    @property
    def hits(self) -> int:
        return len(self.boxes)

    @property
    def first_frame(self) -> int:
        return min(box.frame_index for box in self.boxes)

    @property
    def last_frame(self) -> int:
        return max(box.frame_index for box in self.boxes)

    @property
    def best(self) -> FrameBox:
        """The most confident box: what a report should draw."""
        return max(self.boxes, key=lambda box: box.confidence)

    @property
    def mean_confidence(self) -> float:
        return sum(box.confidence for box in self.boxes) / max(1, len(self.boxes))

    def add(self, box: FrameBox) -> None:
        self.boxes.append(box)
        self.boxes.sort(key=lambda item: item.frame_index)
        self.misses = 0

    def merged_with(self, other: "Track") -> "Track":
        """This track with another's boxes folded in, keeping this id and class."""
        boxes = sorted(self.boxes + other.boxes, key=lambda box: box.frame_index)
        return Track(track_id=self.track_id, class_code=self.class_code, class_name=self.class_name, boxes=boxes)

    def as_dict(self) -> dict:
        best = self.best
        return {
            "track_id": self.track_id,
            "class_code": self.class_code,
            "class_name": self.class_name,
            "first_frame": self.first_frame,
            "last_frame": self.last_frame,
            "frames_seen": self.hits,
            "best_frame": best.frame_index,
            "confidence": best.confidence,
            "mean_confidence": round(self.mean_confidence, 4),
            "x1": best.x1,
            "y1": best.y1,
            "x2": best.x2,
            "y2": best.y2,
        }


class IoUTracker:
    """Greedy IoU association with a track life cycle.

    ``update`` is called once per analysed frame with that frame's detections, in
    order. ``finish`` closes the tracks and returns the confirmed ones, which is
    the number a clip should report.
    """

    def __init__(
        self,
        iou_threshold: float = DEFAULT_IOU_THRESHOLD,
        max_missed: int = DEFAULT_MAX_MISSED,
        min_hits: int = DEFAULT_MIN_HITS,
    ) -> None:
        if not 0.0 < iou_threshold <= 1.0:
            raise ValueError("iou_threshold must be greater than 0 and at most 1")
        if max_missed < 0:
            raise ValueError("max_missed cannot be negative")
        if min_hits < 1:
            raise ValueError("min_hits must be at least 1")
        self.iou_threshold = iou_threshold
        self.max_missed = max_missed
        self.min_hits = min_hits
        self._active: list[Track] = []
        self._closed: list[Track] = []
        self._next_id = 1
        self.frames_seen = 0

    # -- state -----------------------------------------------------------
    @property
    def active(self) -> list[Track]:
        return list(self._active)

    @property
    def closed(self) -> list[Track]:
        return list(self._closed)

    @property
    def discarded(self) -> list[Track]:
        """Tracks that never reached ``min_hits``: real detections, not defects."""
        return [track for track in self._closed if track.hits < self.min_hits]

    # -- association -----------------------------------------------------
    def update(self, detections, frame_index: int) -> list[Track]:
        """Add one frame's detections and return the confirmed tracks so far."""
        self.frames_seen += 1
        candidates = []
        for track in self._active:
            for position, detection in enumerate(detections):
                if detection.class_code != track.class_code:
                    # Different damage classes are different defects, however much
                    # their boxes overlap.
                    continue
                overlap = iou(track.best, detection)
                if overlap >= self.iou_threshold:
                    candidates.append((overlap, track.track_id, position))
        candidates.sort(key=lambda item: (-item[0], item[1], item[2]))

        claimed_tracks: set[int] = set()
        claimed_detections: set[int] = set()
        by_id = {track.track_id: track for track in self._active}
        for overlap, track_id, position in candidates:
            if track_id in claimed_tracks or position in claimed_detections:
                continue
            detection = detections[position]
            by_id[track_id].add(
                FrameBox(
                    frame_index=frame_index,
                    confidence=float(detection.confidence),
                    x1=float(detection.x1),
                    y1=float(detection.y1),
                    x2=float(detection.x2),
                    y2=float(detection.y2),
                )
            )
            claimed_tracks.add(track_id)
            claimed_detections.add(position)

        # A track the detector lost this frame gets one miss, not a new identity.
        for track in list(self._active):
            if track.track_id in claimed_tracks:
                continue
            track.misses += 1
            if track.misses > self.max_missed:
                self._active.remove(track)
                self._closed.append(track)

        # Anything left over is a defect that has just appeared.
        for position, detection in enumerate(detections):
            if position in claimed_detections:
                continue
            self._active.append(
                Track(
                    track_id=self._next_id,
                    class_code=detection.class_code,
                    class_name=detection.class_name,
                    boxes=[
                        FrameBox(
                            frame_index=frame_index,
                            confidence=float(detection.confidence),
                            x1=float(detection.x1),
                            y1=float(detection.y1),
                            x2=float(detection.x2),
                            y2=float(detection.y2),
                        )
                    ],
                )
            )
            self._next_id += 1

        return [track for track in self._active if track.hits >= self.min_hits]

    def finish(self) -> list[Track]:
        """Close every track, merge fragments, and return the confirmed defects.

        Safe to call twice: the second call returns the same answer.
        """
        if self._active:
            self._closed.extend(self._active)
            self._active = []
        merged = self.merge_fragments(self._closed)
        self._closed = merged
        return sorted(
            [track for track in merged if track.hits >= self.min_hits],
            key=lambda track: (track.first_frame, track.track_id),
        )

    def merge_fragments(self, tracks: list[Track] | None = None, iou_threshold: float = 0.5) -> list[Track]:
        """Fold a track that died and restarted into the one it continued.

        Only tracks of the same class whose frame ranges do not overlap are merged,
        so two potholes visible at the same time are never collapsed into one.
        """
        remaining = sorted(
            list(self._closed if tracks is None else tracks),
            key=lambda track: (track.first_frame, track.track_id),
        )
        merged_any = True
        while merged_any:
            merged_any = False
            for index, track in enumerate(remaining):
                for other in remaining[index + 1 :]:
                    if other.class_code != track.class_code:
                        continue
                    if other.first_frame <= track.last_frame:
                        continue
                    if iou(track.best, other.best) < iou_threshold:
                        continue
                    remaining.remove(track)
                    remaining.remove(other)
                    remaining.append(track.merged_with(other))
                    remaining.sort(key=lambda item: (item.first_frame, item.track_id))
                    merged_any = True
                    break
                if merged_any:
                    break
        return remaining
