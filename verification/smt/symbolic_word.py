"""Dual-interpretation 64-bit symbolic word wrappers for Z3 and Bitwuzla.

Both :class:`Z3BV64` and :class:`BitwuzlaBV64` satisfy
:class:`BitVector._kernels.Word`, letting the exact production kernels execute
symbolically over ``QF_BV``.
"""

from collections.abc import Callable
from typing import Self

import bitwuzla as bz
import z3

from BitVector._kernels import WORD_BITS, WORD_MASK


def _check_shift(shift: int) -> None:
    if not 0 <= shift < WORD_BITS:
        raise ValueError(f"shift {shift} out of range [0, {WORD_BITS})")


class Z3BV64:
    """Symbolic 64-bit unsigned word backed by Z3 ``BitVecRef``."""

    __slots__ = ("expr",)

    def __init__(self, expr: z3.BitVecRef) -> None:
        """Wraps a 64-bit Z3 bit-vector expression."""
        self.expr = expr

    @classmethod
    def from_int(cls, value: int) -> Self:
        """Constructs a constant 64-bit Z3 bit-vector from an integer."""
        return cls(z3.BitVecVal(value & WORD_MASK, WORD_BITS))

    @classmethod
    def var(cls, name: str) -> Self:
        """Constructs a free symbolic 64-bit Z3 bit-vector variable."""
        return cls(z3.BitVec(name, WORD_BITS))

    def __and__(self, other: Self, /) -> Self:
        return self.__class__(self.expr & other.expr)

    def __or__(self, other: Self, /) -> Self:
        return self.__class__(self.expr | other.expr)

    def __xor__(self, other: Self, /) -> Self:
        return self.__class__(self.expr ^ other.expr)

    def __lshift__(self, shift: int, /) -> Self:
        _check_shift(shift)
        return self.__class__(self.expr << z3.BitVecVal(shift, WORD_BITS))

    def __rshift__(self, shift: int, /) -> Self:
        _check_shift(shift)
        return self.__class__(z3.LShR(self.expr, z3.BitVecVal(shift, WORD_BITS)))


class BitwuzlaBV64:
    """Symbolic 64-bit unsigned word backed by Bitwuzla ``Term``."""

    __slots__ = ("term", "tm")

    def __init__(self, tm: bz.TermManager, term: bz.Term) -> None:
        """Wraps a 64-bit Bitwuzla term paired with its ``TermManager``."""
        self.tm = tm
        self.term = term

    @classmethod
    def make_const(cls, tm: bz.TermManager) -> Callable[[int], Self]:
        """Returns a constant constructor bound to ``tm``."""
        sort = tm.mk_bv_sort(WORD_BITS)

        def _const(value: int) -> Self:
            return cls(tm, tm.mk_bv_value(sort, value & WORD_MASK))

        return _const

    @classmethod
    def var(cls, tm: bz.TermManager, name: str) -> Self:
        """Constructs a free symbolic 64-bit Bitwuzla variable."""
        sort = tm.mk_bv_sort(WORD_BITS)
        return cls(tm, tm.mk_const(sort, name))

    def __and__(self, other: Self, /) -> Self:
        return self.__class__(
            self.tm,
            self.tm.mk_term(bz.Kind.BV_AND, [self.term, other.term]),
        )

    def __or__(self, other: Self, /) -> Self:
        return self.__class__(
            self.tm,
            self.tm.mk_term(bz.Kind.BV_OR, [self.term, other.term]),
        )

    def __xor__(self, other: Self, /) -> Self:
        return self.__class__(
            self.tm,
            self.tm.mk_term(bz.Kind.BV_XOR, [self.term, other.term]),
        )

    def __lshift__(self, shift: int, /) -> Self:
        _check_shift(shift)
        sort = self.tm.mk_bv_sort(WORD_BITS)
        return self.__class__(
            self.tm,
            self.tm.mk_term(
                bz.Kind.BV_SHL,
                [self.term, self.tm.mk_bv_value(sort, shift)],
            ),
        )

    def __rshift__(self, shift: int, /) -> Self:
        _check_shift(shift)
        sort = self.tm.mk_bv_sort(WORD_BITS)
        return self.__class__(
            self.tm,
            self.tm.mk_term(
                bz.Kind.BV_SHR,
                [self.term, self.tm.mk_bv_value(sort, shift)],
            ),
        )
