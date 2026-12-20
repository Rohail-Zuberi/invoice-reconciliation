"""Spatial grouping for the inspector. No supplier or order information."""

from collections.abc import Sequence

from .domain import Evidence


def text_rows(words: Sequence[Evidence]) -> list[list[Evidence]]:
    """Cluster a displayed page by vertical overlap, then sort each row left to right."""
    rows: list[list[Evidence]] = []
    for word in sorted(words, key=lambda w: (w.box.top + w.box.bottom, w.box.left)):
        if rows:
            anchor = rows[-1][0].box
            box = word.box
            overlap = min(anchor.bottom, box.bottom) - max(anchor.top, box.top)
            if overlap >= 0.5 * min(box.bottom - box.top, anchor.bottom - anchor.top):
                rows[-1].append(word)
                continue
        rows.append([word])
    for row in rows:
        row.sort(key=lambda word: word.box.left)
    return rows
