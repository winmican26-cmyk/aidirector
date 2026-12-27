from typing import List, Optional

from .models import TrackPoint


class ObjectTracker:
    def __init__(self, model_path: str, tracker_cfg: str = "bytetrack.yaml", expected_classes: Optional[tuple[str, ...]] = None):
        try:
            from ultralytics import YOLO
        except ImportError as exc:
            raise RuntimeError("ultralytics is required for ObjectTracker") from exc

        self.model = YOLO(model_path)
        self.tracker_cfg = tracker_cfg
        self.expected_classes = expected_classes
        if expected_classes:
            model_classes = {str(name) for name in self.model.names.values()}
            missing = sorted(set(expected_classes) - model_classes)
            if missing:
                raise RuntimeError(f"Detector model is missing expected classes: {', '.join(missing)}")

    def infer_video(self, video_path: str):
        return self.model.track(
            source=video_path,
            stream=True,
            persist=True,
            tracker=self.tracker_cfg,
            verbose=False,
        )

    def extract_tracks(self, result, t: float) -> List[TrackPoint]:
        output = []
        boxes = getattr(result, "boxes", None)
        if boxes is None:
            return output

        xyxy = boxes.xyxy.cpu().numpy() if boxes.xyxy is not None else []
        confs = boxes.conf.cpu().numpy() if boxes.conf is not None else []
        clss = boxes.cls.cpu().numpy() if boxes.cls is not None else []
        ids = boxes.id.cpu().numpy() if boxes.id is not None else [-1] * len(xyxy)

        for box, conf, cls_id, track_id in zip(xyxy, confs, clss, ids):
            x1, y1, x2, y2 = map(float, box)
            cls_name = self.model.names[int(cls_id)]
            output.append(
                TrackPoint(
                    t=t,
                    x1=x1,
                    y1=y1,
                    x2=x2,
                    y2=y2,
                    track_id=int(track_id) if track_id is not None else -1,
                    cls_name=str(cls_name),
                    conf=float(conf),
                )
            )
        return output
