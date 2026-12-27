"""Shared formatting utilities for the football pipeline."""
from __future__ import annotations


def format_upload_limit(num_bytes: int) -> str:
    """Format byte counts as per refined fix requirements."""
    gb = num_bytes / (1024 ** 3)
    mb = num_bytes / (1024 ** 2)
    kb = num_bytes / 1024

    if gb >= 1:
        return f"{gb:.1f} GB"
    if mb >= 1:
        return f"{mb:.0f} MB"
    return f"{kb:.0f} KB"
