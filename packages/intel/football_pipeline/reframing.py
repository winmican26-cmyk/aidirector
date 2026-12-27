from typing import List, Tuple

from .models import TrackPoint


class SmartReframer:
    def __init__(self, cfg):
        self.cfg = cfg
        self.prev_center_x = None

    def pick_focus_x(self, tracks: List[TrackPoint], frame_w: int) -> float:
        balls = [track for track in tracks if track.cls_name == "ball"]
        players = [track for track in tracks if track.cls_name in ("player", "goalkeeper")]

        if balls:
            ball_x = sum((track.x1 + track.x2) / 2.0 for track in balls) / len(balls)
        else:
            ball_x = None

        if players:
            player_x = sum((track.x1 + track.x2) / 2.0 for track in players) / len(players)
        else:
            player_x = frame_w / 2.0

        center_x = (
            self.cfg.favor_ball_weight * ball_x + self.cfg.favor_player_weight * player_x
            if ball_x is not None
            else player_x
        )

        if self.prev_center_x is None:
            smoothed = center_x
        else:
            smoothed = self.cfg.crop_smoothing * self.prev_center_x + (1 - self.cfg.crop_smoothing) * center_x

        self.prev_center_x = smoothed
        return max(0.0, min(float(frame_w), float(smoothed)))

    def crop_box(self, frame_w: int, frame_h: int, center_x: float) -> Tuple[int, int, int, int]:
        target_ratio = self.cfg.output_width / self.cfg.output_height
        crop_h = frame_h
        crop_w = min(frame_w, int(crop_h * target_ratio))

        x1 = int(center_x - crop_w / 2.0)
        x1 = max(0, min(frame_w - crop_w, x1))
        x2 = x1 + crop_w
        return x1, 0, x2, frame_h
