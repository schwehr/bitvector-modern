"""SMT QF_BV and exhaustive verification for GF(2) / GF(2^n) kernels."""

import bitwuzla as bz
import z3

from BitVector import BitVector
from BitVector._kernels import gf2_divmod_int, gf2_mul_int
from verification.smt.spec import assert_bz_unsat, assert_z3_unsat

AES_MODULUS = 0x11B  # x^8 + x^4 + x^3 + x + 1


def _z3_clmul(a: z3.BitVecRef, b: z3.BitVecRef, width: int) -> z3.BitVecRef:
    out_width = width * 2
    a_ext = z3.ZeroExt(width, a)
    acc: z3.BitVecRef = z3.BitVecVal(0, out_width)
    for i in range(width):
        bit = z3.Extract(i, i, b)
        acc = z3.If(bit == z3.BitVecVal(1, 1), acc ^ (a_ext << i), acc)
    return acc


def _z3_gf2_reduce(poly: z3.BitVecRef, mod: int, mod_deg: int) -> z3.BitVecRef:
    width = poly.size()
    mod_bv = z3.BitVecVal(mod, width)
    rem = poly
    for deg in range(width - 1, mod_deg - 1, -1):
        shift = deg - mod_deg
        lead = z3.Extract(deg, deg, rem)
        rem = z3.If(lead == z3.BitVecVal(1, 1), rem ^ (mod_bv << shift), rem)
    return z3.Extract(mod_deg - 1, 0, rem)


def _z3_gf2_divmod_fixed(
    dividend: z3.BitVecRef,
    divisor: z3.BitVecRef,
    divisor_deg: int,
) -> tuple[z3.BitVecRef, z3.BitVecRef]:
    width = dividend.size()
    div_ext = z3.ZeroExt(width - divisor.size(), divisor)
    q: z3.BitVecRef = z3.BitVecVal(0, width)
    rem = dividend
    for deg in range(width - 1, divisor_deg - 1, -1):
        shift = deg - divisor_deg
        lead = z3.Extract(deg, deg, rem)
        q = z3.If(lead == z3.BitVecVal(1, 1), q | z3.BitVecVal(1 << shift, width), q)
        rem = z3.If(lead == z3.BitVecVal(1, 1), rem ^ (div_ext << shift), rem)
    return q, rem


def _ref_clmul8(a: int, b: int) -> int:
    """Exact integer evaluator of ``_z3_clmul(..., 8)`` / ``_bz_clmul8``."""
    acc = 0
    for i in range(8):
        if (b >> i) & 1:
            acc ^= a << i
    return acc


def _ref_aes_reduce(poly: int) -> int:
    """Exact integer evaluator of ``_z3_gf2_reduce(..., AES_MODULUS, 8)``."""
    rem = poly
    for deg in range(15, 7, -1):
        if (rem >> deg) & 1:
            rem ^= AES_MODULUS << (deg - 8)
    return rem & 0xFF


def verify_runtime_gf2_correspondence() -> None:
    """Proves runtime GF(2^8) kernels match the SMT reference models on all 2^16 pairs.

    Exhaustively checks ``gf2_mul_int`` and ``gf2_divmod_int`` (mod ``0x11B``)
    over all ``256 * 256`` 8-bit operand pairs, and cross-checks
    ``BitVector.gf_multiply`` / ``BitVector.gf_multiply_modular`` on all basis
    pairs plus boundary values.
    """
    for a in range(256):
        for b in range(256):
            ref_prod = _ref_clmul8(a, b)
            run_prod = gf2_mul_int(a, b)
            if run_prod != ref_prod:
                raise AssertionError(
                    f"gf2_mul_int mismatch for ({a:#x}, {b:#x}): "
                    f"{run_prod:#x} != {ref_prod:#x}"
                )
            ref_rem = _ref_aes_reduce(ref_prod)
            run_rem = gf2_divmod_int(run_prod, AES_MODULUS)[1]
            if run_rem != ref_rem:
                raise AssertionError(
                    f"gf2_divmod_int AES reduction mismatch for ({a:#x}, {b:#x}): "
                    f"{run_rem:#x} != {ref_rem:#x}"
                )

    mod_bv = BitVector.from_int(AES_MODULUS, size=9)
    probe_values = sorted({*(1 << i for i in range(8)), 0, 1, 2, 0x57, 0x83, 0xFF})
    for a in probe_values:
        bv_a = BitVector.from_int(a, size=8)
        for b in probe_values:
            bv_b = BitVector.from_int(b, size=8)
            expected_prod = _ref_clmul8(a, b)
            if int(bv_a.gf_multiply(bv_b)) != expected_prod:
                raise AssertionError(
                    f"BitVector.gf_multiply mismatch for ({a:#x}, {b:#x})"
                )
            expected_rem = _ref_aes_reduce(expected_prod)
            if int(bv_a.gf_multiply_modular(bv_b, mod_bv, 8)) != expected_rem:
                raise AssertionError(
                    f"BitVector.gf_multiply_modular mismatch for ({a:#x}, {b:#x})"
                )


def verify_clmul_axioms() -> None:
    """Proves GF(2)[x] reference carry-less multiply axioms (w=4, 8, 16) in Z3.

    Runtime correspondence to ``_z3_clmul`` is proved exhaustively for all
    8-bit operand pairs in :func:`verify_runtime_gf2_correspondence` and tested
    via Hypothesis for wider polynomials in ``tests/test_invariants.py``.
    """
    for width in (4, 8, 16):
        a, b, c = z3.BitVecs("a b c", width)
        one = z3.BitVecVal(1, width)
        zero = z3.BitVecVal(0, width)
        assert_z3_unsat(
            [_z3_clmul(a, b, width) != _z3_clmul(b, a, width)],
            f"clmul_comm(w={width})",
        )
        assert_z3_unsat(
            [
                _z3_clmul(a, b ^ c, width)
                != (_z3_clmul(a, b, width) ^ _z3_clmul(a, c, width))
            ],
            f"clmul_distrib(w={width})",
        )
        assert_z3_unsat(
            [_z3_clmul(a, zero, width) != z3.BitVecVal(0, width * 2)],
            f"clmul_zero(w={width})",
        )
        assert_z3_unsat(
            [_z3_clmul(a, one, width) != z3.ZeroExt(width, a)],
            f"clmul_one(w={width})",
        )


def verify_gf2_division_identity() -> None:
    """Proves a = q*m ^ r and deg(r) < deg(m) for all 8-bit a and nonzero 5-bit m."""
    for divisor_val in range(1, 32):
        div_deg = divisor_val.bit_length() - 1
        a = z3.BitVec("a", 8)
        m = z3.BitVecVal(divisor_val, 8)
        q, r = _z3_gf2_divmod_fixed(a, m, div_deg)
        prod = _z3_clmul(q, m, 8)
        reconstructed = z3.Extract(7, 0, prod) ^ r
        high_prod_nonzero = z3.Extract(15, 8, prod) != z3.BitVecVal(0, 8)
        bad = [reconstructed != a, high_prod_nonzero]
        if div_deg < 8:
            bad.append(z3.LShR(r, z3.BitVecVal(div_deg, 8)) != z3.BitVecVal(0, 8))
        assert_z3_unsat(bad, f"gf2_divmod_identity(divisor={divisor_val})")

    # Exhaustive check of runtime gf2_divmod_int over 8-bit a and 1..31 m
    for divisor_val in range(1, 32):
        for dividend_val in range(256):
            q_i, r_i = gf2_divmod_int(dividend_val, divisor_val)
            if (gf2_mul_int(q_i, divisor_val) ^ r_i) != dividend_val:
                raise AssertionError(
                    f"gf2_divmod_int identity failed for {dividend_val} / {divisor_val}"
                )
            if r_i.bit_length() >= divisor_val.bit_length():
                raise AssertionError(
                    f"gf2_divmod_int degree bound failed for {dividend_val} / {divisor_val}"
                )


def _bz_clmul8(tm: bz.TermManager, a: bz.Term, b: bz.Term) -> bz.Term:
    sort16 = tm.mk_bv_sort(16)
    a16 = tm.mk_term(bz.Kind.BV_ZERO_EXTEND, [a], [8])
    acc = tm.mk_bv_value(sort16, 0)
    one1 = tm.mk_bv_value(tm.mk_bv_sort(1), 1)
    for i in range(8):
        bit = tm.mk_term(bz.Kind.BV_EXTRACT, [b], [i, i])
        cond = tm.mk_term(bz.Kind.EQUAL, [bit, one1])
        shifted = tm.mk_term(bz.Kind.BV_SHL, [a16, tm.mk_bv_value(sort16, i)])
        xored = tm.mk_term(bz.Kind.BV_XOR, [acc, shifted])
        acc = tm.mk_term(bz.Kind.ITE, [cond, xored, acc])
    return acc


def _bz_aes_mul(tm: bz.TermManager, a: bz.Term, b: bz.Term) -> bz.Term:
    sort16 = tm.mk_bv_sort(16)
    mod16 = tm.mk_bv_value(sort16, AES_MODULUS)
    one1 = tm.mk_bv_value(tm.mk_bv_sort(1), 1)
    rem = _bz_clmul8(tm, a, b)
    for deg in range(15, 7, -1):
        lead = tm.mk_term(bz.Kind.BV_EXTRACT, [rem], [deg, deg])
        cond = tm.mk_term(bz.Kind.EQUAL, [lead, one1])
        shifted = tm.mk_term(bz.Kind.BV_SHL, [mod16, tm.mk_bv_value(sort16, deg - 8)])
        xored = tm.mk_term(bz.Kind.BV_XOR, [rem, shifted])
        rem = tm.mk_term(bz.Kind.ITE, [cond, xored, rem])
    return tm.mk_term(bz.Kind.BV_EXTRACT, [rem], [7, 0])


def verify_aes_gf256_axioms() -> None:
    """Proves GF(2^8) field axioms mod 0x11B in Z3 and Bitwuzla plus inverse table."""
    a, b = z3.BitVecs("a b", 8)
    one = z3.BitVecVal(1, 8)

    def mul(x: z3.BitVecRef, y: z3.BitVecRef) -> z3.BitVecRef:
        return _z3_gf2_reduce(_z3_clmul(x, y, 8), AES_MODULUS, 8)

    # Commutativity and multiplicative identity in Z3
    assert_z3_unsat([mul(a, b) != mul(b, a)], "aes_mul_comm")
    assert_z3_unsat([mul(a, one) != a], "aes_mul_identity")

    # Cross-check commutativity and prove distributivity in Bitwuzla
    # (Bitwuzla's SAT/rewrite engine discharges GF(2^8) distributivity much
    # faster than Z3's bit-blaster.)
    tm = bz.TermManager()
    sort8 = tm.mk_bv_sort(8)
    ba = tm.mk_const(sort8, "a")
    bb = tm.mk_const(sort8, "b")
    bc = tm.mk_const(sort8, "c")
    assert_bz_unsat(
        tm,
        [
            tm.mk_term(
                bz.Kind.DISTINCT, [_bz_aes_mul(tm, ba, bb), _bz_aes_mul(tm, bb, ba)]
            )
        ],
        "aes_mul_comm",
    )
    b_lhs = _bz_aes_mul(tm, ba, tm.mk_term(bz.Kind.BV_XOR, [bb, bc]))
    b_rhs = tm.mk_term(
        bz.Kind.BV_XOR, [_bz_aes_mul(tm, ba, bb), _bz_aes_mul(tm, ba, bc)]
    )
    assert_bz_unsat(
        tm,
        [tm.mk_term(bz.Kind.DISTINCT, [b_lhs, b_rhs])],
        "aes_mul_distrib",
    )

    # Exhaustively establish runtime == SMT model across all 256x256 8-bit pairs
    # before transferring SMT-proved commutativity + distributivity to the
    # runtime GF(2^8) kernels.
    verify_runtime_gf2_correspondence()

    # By commutativity + distributivity (both proved above) and runtime-model
    # correspondence, GF(2^8) mul is bilinear over F_2; associativity therefore
    # holds for all (a, b, c) iff it holds for all 8^3 = 512 basis triples.
    mod_bv = BitVector.from_int(AES_MODULUS, size=9)

    def _aes_mul_int(x: int, y: int) -> int:
        return gf2_divmod_int(gf2_mul_int(x, y), AES_MODULUS)[1]

    for i in range(8):
        ei = 1 << i
        for j in range(8):
            ej = 1 << j
            eij = _aes_mul_int(ei, ej)
            for k in range(8):
                ek = 1 << k
                if _aes_mul_int(eij, ek) != _aes_mul_int(ei, _aes_mul_int(ej, ek)):
                    raise AssertionError(
                        f"AES GF(2^8) associativity failed on basis ({i}, {j}, {k})"
                    )

    # Exhaustive check of runtime BitVector GF(2^8) inverse over all 255 nonzero elements
    for val in range(1, 256):
        elem = BitVector.from_int(val, size=8)
        inv = elem.gf_MI(mod_bv, 8)
        if not isinstance(inv, BitVector):
            raise TypeError(f"Expected GF(2^8) inverse for {val:#x}, got {inv!r}")
        prod = elem.gf_multiply_modular(inv, mod_bv, 8)
        if int(prod) != 1:
            raise AssertionError(
                f"GF(2^8) inverse check failed: {val:#x} * {int(inv):#x} = {int(prod):#x}"
            )


def main() -> None:
    """Runs all Layer 2 SMT QF_BV and exhaustive GF(2^n) checks."""
    checks = [
        ("clmul_axioms w=4,8,16 reference spec (Z3)", verify_clmul_axioms),
        ("gf2_divmod_identity (Z3 + exhaustive 8x5)", verify_gf2_division_identity),
        (
            "runtime GF(2^8) correspondence (256x256 + BitVector)",
            verify_runtime_gf2_correspondence,
        ),
        (
            "aes_gf256_axioms + 255 inverses (Z3 + Bitwuzla + runtime)",
            verify_aes_gf256_axioms,
        ),
    ]
    for name, fn in checks:
        fn()
        print(f"PASS: {name}")


if __name__ == "__main__":
    main()
