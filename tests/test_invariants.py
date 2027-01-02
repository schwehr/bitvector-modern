"""Stateful representation-invariant tests and bug regressions for BitVector."""

import copy
import pickle
from typing import Literal

import hypothesis.strategies as st
import pytest
from hypothesis import given, settings
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

from BitVector import BitVector
from BitVector._kernels import (
    WORD_BITS,
    WORD_MASK,
    bitwise_binary_words,
    gf2_mul_int,
    identity_word,
    words_needed,
)

_BITSTRINGS = st.text(alphabet="01", max_size=200)
_SHIFTS = st.integers(min_value=0, max_value=140)


def assert_invariants(bv: BitVector, model: str) -> None:
    """Asserts core representation invariants R1-R4, R6, and model equality.

    Args:
        bv: Concrete BitVector instance under test.
        model: Reference bitstring model of ``bv``.

    """
    assert len(bv) == len(model)
    assert len(bv.vector) == words_needed(len(bv))
    for word in bv.vector:
        assert 0 <= word <= WORD_MASK
    rem = len(bv) % WORD_BITS
    if rem:
        assert (bv.vector[-1] >> rem) == 0
    assert str(bv) == model
    expected_int = int(model, 2) if model else 0
    assert int(bv) == expected_int
    assert BitVector.from_bitstring(str(bv)) == bv
    assert BitVector.from_int(int(bv), size=len(bv)) == bv


def _pad_pair(left: str, right: str) -> tuple[str, str]:
    width = max(len(left), len(right))
    return left.zfill(width), right.zfill(width)


class BitVectorStateMachine(RuleBasedStateMachine):
    """Stateful model-based checker for BitVector mutators and queries."""

    def __init__(self) -> None:
        """Initializes an empty BitVector alongside its string reference model."""
        super().__init__()
        self.bv = BitVector(size=0)
        self.model = ""

    @rule(bits=_BITSTRINGS)
    def init_bitstring(self, bits: str) -> None:
        self.bv = BitVector.from_bitstring(bits)
        self.model = bits

    @rule(index=st.integers(min_value=-200, max_value=200), bit=st.integers(0, 1))
    def set_bit(self, index: int, bit: int) -> None:
        n = len(self.model)
        if n == 0:
            return
        pos = index % n
        self.bv[index if -n <= index < n else pos] = bit
        target = index if -n <= index < n else pos
        norm = target if target >= 0 else target + n
        self.model = f"{self.model[:norm]}{bit}{self.model[norm + 1 :]}"

    @rule(bits=_BITSTRINGS)
    def set_full_slice(self, bits: str) -> None:
        replacement = bits[: len(self.model)].zfill(len(self.model))
        if not self.model:
            replacement = ""
        self.bv[:] = BitVector.from_bitstring(replacement)
        self.model = replacement

    @rule(start=st.integers(0, 200), length=st.integers(1, 140), bits=_BITSTRINGS)
    def set_contiguous_slice(self, start: int, length: int, bits: str) -> None:
        n = len(self.model)
        if n == 0:
            return
        s = start % n
        stop = min(n, s + length)
        span = stop - s
        rep = bits[:span].zfill(span)
        self.bv[s:stop] = BitVector.from_bitstring(rep)
        self.model = self.model[:s] + rep + self.model[stop:]

    @rule(n=_SHIFTS)
    def shift_left(self, n: int) -> None:
        self.bv.shift_left(n)
        if n >= len(self.model):
            self.model = "0" * len(self.model)
        else:
            self.model = self.model[n:] + ("0" * n)

    @rule(n=_SHIFTS)
    def shift_right(self, n: int) -> None:
        self.bv.shift_right(n)
        if n >= len(self.model):
            self.model = "0" * len(self.model)
        else:
            self.model = ("0" * n) + self.model[: len(self.model) - n]

    @rule()
    def shift_left_by_one(self) -> None:
        self.bv.shift_left_by_one()
        if self.model:
            self.model = self.model[1:] + "0"

    @rule()
    def shift_right_by_one(self) -> None:
        self.bv.shift_right_by_one()
        if self.model:
            self.model = "0" + self.model[:-1]

    @rule(n=_SHIFTS)
    def pad_from_left(self, n: int) -> None:
        self.bv.pad_from_left(n)
        self.model = ("0" * n) + self.model

    @rule(n=_SHIFTS)
    def pad_from_right(self, n: int) -> None:
        self.bv.pad_from_right(n)
        self.model = self.model + ("0" * n)

    @rule(other_bits=st.text(alphabet="01", max_size=140))
    def concat_new(self, other_bits: str) -> None:
        other = BitVector.from_bitstring(other_bits)
        self.bv = self.bv + other
        self.model = self.model + other_bits

    @rule(other_bits=st.text(alphabet="01", max_size=140))
    def concat_inplace(self, other_bits: str) -> None:
        other = BitVector.from_bitstring(other_bits)
        self.bv += other
        self.model = self.model + other_bits

    @rule()
    def self_concat(self) -> None:
        if len(self.model) > 512:
            return
        self.bv += self.bv
        self.model = self.model + self.model

    @rule()
    def invert(self) -> None:
        self.bv = ~self.bv
        self.model = "".join("1" if b == "0" else "0" for b in self.model)

    @rule(
        op=st.sampled_from(["and", "or", "xor"]),
        other_bits=st.text(alphabet="01", max_size=140),
        inplace=st.booleans(),
    )
    def bitwise_op(self, op: str, other_bits: str, inplace: bool) -> None:
        other = BitVector.from_bitstring(other_bits)
        left, right = _pad_pair(self.model, other_bits)
        if op == "and":
            if inplace:
                self.bv &= other
            else:
                self.bv = self.bv & other
            self.model = "".join(
                "1" if a == "1" and b == "1" else "0"
                for a, b in zip(left, right, strict=True)
            )
        elif op == "or":
            if inplace:
                self.bv |= other
            else:
                self.bv = self.bv | other
            self.model = "".join(
                "1" if a == "1" or b == "1" else "0"
                for a, b in zip(left, right, strict=True)
            )
        else:
            if inplace:
                self.bv ^= other
            else:
                self.bv = self.bv ^ other
            self.model = "".join(
                "1" if a != b else "0" for a, b in zip(left, right, strict=True)
            )

    @rule()
    def self_xor(self) -> None:
        self.bv ^= self.bv
        self.model = "0" * len(self.model)

    @rule(
        amount=st.integers(-140, 140),
        left=st.booleans(),
        inplace=st.booleans(),
    )
    def rotate(self, amount: int, left: bool, inplace: bool) -> None:
        if not self.model:
            return
        n = len(self.model)
        if left:
            if inplace:
                self.bv <<= amount
            else:
                self.bv = self.bv << amount
            k = amount % n
            self.model = self.model[k:] + self.model[:k]
        else:
            if inplace:
                self.bv >>= amount
            else:
                self.bv = self.bv >> amount
            k = (-amount) % n
            self.model = self.model[k:] + self.model[:k]

    @rule(val=st.integers(0, 1))
    def reset_bits(self, val: int) -> None:
        self.bv.reset(val)
        self.model = str(val) * len(self.model)

    @rule()
    def copy_isolation(self) -> None:
        """Checks R5: copies never alias the backing array."""
        if not self.model:
            return
        for cloned in (copy.copy(self.bv), copy.deepcopy(self.bv), self.bv[:]):
            assert cloned.vector is not self.bv.vector
            cloned[0] = 1 - cloned[0]
            assert str(self.bv) == self.model

    @rule(
        start=st.one_of(st.none(), st.integers(-200, 200)),
        stop=st.one_of(st.none(), st.integers(-200, 200)),
        step=st.sampled_from([-3, -2, -1, 1, 2, 3]),
    )
    def slice_read(self, start: int | None, stop: int | None, step: int) -> None:
        n = len(self.model)
        if start is not None and not -n <= start <= n:
            return
        if stop is not None and not -n <= stop <= n:
            return
        if step == 1 and start is not None and stop is not None:
            norm_start = start if start >= 0 else n + start
            norm_stop = stop if stop >= 0 else n + stop
            if norm_stop < norm_start:
                return
        sliced = self.bv[start:stop:step]
        assert str(sliced) == self.model[start:stop:step]

    @rule()
    def reverse_check(self) -> None:
        rev = self.bv.reverse()
        assert str(rev) == self.model[::-1]
        assert rev.reverse() == self.bv

    @rule()
    def query_consistency(self) -> None:
        assert self.bv.bit_count() == self.model.count("1")
        assert self.bv.is_power_of_2() == (self.model.count("1") == 1)
        if self.model:
            expected_next = self.model.find("1")
            assert self.bv.next_set_bit(0) == expected_next
            if expected_next != -1:
                assert self.bv.rank_of_bit_set_at_index(expected_next) == 1

    @invariant()
    def check_rep(self) -> None:
        assert_invariants(self.bv, self.model)


BitVectorStateMachine.TestCase.settings = settings(
    max_examples=50,
    stateful_step_count=20,
    deadline=None,
)
TestBitVectorStateMachine = BitVectorStateMachine.TestCase


def test_copy_no_aliasing() -> None:
    """Verifies copy.copy, deepcopy, slicing, and pickle never alias storage [B3]."""
    bv = BitVector.from_bitstring("10110" * 16)
    clones = [
        copy.copy(bv),
        copy.deepcopy(bv),
        bv[:],
        pickle.loads(pickle.dumps(bv)),  # noqa: S301
    ]
    original = str(bv)
    for clone in clones:
        assert clone.vector is not bv.vector
        clone[0] = 0 if clone[0] else 1
        assert str(bv) == original


def test_shift_by_one_preserves_padding_invariant() -> None:
    """Verifies shift_right_by_one and shift_left_by_one preserve R3 [B11]."""
    bv = BitVector.from_bitstring("111")
    bv.shift_right_by_one()
    assert_invariants(bv, "011")
    bv.pad_from_right(1)
    assert_invariants(bv, "0110")

    empty = BitVector(size=0)
    empty.shift_left_by_one()
    assert_invariants(empty, "")
    empty.shift_right_by_one()
    assert_invariants(empty, "")


def test_gf_divide_by_modulus_edge_cases() -> None:
    """Regression tests for degree-0 modulus, empty dividend, and zero modulus."""
    q1, r1 = BitVector.from_bitstring("111").gf_divide_by_modulus(
        BitVector.from_bitstring("1"),
        0,
    )
    assert str(q1) == "111"
    assert str(r1) == ""

    q2, r2 = BitVector.from_bitstring("1").gf_divide_by_modulus(
        BitVector.from_bitstring("1"),
        0,
    )
    assert str(q2) == "1"
    assert str(r2) == ""

    q3, r3 = BitVector(size=0).gf_divide_by_modulus(
        BitVector.from_bitstring("1"),
        0,
    )
    assert str(q3) == ""
    assert str(r3) == ""

    with pytest.raises(ZeroDivisionError, match=r"^Modulus polynomial cannot be zero$"):
        BitVector.from_bitstring("101").gf_divide_by_modulus(
            BitVector.from_bitstring("0"),
            0,
        )


@pytest.mark.parametrize("op", ["and", "or", "xor"])
def test_bitwise_binary_words_requires_equal_length(
    op: Literal["and", "or", "xor"],
) -> None:
    """Verifies bitwise_binary_words enforces strict equal-length word buffers."""
    with pytest.raises(ValueError, match=r"argument 2 is shorter|argument 2 is longer"):
        bitwise_binary_words([1, 2], [1], 64, op, identity_word)


@pytest.mark.parametrize(
    ("shift", "width"),
    [
        (1, 64),
        (7, 64),
        (31, 64),
        (63, 64),
        (1, 128),
        (7, 128),
        (31, 128),
        (63, 128),
    ],
)
def test_extract_slice_no_word_overflow(shift: int, width: int) -> None:
    """Regression test: shifted word-aligned slices must not leak high bits.

    Catches unmasked ``<< (64 - shift)`` overflows under Python's arbitrary-
    precision ``int`` semantics when ``mask_last_word`` is a no-op (e.g.,
    ``BitVector.from_bitstring("0" * 65 + "1")[1:65]``).
    """
    bits = ("0" * (shift + width)) + "1"
    bv = BitVector.from_bitstring(bits)
    sliced = bv[shift : shift + width]
    assert_invariants(sliced, "0" * width)


@given(
    dividend_bits=st.text(alphabet="01", min_size=1, max_size=24),
    divisor_int=st.integers(min_value=1, max_value=511),
)
def test_gf_divide_by_modulus_identity(dividend_bits: str, divisor_int: int) -> None:
    """Checks Euclidean identity a = q * m ^ r and deg(r) < deg(m) over GF(2)."""
    dividend = BitVector.from_bitstring(dividend_bits)
    divisor = BitVector.from_int(divisor_int)
    degree = max(0, divisor.bit_count() and len(divisor) - 1)
    q, r = dividend.gf_divide_by_modulus(divisor, degree)
    assert (gf2_mul_int(int(q), int(divisor)) ^ int(r)) == int(dividend)
    assert int(r).bit_length() < int(divisor).bit_length()
