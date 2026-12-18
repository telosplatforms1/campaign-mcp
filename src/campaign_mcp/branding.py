"""Inline the board wordmark in standalone HTML so private reports stay offline."""
from pathlib import Path


def wordmark(*, dark: bool) -> str:
    variant = "dark" if dark else "light"
    return (Path(__file__).with_name("board") / "brand" / f"horizontal-on-{variant}.svg").read_text(encoding="utf-8")
