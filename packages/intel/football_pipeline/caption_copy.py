from __future__ import annotations

from pathlib import Path
from typing import Any

from .config import PipelineConfig


def _infer_team_label(clip_product: dict[str, Any]) -> str:
    change = clip_product.get("confirmed_score_change_used") or {}
    file_used = str(clip_product.get("file_used") or "")
    stem = Path(file_used).stem.strip()
    if stem:
        token = stem.replace("_", " ").replace("-", " ").split()[0]
        if token:
            return token.upper()
    score_after = str(change.get("new_score") or "").strip()
    if score_after:
        return "HOME SIDE"
    return "MATCH"


def _score_label(clip_product: dict[str, Any], config: PipelineConfig) -> str | None:
    if not config.allow_score_in_caption:
        return None
    change = clip_product.get("confirmed_score_change_used") or {}
    score_after = str(change.get("new_score") or "").strip()
    return score_after or None


def _localized_non_goal_context(clip_product: dict[str, Any]) -> dict[str, float] | None:
    window = clip_product.get("localized_non_goal_window_used") or {}
    start = window.get("start_time")
    end = window.get("end_time")
    if start is None or end is None:
        return None
    return {
        "start_time": float(start),
        "end_time": float(end),
        "duration_seconds": float(window.get("duration_seconds", max(0.0, float(end) - float(start)))),
    }


def _clean_lines(lines: list[str], config: PipelineConfig) -> list[str]:
    max_words = max(1, int(config.caption_max_words_per_line))
    cleaned = []
    for line in lines[: config.caption_max_lines]:
        words = [word for word in str(line).strip().upper().split() if word]
        if not words:
            continue
        cleaned.append(" ".join(words[:max_words]))
    return cleaned[: config.caption_max_lines] or ["MATCH MOMENT"]


def _template_mode_index(template_count: int, seed_text: str, config: PipelineConfig) -> int:
    if template_count <= 1:
        return 0
    if config.copy_template_selection_mode == "first":
        return 0
    if config.copy_template_selection_mode == "score_first":
        return min(1, template_count - 1)
    checksum = sum(ord(ch) for ch in seed_text)
    return checksum % template_count


def _intent_bucket(product_type: str) -> str:
    if product_type == "localized_action_clip":
        return "action"
    if product_type == "celebration_clip":
        return "celebration"
    if product_type == "save_candidate_clip":
        return "save_candidate"
    if product_type == "near_miss_candidate_clip":
        return "near_miss_candidate"
    if product_type == "blocked_shot_candidate_clip":
        return "blocked_shot_candidate"
    if product_type == "build_up_candidate_clip":
        return "build_up_candidate"
    if product_type == "dribble_candidate_clip":
        return "dribble_candidate"
    if product_type == "dribble_sequence_clip":
        return "dribble_sequence"
    return "replay_like"


def generate_caption_candidates(
    clip_product: dict[str, Any],
    *,
    config: PipelineConfig,
) -> list[dict[str, Any]]:
    product_type = str(clip_product.get("product_type", "clip"))
    intent = _intent_bucket(product_type)
    team = _infer_team_label(clip_product)
    score = _score_label(clip_product, config)
    localized_window = _localized_non_goal_context(clip_product)
    change = clip_product.get("confirmed_score_change_used") or {}
    previous_score = str(change.get("previous_score") or "").strip()
    new_score = str(change.get("new_score") or "").strip()

    templates: list[tuple[str, list[str], str]] = []
    if intent == "action":
        templates = [
            (
                "action_breakthrough",
                [team, "BREAKS THROUGH", score or "GOAL"],
                "Action copy favored a direct scoring cue tied to the localized strike sequence.",
            ),
            (
                "action_scoreline",
                [team, "MAKES IT", score or "COUNT"],
                "Action copy used the score-change context to make the action clip feel event-specific.",
            ),
            (
                "action_finish",
                ["CLINICAL", "FINISH", team],
                "Action copy emphasized the finish itself without pretending transcript awareness.",
            ),
        ]
    elif intent == "celebration":
        templates = [
            (
                "celebration_erupts",
                [team, "FANS ERUPT", score or "AT LAST"],
                "Celebration copy leaned into the immediate crowd-and-player reaction after the score confirmation.",
            ),
            (
                "celebration_lift",
                ["THE PLACE", "GOES WILD", team],
                "Celebration copy emphasized atmosphere instead of replay or action language.",
            ),
            (
                "celebration_scoreline",
                [team, "CELEBRATES", score or new_score or previous_score or "THE LEAD"],
                "Celebration copy tied the reaction to the changed scoreboard state.",
            ),
        ]
    elif intent == "save_candidate":
        templates = [
            (
                "save_candidate_denied",
                [team, "DENIED THERE", "WHAT A STOP"],
                "Non-goal save-style copy frames the moment as a strong denial without claiming semantic goalkeeper understanding.",
            ),
            (
                "save_candidate_big_stop",
                ["BIG SAVE", "BIG MOMENT", team],
                "Non-goal save-style copy leans into the reaction value of a likely stop sequence.",
            ),
            (
                "save_candidate_kept_out",
                [team, "KEPT OUT", "AT THE DEATH"],
                "Non-goal save-style copy emphasizes that the chance stayed out rather than implying a scored event.",
            ),
        ]
    elif intent == "near_miss_candidate":
        templates = [
            (
                "near_miss_so_close",
                [team, "SO CLOSE", "NOT THIS TIME"],
                "Near-miss copy frames the chance as a close call without pretending full semantic shot analysis.",
            ),
            (
                "near_miss_inches",
                ["INCHES AWAY", "FROM A", "BIG MOMENT"],
                "Near-miss copy emphasizes how close the sequence felt rather than calling it a goal event.",
            ),
            (
                "near_miss_wide",
                [team, "JUST WIDE", "OF THE POST"],
                "Near-miss copy uses familiar football language while staying within the current heuristic event type.",
            ),
        ]
    elif intent == "blocked_shot_candidate":
        templates = [
            (
                "blocked_shot_stands_tall",
                [team, "SHOT BLOCKED", "STANDS TALL"],
                "Blocked-shot copy frames the moment as an interruption at the shot stage without claiming true semantic defender tracking.",
            ),
            (
                "blocked_shot_denied",
                ["BIG BLOCK", "DENIED AGAIN", team],
                "Blocked-shot copy leans into the interruption feel rather than a keeper save or a wide miss.",
            ),
            (
                "blocked_shot_crowded_out",
                [team, "CROWDED OUT", "IN THE BOX"],
                "Blocked-shot copy emphasizes a congested shooting lane using the current lightweight label only.",
            ),
        ]
    elif intent == "build_up_candidate":
        templates = [
            (
                "build_up_candidate_opens_it_up",
                [team, "OPENS THEM UP", "BUILD UP"],
                "Build-up copy frames the sequence as the attacking setup before the payoff moment without claiming true key-pass understanding.",
            ),
            (
                "build_up_candidate_before_the_chance",
                ["BEFORE THE", "BIG CHANCE", team],
                "Build-up copy emphasizes the lead-in sequence rather than the final shot outcome.",
            ),
            (
                "build_up_candidate_attack_started",
                [team, "ATTACK STARTED", "RIGHT HERE"],
                "Build-up copy highlights the attacking pattern that led into the event while staying heuristic.",
            ),
        ]
    elif intent == "dribble_candidate":
        templates = [
            (
                "dribble_candidate_progression",
                [team, "DRIVES FORWARD", "ON THE RUN"],
                "Dribble/carry copy frames the sequence as progressive attacking movement without claiming semantic dribble certainty.",
            ),
            (
                "dribble_candidate_carry",
                ["CARRYING IT", "THROUGH LINES", team],
                "Dribble/carry copy emphasizes sustained progression rather than a shot outcome.",
            ),
            (
                "dribble_candidate_skill_run",
                [team, "SKILL RUN", "IN MOTION"],
                "Dribble/carry copy highlights a likely progression moment using the current lightweight label only.",
            ),
        ]
    elif intent == "dribble_sequence":
        if config.dribble_sequence_caption_copy_strict_mode:
            templates = [
                (
                    "dribble_sequence_what_a_run",
                    ["WHAT A RUN", "GLIDES PAST", "TOO SMOOTH"],
                    "Strict dribble-sequence copy avoids placeholder-like labels and keeps the sequence readable as a progression short.",
                ),
                (
                    "dribble_sequence_cant_stop_him",
                    ["CAN'T STOP HIM", "TOO SMOOTH", "WHAT A RUN"],
                    "Strict dribble-sequence copy emphasizes progression momentum without team-name placeholders.",
                ),
                (
                    "dribble_sequence_kept_going",
                    ["HE KEPT GOING", "GLIDES PAST", "UNSTOPPABLE"],
                    "Strict dribble-sequence copy keeps the final short watchable without pretending semantic dribble certainty.",
                ),
            ]
        else:
            templates = [
                (
                    "dribble_sequence_what_a_run",
                    ["WHAT A RUN", team, "ON THE MOVE"],
                    "Dribble-sequence copy frames the clip as a watchable progression sequence without claiming true dribble semantics.",
                ),
                (
                    "dribble_sequence_skill_level",
                    ["SKILL LEVEL", "THROUGH LINES", team],
                    "Dribble-sequence copy emphasizes skillful carry momentum rather than a shot outcome.",
                ),
                (
                    "dribble_sequence_kept_going",
                    ["HE KEPT GOING", team, "UNSTOPPABLE"],
                    "Dribble-sequence copy highlights a sustained progression moment using the current heuristic sequence only.",
                ),
            ]
    else:
        templates = [
            (
                "replay_second_look",
                ["ONE MORE LOOK", "AT THE", score or "GOAL"],
                "Replay-like copy highlighted a second-look feel without claiming true replay detection.",
            ),
            (
                "replay_breakdown",
                [team, "AGAIN FROM", "ANOTHER ANGLE"],
                "Replay-like copy framed the clip as a later revisit rather than live action.",
            ),
            (
                "replay_revisit",
                ["HOW IT", "BECAME", score or "1-0"],
                "Replay-like copy used the changed scoreline to anchor the later aftermath view.",
            ),
        ]

    aggressiveness = config.preferred_copy_aggressiveness
    if aggressiveness == "high":
        templates = templates[:2]
    elif aggressiveness == "low":
        templates = templates[1:] + templates[:1]

    candidates = []
    for index, (template_id, raw_lines, rationale) in enumerate(templates, start=1):
        lines = _clean_lines(raw_lines, config)
        compactness = sum(len(line.split()) for line in lines)
        score_bonus = 0.1 if score and any(score in line for line in lines) else 0.0
        tone_bonus = 0.05 if config.caption_tone_style_mode == "hype" and intent in {"action", "celebration", "save_candidate", "near_miss_candidate", "blocked_shot_candidate"} else 0.0
        clarity_bonus = max(0.0, 0.2 - max(0, compactness - len(lines)) * 0.03)
        final_score = round(0.5 + score_bonus + tone_bonus + clarity_bonus - (index - 1) * 0.02, 3)
        if localized_window and intent in {"save_candidate", "near_miss_candidate", "blocked_shot_candidate"}:
            final_score = round(final_score + 0.01, 3)
        candidates.append(
            {
                "template_id": template_id,
                "intent_bucket": intent,
                "lines": lines,
                "flat_text": " / ".join(lines),
                "score": final_score,
                "rationale": rationale,
                "localized_window_used": localized_window,
            }
        )
    return candidates


def select_caption_copy(
    clip_product: dict[str, Any],
    *,
    config: PipelineConfig,
    render_options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    render_options = render_options or {}
    candidates = generate_caption_candidates(clip_product, config=config)
    product_type = str(clip_product.get("product_type", "clip"))
    seed_text = f"{product_type}|{render_options.get('caption_preset')}|{render_options.get('clip_length_bias')}"
    index = _template_mode_index(len(candidates), seed_text, config)
    ranked = sorted(
        candidates,
        key=lambda item: (-float(item.get("score", 0.0)), item.get("template_id", "")),
    )
    if config.copy_template_selection_mode in {"first", "score_first"}:
        selected = ranked[index]
    else:
        selected = candidates[index]
    return {
        "caption_candidates_considered": candidates,
        "selected_caption_copy": selected["lines"],
        "selected_caption_flat_text": selected["flat_text"],
        "copy_selection_rationale": selected["rationale"],
        "selected_template_id": selected["template_id"],
        "intent_bucket": selected["intent_bucket"],
    }
