from football_pipeline.scoreboard_parser import parse_scoreboard_read


def test_masks_clock_before_score_search() -> None:
    """Check that '41:56' is extracted as clock and NOT score."""
    parsed = parse_scoreboard_read(
        timestamp=100.0,
        raw_text="SPORTING 41:56",
        template_match=True,
        allow_score_only=True,
    )

    assert parsed.clock_text == "41:56"
    assert parsed.score_text is None
    assert parsed.read_type == "clock_only"
    assert "clock_extracted_and_masked_before_score_search" in parsed.notes
    print("test_masks_clock_before_score_search: PASSED")


def test_rejects_clock_as_fake_score() -> None:
    """Check that a lone clock is not hallucinated as a score."""
    parsed = parse_scoreboard_read(
        timestamp=101.0,
        raw_text="41:56",
        template_match=True,
        allow_score_only=True,
    )

    assert parsed.clock_text == "41:56"
    assert parsed.score_text is None
    assert parsed.read_type == "clock_only"
    print("test_rejects_clock_as_fake_score: PASSED")


def test_accepts_real_score_only_after_clock_masking() -> None:
    """Check that both can be extracted together when present."""
    parsed = parse_scoreboard_read(
        timestamp=102.0,
        raw_text="67:14 0-0",
        template_match=True,
        allow_score_only=True,
    )

    assert parsed.clock_text == "67:14"
    assert parsed.score_text == "0-0"
    assert parsed.read_type == "full"
    print("test_accepts_real_score_only_after_clock_masking: PASSED")


def test_accepts_score_only_when_no_clock_but_valid_template() -> None:
    """Check that without clock, score-only is accepted via template_match=True."""
    parsed = parse_scoreboard_read(
        timestamp=103.0,
        raw_text="0-0",
        template_match=True,
        allow_score_only=True,
    )

    assert parsed.clock_text is None
    assert parsed.score_text == "0-0"
    assert parsed.read_type == "score_only"
    print("test_accepts_score_only_when_no_clock_but_valid_template: PASSED")


def test_rejects_absurd_score_ranges() -> None:
    """Check that implausible scores (like misread clocks) are discarded."""
    parsed = parse_scoreboard_read(
        timestamp=104.0,
        raw_text="41-56",
        template_match=True,
        allow_score_only=True,
    )

    assert parsed.score_text is None
    assert parsed.read_type == "invalid"
    print("test_rejects_absurd_score_ranges: PASSED")


def test_keeps_small_realistic_scores() -> None:
    """Check that real scores are preserved."""
    parsed = parse_scoreboard_read(
        timestamp=105.0,
        raw_text="2-1",
        template_match=True,
        allow_score_only=True,
    )

    assert parsed.score_text == "2-1"
    assert parsed.read_type == "score_only"
    print("test_keeps_small_realistic_scores: PASSED")


if __name__ == "__main__":
    test_masks_clock_before_score_search()
    test_rejects_clock_as_fake_score()
    test_accepts_real_score_only_after_clock_masking()
    test_accepts_score_only_when_no_clock_but_valid_template()
    test_rejects_absurd_score_ranges()
    test_keeps_small_realistic_scores()
    print("\nALL DECONFLICTION TESTS PASSED")
