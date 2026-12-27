from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional


# ---------------------------------------------------------------------------
# Clock patterns: extracted FIRST to allow masking.
# ---------------------------------------------------------------------------
CLOCK_REGEXES = [
    # group 'min', group 'sec'
    re.compile(r"\b(?P<min>\d{1,3})[:.](?P<sec>\d{2})\b"),
]

# ---------------------------------------------------------------------------
# Score patterns: extracted AFTER clock masking.
# ---------------------------------------------------------------------------
STRICT_SCORE_REGEXES = [
    # "1-0"
    re.compile(r"\b(?P<home>\d{1,2})\s*[-]\s*(?P<away>\d{1,2})\b"),
    # "1 0"
    re.compile(r"\b(?P<home>\d{1,2})\s+(?P<away>\d{1,2})\b"),
]

# We disable colon-based score parsing by default to reduce collision with clocks.
ALLOW_COLON_SCORE = False
if ALLOW_COLON_SCORE:
    STRICT_SCORE_REGEXES.append(
        re.compile(r"\b(?P<home>\d{1,2})\s*:\s*(?P<away>\d{1,2})\b")
    )


@dataclass
class ParsedScoreboardRead:
    """Detailed output from the context-aware parser."""
    timestamp: float
    score_text: Optional[str]
    clock_text: Optional[str]
    read_type: str  # full, score_only, clock_only, invalid
    parser_confidence: float
    template_match: bool
    raw_text: str
    masked_text: str
    notes: list[str]


def normalize_clock(minutes: str, seconds: str) -> Optional[str]:
    """Ensure clock is in M:SS format."""
    if not minutes.isdigit() or not seconds.isdigit():
        return None

    mins = int(minutes)
    secs = int(seconds)

    if secs < 0 or secs > 59:
        return None

    return f"{mins}:{secs:02d}"


def normalize_score(home: str, away: str) -> Optional[str]:
    """Normalize and filter implausible football scores."""
    if not home.isdigit() or not away.isdigit():
        return None

    h = int(home)
    a = int(away)

    # Hard plausibility filter: ignore scores > 20 (usually OCR noise/clocks).
    if h > 20 or a > 20:
        return None

    return f"{h}-{a}"


def is_plausible_football_score(score_text: str) -> bool:
    """Final sanity check for the score string."""
    try:
        home_str, away_str = score_text.split("-")
        home = int(home_str)
        away = int(away_str)
    except Exception:
        return False

    if home < 0 or away < 0:
        return False
    if home > 20 or away > 20:
        return False

    return True


def extract_clock(text: str) -> tuple[Optional[str], Optional[re.Match]]:
    """Scan and return the first valid clock candidate and its match object."""
    clean = (
        text.replace("O", "0")
            .replace("o", "0")
            .replace("|", " ")
            .replace("I", "1")
    )

    for rx in CLOCK_REGEXES:
        m = rx.search(clean)
        if not m:
            continue

        clock_text = normalize_clock(m.group("min"), m.group("sec"))
        if clock_text is not None:
            return clock_text, m

    return None, None


def mask_match_span(text: str, match_obj: re.Match) -> str:
    """Replace a match's physical span with spaces to avoid duplicate extraction."""
    start, end = match_obj.span()
    return text[:start] + (" " * (end - start)) + text[end:]


def extract_score_from_masked_text(text: str) -> Optional[str]:
    """Scan the text (where the clock is presumably masked) for score patterns."""
    clean = (
        text.replace("—", "-")
            .replace("–", "-")
            .replace("_", "-")
            .replace("|", " ")
            .replace("O", "0")
            .replace("o", "0")
    )

    for rx in STRICT_SCORE_REGEXES:
        for m in rx.finditer(clean):
            score_text = normalize_score(m.group("home"), m.group("away"))
            if score_text is None:
                continue
            if not is_plausible_football_score(score_text):
                continue

            # Return the first plausible match
            return score_text

    return None


def parse_scoreboard_read(
    *,
    timestamp: float,
    raw_text: str,
    template_match: bool,
    allow_score_only: bool = True,
) -> ParsedScoreboardRead:
    """
    Two-pass parsing strategy:
    1. Extract clock first.
    2. Mask the clock substring (to prevent clock segments being read as scores).
    3. Extract score from remaining text.
    4. Guard score-only reads with template_match requirement.
    """
    notes: list[str] = []

    clock_text, clock_match = extract_clock(raw_text)

    masked_text = raw_text
    if clock_match is not None:
        masked_text = mask_match_span(raw_text, clock_match)
        notes.append("clock_extracted_and_masked_before_score_search")

    score_text = extract_score_from_masked_text(masked_text)

    # Case 1: Full Read
    if score_text and clock_text:
        confidence = 0.98 if template_match else 0.90
        return ParsedScoreboardRead(
            timestamp=timestamp,
            score_text=score_text,
            clock_text=clock_text,
            read_type="full",
            parser_confidence=confidence,
            template_match=template_match,
            raw_text=raw_text,
            masked_text=masked_text,
            notes=notes,
        )

    # Case 2: Score-Only (Secondary recovery)
    if score_text and allow_score_only and template_match:
        notes.append("score_only_recovery")
        return ParsedScoreboardRead(
            timestamp=timestamp,
            score_text=score_text,
            clock_text=None,
            read_type="score_only",
            parser_confidence=0.82,
            template_match=template_match,
            raw_text=raw_text,
            masked_text=masked_text,
            notes=notes,
        )

    # Case 3: Clock-Only
    if clock_text:
        notes.append("clock_only_no_plausible_score_found")
        return ParsedScoreboardRead(
            timestamp=timestamp,
            score_text=None,
            clock_text=clock_text,
            read_type="clock_only",
            parser_confidence=0.45 if template_match else 0.30,
            template_match=template_match,
            raw_text=raw_text,
            masked_text=masked_text,
            notes=notes,
        )

    # Case 4: Invalid
    notes.append("no_valid_clock_or_score")
    return ParsedScoreboardRead(
        timestamp=timestamp,
        score_text=None,
        clock_text=None,
        read_type="invalid",
        parser_confidence=0.0,
        template_match=template_match,
        raw_text=raw_text,
        masked_text=masked_text,
        notes=notes,
    )
