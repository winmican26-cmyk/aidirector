class PitchEstimator:
    """
    Batch 1 placeholder.

    Pitch localization is intentionally deferred until Batch 2 because goal
    detection can improve materially from scoreboard/audio/replay evidence
    before we spend accuracy budget on spatial semantics.
    """

    def estimate(self, frame):
        return None
