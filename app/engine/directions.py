"""Counting-line directions - the single source of truth.

A line has two walking directions, A->B and B->A. The stored ``direction``
value says what each of them means: ``I`` (counts as IN), ``O`` (counts as
OUT) or ``X`` (ignored). Two characters, A->B first, so ``IO`` counts A->B as
IN and B->A as OUT, and ``XX`` ignores the line entirely.

Older values (``A_TO_B``, ``BOTH``, ``A_TO_B_IN`` ...) are still understood and
are simply expanded to their slot form, so rows written by earlier versions
keep counting exactly as before.

Everything that has to interpret a direction - the counting engine, the API
schemas and the frame annotator - goes through this module, so the three can
never drift apart again.
"""
from __future__ import annotations

import logging
from typing import Dict, Optional, Tuple

log = logging.getLogger(__name__)

# How a track travelled across the line.
CROSS_A_TO_B = "A_TO_B"
CROSS_B_TO_A = "B_TO_A"

DEFAULT_DIRECTION = "BOTH"

#: Slot character -> counted as ("I" = IN, "O" = OUT, "X" = ignored).
SLOT_MEANING: Dict[str, Optional[str]] = {"I": "IN", "O": "OUT", "X": None}
SLOT_CHARS = "".join(SLOT_MEANING)

#: Values written by earlier versions, expanded to the two-slot form.
LEGACY_DIRECTIONS: Dict[str, str] = {
    "A_TO_B": "IX",
    "B_TO_A": "XI",
    "BOTH": "IO",
    # Superseded intermediate names, kept so older rows keep working.
    "BOTH_IN": "IO",
    "BOTH_OUT": "OI",
    "A_TO_B_IN": "IO",
    "A_TO_B_OUT": "OO",
    "A_TO_B_IGNORE": "XO",
    "B_TO_A_IN": "II",
    "B_TO_A_OUT": "IO",
    "B_TO_A_IGNORE": "IX",
}

_SLOT_ERROR = (
    "direction must be two of I/O/X (A->B then B->A), "
    "or a legacy value: " + ", ".join(LEGACY_DIRECTIONS)
)


def normalise(value: Optional[str]) -> str:
    """Return the canonical two-slot form of ``value``.

    Raises :class:`ValueError` for anything that is not a known direction, so
    the API can reject it instead of storing a value that silently counts both
    ways.
    """
    candidate = (value or "").strip().upper()
    if candidate in LEGACY_DIRECTIONS:
        return LEGACY_DIRECTIONS[candidate]
    if len(candidate) == 2 and all(char in SLOT_CHARS for char in candidate):
        return candidate
    raise ValueError(_SLOT_ERROR)


def slots(value: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """Return ``(a_to_b_meaning, b_to_a_meaning)``, each ``IN``/``OUT``/``None``.

    Never raises: an unknown value falls back to counting both ways (which is
    what ``BOTH`` means) so a bad row can not stop the counting pipeline.
    """
    try:
        canonical = normalise(value)
    except ValueError:
        log.warning("Unknown line direction %r, treating as BOTH", value)
        canonical = LEGACY_DIRECTIONS[DEFAULT_DIRECTION]
    return SLOT_MEANING[canonical[0]], SLOT_MEANING[canonical[1]]


def meaning_for(configured: Optional[str], movement: Optional[str]) -> Optional[str]:
    """Map how a track moved onto ``IN`` / ``OUT`` / ``None`` (ignored)."""
    a_to_b, b_to_a = slots(configured)
    if movement == CROSS_B_TO_A:
        return b_to_a
    return a_to_b
