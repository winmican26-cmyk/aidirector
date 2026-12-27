"""
Claude AI Intelligence Layer — OmegaClips

Three capabilities:
1. Vision-based event detection  — goals, dribbles, scoreboard reading
2. Viral caption generation      — viral hook title + audio atmosphere description
3. Natural-language query engine — interpret user requests into event selections

All capabilities degrade gracefully: if the Anthropic SDK is missing or no API
key is configured the module returns stub results and the pipeline continues with
heuristic-only mode.
"""
from __future__ import annotations

import base64
import json
import logging
import os
from typing import Any, Optional

import cv2

try:
    import anthropic
    _ANTHROPIC_AVAILABLE = True
except ImportError:
    _ANTHROPIC_AVAILABLE = False

from .config import PipelineConfig

logger = logging.getLogger("omegaclips.claude")


# ── Frame Sampling ─────────────────────────────────────────────────────────────

def _sample_frames(
    video_path: str,
    start_sec: float,
    end_sec: float,
    n_frames: int = 4,
    max_width: int = 640,
) -> list[str]:
    """Return base64-encoded JPEG strings for N evenly-spaced frames."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        return []
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    duration = max(end_sec - start_sec, 0.1)
    step = duration / max(n_frames - 1, 1)
    frames_b64: list[str] = []
    for i in range(n_frames):
        ts = start_sec + i * step
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(ts * fps))
        ok, frame = cap.read()
        if not ok or frame is None:
            continue
        h, w = frame.shape[:2]
        if w > max_width:
            frame = cv2.resize(frame, (max_width, int(h * max_width / w)))
        _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
        frames_b64.append(base64.b64encode(buf.tobytes()).decode("utf-8"))
    cap.release()
    return frames_b64


# ── Client Factory ─────────────────────────────────────────────────────────────

def _get_client(config: PipelineConfig) -> Optional[Any]:
    """Return an Anthropic client if SDK is present and an API key is available."""
    if not _ANTHROPIC_AVAILABLE:
        return None
    api_key = (
        getattr(config, "claude_api_key", None)
        or os.getenv("ANTHROPIC_API_KEY")
    )
    if not api_key:
        return None
    return anthropic.Anthropic(api_key=api_key)


def _parse_json_response(raw: str) -> dict:
    """Strip markdown fences and parse JSON."""
    raw = raw.strip()
    if raw.startswith("```"):
        lines = raw.split("\n")
        raw = "\n".join(lines[1:-1])
    return json.loads(raw)


# ══════════════════════════════════════════════════════════════════════════════
# 1. VISION-BASED EVENT DETECTION
# ══════════════════════════════════════════════════════════════════════════════

_EVENT_DETECT_SYSTEM = (
    "You are an expert football (soccer) video analyst. Identify the PRIMARY event type in the provided frames.\n\n"
    "EVENT TYPES — pick the single best match:\n\n"
    "GOAL — players celebrating (arms raised, sprinting, crowd surge), ball crossing goal line,\n"
    "  scoreboard score change, goalkeeper retrieving ball from net, referee pointing to centre circle.\n"
    "  Set goal_scored=true. This OVERRIDES all other labels.\n\n"
    "DRIBBLE — one outfield player carrying the ball and beating defenders:\n"
    "  - Tight footwork, step-overs, feints, sudden direction changes\n"
    "  - Defender(s) left behind or sliding/lunging to stop the run\n\n"
    "SHOT — direct attempt at goal that does NOT result in a goal:\n"
    "  - Player striking ball toward goal; ball mid-flight toward keeper/post/bar\n\n"
    "SAVE — goalkeeper stopping a clear scoring chance:\n"
    "  - Spectacular dive, fingertip deflection, one-on-one block\n\n"
    "CROSS — wide delivery into the penalty area:\n"
    "  - Player near byline sending ball infield; bodies flooding the box\n\n"
    "ASSIST — final pass or touch directly creating a goal/shot:\n"
    "  - Through-ball, cutback, or pass that is immediately converted\n\n"
    "SCRAMBLE — chaotic multi-player contest near goal:\n"
    "  - Loose ball, blocks, deflections, rebounds in tight space\n\n"
    "CLEARANCE — defensive action clearing danger:\n"
    "  - Headed or kicked ball away from goal under pressure\n\n"
    "TACKLE — defender making a challenge to win the ball:\n"
    "  - Sliding tackle (defender on ground, boot aimed at ball)\n"
    "  - Standing challenge (shoulder-to-shoulder or foot block)\n"
    "  - Ball clearly contested between at least two players\n\n"
    "HARD_TACKLE / FOUL — excessive force or reckless challenge:\n"
    "  - Defender catches player rather than ball; player falls or writhes\n"
    "  - Referee whistle signal visible or referee approaching players\n"
    "  - Cluster of players surrounding referee, hands raised in protest\n"
    "  - Set event_subtype='foul'\n\n"
    "AERIAL_DUEL — two or more players jumping to contest ball in the air:\n"
    "  - Both players airborne, heads or shoulders colliding or competing\n"
    "  - Ball visible at head height or above\n\n"
    "THROW_IN — ball put back in play from the sideline by hand:\n"
    "  - Player standing at touchline, both arms raised straight overhead, ball behind head\n"
    "  - Play paused; players positioning near sideline\n\n"
    "FREE_KICK — direct or indirect kick from a stationary position:\n"
    "  - Ball placed on grass, players forming a wall, referee pointing to spot\n"
    "  - Kicker running up to stationary ball from set position\n\n"
    "GOAL_KICK — goalkeeper restart from the 6-yard box:\n"
    "  - Goalkeeper placing ball on or near the 6-yard line\n"
    "  - Long clearance kick from inside own penalty area\n\n"
    "CORNER_KICK — restart taken from the corner arc:\n"
    "  - Ball placed at corner flag, players flooding penalty area\n"
    "  - Delivery from tight angle near the corner arc\n\n"
    "PENALTY — penalty kick attempt from the penalty spot:\n"
    "  - Single player facing goalkeeper from penalty spot (12 yards)\n"
    "  - Referee pointing to spot; other players outside the box\n\n"
    "YELLOW_CARD — referee booking a player:\n"
    "  - Referee holding yellow card above head\n"
    "  - Player facing referee, possibly arguing; teammates nearby\n\n"
    "RED_CARD — player sent off:\n"
    "  - Referee holding red card above head\n"
    "  - Player leaving the field; possibly being restrained\n\n"
    "KEEPER_PUNCH — goalkeeper punching or claiming a high ball:\n"
    "  - Goalkeeper jumping with fists extended to punch ball away\n"
    "  - Or goalkeeper catching ball at full stretch above head\n\n"
    "Confidence guide:\n"
    "  1.0 = unmistakable  |  0.7 = strong evidence  |  0.5 = probable  |  0.3 = weak signal\n\n"
    "Respond ONLY with valid JSON — no other text:\n"
    "{\n"
    '  "event_type": "goal"|"dribble"|"shot"|"save"|"cross"|"assist"|"scramble"|"clearance"|\n'
    '               "tackle"|"hard_tackle"|"aerial_duel"|"throw_in"|"free_kick"|"goal_kick"|\n'
    '               "corner_kick"|"penalty"|"yellow_card"|"red_card"|"keeper_punch"|"other",\n'
    '  "event_subtype": null | "foul" | "accidental",\n'
    '  "goal_scored": true | false,\n'
    '  "assist_provided": true | false,\n'
    '  "scoreboard_text": "e.g. 1-0" | null,\n'
    '  "confidence": 0.0-1.0,\n'
    '  "rationale": "one concise sentence"\n'
    "}\n\n"
    "Rules:\n"
    "- If ANY celebration or scoreboard change is visible, set goal_scored=true and event_type=goal.\n"
    "- Choose the single MOST prominent event.\n"
    "- Do NOT default to 'other' if any of the listed types fits even moderately.\n"
    "- For restarts (throw_in, free_kick, goal_kick, corner_kick): set confidence <= 0.65 unless very clear."
)

_CLAUDE_EVENT_TYPE_MAP = {
    "goal":        "likely_goal_moment",
    "assist":      "likely_cutback_or_final_pass",
    "dribble":     "likely_dribble_breakthrough",
    "shot":        "likely_shot_like_action",
    "save":        "likely_save_like_aftermath",
    "cross":       "likely_cross_like_delivery",
    "scramble":    "likely_scramble_box_action",
    "clearance":   "likely_clearance_or_reset_touch",
    # New event types
    "tackle":      "likely_tackle_action",
    "hard_tackle": "likely_foul_or_hard_tackle",
    "aerial_duel": "likely_aerial_contest",
    "throw_in":    "likely_throw_in_restart",
    "free_kick":   "likely_free_kick_restart",
    "goal_kick":   "likely_goal_kick_restart",
    "corner_kick": "likely_corner_kick_restart",
    "penalty":     "likely_penalty_kick",
    "yellow_card": "likely_yellow_card_moment",
    "red_card":    "likely_red_card_moment",
    "keeper_punch":"likely_keeper_punch_or_claim",
    "other":       "unresolved_or_ambiguous_action",
}


def detect_event_in_window(
    video_path: str,
    start_sec: float,
    end_sec: float,
    event_id: str,
    config: PipelineConfig,
) -> dict[str, Any]:
    """Use Claude Vision to detect and classify a football event window."""
    client = _get_client(config)
    if client is None:
        return _skipped_vision(event_id, "no_client")

    n_frames = int(getattr(config, "claude_vision_frames_per_event", 4))
    frames = _sample_frames(video_path, start_sec, end_sec, n_frames)
    if not frames:
        return _skipped_vision(event_id, "no_frames")

    model = getattr(config, "claude_model", "claude-sonnet-4-6")
    content: list[dict] = [
        {
            "type": "text",
            "text": (
                f"Analyse these {len(frames)} frames from a football clip "
                f"({start_sec:.1f}s – {end_sec:.1f}s). Identify the event."
            ),
        }
    ]
    for frame_b64 in frames:
        content.append({
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": "image/jpeg",
                "data": frame_b64,
            },
        })

    try:
        resp = client.messages.create(
            model=model,
            max_tokens=256,
            system=_EVENT_DETECT_SYSTEM,
            messages=[{"role": "user", "content": content}],
        )
        data = _parse_json_response(resp.content[0].text)
        raw_type = str(data.get("event_type", "other"))
        goal_scored = bool(data.get("goal_scored", False))
        if goal_scored:
            raw_type = "goal"
        pipeline_type = _CLAUDE_EVENT_TYPE_MAP.get(raw_type, "unresolved_or_ambiguous_action")
        return {
            "event_id": event_id,
            "claude_raw_event_type": raw_type,
            "claude_event_subtype": data.get("event_subtype"),
            "claude_event_type_label": pipeline_type,
            "claude_goal_scored": goal_scored,
            "claude_assist_provided": bool(data.get("assist_provided", False)),
            "claude_scoreboard_text": data.get("scoreboard_text"),
            "claude_confidence": float(data.get("confidence", 0.0)),
            "claude_rationale": str(data.get("rationale", "")),
            "skipped": False,
        }
    except Exception as exc:
        logger.warning("Claude vision detection failed for %s: %s", event_id, exc)
        return _skipped_vision(event_id, str(exc)[:120])


def detect_events_batch(
    video_path: str,
    events: list[dict[str, Any]],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Run Claude Vision event detection across a batch of event windows."""
    if not getattr(config, "claude_vision_enabled", False):
        return {"events": [], "skipped": True, "reason": "claude_vision_disabled"}

    results: list[dict[str, Any]] = []
    for ev in events:
        r = detect_event_in_window(
            video_path=video_path,
            start_sec=float(ev.get("clip_start_sec", ev.get("start_sec", 0.0))),
            end_sec=float(ev.get("clip_end_sec", ev.get("end_sec", 0.0))),
            event_id=str(ev.get("event_id", "")),
            config=config,
        )
        results.append(r)

    goal_count  = sum(1 for r in results if r.get("claude_goal_scored"))
    skipped     = sum(1 for r in results if r.get("skipped"))
    return {
        "events": results,
        "goal_count": goal_count,
        "processed_count": len(results) - skipped,
        "skipped_count": skipped,
    }


def _skipped_vision(event_id: str, reason: str) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "claude_raw_event_type": None,
        "claude_event_subtype": None,
        "claude_event_type_label": None,
        "claude_goal_scored": False,
        "claude_assist_provided": False,
        "claude_scoreboard_text": None,
        "claude_confidence": 0.0,
        "claude_rationale": "",
        "skipped": True,
        "skip_reason": reason,
    }


# ══════════════════════════════════════════════════════════════════════════════
# 2. VIRAL CAPTION GENERATION
# ══════════════════════════════════════════════════════════════════════════════

_CAPTION_SYSTEM = (
    "You are a viral social-media editor for football (soccer) highlights.\n"
    "Write a punchy, emotional, platform-ready caption for a short football clip.\n\n"
    "Rules:\n"
    "- primary: 2–6 words MAX. ALL CAPS. Must be SHOCKING, EMOTIONAL, or HYPE.\n"
    "- secondary: describes the sound / crowd atmosphere in 4–8 words. Title Case.\n"
    "  Examples: 'Crowd Absolutely Loses It', 'Stadium In Total Disbelief'\n"
    "- Do NOT use unverifiable facts (player names, exact scores) unless provided.\n"
    "- Think viral TikTok / Instagram Reels energy.\n\n"
    "Event-type guidance:\n"
    "- likely_goal_moment → use explosive celebration language: 'THAT'S A GOAL!', 'UNSTOPPABLE', 'NET BUSTER'\n"
    "- likely_cutback_or_final_pass (assist) → highlight the setup: 'PERFECT ASSIST', 'WHAT A DELIVERY', 'THAT PASS THO'\n"
    "- likely_shot_like_action → focus on danger: 'SO CLOSE', 'SCREAMER INCOMING', 'NEARLY!'\n"
    "- likely_save_like_aftermath → keeper heroics: 'INCREDIBLE SAVE', 'HOW DID HE STOP THAT'\n"
    "- likely_dribble_breakthrough → skill emphasis: 'UNPLAYABLE', 'JUST MAGIC', 'DEFENSE DESTROYED'\n\n"
    "Respond ONLY with valid JSON — no other text:\n"
    "{\n"
    '  "primary": "THE VIRAL HOOK",\n'
    '  "secondary": "Crowd Loses Its Mind",\n'
    '  "style": "viral_short_hook" | "reaction_punch" | "commentary_light",\n'
    '  "confidence": 0.0-1.0\n'
    "}"
)


def generate_viral_caption(
    event_type: str,
    *,
    score_context: str = "",
    crowd_reaction: str = "",
    clip_duration: float = 8.0,
    additional_context: str = "",
    config: PipelineConfig,
) -> dict[str, Any]:
    """Generate a viral caption (primary hook + audio description) via Claude."""
    client = _get_client(config)
    if client is None:
        return _skipped_caption()

    model = getattr(config, "claude_model", "claude-sonnet-4-6")
    max_tokens = int(getattr(config, "claude_caption_max_tokens", 128))

    parts = [
        f"Football event: {event_type}",
        f"Clip duration: {clip_duration:.1f}s",
    ]
    if score_context:
        parts.append(f"Score context: {score_context}")
    if crowd_reaction:
        parts.append(f"Audio/atmosphere cue: {crowd_reaction}")
    if additional_context:
        parts.append(f"Extra context: {additional_context}")

    try:
        resp = client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=_CAPTION_SYSTEM,
            messages=[{"role": "user", "content": "\n".join(parts)}],
        )
        data = _parse_json_response(resp.content[0].text)
        return {
            "primary":    str(data.get("primary", "")).strip().upper()[:80],
            "secondary":  str(data.get("secondary", "")).strip()[:120],
            "style":      str(data.get("style", "viral_short_hook")),
            "confidence": float(data.get("confidence", 0.8)),
            "skipped": False,
        }
    except Exception as exc:
        logger.warning("Claude caption generation failed: %s", exc)
        return _skipped_caption()


def generate_captions_batch(
    events: list[dict[str, Any]],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Generate viral captions for every event in the batch."""
    if not getattr(config, "claude_caption_enabled", False):
        return {"events": [], "skipped": True, "reason": "claude_caption_disabled"}

    results: list[dict[str, Any]] = []
    for ev in events:
        event_type   = str(ev.get("event_type_label", "unresolved_or_ambiguous_action"))
        score_ctx    = _score_context(ev)
        clip_dur     = float(ev.get("clip_end_sec", 0.0)) - float(ev.get("clip_start_sec", 0.0))
        caption      = generate_viral_caption(
            event_type=event_type,
            score_context=score_ctx,
            clip_duration=clip_dur,
            config=config,
        )
        results.append({
            "event_id":      str(ev.get("event_id", "")),
            "candidate_key": str(ev.get("candidate_key", "")),
            **caption,
        })

    generated = sum(1 for r in results if not r.get("skipped"))
    return {
        "events": results,
        "generated_count": generated,
        "skipped_count": len(results) - generated,
    }


def _score_context(ev: dict[str, Any]) -> str:
    prev = ev.get("previous_score", "")
    new  = ev.get("new_score", "")
    if prev and new:
        return f"{prev} → {new}"
    return new or ""


def _skipped_caption() -> dict[str, Any]:
    return {
        "primary":    "",
        "secondary":  "",
        "style":      "minimal_clean",
        "confidence": 0.0,
        "skipped":    True,
    }


# ══════════════════════════════════════════════════════════════════════════════
# 3. NATURAL-LANGUAGE QUERY INTERPRETATION
# ══════════════════════════════════════════════════════════════════════════════

_QUERY_SYSTEM = (
    "You are a football highlights assistant. The user has asked about football clips.\n"
    "Interpret their request and return the matching event types.\n\n"
    "Available pipeline event_type labels:\n"
    "  likely_goal_moment, likely_dribble_breakthrough, likely_shot_like_action,\n"
    "  likely_save_like_aftermath, likely_cross_like_delivery, likely_cutback_or_final_pass,\n"
    "  likely_scramble_box_action, likely_clearance_or_reset_touch,\n"
    "  likely_tackle_action, likely_foul_or_hard_tackle, likely_aerial_contest,\n"
    "  likely_throw_in_restart, likely_free_kick_restart, likely_goal_kick_restart,\n"
    "  likely_corner_kick_restart, likely_penalty_kick,\n"
    "  likely_yellow_card_moment, likely_red_card_moment, likely_keeper_punch_or_claim\n\n"
    "Respond ONLY with valid JSON — no other text:\n"
    "{\n"
    '  "intent": "goals"|"dribbles"|"saves"|"shots"|"assists"|"tackles"|"fouls"|"cards"|\n'
    '            "restarts"|"set_pieces"|"best_moments"|"long_form"|"other",\n'
    '  "event_types": ["likely_goal_moment", ...],\n'
    '  "wants_all": true | false,\n'
    '  "wants_render": true | false,\n'
    '  "time_window_start_sec": null | number,\n'
    '  "time_window_end_sec": null | number,\n'
    '  "max_clips": null | number,\n'
    '  "sort_by": "score" | "time" | "importance",\n'
    '  "rationale": "one sentence"\n'
    "}\n\n"
    "wants_render = true when the user says 'show me', 'generate', 'create', 'render', 'make me a clip'.\n"
    "For 'restarts' include throw_in + free_kick + corner_kick + goal_kick.\n"
    "For 'set_pieces' include free_kick + corner_kick + penalty.\n"
    "For 'best_moments' include goals + dribbles + saves + shots."
)

_KEYWORD_EVENT_MAP: dict[str, str] = {
    "goal":        "likely_goal_moment",
    "goals":       "likely_goal_moment",
    "dribble":     "likely_dribble_breakthrough",
    "dribbles":    "likely_dribble_breakthrough",
    "save":        "likely_save_like_aftermath",
    "saves":       "likely_save_like_aftermath",
    "shot":        "likely_shot_like_action",
    "shots":       "likely_shot_like_action",
    "cross":       "likely_cross_like_delivery",
    "crosses":     "likely_cross_like_delivery",
    "assist":      "likely_cutback_or_final_pass",
    "assists":     "likely_cutback_or_final_pass",
    "clearance":   "likely_clearance_or_reset_touch",
    "scramble":    "likely_scramble_box_action",
    "tackle":      "likely_tackle_action",
    "tackles":     "likely_tackle_action",
    "foul":        "likely_foul_or_hard_tackle",
    "fouls":       "likely_foul_or_hard_tackle",
    "hard tackle": "likely_foul_or_hard_tackle",
    "aerial":      "likely_aerial_contest",
    "header":      "likely_aerial_contest",
    "throw":       "likely_throw_in_restart",
    "throw in":    "likely_throw_in_restart",
    "throw-in":    "likely_throw_in_restart",
    "free kick":   "likely_free_kick_restart",
    "freekick":    "likely_free_kick_restart",
    "goal kick":   "likely_goal_kick_restart",
    "goalkick":    "likely_goal_kick_restart",
    "corner":      "likely_corner_kick_restart",
    "corners":     "likely_corner_kick_restart",
    "penalty":     "likely_penalty_kick",
    "penalties":   "likely_penalty_kick",
    "pen":         "likely_penalty_kick",
    "yellow":      "likely_yellow_card_moment",
    "yellow card": "likely_yellow_card_moment",
    "red":         "likely_red_card_moment",
    "red card":    "likely_red_card_moment",
    "booking":     "likely_yellow_card_moment",
    "sent off":    "likely_red_card_moment",
    "keeper":      "likely_keeper_punch_or_claim",
    "punch":       "likely_keeper_punch_or_claim",
}


def interpret_query(
    query: str,
    available_events: list[dict[str, Any]],
    config: PipelineConfig,
) -> dict[str, Any]:
    """Interpret a natural-language user query and return filtered/sorted events."""
    client = _get_client(config)
    if client is None:
        return _fallback_keyword_query(query, available_events)

    model = getattr(config, "claude_model", "claude-sonnet-4-6")
    cap   = int(getattr(config, "claude_query_max_events_in_context", 50))

    event_catalog = json.dumps(
        [
            {
                "event_id":   ev.get("event_id"),
                "event_type": ev.get("event_type_label"),
                "start_sec":  ev.get("clip_start_sec"),
                "score":      ev.get("score", ev.get("packaging_quality_score")),
            }
            for ev in available_events[:cap]
        ],
        indent=2,
    )
    user_msg = f"User request: {query}\n\nAvailable events:\n{event_catalog}"

    try:
        resp = client.messages.create(
            model=model,
            max_tokens=512,
            system=_QUERY_SYSTEM,
            messages=[{"role": "user", "content": user_msg}],
        )
        data    = _parse_json_response(resp.content[0].text)
        selected = _apply_query_filter(data, available_events)
        return {
            "intent":          data.get("intent", "other"),
            "selected_events": selected,
            "rationale":       data.get("rationale", ""),
            "wants_long_form": data.get("intent") == "long_form",
            "wants_render":    bool(data.get("wants_render", False)),
            "skipped":         False,
        }
    except Exception as exc:
        logger.warning("Claude query interpretation failed: %s", exc)
        return _fallback_keyword_query(query, available_events)


def _apply_query_filter(
    intent_data: dict[str, Any],
    events: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if intent_data.get("wants_all"):
        return list(events)

    requested = set(intent_data.get("event_types", []))
    t_start   = intent_data.get("time_window_start_sec")
    t_end     = intent_data.get("time_window_end_sec")
    max_clips = intent_data.get("max_clips")

    filtered = [
        ev for ev in events
        if (not requested or ev.get("event_type_label") in requested)
        and (t_start is None or float(ev.get("clip_start_sec", 0)) >= t_start)
        and (t_end   is None or float(ev.get("clip_start_sec", 0)) <= t_end)
    ]

    sort_key = intent_data.get("sort_by", "score")
    if sort_key == "time":
        filtered.sort(key=lambda e: float(e.get("clip_start_sec", 0.0)))
    elif sort_key == "importance":
        _IMPORTANCE = {
            "likely_goal_moment":           1.00,
            "likely_penalty_kick":          0.92,
            "likely_red_card_moment":       0.88,
            "likely_save_like_aftermath":   0.85,
            "likely_dribble_breakthrough":  0.82,
            "likely_shot_like_action":      0.78,
            "likely_foul_or_hard_tackle":   0.75,
            "likely_cutback_or_final_pass": 0.70,
            "likely_cross_like_delivery":   0.65,
            "likely_scramble_box_action":   0.62,
            "likely_tackle_action":         0.60,
            "likely_aerial_contest":        0.58,
            "likely_keeper_punch_or_claim": 0.57,
            "likely_yellow_card_moment":    0.55,
            "likely_free_kick_restart":     0.50,
            "likely_corner_kick_restart":   0.48,
            "likely_clearance_or_reset_touch": 0.45,
            "likely_throw_in_restart":      0.30,
            "likely_goal_kick_restart":     0.28,
        }
        filtered.sort(
            key=lambda e: -_IMPORTANCE.get(str(e.get("event_type_label", "")), 0.5)
        )
    else:  # score
        filtered.sort(
            key=lambda e: -(
                float(e.get("score", e.get("packaging_quality_score", 0.0)) or 0.0)
            )
        )

    if max_clips:
        filtered = filtered[:int(max_clips)]
    return filtered


def _fallback_keyword_query(
    query: str,
    events: list[dict[str, Any]],
) -> dict[str, Any]:
    """Keyword-based fallback when Claude is unavailable."""
    q_lower = query.lower()
    requested: set[str] = set()
    for kw, etype in _KEYWORD_EVENT_MAP.items():
        if kw in q_lower:
            requested.add(etype)

    wants_long = any(w in q_lower for w in ("recap", "full", "long", "match", "all"))

    selected = (
        events
        if not requested
        else [ev for ev in events if ev.get("event_type_label") in requested]
    )
    wants_render = any(w in q_lower for w in ("render", "generate", "create", "show me", "make"))
    return {
        "intent":          "long_form" if wants_long else ("other" if not requested else next(iter(requested))),
        "selected_events": selected,
        "rationale":       "Keyword-based fallback (Claude unavailable)",
        "wants_long_form": wants_long,
        "wants_render":    wants_render,
        "skipped":         True,
    }


# ══════════════════════════════════════════════════════════════════════════════
# 4. APPLY CLAUDE DETECTIONS BACK INTO PACKAGED EVENTS
# ══════════════════════════════════════════════════════════════════════════════

def enrich_events_with_claude_detections(
    packaged_events: list[dict[str, Any]],
    vision_batch_result: dict[str, Any],
) -> list[dict[str, Any]]:
    """Merge Claude Vision detections back into packaged events.

    Goals: always override event_type_label when Claude confirms goal_scored,
    even if the heuristic already assigned a different label.
    Assists: upgrade label when Claude detects assist_provided with high confidence.
    Other labels: only upgrade if the current label is ambiguous.
    """
    all_detections: dict[str, dict] = {
        str(r.get("event_id", "")): r
        for r in vision_batch_result.get("events", [])
        if not r.get("skipped")
    }

    enriched = []
    for ev in packaged_events:
        ev = dict(ev)  # shallow copy
        det = all_detections.get(str(ev.get("event_id", "")))
        if det:
            confidence = float(det.get("claude_confidence", 0.0))
            ev["claude_event_type_label"] = det["claude_event_type_label"]
            ev["claude_goal_scored"]      = det["claude_goal_scored"]
            ev["claude_assist_provided"]  = det.get("claude_assist_provided", False)
            ev["claude_scoreboard_text"]  = det["claude_scoreboard_text"]
            ev["claude_confidence"]       = confidence
            ev["claude_rationale"]        = det["claude_rationale"]

            # Goals: override unconditionally — Claude vision is authoritative here
            if det["claude_goal_scored"] and confidence >= 0.50:
                ev["event_type_label"] = "likely_goal_moment"
            # Assists: upgrade when confident, even if heuristic had a different label
            elif (
                det.get("claude_assist_provided")
                and confidence >= 0.65
            ):
                ev["event_type_label"] = "likely_cutback_or_final_pass"
            # High-confidence Claude label: override the heuristic regardless of what it was
            elif (
                confidence >= 0.75
                and det["claude_event_type_label"] not in (None, "unresolved_or_ambiguous_action")
            ):
                ev["event_type_label"] = det["claude_event_type_label"]
            # Moderate confidence: only correct ambiguous or mismatched heuristic labels
            elif (
                confidence >= 0.55
                and ev.get("event_type_label") in (
                    "unresolved_or_ambiguous_action",
                    None,
                )
                and det["claude_event_type_label"] not in (None, "unresolved_or_ambiguous_action")
            ):
                ev["event_type_label"] = det["claude_event_type_label"]

        enriched.append(ev)
    return enriched


def apply_claude_captions(
    packaged_events: list[dict[str, Any]],
    caption_batch_result: dict[str, Any],
) -> list[dict[str, Any]]:
    """Merge Claude-generated captions into packaged events."""
    caption_map: dict[str, dict] = {
        str(r.get("event_id", "")): r
        for r in caption_batch_result.get("events", [])
        if not r.get("skipped")
    }

    enriched = []
    for ev in packaged_events:
        ev = dict(ev)
        cap = caption_map.get(str(ev.get("event_id", "")))
        if cap and cap.get("primary"):
            ev["claude_primary_caption"]   = cap["primary"]
            ev["claude_secondary_caption"] = cap.get("secondary", "")
            ev["claude_caption_style"]     = cap.get("style", "viral_short_hook")
            ev["claude_caption_confidence"] = cap.get("confidence", 0.0)
        enriched.append(ev)
    return enriched


# ── Section 5: Full-Video Claude Scan ────────────────────────────────────────

def scan_full_video_for_events(
    video_path: str,
    duration_sec: float,
    config: "PipelineConfig",
    scoreboard_changes: list[dict] | None = None,
) -> dict[str, Any]:
    """Scan the entire video at regular intervals to discover events heuristics miss.

    Samples every ``claude_scan_interval_sec`` seconds, calls
    ``detect_event_in_window`` on each window, and returns all detected
    events with confidence >= ``claude_scan_min_confidence``.

    Returns ``{"events": [...], "skipped": bool, "windows_scanned": int}``.
    """
    if scoreboard_changes is None:
        scoreboard_changes = []

    if not getattr(config, "claude_full_scan_enabled", True):
        return {"events": [], "skipped": True, "windows_scanned": 0}

    if not getattr(config, "claude_vision_enabled", True):
        return {"events": [], "skipped": True, "windows_scanned": 0}

    interval   = float(getattr(config, "claude_scan_interval_sec",  8.0))
    window_sec = float(getattr(config, "claude_scan_window_size_sec", 8.0))
    min_conf   = float(getattr(config, "claude_scan_min_confidence", 0.50))

    if duration_sec <= 0.0 or interval <= 0.0:
        return {"events": [], "skipped": True, "windows_scanned": 0}

    events: list[dict[str, Any]] = []
    windows_scanned = 0
    t = 0.0
    while t < duration_sec:
        end_t = min(t + window_sec, duration_sec)

        det = detect_event_in_window(
            video_path=video_path,
            start_sec=t,
            end_sec=end_t,
            event_id=f"scan_{int(t)}",
            config=config,
        )
        windows_scanned += 1

        if not det.get("skipped") and float(det.get("claude_confidence", 0.0)) >= min_conf:
            det["event_source"] = "claude_scan"
            det["source_start_sec"] = t
            det["source_end_sec"]   = end_t
            events.append(det)

        t += interval

    logger.info(
        "claude_scan: scanned %d windows, found %d events (min_conf=%.2f)",
        windows_scanned, len(events), min_conf,
    )
    return {"events": events, "skipped": False, "windows_scanned": windows_scanned}


# ── Section 6: Claude-Driven Segment Render Plan ──────────────────────────────

# Rule-based speed defaults (used when Claude API is unavailable)
_DEFAULT_SPEEDS: dict[str, float] = {
    "likely_goal_moment":              0.85,
    "likely_save_like_aftermath":      0.90,
    "likely_dribble_breakthrough":     0.90,
    "likely_penalty_kick":             0.90,
    "likely_tackle_action":            1.0,
    "likely_foul_or_hard_tackle":      1.0,
    "likely_shot_like_action":         1.0,
    "likely_cross_like_delivery":      1.0,
    "likely_aerial_contest":           1.0,
    "likely_yellow_card_moment":       1.0,
    "likely_red_card_moment":          1.0,
    "likely_keeper_punch_or_claim":    1.0,
    "likely_cutback_or_final_pass":    1.0,
    "likely_scramble_box_action":      1.0,
    "likely_free_kick_restart":        1.25,
    "likely_corner_kick_restart":      1.25,
    "likely_throw_in_restart":         1.75,
    "likely_goal_kick_restart":        1.75,
    "likely_clearance_or_reset_touch": 1.50,
    "unresolved_or_ambiguous_action":  1.25,
}

_RENDER_PLAN_SYSTEM = """You are an expert football video editor.

Given a list of detected football event segments, decide for each segment:
- speed_multiplier (float): how fast to play it back
  • 0.75–0.90 = slight slow-motion (goals, saves, dribbles, penalties)
  • 1.0 = normal speed (tackles, shots, crosses, cards)
  • 1.25–1.75 = fast-forward (set-piece restarts, build-up, throw-ins, goal kicks)
- transition_type (string): "cut" or "fade"
- include_in_long_form (bool): true if worth including in the 11-min highlight

Return ONLY valid JSON matching this schema:
{
  "segments": [
    {
      "event_id": "<string>",
      "speed_multiplier": <float 0.5–2.0>,
      "transition_type": "cut" | "fade",
      "include_in_long_form": <bool>
    }
  ]
}

Rules:
- Goals, saves, and dribbles should always be slightly slowed (0.85–0.95)
- Throw-ins, goal kicks, free kick run-ups: fast-forward at 1.5–1.75
- Cards, tackles, shots: normal speed 1.0
- Corners and free kicks at the wall: 1.0–1.25 (keep the tactical shape visible)
- Use "fade" for red cards and injury moments; "cut" for everything else
- Include all goals, saves, shots, and dribbles in long-form
- Exclude pure restarts (throw-ins, goal kicks) from long-form unless budget allows
- Respond ONLY with the JSON object above — no markdown, no extra text."""


def generate_segment_render_plan(
    events: list[dict[str, Any]],
    config: "PipelineConfig",
) -> dict[str, Any]:
    """Ask Claude to decide per-segment speed multiplier and transition type.

    Falls back to rule-based ``_DEFAULT_SPEEDS`` when the Claude API is
    unavailable or disabled.

    Returns ``{"segments": [{event_id, speed_multiplier, transition_type,
    include_in_long_form}], "skipped": bool}``.
    """
    if not getattr(config, "lf_speed_ramping_enabled", True):
        return _render_plan_from_rules(events, skipped=True)

    client = _get_client(config)
    if client is None or not events:
        return _render_plan_from_rules(events, skipped=not events)

    # Build a compact summary list for the prompt
    summaries = []
    for ev in events:
        summaries.append({
            "event_id":   str(ev.get("event_id", ev.get("candidate_key", ""))),
            "event_type": str(ev.get("event_type_label", ev.get("claude_event_type_label", "unresolved_or_ambiguous_action"))),
            "duration_sec": round(float(ev.get("duration_sec", ev.get("seg_duration_sec", 5.0))), 2),
            "confidence": round(float(ev.get("claude_confidence", ev.get("quality", 0.5))), 2),
            "is_goal":    bool(ev.get("claude_goal_scored", False)),
        })

    user_msg = (
        "Here are the detected football segments. Return the render plan JSON.\n\n"
        + json.dumps(summaries)
    )

    try:
        resp = client.messages.create(
            model=getattr(config, "claude_model", "claude-haiku-4-5-20251001"),
            max_tokens=1024,
            system=_RENDER_PLAN_SYSTEM,
            messages=[{"role": "user", "content": user_msg}],
        )
        raw = resp.content[0].text.strip()
        data = _parse_json_response(raw)
        segments = data.get("segments", [])
        if not isinstance(segments, list):
            raise ValueError("segments not a list")
        # Validate / clamp each entry
        cleaned = []
        for seg in segments:
            cleaned.append({
                "event_id":           str(seg.get("event_id", "")),
                "speed_multiplier":   max(0.5, min(2.0, float(seg.get("speed_multiplier", 1.0)))),
                "transition_type":    seg.get("transition_type", "cut") if seg.get("transition_type") in ("cut", "fade") else "cut",
                "include_in_long_form": bool(seg.get("include_in_long_form", True)),
            })
        logger.debug("claude render plan: %d segments planned by Claude", len(cleaned))
        return {"segments": cleaned, "skipped": False}
    except Exception as exc:
        logger.warning("generate_segment_render_plan API error (%s) — using rule fallback", exc)
        return _render_plan_from_rules(events, skipped=False)


def _render_plan_from_rules(
    events: list[dict[str, Any]],
    *,
    skipped: bool = True,
) -> dict[str, Any]:
    """Build a render plan using the rule-based _DEFAULT_SPEEDS table."""
    segments = []
    for ev in events:
        etype = str(
            ev.get("event_type_label")
            or ev.get("claude_event_type_label")
            or "unresolved_or_ambiguous_action"
        )
        speed = _DEFAULT_SPEEDS.get(etype, 1.0)
        is_restart = etype in (
            "likely_throw_in_restart",
            "likely_goal_kick_restart",
            "likely_clearance_or_reset_touch",
        )
        segments.append({
            "event_id":           str(ev.get("event_id", ev.get("candidate_key", ""))),
            "speed_multiplier":   speed,
            "transition_type":    "fade" if etype in ("likely_red_card_moment",) else "cut",
            "include_in_long_form": not is_restart,
        })
    return {"segments": segments, "skipped": skipped}
