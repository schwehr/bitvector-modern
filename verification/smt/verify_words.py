"""SMT QF_BV equivalence proofs for ``BitVector._kernels`` word operations."""

from typing import Literal

import bitwuzla as bz
import z3

from BitVector._kernels import (
    WORD_BITS,
    append_words_inplace,
    bitwise_binary_words,
    extract_slice_words,
    invert_words,
    mask_last_word,
    pad_left_words,
    shift_left_words,
    shift_right_words,
    words_needed,
)
from verification.smt.spec import (
    assert_bz_unsat,
    assert_z3_unsat,
    bz_bitrev64,
    bz_get_bit,
    bz_tail_nonzero_terms,
    check_r2_length,
    z3_bitrev64,
    z3_get_bit,
    z3_tail_zero_cond,
)
from verification.smt.symbolic_word import Z3BV64, BitwuzlaBV64


def verify_bitrev64_bijection() -> None:
    """Proves ``BIT_REV_8`` byte translation reverses every 64-bit word (Z3 + Bitwuzla)."""
    x = z3.BitVec("x", WORD_BITS)
    rev_z3 = z3_bitrev64(x)
    bad_z3 = [
        z3.Extract(i, i, x) != z3.Extract(63 - i, 63 - i, rev_z3)
        for i in range(WORD_BITS)
    ]
    assert_z3_unsat(bad_z3, "bitrev64_bijection")

    tm = bz.TermManager()
    bx = tm.mk_const(tm.mk_bv_sort(WORD_BITS), "x")
    rev_bz = bz_bitrev64(tm, bx)
    bad_bz = [
        tm.mk_term(
            bz.Kind.DISTINCT,
            [
                tm.mk_term(bz.Kind.BV_EXTRACT, [bx], [i, i]),
                tm.mk_term(bz.Kind.BV_EXTRACT, [rev_bz], [63 - i, 63 - i]),
            ],
        )
        for i in range(WORD_BITS)
    ]
    assert_bz_unsat(tm, bad_bz, "bitrev64_bijection")


def verify_mask_last_word() -> None:
    """Proves ``mask_last_word`` establishes R3 and preserves valid bits (Z3 + Bitwuzla)."""
    sizes = [1, 7, 63, 64, 65, 127, 128, 129, 191, 192, 255, 256]
    for size in sizes:
        n_words = words_needed(size)
        src = [Z3BV64.var(f"w{i}") for i in range(n_words)]
        out = list(src)
        mask_last_word(out, size, Z3BV64.from_int)
        src_exprs = [w.expr for w in src]
        out_exprs = [w.expr for w in out]
        bad = [
            z3_get_bit(out_exprs, i) != z3_get_bit(src_exprs, i) for i in range(size)
        ]
        bad.append(z3.Not(z3_tail_zero_cond(out_exprs, size)))
        assert_z3_unsat(bad, f"mask_last_word(size={size})")

        tm = bz.TermManager()
        bz_const = BitwuzlaBV64.make_const(tm)
        bsrc = [BitwuzlaBV64.var(tm, f"w{i}") for i in range(n_words)]
        bout = list(bsrc)
        mask_last_word(bout, size, bz_const)
        bsrc_t = [w.term for w in bsrc]
        bout_t = [w.term for w in bout]
        bad_bz = [
            tm.mk_term(
                bz.Kind.DISTINCT, [bz_get_bit(tm, bout_t, i), bz_get_bit(tm, bsrc_t, i)]
            )
            for i in range(size)
        ]
        bad_bz.extend(bz_tail_nonzero_terms(tm, bout_t, size))
        assert_bz_unsat(tm, bad_bz, f"mask_last_word(size={size})")


def verify_extract_slice_words() -> None:
    """Proves ``extract_slice_words`` refines bit slicing and preserves R2/R3."""
    cases = [
        (64, 0, 1),
        (64, 0, 64),
        (64, 1, 64),
        (64, 7, 39),
        (128, 0, 128),
        (128, 1, 127),
        (128, 7, 71),
        (128, 31, 95),
        (128, 63, 128),
        (128, 64, 128),
        (128, 65, 120),
        (192, 5, 190),
        (256, 63, 193),
        (256, 64, 192),
    ]
    for size, start, stop in cases:
        n_words = words_needed(size)
        slice_len = stop - start
        src = [Z3BV64.var(f"s{i}") for i in range(n_words)]
        out = extract_slice_words(src, start, stop, Z3BV64.from_int)
        check_r2_length(len(out), slice_len, f"extract_slice({start}:{stop})")
        src_e = [w.expr for w in src]
        out_e = [w.expr for w in out]
        bad = [
            z3_get_bit(out_e, j) != z3_get_bit(src_e, start + j)
            for j in range(slice_len)
        ]
        bad.append(z3.Not(z3_tail_zero_cond(out_e, slice_len)))
        assert_z3_unsat(bad, f"extract_slice_words({size}, {start}, {stop})")

    # Cross-check cross-word cases in Bitwuzla
    for size, start, stop in [
        (128, 1, 127),
        (128, 7, 71),
        (128, 63, 128),
        (192, 5, 190),
    ]:
        tm = bz.TermManager()
        bz_const = BitwuzlaBV64.make_const(tm)
        n_words = words_needed(size)
        slice_len = stop - start
        bsrc = [BitwuzlaBV64.var(tm, f"s{i}") for i in range(n_words)]
        bout = extract_slice_words(bsrc, start, stop, bz_const)
        bsrc_t = [w.term for w in bsrc]
        bout_t = [w.term for w in bout]
        bad_bz = [
            tm.mk_term(
                bz.Kind.DISTINCT,
                [bz_get_bit(tm, bout_t, j), bz_get_bit(tm, bsrc_t, start + j)],
            )
            for j in range(slice_len)
        ]
        bad_bz.extend(bz_tail_nonzero_terms(tm, bout_t, slice_len))
        assert_bz_unsat(tm, bad_bz, f"extract_slice_words({size}, {start}, {stop})")


def verify_shift_left_words() -> None:
    """Proves ``shift_left_words`` matches bit-level logical left shift and R3."""
    sizes = [1, 63, 64, 65, 127, 128, 190]
    shifts = [1, 7, 32, 63, 64, 65, 127, 128, 200]
    zero = z3.BitVecVal(0, 1)
    for size in sizes:
        n_words = words_needed(size)
        for n in shifts:
            src = [Z3BV64.var(f"w{i}") for i in range(n_words)]
            out = shift_left_words(src, size, n, Z3BV64.from_int)
            check_r2_length(len(out), size, f"shift_left({size}, {n})")
            src_e = [w.expr for w in src]
            out_e = [w.expr for w in out]
            bad = [
                z3_get_bit(out_e, i)
                != (z3_get_bit(src_e, i + n) if i + n < size else zero)
                for i in range(size)
            ]
            bad.append(z3.Not(z3_tail_zero_cond(out_e, size)))
            assert_z3_unsat(bad, f"shift_left_words(size={size}, n={n})")

    # Cross-check representative cross-word cases in Bitwuzla
    for size, n in [(65, 1), (127, 7), (128, 64), (190, 65)]:
        tm = bz.TermManager()
        bz_const = BitwuzlaBV64.make_const(tm)
        n_words = words_needed(size)
        bsrc = [BitwuzlaBV64.var(tm, f"w{i}") for i in range(n_words)]
        bout = shift_left_words(bsrc, size, n, bz_const)
        bsrc_t = [w.term for w in bsrc]
        bout_t = [w.term for w in bout]
        bzero = tm.mk_bv_value(tm.mk_bv_sort(1), 0)
        bad_bz = [
            tm.mk_term(
                bz.Kind.DISTINCT,
                [
                    bz_get_bit(tm, bout_t, i),
                    bz_get_bit(tm, bsrc_t, i + n) if i + n < size else bzero,
                ],
            )
            for i in range(size)
        ]
        bad_bz.extend(bz_tail_nonzero_terms(tm, bout_t, size))
        assert_bz_unsat(tm, bad_bz, f"shift_left_words(size={size}, n={n})")


def verify_shift_right_words() -> None:
    """Proves ``shift_right_words`` matches bit-level logical right shift and R3."""
    sizes = [1, 63, 64, 65, 127, 128, 190]
    shifts = [1, 7, 32, 63, 64, 65, 127, 128, 200]
    zero = z3.BitVecVal(0, 1)
    for size in sizes:
        n_words = words_needed(size)
        for n in shifts:
            src = [Z3BV64.var(f"w{i}") for i in range(n_words)]
            out = shift_right_words(src, size, n, Z3BV64.from_int)
            check_r2_length(len(out), size, f"shift_right({size}, {n})")
            src_e = [w.expr for w in src]
            out_e = [w.expr for w in out]
            bad = [
                z3_get_bit(out_e, i) != (z3_get_bit(src_e, i - n) if i >= n else zero)
                for i in range(size)
            ]
            bad.append(z3.Not(z3_tail_zero_cond(out_e, size)))
            assert_z3_unsat(bad, f"shift_right_words(size={size}, n={n})")

    for size, n in [(3, 1), (65, 1), (127, 7), (128, 64), (190, 65)]:
        tm = bz.TermManager()
        bz_const = BitwuzlaBV64.make_const(tm)
        n_words = words_needed(size)
        bsrc = [BitwuzlaBV64.var(tm, f"w{i}") for i in range(n_words)]
        bout = shift_right_words(bsrc, size, n, bz_const)
        bsrc_t = [w.term for w in bsrc]
        bout_t = [w.term for w in bout]
        bzero = tm.mk_bv_value(tm.mk_bv_sort(1), 0)
        bad_bz = [
            tm.mk_term(
                bz.Kind.DISTINCT,
                [
                    bz_get_bit(tm, bout_t, i),
                    bz_get_bit(tm, bsrc_t, i - n) if i >= n else bzero,
                ],
            )
            for i in range(size)
        ]
        bad_bz.extend(bz_tail_nonzero_terms(tm, bout_t, size))
        assert_bz_unsat(tm, bad_bz, f"shift_right_words(size={size}, n={n})")


def verify_pad_left_words() -> None:
    """Proves ``pad_left_words`` prepends ``n`` zeros and preserves bits and R2/R3."""
    zero = z3.BitVecVal(0, 1)
    for size in [0, 1, 63, 64, 65, 128, 192]:
        n_words = words_needed(size)
        for n in [1, 7, 63, 64, 65, 128]:
            src = [Z3BV64.var(f"p{i}") for i in range(n_words)]
            out = pad_left_words(src, size, n, Z3BV64.from_int)
            total = size + n
            check_r2_length(len(out), total, f"pad_left({size}, {n})")
            src_e = [w.expr for w in src]
            out_e = [w.expr for w in out]
            bad = [
                z3_get_bit(out_e, i) != (zero if i < n else z3_get_bit(src_e, i - n))
                for i in range(total)
            ]
            bad.append(z3.Not(z3_tail_zero_cond(out_e, total)))
            assert_z3_unsat(bad, f"pad_left_words(size={size}, n={n})")


def verify_append_words_inplace() -> None:
    """Proves ``append_words_inplace`` refines bit concatenation incl. self-aliasing."""
    pairs = [
        (0, 1),
        (1, 1),
        (7, 63),
        (63, 65),
        (64, 64),
        (65, 70),
        (70, 70),
        (128, 128),
    ]
    for left_size, right_size in pairs:
        orig_left = [Z3BV64.var(f"l{i}") for i in range(words_needed(left_size))]
        dst = list(orig_left)
        right = [Z3BV64.var(f"r{i}") for i in range(words_needed(right_size))]
        append_words_inplace(dst, left_size, right, right_size, Z3BV64.from_int)
        total = left_size + right_size
        check_r2_length(len(dst), total, f"append_inplace({left_size}, {right_size})")
        left_e = [w.expr for w in orig_left]
        right_e = [w.expr for w in right]
        out_e = [w.expr for w in dst]
        bad = [
            z3_get_bit(out_e, i)
            != (
                z3_get_bit(left_e, i)
                if i < left_size
                else z3_get_bit(right_e, i - left_size)
            )
            for i in range(total)
        ]
        bad.append(z3.Not(z3_tail_zero_cond(out_e, total)))
        assert_z3_unsat(bad, f"append_words_inplace({left_size}, {right_size})")

    # Explicit self-aliasing proof: append_words_inplace(vec, size, vec, size)
    for size in [1, 3, 63, 64, 70, 128]:
        orig = [Z3BV64.var(f"a{i}") for i in range(words_needed(size))]
        vec = list(orig)
        append_words_inplace(vec, size, vec, size, Z3BV64.from_int)
        total = size * 2
        check_r2_length(len(vec), total, f"self_append_inplace({size})")
        orig_e = [w.expr for w in orig]
        out_e = [w.expr for w in vec]
        bad = [
            z3_get_bit(out_e, i) != z3_get_bit(orig_e, i if i < size else i - size)
            for i in range(total)
        ]
        bad.append(z3.Not(z3_tail_zero_cond(out_e, total)))
        assert_z3_unsat(bad, f"self_append_words_inplace({size})")

    # Bitwuzla cross-check on unaligned cross-word append and self-aliasing
    for left_size, right_size in [(7, 63), (65, 70)]:
        tm = bz.TermManager()
        bz_const = BitwuzlaBV64.make_const(tm)
        orig_bl = [
            BitwuzlaBV64.var(tm, f"l{i}") for i in range(words_needed(left_size))
        ]
        bdst = list(orig_bl)
        br = [BitwuzlaBV64.var(tm, f"r{i}") for i in range(words_needed(right_size))]
        append_words_inplace(bdst, left_size, br, right_size, bz_const)
        total = left_size + right_size
        bl_t = [w.term for w in orig_bl]
        br_t = [w.term for w in br]
        bout_t = [w.term for w in bdst]
        bad_bz = [
            tm.mk_term(
                bz.Kind.DISTINCT,
                [
                    bz_get_bit(tm, bout_t, i),
                    bz_get_bit(tm, bl_t, i)
                    if i < left_size
                    else bz_get_bit(tm, br_t, i - left_size),
                ],
            )
            for i in range(total)
        ]
        bad_bz.extend(bz_tail_nonzero_terms(tm, bout_t, total))
        assert_bz_unsat(tm, bad_bz, f"append_words_inplace({left_size}, {right_size})")


def verify_invert_and_bitwise_words() -> None:
    """Proves ``invert_words`` and ``bitwise_binary_words`` refine bit specs and R3."""
    ops: tuple[Literal["and", "or", "xor"], ...] = ("and", "or", "xor")
    for size in [0, 1, 63, 64, 65, 128, 190]:
        n_words = words_needed(size)
        left = [Z3BV64.var(f"l{i}") for i in range(n_words)]
        right = [Z3BV64.var(f"r{i}") for i in range(n_words)]
        left_e = [w.expr for w in left]
        right_e = [w.expr for w in right]

        inv_out = invert_words(left, size, Z3BV64.from_int)
        check_r2_length(len(inv_out), size, f"invert({size})")
        inv_e = [w.expr for w in inv_out]
        bad_inv = [z3_get_bit(inv_e, i) != ~z3_get_bit(left_e, i) for i in range(size)]
        bad_inv.append(z3.Not(z3_tail_zero_cond(inv_e, size)))
        assert_z3_unsat(bad_inv, f"invert_words({size})")

        for op in ops:
            out = bitwise_binary_words(left, right, size, op, Z3BV64.from_int)
            check_r2_length(len(out), size, f"bitwise_{op}({size})")
            out_e = [w.expr for w in out]
            bad_op = []
            for i in range(size):
                lb = z3_get_bit(left_e, i)
                rb = z3_get_bit(right_e, i)
                if op == "and":
                    expected = lb & rb
                elif op == "or":
                    expected = lb | rb
                else:
                    expected = lb ^ rb
                bad_op.append(z3_get_bit(out_e, i) != expected)
            bad_op.append(z3.Not(z3_tail_zero_cond(out_e, size)))
            assert_z3_unsat(bad_op, f"bitwise_binary_words({op}, {size})")


def main() -> None:
    """Runs all Layer 2 SMT QF_BV word-kernel proofs (Z3 + Bitwuzla)."""
    checks = [
        ("bitrev64_bijection (Z3 + Bitwuzla)", verify_bitrev64_bijection),
        ("mask_last_word (Z3 + Bitwuzla)", verify_mask_last_word),
        ("extract_slice_words (Z3 + Bitwuzla)", verify_extract_slice_words),
        ("shift_left_words (Z3 + Bitwuzla)", verify_shift_left_words),
        ("shift_right_words (Z3 + Bitwuzla)", verify_shift_right_words),
        ("pad_left_words (Z3)", verify_pad_left_words),
        (
            "append_words_inplace + self-alias (Z3 + Bitwuzla)",
            verify_append_words_inplace,
        ),
        ("invert_words + bitwise_binary_words (Z3)", verify_invert_and_bitwise_words),
    ]
    for name, fn in checks:
        fn()
        print(f"PASS: {name}")


if __name__ == "__main__":
    main()
