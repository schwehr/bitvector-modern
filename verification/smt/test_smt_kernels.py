"""Pytest bridge exposing SMT QF_BV kernel proofs for mutmut mutation testing."""

from verification.smt import verify_gf2, verify_words


def test_smt_bitrev64_bijection() -> None:
    """Checks 64-bit BIT_REV_8 reversal bijection in Z3 and Bitwuzla."""
    verify_words.verify_bitrev64_bijection()


def test_smt_mask_last_word() -> None:
    """Checks mask_last_word establishes R3 and preserves valid bits."""
    verify_words.verify_mask_last_word()


def test_smt_extract_slice_words() -> None:
    """Checks extract_slice_words refines bit slicing and preserves R2/R3."""
    verify_words.verify_extract_slice_words()


def test_smt_shift_left_words() -> None:
    """Checks shift_left_words matches bit-level logical left shift and R3."""
    verify_words.verify_shift_left_words()


def test_smt_shift_right_words() -> None:
    """Checks shift_right_words matches bit-level logical right shift and R3."""
    verify_words.verify_shift_right_words()


def test_smt_pad_left_words() -> None:
    """Checks pad_left_words prepends zeros and preserves bits and R2/R3."""
    verify_words.verify_pad_left_words()


def test_smt_append_words_inplace() -> None:
    """Checks append_words_inplace refines concatenation including self-aliasing."""
    verify_words.verify_append_words_inplace()


def test_smt_invert_and_bitwise_words() -> None:
    """Checks invert_words and bitwise_binary_words refine bit specs and R3."""
    verify_words.verify_invert_and_bitwise_words()


def test_smt_gf2_divmod_identity() -> None:
    """Checks GF(2) division identity and degree bound via Z3 and exhaustive check."""
    verify_gf2.verify_gf2_division_identity()


def test_smt_runtime_gf2_correspondence() -> None:
    """Checks runtime GF(2^8) kernels match SMT reference models on all 2^16 pairs."""
    verify_gf2.verify_runtime_gf2_correspondence()
