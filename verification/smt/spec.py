"""Shared SMT specification helpers for Z3 and Bitwuzla ``QF_BV`` proofs."""

from collections.abc import Sequence

import bitwuzla as bz
import z3

from BitVector._kernels import (
    BIT_REV_8,
    WORD_BIT_MASK,
    WORD_BITS,
    WORD_SHIFT,
    words_needed,
)


def z3_get_bit(words: Sequence[z3.BitVecRef], idx: int) -> z3.BitVecRef:
    """Returns the 1-bit Z3 expression for logical bit ``idx`` (LSB-first)."""
    word = words[idx >> WORD_SHIFT]
    shift = idx & WORD_BIT_MASK
    return z3.Extract(shift, shift, word)


def z3_tail_zero_cond(words: Sequence[z3.BitVecRef], size: int) -> z3.BoolRef:
    """Returns the Z3 predicate asserting R3 (zero tail padding bits)."""
    rem = size & WORD_BIT_MASK
    if not words or rem == 0:
        return z3.BoolVal(val=True)
    return z3.LShR(words[-1], z3.BitVecVal(rem, WORD_BITS)) == z3.BitVecVal(
        0, WORD_BITS
    )


def z3_bitrev8_lut(byte_expr: z3.BitVecRef) -> z3.BitVecRef:
    """Models lookup through ``BitVector._kernels.BIT_REV_8`` as an ITE chain."""
    result: z3.BitVecRef = z3.BitVecVal(BIT_REV_8[0], 8)
    for idx in range(1, 256):
        result = z3.If(
            byte_expr == z3.BitVecVal(idx, 8),
            z3.BitVecVal(BIT_REV_8[idx], 8),
            result,
        )
    return result


def z3_bitrev64(word: z3.BitVecRef) -> z3.BitVecRef:
    """Reverses each byte of ``word`` via ``BIT_REV_8`` and concatenates big-endian."""
    return z3.Concat(
        *[z3_bitrev8_lut(z3.Extract(8 * k + 7, 8 * k, word)) for k in range(8)]
    )


def assert_z3_unsat(
    bad_conditions: Sequence[z3.BoolRef],
    label: str,
) -> None:
    """Asserts that no assignment satisfies any formula in ``bad_conditions``."""
    solver = z3.SolverFor("QF_BV")
    if not bad_conditions:
        return
    solver.add(z3.Or(*bad_conditions))
    result = solver.check()
    if result != z3.unsat:
        detail = solver.model() if result == z3.sat else result
        raise AssertionError(f"Z3 proof failed for {label}: {detail}")


def bz_get_bit(
    tm: bz.TermManager,
    words: Sequence[bz.Term],
    idx: int,
) -> bz.Term:
    """Returns the 1-bit Bitwuzla term for logical bit ``idx`` (LSB-first)."""
    shift = idx & WORD_BIT_MASK
    return tm.mk_term(bz.Kind.BV_EXTRACT, [words[idx >> WORD_SHIFT]], [shift, shift])


def bz_tail_nonzero_terms(
    tm: bz.TermManager,
    words: Sequence[bz.Term],
    size: int,
) -> list[bz.Term]:
    """Returns Bitwuzla formulas asserting R3 is violated (empty if aligned)."""
    rem = size & WORD_BIT_MASK
    if not words or rem == 0:
        return []
    sort = tm.mk_bv_sort(WORD_BITS)
    shifted = tm.mk_term(
        bz.Kind.BV_SHR,
        [words[-1], tm.mk_bv_value(sort, rem)],
    )
    return [tm.mk_term(bz.Kind.DISTINCT, [shifted, tm.mk_bv_value(sort, 0)])]


def bz_bitrev8_lut(tm: bz.TermManager, byte_term: bz.Term) -> bz.Term:
    """Models lookup through ``BitVector._kernels.BIT_REV_8`` in Bitwuzla."""
    byte_sort = tm.mk_bv_sort(8)
    result = tm.mk_bv_value(byte_sort, BIT_REV_8[0])
    for idx in range(1, 256):
        cond = tm.mk_term(bz.Kind.EQUAL, [byte_term, tm.mk_bv_value(byte_sort, idx)])
        result = tm.mk_term(
            bz.Kind.ITE, [cond, tm.mk_bv_value(byte_sort, BIT_REV_8[idx]), result]
        )
    return result


def bz_bitrev64(tm: bz.TermManager, word: bz.Term) -> bz.Term:
    """Reverses each byte of ``word`` via ``BIT_REV_8`` and concatenates big-endian."""
    bytes_rev = [
        bz_bitrev8_lut(tm, tm.mk_term(bz.Kind.BV_EXTRACT, [word], [8 * k + 7, 8 * k]))
        for k in range(8)
    ]
    return tm.mk_term(bz.Kind.BV_CONCAT, bytes_rev)


def bz_or_all(tm: bz.TermManager, formulas: Sequence[bz.Term]) -> bz.Term:
    """Disjoins a non-empty sequence of boolean Bitwuzla terms."""
    acc = formulas[0]
    for item in formulas[1:]:
        acc = tm.mk_term(bz.Kind.OR, [acc, item])
    return acc


def assert_bz_unsat(
    tm: bz.TermManager,
    bad_conditions: Sequence[bz.Term],
    label: str,
) -> None:
    """Asserts that no assignment satisfies any formula in ``bad_conditions``."""
    if not bad_conditions:
        return
    solver = bz.Bitwuzla(tm, bz.Options())
    solver.assert_formula(bz_or_all(tm, bad_conditions))
    result = solver.check_sat()
    if result != bz.Result.UNSAT:
        raise AssertionError(f"Bitwuzla proof failed for {label}: {result}")


def check_r2_length(actual_len: int, size: int, label: str) -> None:
    """Checks invariant R2 (exact word count) statically for concrete sizes."""
    expected = words_needed(size)
    if actual_len != expected:
        raise AssertionError(
            f"R2 failed for {label}: got {actual_len} words, expected {expected}"
        )
