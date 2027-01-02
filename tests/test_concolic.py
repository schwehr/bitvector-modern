"""Targeted concolic tests using hypothesis-crosshair on non-I/O BitVector paths."""

import hypothesis.strategies as st
import pytest
from hypothesis import given, settings

from BitVector import BitVector

pytest.importorskip(
    "hypothesis_crosshair_provider",
    reason="Install verify dependency group for hypothesis-crosshair",
)


@settings(backend="crosshair", max_examples=15, deadline=None)
@given(
    size=st.integers(min_value=0, max_value=128),
    start=st.integers(min_value=0, max_value=128),
    stop=st.integers(min_value=0, max_value=128),
)
def test_resolve_slice_range_matches_slice_indices(
    size: int,
    start: int,
    stop: int,
) -> None:
    """Verifies _resolve_slice_range agrees with slice.indices on valid bounds."""
    if start > size or stop > size or stop < start:
        return
    bv = BitVector(size=size)
    assert (
        bv._resolve_slice_range(slice(start, stop))
        == slice(start, stop).indices(size)[:2]
    )


@settings(backend="crosshair", max_examples=15, deadline=None)
@given(size=st.integers(min_value=0, max_value=130))
def test_zero_init_length_and_tail_padding(size: int) -> None:
    """Verifies BitVector(size=n) sets exact length and word count."""
    bv = BitVector(size=size)
    assert len(bv) == size
    assert len(bv.vector) == (size + 63) // 64


@settings(backend="crosshair", max_examples=15, deadline=None)
@given(bits=st.lists(st.integers(min_value=0, max_value=1), min_size=1, max_size=16))
def test_bitlist_roundtrip_and_setitem(bits: list[int]) -> None:
    """Verifies from_bitlist, __getitem__, and __setitem__ stay consistent."""
    bv = BitVector.from_bitlist(bits)
    assert [bv[i] for i in range(len(bits))] == bits
    bv[0] = 1 - bits[0]
    assert bv[0] == 1 - bits[0]


@settings(backend="crosshair", max_examples=15, deadline=None)
@given(
    a_bits=st.lists(st.integers(min_value=0, max_value=1), min_size=1, max_size=12),
    b_bits=st.lists(st.integers(min_value=0, max_value=1), min_size=1, max_size=12),
)
def test_de_morgan_law_concolic(a_bits: list[int], b_bits: list[int]) -> None:
    """Checks De Morgan's law ~(a & b) == (~a) | (~b) on equal-length vectors."""
    width = min(len(a_bits), len(b_bits))
    a = BitVector.from_bitlist(a_bits[:width])
    b = BitVector.from_bitlist(b_bits[:width])
    assert (~(a & b)).vector == ((~a) | (~b)).vector
