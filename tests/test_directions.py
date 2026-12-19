"""Unit tests for the line-direction vocabulary (app.engine.directions)."""
from __future__ import annotations

import pytest

from app.engine import directions


@pytest.mark.parametrize(
    "value, expected",
    [
        # canonical two-slot form
        ("IO", "IO"),
        ("oi", "OI"),
        ("XX", "XX"),
        # legacy values keep their original meaning
        ("A_TO_B", "IX"),
        ("B_TO_A", "XI"),
        ("BOTH", "IO"),
        ("BOTH_IN", "IO"),
        ("BOTH_OUT", "OI"),
        ("A_TO_B_IN", "IO"),
        ("A_TO_B_OUT", "OO"),
        ("A_TO_B_IGNORE", "XO"),
        ("B_TO_A_IN", "II"),
        ("B_TO_A_OUT", "IO"),
        ("B_TO_A_IGNORE", "IX"),
    ],
)
def test_normalise_maps_every_known_direction(value, expected):
    assert directions.normalise(value) == expected


@pytest.mark.parametrize("value", ["", None, "TO_B", "IIX", "IN", "A->B"])
def test_normalise_rejects_unknown_values(value):
    with pytest.raises(ValueError):
        directions.normalise(value)


def test_slots_never_raise_and_fall_back_to_both():
    assert directions.slots("IO") == ("IN", "OUT")
    assert directions.slots("XD") == ("IN", "OUT")  # unknown -> BOTH, not a crash
    assert directions.slots(None) == ("IN", "OUT")


def test_meaning_for_matches_the_documented_slot_order():
    # "IO" counts A->B as IN and B->A as OUT
    assert directions.meaning_for("IO", directions.CROSS_A_TO_B) == "IN"
    assert directions.meaning_for("IO", directions.CROSS_B_TO_A) == "OUT"
    # "IX" ignores B->A
    assert directions.meaning_for("IX", directions.CROSS_B_TO_A) is None
    # "XX" ignores the whole line
    assert directions.meaning_for("XX", directions.CROSS_A_TO_B) is None
    assert directions.meaning_for("XX", directions.CROSS_B_TO_A) is None


def test_annotator_and_schemas_agree_with_the_engine():
    """The three consumers must never disagree about a stored direction."""
    from app.api.v1.schemas import _normalise_direction
    from app.engine.annotator import _parse_line_slots

    for legacy, expected in directions.LEGACY_DIRECTIONS.items():
        assert _normalise_direction(legacy) == expected
        assert _parse_line_slots(legacy) == directions.slots(expected)
        for movement in (directions.CROSS_A_TO_B, directions.CROSS_B_TO_A):
            meaning = directions.meaning_for(expected, movement)
            slot = directions.slots(expected)
            assert meaning == (slot[0] if movement == directions.CROSS_A_TO_B else slot[1])
