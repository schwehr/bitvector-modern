# SPDX-License-Identifier: PSF-2.0

"""Pure 64-bit word and GF(2) polynomial kernels for BitVector.

These stateless kernels accept any word type satisfying :class:`Word` (Python
``int`` at runtime, or symbolic 64-bit bit-vectors under SMT verification) so
the exact same code runs in production and in ``QF_BV`` equivalence proofs.
All masks are unsigned (``WORD_MASK ^ mask`` rather than ``~mask``) and all
shift amounts stay strictly within ``[0, WORD_BITS)``.
"""

from collections.abc import Callable, MutableSequence, Sequence
from typing import Literal, Protocol, Self

WORD_BITS: int = 64
WORD_SHIFT: int = 6
WORD_BIT_MASK: int = WORD_BITS - 1
WORD_MASK: int = (1 << WORD_BITS) - 1

# Lookup table for 8-bit bit-reversal used in word/byte integer conversion.
BIT_REV_8: bytes = bytes(
    sum(((b >> i) & 1) << (7 - i) for i in range(8)) for b in range(256)
)


class Word(Protocol):
    """Structural interface for unsigned 64-bit words.

    Satisfied by Python ``int`` at runtime and by symbolic ``BV64`` wrappers
    during SMT verification.
    """

    def __and__(self, other: Self, /) -> Self: ...
    def __or__(self, other: Self, /) -> Self: ...
    def __xor__(self, other: Self, /) -> Self: ...
    def __lshift__(self, shift: int, /) -> Self: ...
    def __rshift__(self, shift: int, /) -> Self: ...


def words_needed(size: int) -> int:
    """Returns the exact number of 64-bit words required to store ``size`` bits.

    Args:
        size: Non-negative number of bits.

    Returns:
        ``ceil(size / 64)``.

    """
    return (size + WORD_BIT_MASK) // WORD_BITS


def identity_word(value: int) -> int:
    """Returns ``value`` unchanged as the runtime ``int`` word constructor.

    Args:
        value: Unsigned 64-bit constant integer.

    Returns:
        The same integer value.

    """
    return value


def mask_last_word[W: Word](
    words: MutableSequence[W],
    size: int,
    const: Callable[[int], W],
) -> None:
    """Clears unused trailing padding bits in the final word in-place.

    Args:
        words: Packed LSB-first word buffer.
        size: Logical bit length of the vector.
        const: Constructor mapping an unsigned 64-bit integer to ``W``.

    """
    if not words:
        return
    rem = size & WORD_BIT_MASK
    if rem != 0:
        words[-1] = words[-1] & const((1 << rem) - 1)


def extract_slice_words[W: Word](
    words: Sequence[W],
    start: int,
    stop: int,
    const: Callable[[int], W],
) -> list[W]:
    """Extracts packed words for logical bit range ``[start, stop)``.

    Precondition: ``0 <= start < stop`` and ``stop <= len(words) * WORD_BITS``.

    Args:
        words: Source packed LSB-first word buffer.
        start: Inclusive start bit index.
        stop: Exclusive stop bit index.
        const: Constructor mapping an unsigned 64-bit integer to ``W``.

    Returns:
        A freshly allocated word list satisfying ``R2`` and ``R3``.

    """
    slice_len = stop - start
    w_start = start >> WORD_SHIFT
    shift = start & WORD_BIT_MASK
    num_words = words_needed(slice_len)

    if shift == 0:
        out = list(words[w_start : w_start + num_words])
    else:
        n_vec = len(words)
        mask_shift = const((1 << shift) - 1)
        inv_shift = WORD_BITS - shift
        zero = const(0)
        out = [
            (words[w_start + i] >> shift)
            | (
                ((words[w_start + i + 1] & mask_shift) << inv_shift)
                if w_start + i + 1 < n_vec
                else zero
            )
            for i in range(num_words)
        ]

    mask_last_word(out, slice_len, const)
    return out


def shift_left_words[W: Word](
    words: Sequence[W],
    size: int,
    n: int,
    const: Callable[[int], W],
) -> list[W]:
    # pylint: disable=too-many-locals
    """Logically shifts a ``size``-bit vector left by ``n`` bits (zero-fill right).

    In this library's indexing, bit ``0`` is the leftmost bit, so shifting left
    moves bit ``i + n`` into position ``i`` and fills positions
    ``[max(0, size - n), size)`` with zeros. Precondition: ``n > 0``.

    Args:
        words: Source packed LSB-first word buffer.
        size: Logical bit length of the vector.
        n: Positive number of bit positions to shift left.
        const: Constructor mapping an unsigned 64-bit integer to ``W``.

    Returns:
        A freshly allocated word list of length ``len(words)``.

    """
    n_words = len(words)
    zero = const(0)
    out = [zero] * n_words

    word_shift = n >> WORD_SHIFT
    bit_shift = n & WORD_BIT_MASK

    if bit_shift == 0:
        for i in range(n_words - word_shift):
            out[i] = words[i + word_shift]
    else:
        low_mask = const((1 << bit_shift) - 1)
        inv_shift = WORD_BITS - bit_shift
        for i in range(n_words - word_shift):
            val = words[i + word_shift] >> bit_shift
            if i + word_shift + 1 < n_words:
                val = val | ((words[i + word_shift + 1] & low_mask) << inv_shift)
            out[i] = val

    clear_from = max(0, size - n)
    clear_word = clear_from >> WORD_SHIFT
    clear_bit = clear_from & WORD_BIT_MASK
    if clear_word < n_words:
        out[clear_word] = out[clear_word] & const((1 << clear_bit) - 1)
        for i in range(clear_word + 1, n_words):
            out[i] = zero

    return out


def shift_right_words[W: Word](
    words: Sequence[W],
    size: int,
    n: int,
    const: Callable[[int], W],
) -> list[W]:
    # pylint: disable=too-many-locals
    """Logically shifts a ``size``-bit vector right by ``n`` bits (zero-fill left).

    Bit ``i - n`` moves into position ``i`` and positions
    ``[0, min(size, n))`` are filled with zeros. Precondition: ``n > 0``.

    Args:
        words: Source packed LSB-first word buffer.
        size: Logical bit length of the vector.
        n: Positive number of bit positions to shift right.
        const: Constructor mapping an unsigned 64-bit integer to ``W``.

    Returns:
        A freshly allocated word list of length ``len(words)`` satisfying ``R3``.

    """
    n_words = len(words)
    zero = const(0)
    word_mask = const(WORD_MASK)
    out = [zero] * n_words

    word_shift = n >> WORD_SHIFT
    bit_shift = n & WORD_BIT_MASK

    if bit_shift == 0:
        for i in range(word_shift, n_words):
            out[i] = words[i - word_shift]
    else:
        inv_shift = WORD_BITS - bit_shift
        for i in range(word_shift, n_words):
            val = (words[i - word_shift] << bit_shift) & word_mask
            if i - word_shift - 1 >= 0:
                val = val | (words[i - word_shift - 1] >> inv_shift)
            out[i] = val

    clear_until = min(size, n)
    clear_word = clear_until >> WORD_SHIFT
    clear_bit = clear_until & WORD_BIT_MASK
    for i in range(clear_word):
        out[i] = zero
    if clear_word < n_words:
        # Use unsigned XOR complement rather than Python's signed ~mask.
        out[clear_word] = out[clear_word] & const(WORD_MASK ^ ((1 << clear_bit) - 1))

    mask_last_word(out, size, const)
    return out


def pad_left_words[W: Word](
    words: Sequence[W],
    size: int,
    n: int,
    const: Callable[[int], W],
) -> list[W]:
    # pylint: disable=too-many-locals
    """Prepends ``n`` zero bits on the left of a ``size``-bit vector.

    Precondition: ``n > 0``.

    Args:
        words: Source packed LSB-first word buffer.
        size: Logical bit length of the source vector.
        n: Positive number of zero bits to prepend.
        const: Constructor mapping an unsigned 64-bit integer to ``W``.

    Returns:
        A freshly allocated word list of length ``words_needed(size + n)``.

    """
    zero = const(0)
    if size == 0:
        return [zero] * words_needed(n)

    total_size = size + n
    out_len = words_needed(total_size)
    word_shift = n >> WORD_SHIFT
    bit_shift = n & WORD_BIT_MASK
    num_old_words = words_needed(size)
    out = [zero] * out_len

    if bit_shift == 0:
        for i in range(num_old_words):
            out[i + word_shift] = words[i]
    else:
        word_mask = const(WORD_MASK)
        shift_right = WORD_BITS - bit_shift
        for i in range(num_old_words):
            w = words[i]
            out[i + word_shift] = out[i + word_shift] | ((w << bit_shift) & word_mask)
            if i + word_shift + 1 < out_len:
                out[i + word_shift + 1] = out[i + word_shift + 1] | (w >> shift_right)

    mask_last_word(out, total_size, const)
    return out


def append_words_inplace[W: Word](
    dst: MutableSequence[W],
    dst_size: int,
    src: Sequence[W],
    src_size: int,
    const: Callable[[int], W],
) -> None:
    # pylint: disable=too-many-locals
    """Appends ``src`` (``src_size`` bits) onto ``dst`` (``dst_size`` bits) in-place.

    Only extends ``dst`` and writes words starting at ``dst_size >> WORD_SHIFT``,
    keeping repeated fixed-size appends amortized O(len(src)) instead of copying
    the existing prefix. Snapshots ``src`` only when ``dst is src`` (self-aliasing).
    Preconditions: ``src_size > 0`` and ``len(dst) == words_needed(dst_size)``.

    Args:
        dst: Destination packed LSB-first word buffer mutated in-place.
        dst_size: Logical bit length of ``dst`` before appending.
        src: Source packed LSB-first word buffer.
        src_size: Positive logical bit length of ``src``.
        const: Constructor mapping an unsigned 64-bit integer to ``W``.

    """
    if dst is src:
        src = list(src)

    total_size = dst_size + src_size
    out_len = words_needed(total_size)
    start_word = dst_size >> WORD_SHIFT
    offset = dst_size & WORD_BIT_MASK
    num_src_words = words_needed(src_size)

    if out_len > len(dst):
        zero = const(0)
        dst.extend([zero] * (out_len - len(dst)))

    if offset == 0:
        for i in range(num_src_words):
            dst[start_word + i] = src[i]
    else:
        dst[start_word] = dst[start_word] & const((1 << offset) - 1)
        word_mask = const(WORD_MASK)
        shift_right = WORD_BITS - offset
        for i in range(num_src_words):
            w = src[i]
            dst[start_word + i] = dst[start_word + i] | ((w << offset) & word_mask)
            if start_word + i + 1 < out_len:
                dst[start_word + i + 1] = dst[start_word + i + 1] | (w >> shift_right)

    mask_last_word(dst, total_size, const)


def invert_words[W: Word](
    words: Sequence[W],
    size: int,
    const: Callable[[int], W],
) -> list[W]:
    """Inverts all logical bits in a packed word buffer.

    Args:
        words: Source packed LSB-first word buffer.
        size: Logical bit length of the vector.
        const: Constructor mapping an unsigned 64-bit integer to ``W``.

    Returns:
        A freshly allocated word list with every valid bit flipped and tail
        padding cleared.

    """
    full_mask = const(WORD_MASK)
    out = [w ^ full_mask for w in words]
    mask_last_word(out, size, const)
    return out


def bitwise_binary_words[W: Word](
    left: Sequence[W],
    right: Sequence[W],
    size: int,
    op: Literal["and", "or", "xor"],
    const: Callable[[int], W],
) -> list[W]:
    """Applies a word-level binary bitwise operation to equal-length buffers.

    Args:
        left: Left operand word buffer.
        right: Right operand word buffer (same length as ``left``).
        size: Logical bit length of both operands.
        op: Operation selector: ``"and"``, ``"or"``, or ``"xor"``.
        const: Constructor mapping an unsigned 64-bit integer to ``W``.

    Returns:
        A freshly allocated word list with tail padding cleared.

    """
    if op == "and":
        out = [a & b for a, b in zip(left, right, strict=True)]
    elif op == "or":
        out = [a | b for a, b in zip(left, right, strict=True)]
    else:
        out = [a ^ b for a, b in zip(left, right, strict=True)]
    mask_last_word(out, size, const)
    return out


def gf2_mul_int(a: int, b: int) -> int:
    """Multiplies two polynomials over GF(2) encoded as non-negative integers.

    Args:
        a: First polynomial (bit ``k`` is the coefficient of ``x^k``).
        b: Second polynomial (bit ``k`` is the coefficient of ``x^k``).

    Returns:
        Carry-less polynomial product ``a * b`` in GF(2)[x].

    """
    result = 0
    while b:
        if b & 1:
            result ^= a
        a <<= 1
        b >>= 1
    return result


def gf2_divmod_int(dividend: int, divisor: int) -> tuple[int, int]:
    """Divides two polynomials over GF(2) encoded as non-negative integers.

    Satisfies ``dividend == gf2_mul_int(quotient, divisor) ^ remainder`` with
    ``remainder.bit_length() < divisor.bit_length()``.

    Args:
        dividend: Dividend polynomial.
        divisor: Non-zero divisor polynomial.

    Returns:
        Tuple ``(quotient, remainder)`` in GF(2)[x].

    Raises:
        ZeroDivisionError: If ``divisor`` is zero.

    """
    if divisor == 0:
        raise ZeroDivisionError("Modulus polynomial cannot be zero")
    divisor_bits = divisor.bit_length()
    quotient = 0
    remainder = dividend
    while remainder.bit_length() >= divisor_bits:
        shift = remainder.bit_length() - divisor_bits
        quotient |= 1 << shift
        remainder ^= divisor << shift
    return quotient, remainder
