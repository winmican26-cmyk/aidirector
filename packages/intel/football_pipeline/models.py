from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class TrackPoint:
    t: float
    x1: float
    y1: float
    x2: float
    y2: float
    track_id: int
    cls_name: str
    conf: float


@dataclass
class OcrReadDebug:
    """Debug info for a single OCR read."""
    t: float
    frame_index: Optional[int]
    roi: Optional[Tuple[int, int, int, int]]
    raw_text: str
    normalized_text: str
    parsed_home: Optional[int]
    parsed_away: Optional[int]
    parse_valid: bool
    ocr_confidence: float
    backend: str
    failure_reason: Optional[str]
    contributed_to_confirmed: bool
    read_type: str = "invalid"  # full, score_only, clock_only, invalid
    parser_confidence: float = 0.0
    template_match: bool = False
    preprocess_variant: Optional[str] = None
    subcrop_label: Optional[str] = None
    segmentation_template: Optional[str] = None
    score_variants: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class ScoreboardState:
    t: float
    home_score: Optional[int]
    away_score: Optional[int]
    clock_text: Optional[str]
    raw_text: str
    confidence: float
    read_type: str = "invalid"
    parser_confidence: float = 0.0
    template_match: bool = False
    normalized_text: str = ""
    warnings: List[str] = field(default_factory=list)
    # Debug metadata
    parse_valid: bool = False
    failure_reason: Optional[str] = None
    ocr_backend: str = ""
    roi: Optional[Tuple[int, int, int, int]] = None
    frame_index: Optional[int] = None
    preprocess_variant: Optional[str] = None
    subcrop_label: Optional[str] = None
    segmentation_template: Optional[str] = None
    score_variants: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class ReplaySignal:
    t: float
    score: float
    matched_template: Optional[str] = None


@dataclass
class AudioSignal:
    t: float
    rms: float
    zscore: float


@dataclass
class FrameContext:
    t: float
    tracks: List[TrackPoint] = field(default_factory=list)
    scoreboard: Optional[ScoreboardState] = None
    replay: Optional[ReplaySignal] = None
    audio: Optional[AudioSignal] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class CandidateEvent:
    event_type: str
    t_start: float
    t_peak: float
    t_end: float
    score: float
    reasons: List[str]
    evidence: Dict[str, Any] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
