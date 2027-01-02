# Formal Verification Analysis for `bitvector-modern`

> **Note on file naming:** The request references `bitvector.py`. In this
> repository, the implementation currently lives at
> [BitVector/BitVector.py](BitVector/BitVector.py) (2,252 lines, one class, 79
> methods including private helpers) and is scheduled in [PLAN.md](PLAN.md) §4.1
> to split into `src/BitVector/{_core.py, _gf2.py, _io.py, protocol.py}` during
> Phase 3 (`P3-1`).

This document analyzes the best way to set up formal verification for
`BitVector/BitVector.py` on Python `>=3.14` (tested locally on Python 3.14.3,
Linux `x86_64`), grounded in direct tool probes and the repository's
modernization roadmap in [PLAN.md](PLAN.md) and [TASKS.md](TASKS.md).

______________________________________________________________________

## 1. Executive Summary & Recommended Architecture

**Do not try to point a single off-the-shelf Python verifier at the entire
2,252-line `BitVector/BitVector.py`.** Direct probes on this machine show why:
`ESBMC-Python 8.9.0` rejects `array.array('Q')` during parsing; `Nagini 1.3.1`
pins `mypy==1.5.0` (conflicting with `pyproject.toml` and Python 3.14/PEP 649);
and `CrossHair` models Python `int` as Z3 `IntSort` rather than `BitVecSort`,
cannot confirm `array('Q').tobytes()`, and crashes on Python 3.14's
`map(..., strict=False)`.

Instead, the best architecture for `bitvector-modern` is a **four-layer
"Verified Core + Differential Anchor" stack**, aligned with the repository's own
roadmap so you never waste proof effort on legacy code scheduled for removal in
Phase 2:

```mermaid
flowchart TD
    A["BitVector Public API (BitVector/BitVector.py)"] --> K["Pure Word Kernels (_kernels.py)"]
    A --> V["Slice / Index / Validation Logic"]
    A --> G["GF(2^n) Polynomial Algebra"]
    A --> B["I/O, Streams, Dunders, CPython Boundary"]

    subgraph L1["Layer 1: Stateful Property + Concolic Testing (Every PR)"]
        L1T["Hypothesis RuleBasedStateMachine + HypoFuzz + mutmut"]
        L1C["hypothesis-crosshair (targeted non-array validation)"]
    end

    subgraph L2["Layer 2: SMT QF_BV Equivalence (Kernel / GF2 PRs)"]
        L2S["Dual-interpretation BV64 kernels -> Z3 / Bitwuzla / cvc5"]
    end

    subgraph L3["Layer 3: Kernel-Checked Proofs (Unbounded n & Phase 5)"]
        L3L["Lean 4.37.1 (BitVec + bv_decide + offline LRAT bv_check)"]
    end

    subgraph L4["Layer 4: Verified Rust Backend (Phase 7 / P7-1)"]
        L4R["Verus / Kani / Aeneas -> Lean 4 behind BitVectorProtocol"]
    end

    A --> L1T
    V --> L1C
    K --> L2S
    G --> L2S
    K --> L3L
    G --> L3L
    L4R -. "differential conformance fuzzing" .-> A
```

| Layer                          | Primary Tooling                                                           | Scope                                                                                              | Proof Strength                                                     | Trust Gap                                        | CI Cost                      | When to Adopt                   |
| ------------------------------ | ------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------ | ------------------------------------------------ | ---------------------------- | ------------------------------- |
| **1. Stateful & Concolic**     | `Hypothesis`, `HypoFuzz`, `hypothesis-crosshair`, `mutmut`                | Full public API, invariants `R1`–`R5`, validation edge cases                                       | Statistical + bounded path coverage                                | Minimal (runs real CPython code)                 | `< 30 s` on PR; fuzz nightly | **Now** (Phase 1)               |
| **2. SMT `QF_BV`**             | `z3-solver` + `bitwuzla` (+ `cvc5`) via dual-interpretation `_kernels.py` | 64-bit word kernels, `_BIT_REV_8`, slice/shift/add/pad, bounded GF($2^n$)                          | Exhaustive over all $2^{64k}$ bit states for $k \\in {0..4}$ words | Small (dual-int rules + CPython `array` wrapper) | `1–5 min` on kernel/GF2 PRs  | **Phase 1–2** (gate Phase 5)    |
| **3. Theorem Prover**          | `Lean 4.37.1` (`BitVec`, `bv_decide`, `bv_check` `.lrat`)                 | Arbitrary length $n \\in \\mathbb{N}$, Booth's algorithm, general $\\mathbb{F}\_2[X]$ `gf_inverse` | Kernel-checked mathematical proof (LRAT-verified SAT)              | Manual Python ↔ Lean correspondence              | Seconds with cached `.lrat`  | **Phase 3–5** (before `v1.0.0`) |
| **4. Verified Native Backend** | `Verus`, `Kani`, `Aeneas`/`Charon` → `Lean 4` (Rust/PyO3)                 | Alternative storage backend behind `BitVectorProtocol` (`P7-1` / #77)                              | Zero-gap proof on compiled implementation                          | `rustc` / PyO3 FFI boundary                      | Dedicated backend CI         | **Phase 7** (post-1.0)          |

### Why this beats a single monolithic verifier

1. **Matches the real bugs:** The worst bugs in `BitVector/BitVector.py` are
   representation-invariant leaks across word boundaries, off-by-one loop bounds
   in polynomial division, aliasing on in-place mutation, and slice/index edge
   cases — not generic null-pointer safety.
1. **Matches the existing toolchain:** It extends the repo's existing `uv`,
   `pytest`, `Hypothesis`, `HypoFuzz`, `mutmut` (planned `P4-11`), and strict
   type-checker stack rather than fighting `mypy==1.5.0` pins or JVM installs.
1. **Uses tools already installed on this workstation:** `Z3 4.16.0`,
   `Lean 4.37.1` (with `bv_decide`), `Verus`, `Kani`, and `Aeneas`/`Charon` are
   already installed locally (details in §3).
1. **Protects Phase 5 optimizations:** Every Phase 5 rewrite (`P5-1`–`P5-10`)
   can be formally proved equivalent to the simple bit-level reference model
   *before* merging.

______________________________________________________________________

## 2. Formal Specification of `BitVector`

### 2.1 Concrete state & bit-order duality

A `BitVector` instance has two slots (`__slots__ = ("_size", "vector")`, L60):

- `size: int` — logical bit count `_size`.
- `words: array.array('Q')` — packed unsigned 64-bit little-endian words
  (`ARRAY_TYPE = "Q"`, L43).

The single most error-prone property in this codebase is the **dual bit order**:

- **Internal word storage (LSB-first within each word):** Logical bit index $i
  \\in \[0, \\text{size})$ resides at word `w = i >> 6` (`i // 64`) and bit
  position `b = i & 63` within that word: $$\\text{getBit}(\\text{words}, i) =
  (\\text{words}[i \\gg 6] \\gg (i \\mathbin{&} 63)) \\mathbin{&} 1$$
- **External integer / string order (MSB-first / big-endian):** Logical bit $0$
  is the *most significant* bit of `int(bv)` and index `0` of `str(bv)`.

On a **little-endian host** (the layout decision recorded in `PLAN.md` §6,
**D5**), converting `words.tobytes()` produces byte $8w + k$ containing logical
bits $64w + 8k + 0$ (LSB) through $64w + 8k + 7$ (MSB). Translating each byte
through the 256-entry LUT `_BIT_REV_8` (L46) reverses bit order inside every
byte so byte $8w + k$ now holds logical bit $64w + 8k + 0$ in its MSB and $64w +
8k + 7$ in its LSB. Interpreting the resulting bytes as big-endian
(`int.from_bytes(..., "big")`) places bit $0$ at the top, and right-shifting by
`unused_bits = 64 * len(words) - size` removes the zero tail padding.

Formally, for a single 64-bit word $x$ and byte-reversal map $\\text{rev}\_8$:

$$\\forall i \\in \[0, 64):\\quad \\text{bit}_i(x) = \\text{bit}_{63 -
i}\\bigl(\\text{concat}\_{k=0}^{7} \\text{rev}_8(x_{8k+7..8k})\\bigr)$$

(We verified this exact 64-bit bijection as `unsat` in Z3 during tool probing;
see §3.) On a big-endian host without byteswapping, `tobytes()` reverses the
byte order within each 8-byte word and breaks this identity — which is why audit
finding **B18** exists and why **D5** standardizes on internal little-endian
layout.

### 2.2 Inductive representation invariants (`R1`–`R6`)

Every public constructor must establish, and every public mutator must preserve,
the following invariants (extending `AGENTS.md` §1 and `PLAN.md` §4.3):

| ID     | Invariant                               | Formula                                                                                                                                 |
| ------ | --------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- |
| **R1** | Non-negative size                       | $\\text{size} \\ge 0$                                                                                                                   |
| **R2** | Exact word packing (no over-allocation) | $\\text{len}(\\text{words}) = \\lceil \\text{size} / 64 \\rceil = (\\text{size} + 63) \\gg 6$                                           |
| **R3** | Zero tail padding                       | If $r = \\text{size} \\mathbin{&} 63 > 0$, then $\\text{words}[-1] \\gg r = 0$ (equivalently $\\text{words}[-1] < 2^r$)                 |
| **R4** | Word width bound                        | $\\forall w \\in \\text{words}:; 0 \\le w < 2^{64}$ (enforced at runtime by `array('Q')`, must be explicit in SMT/Lean)                 |
| **R5** | Storage uniqueness (no aliasing)        | Distinct live `BitVector` instances never share the same backing `array.array` buffer (currently violated by `copy.copy`, audit **B3**) |
| **R6** | Representation canonicality             | $\\text{from_bitstring}(\\text{str}(bv)) = bv ;\\land; \\text{from_int}(\\text{int}(bv), \\text{size}=\\text{len}(bv)) = bv$            |

### 2.3 Abstraction function & commuting refinement diagram

Define the mathematical specification type as a finite sequence of booleans:
$$\\text{Spec} = \\text{list}[\\text{bool}] \\quad (\\text{or } \\text{str}
\\text{ over } {\\text{'0'}, \\text{'1'}})$$

The abstraction function $\\alpha$ maps concrete states satisfying `R1`–`R4` to
$\\text{Spec}$: $$\\alpha(\\text{size}, \\text{words}) =
\\bigl\[,\\text{getBit}(\\text{words}, i) ;\\big|; 0 \\le i \<
\\text{size},\\bigr\]$$

and the integer interpretation is: $$\\alpha\_{\\mathbb{N}}(\\text{size},
\\text{words}) = \\sum\_{i=0}^{\\text{size}-1} \\text{getBit}(\\text{words}, i)
\\cdot 2^{\\text{size}-1-i}$$

Every operation `op` must satisfy the standard simulation / refinement diagram:

```mermaid
flowchart LR
    C1["Concrete state (size, words) satisfying R1-R4"] -- "op (packed 64-bit)" --> C2["Concrete state (size', words') satisfying R1-R4"]
    C1 -- "alpha" --> S1["Abstract bits list[bool]"]
    C2 -- "alpha" --> S2["Abstract bits list[bool]"]
    S1 -- "op_spec (reference model)" --> S2
```

For in-place operations, also prove the **frame condition** (no unintended
mutation of other live objects, e.g., `R5`, and correct semantics under
self-aliasing such as `bv += bv`, `bv &= bv`, `bv[:] = bv`).

### 2.4 Concrete bugs & subtleties confirmed on `BitVector/BitVector.py`

Four real findings from auditing and probing the current code illustrate why
this formal model matters immediately:

1. **Invariant violation propagation (`R3` leak: `shift_right_by_one` →
   `pad_from_right`).** `shift_right_by_one` (L1144–1179, audit **B11**) leaves
   a set bit in the unused tail padding of the last word. `str()` and `int()`
   hide it because they stop at `_size` or shift off `unused_bits`, but
   `pad_from_right` (L1690–1706) *relies on `R3`* and never clears the old tail:

   ```python
   bv = BitVector.from_bitstring("111")
   bv.shift_right_by_one()
   # str(bv) == "011", BUT raw bv.vector[0] == 0b1110 (bv.vector[0] >> 3 == 1)
   bv.pad_from_right(1)
   # str(bv) == "0111"  <-- WRONG! Expected "0110".
   ```

   A stateful invariant test asserting `R3` catches this on the very first step.

1. **Newly confirmed `gf_divide_by_modulus` bugs (L2065–2106).** The loop header
   at L2086 writes:

   ```python
   i = 0
   while 1:
       i = i + 1
       if i == len(num):
           break
   ```

   When `deg(mod) == 0` (i.e., `mod = '1'`, `n = 0`), division needs `len(num)`
   iterations, so breaking at `i == len(num)` exits **one iteration early**:

   - `BitVector.from_bitstring('111').gf_divide_by_modulus(BitVector.from_bitstring('1'), 0)`
     returns quotient `'110'` instead of `'111'`.
   - `BitVector.from_bitstring('1').gf_divide_by_modulus(BitVector.from_bitstring('1'), 0)`
     returns quotient `'0'` instead of `'1'`.
   - In addition, empty `num` or zero `mod` (`mod.next_set_bit(0) == -1`)
     produces out-of-range indexing or bogus degree arithmetic.

1. **Non-obvious self-aliasing in `__iadd__` (L760–818).** In `bv += bv`, when
   `start_word > 0` and `offset > 0`, iteration `i = 0` mutates
   `self.vector[start_word]` *before* a later iteration reads
   `other.vector[start_word]` (the same array!). Under current concrete tests
   (e.g., length 70 with `'1' + '0'*63 + '101010'`), `bv += bv` still returned
   the right string because the overwritten bits land at positions `>= 2*offset`
   beyond `total_size` and are masked off by `last_word_bits` (L813–815) —
   except that exact reasoning is the kind of subtle invariant argument that
   should be *proved* (or eliminated by copying on `self is other`), never
   trusted to eyeballing.

1. **Python arbitrary-precision signed complement in `shift_right` (L1258).**
   Line 1258 reads:

   ```python
   new_vec[clear_word] &= ~((1 << clear_bit) - 1)
   ```

   This works in Python because `~x` produces a negative two's-complement
   infinite-precision integer whose low 64 bits happen to match unsigned
   masking. When extracting kernels for SMT `QF_BV`, C, or Rust, rewrite this
   explicitly as `_WORD_MASK ^ ((1 << clear_bit) - 1)` so it behaves identically
   under unsigned 64-bit semantics.

Other open audit bugs directly addressed by this verification plan include
**B3** (`copy.copy` aliases `vector`), **B4** (`from_bitstring` accepts
`_`/`+`/whitespace), **B5** (`from_hex` raises `KeyError`), **B6**
(`from_string`/`get_bitvector_in_ascii` missing `encoding`), **B8**
(`permute`/`unpermute` negative/non-bijective/empty checks), **B9** (foreign
operands raise `AttributeError` instead of returning `NotImplemented`), **B13**
(`min_canonical` crashes on empty vector), and **B18/D5** (big-endian byteswap
inconsistency).

### 2.5 Method-by-method verification matrix

Line numbers refer to [BitVector/BitVector.py](BitVector/BitVector.py). Methods
marked *Skip (Phase 2 deletion)* should **not** receive proof investment.

| Tier                             | Methods (line)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | Target Verification Layer                                       | Key Properties to Prove / Check                                                                                                                                                                                                                  |
| -------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | --------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Word-level kernels**           | `_BIT_REV_8` (L46), `from_int` (L113), `_extract_slice_words` (L482), `__xor__`/`__and__`/`__or__` (L522–617), `__ixor__`/`__iand__`/`__ior__` (L618–716), `__invert__` (L717), `__iadd__` (L760), `__int__` (L932), `shift_left` (L1180), `shift_right` (L1222), `__lshift__`/`__ilshift__`/`__rshift__`/`__irshift__` (L1021–1118), `_mask_unused_bits` (L1624), `pad_from_left` (L1646), `pad_from_right` (L1690), `reset` (L1734), `bit_count` (L1760), `next_set_bit` (L1883), `rank_of_bit_set_at_index` (L1923), `is_power_of_2` (L1957), `reverse` (L1982) | **L1 + L2 (SMT) + L3 (Lean)**                                   | `R1`–`R5`, exact refinement vs. `alpha`, cross-word carry/shift boundaries, self-aliasing (`bv += bv`), `_BIT_REV_8` bijection, Phase 5 optimization equivalence                                                                                 |
| **Slice / index / validation**   | `__init__` (L64), `from_bitstring` (L196), `from_bitlist` (L211), `from_hex` (L224), `__getitem__` (L356), `_resolve_slice_range` (L382), `_get_slice` (L431), `_set_slice` (L1270), `__setitem__` (L1351), `__eq__`/`__ne__`/`__lt__`/`__le__`/`__gt__`/`__ge__` (L1454–1601)                                                                                                                                                                                                                                                                                     | **L1 (Hypothesis + CrossHair) + L2 (bounded index arithmetic)** | Exact match to Python `str` slice/step semantics (**D2**), strict exception types (`IndexError`/`ValueError`/`TypeError`), strict `from_bitstring` alphabet (**B4**), no `bool`/foreign leaks (**B9**, **B10**)                                  |
| **GF($2^n$) algebra**            | `gf_multiply` (L2042), `gf_divide_by_modulus` (L2065), `gf_multiply_modular` (L2107), `gf_MI` (L2126)                                                                                                                                                                                                                                                                                                                                                                                                                                                              | **L1 + L2 (SMT $n \\le 16$) + L3 (Lean arbitrary $n$)**         | Polynomial identity $a = q \\cdot m \\oplus r$ with $\\deg(r) < \\deg(m)$, termination, field axioms (commutativity, associativity, distributivity, inverse for irreducible $m$ e.g. AES `0x11B`), carry-less `int` equivalence (Phase 5 `P5-6`) |
| **Sequence & combinatorics**     | `__add__` (L734), `__len__` (L819), `permute` (L859), `unpermute` (L881), `__iter__` (L1391), `__reversed__` (L1404), `__deepcopy__` (L1602), `__contains__` (L1707), `jaccard_similarity`/`jaccard_distance` (L1825–1864), `hamming_distance` (L1865), `runs` (L2157), `min_canonical` (L2241)                                                                                                                                                                                                                                                                    | **L1 + L3 (Lean for Booth's `min_rotation` in Phase 5)**        | `unpermute(permute(bv, p), p) == bv` for bijections, metric axioms (non-negativity, symmetry, triangle inequality for Hamming), `min_canonical` $\\le$ all rotations and is a rotation, `copy.copy` non-aliasing (**R5**, **B3**)                |
| **I/O & Python dunder boundary** | `from_bytes` (L181), `from_string` (L238), `from_stream` (L252), `from_file_path` (L278), `write_bits_to_stream_object` (L828), `write_to_file` (L905), `get_bitvector_in_ascii` (L948), `get_bitvector_in_hex` (L978), `__str__` (L1424), `__format__` (L1435), `_resize_pad_from_left` (L1632)                                                                                                                                                                                                                                                                   | **L1 (property round-trips + `tmp_path`)**                      | Byte/hex/UTF-8 round-trips (**B6**), chunked `from_file_path` == `from_bytes` independent of chunk size, `format` spec compliance; OS/filesystem behavior stays outside formal proofs                                                            |
| **Skip (Phase 2 deletions)**     | `divide_into_two` (L843, `L10`), `shift_left_by_one` (L1119, `L5`), `shift_right_by_one` (L1144, `L5`), `set_value` (L1779, `L9`), `bit_count_sparse` (L1805, `L6`), `is_power_of_2_sparse` (L1971, `L6`), `gcd` (L1995, `L7`), `multiplicative_inverse` (L2013, `L7`), `test_for_primality` (L2186, `L7`), `gen_random_bits` (L2222, `L8`)                                                                                                                                                                                                                        | *Skip* (verify B11 fix in Phase 1 only via L1)                  | Slated for removal in `TASKS.md` Phase 2 (`P2-4`–`P2-8`)                                                                                                                                                                                         |

______________________________________________________________________

## 3. Empirical Evaluation of Formal Verification Tools (Python 3.14.3)

All probes below were run locally on Linux `x86_64` with Python `3.14.3`
(`uv pip compile --python 3.14`, `uvx --no-build`, and locally installed
binaries).

| Tool                                                                   | Python 3.14 Status (Verified)                                                                                                   | Bit-Vector Support                                        | `array('Q')` / `tobytes()`                                 | Verdict                                                                               |
| ---------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------- | ---------------------------------------------------------- | ------------------------------------------------------------------------------------- |
| **`z3-solver` (`5.5.0.0`) + `bitwuzla` (`0.11.1`) + `cvc5` (`1.5.0`)** | Pre-built 3.14 wheels verified (`z3-solver` & `bitwuzla` tested with `--no-build`); local `Z3 4.16.0` also at `~/.local/bin/z3` | Native, exact `QF_BV` (64-bit+)                           | N/A — verify extracted word kernels                        | **Adopt (Layer 2 primary)**                                                           |
| **`Hypothesis` + `HypoFuzz`**                                          | Already in `pyproject.toml` and active in CI                                                                                    | Concrete CPython execution (full precision)               | Exact (runs real CPython)                                  | **Adopt (Layer 1 primary)**                                                           |
| **`hypothesis-crosshair` + `crosshair-tool` (`0.0.118` / `0.0.119`)**  | Pre-built 3.14 wheels verified; `@settings(backend="crosshair")` passed on `from_bitstring`/`str`                               | Weak — models `int` as Z3 `IntSort`                       | Partial (`array('Q')[0]` OK; `tobytes()` `CANNOT_CONFIRM`) | **Adopt narrowly (Layer 1 helper)**                                                   |
| **`ESBMC` (`8.9.0`, at `~/.local/bin/esbmc`)**                         | Installed locally; `--python .venv/bin/python` invoked                                                                          | 64-bit `int` encoding (unsound for `int(bv)` > 64 bits)   | Fails parsing at L157 (`array('Q')` unsupported)           | **Reject for Python**                                                                 |
| **`Nagini` (`1.3.1`)**                                                 | Resolves but pins `mypy==1.5.0` (hard conflict with `mypy>=1.15.0` & PEP 649)                                                   | Restricted (`--int-bitops-size`)                          | Unsupported; requires JVM (`jpype1`) + Viper               | **Reject**                                                                            |
| **`deal` (`4.24.6`) / `icontract` (`2.7.3`)**                          | Resolve cleanly on 3.14                                                                                                         | Runtime checks only (unless paired with CrossHair)        | Runtime checks only                                        | **Optional** (adds runtime overhead if enabled in prod; prefer `tests/`)              |
| **`Lean 4` (`4.37.1`, at `~/.elan/bin/lean`)**                         | Standalone (no Python dep)                                                                                                      | Native `BitVec` + `bv_decide` (CaDiCaL + LRAT `bv_check`) | Models `Array (BitVec 64)` cleanly                         | **Adopt (Layer 3)**                                                                   |
| **`Knuckledragger` (`0.5.0`)**                                         | Resolves on 3.14 (deps: `sympy`, `lark`, `graphviz`)                                                                            | Uses Z3py directly                                        | Manual encoding only                                       | **Optional experiment** (Lean 4 is already installed and stronger for LRAT/induction) |
| **`Dafny --target:py`**                                                | External toolchain; not installed                                                                                               | Good `bv64` in Dafny, poor Python interop/wrappers        | Emits wrapped collections, breaks `array('Q')` perf        | **Reject** (wrong abstraction for packed pure-Python library)                         |
| **`Verus` / `Kani` / `Aeneas`+`Charon`**                               | All already installed locally (`~/.local/opt/{verus,aeneas}`, `~/.cargo/bin/cargo-kani`)                                        | Native Rust `u64` / `Vec<u64>`                            | Exact native Rust slices/vectors                           | **Adopt in Phase 7 (Layer 4 Rust/PyO3 backend)**                                      |

### Key empirical probe results

1. **Z3 `QF_BV` immediately proved the `_BIT_REV_8` 64-bit word bijection:**
   Running `uvx --python 3.14 --no-build --from z3-solver python ...` proved for
   all 64-bit words `x` that concatenating `bitrev8` of each byte places bit `i`
   at bit `63 - i`: `bitrev64 equivalence check: unsat`.

1. **CrossHair hits three concrete walls on `BitVector/BitVector.py`:** Running
   `analyze_function` + `run_checkables` directly against
   `BitVector/BitVector.py` (with `per_condition_timeout=5`,
   `per_path_timeout=2`) showed:

   - Basic primitives worked: `p_array_q` (`array.array('Q', [x])[0] == x`) →
     `CONFIRMED`; `p_bit_count` (`x.bit_count() <= 8` for `x < 256`) →
     `CONFIRMED`; `p_shift` (`((x << 1) >> 1) == x`) → `CONFIRMED`.
   - **Wall 1 (`IntSort` vs `BitVecSort`):** Even `(x ^ y) == (y ^ x)` for
     `0 <= x, y < 64` returned `CANNOT_CONFIRM` because CrossHair represents
     Python `int` with Z3 `IntSort` (unbounded linear arithmetic) rather than
     bitvectors.
   - **Wall 2 (C-extension buffer methods):** `array('Q').tobytes()` returned
     `CANNOT_CONFIRM`, as did `prop_from_int_roundtrip`, `prop_getitem_setitem`,
     and `prop_extract_slice_model`.
   - **Wall 3 (Python 3.14 `map(..., strict=False)`):** Calling
     `shift_right_by_one` failed immediately with
     `EXEC_ERR: TypeError: _map() got an unexpected keyword argument 'strict'`.
     This affects `__xor__`, `__and__`, `__or__`, `__ixor__`, `__iand__`,
     `__ior__`, `shift_left_by_one`, and `shift_right_by_one`.

1. **ESBMC 8.9.0 fails immediately on `array.array('Q')`:**
   `esbmc --python .venv/bin/python BitVector/BitVector.py --parse-tree-only`
   exited with:

   ```text
   ERROR: BitVector/BitVector.py:157:14: unsupported: array.array is modelled only for an integer or 'd' typecode
   ```

   Beyond `'Q'`, ESBMC-Python lacks operational models for `bytes.translate`,
   `int.from_bytes`, and `copy.deepcopy`, and encodes Python `int` as 64-bit
   bitvectors (making proofs about arbitrary-precision `int(bv)` unsound past 64
   bits).

1. **Pre-installed local high-assurance tools:** This workstation already has
   `Z3 4.16.0` (`~/.local/bin/z3`, from `~/.local/opt/verus/z3`), `Lean 4.37.1`
   (`~/.elan/bin/lean`, `lake`, `elan`), `ESBMC 8.9.0` (`~/.local/bin/esbmc`),
   `Verus` (`~/.local/opt/verus`), `Kani` (`~/.cargo/bin/cargo-kani`), and
   `Aeneas`/`Charon` (`~/.local/bin/aeneas`, `~/.local/bin/charon`). No heavy
   native compiler installation is required to start Layer 2, Layer 3, or Layer
   4 experiments locally.

______________________________________________________________________

## 4. Detailed Setup Blueprint

### 4.1 Prerequisite: extract pure 64-bit word kernels (`_kernels.py`)

Before writing SMT proofs, extract the word-level math into stateless functions
with named geometry constants (directly implementing `PLAN.md` **I7**):

- Define `_WORD_BITS = 64` and `_WORD_MASK = (1 << _WORD_BITS) - 1` (eliminate
  scattered `64`, `63`, `0xFFFFFFFFFFFFFFFF`, and `itemsize * 8` literals).
- Use **unsigned masking only**: `_WORD_MASK ^ mask`, never `~mask`.
- Keep shift amounts explicitly bounded in `[0, 64)` at the kernel boundary.
- Do **not** use `map(..., strict=False)`, `bytes.translate`, or `copy.deepcopy`
  inside a kernel function.
- Keep storage mutation outside the kernel (or pass plain indexable word buffers
  `list[int]` / `array.array[int]`).

Why this works:

- **Zero runtime overhead:** Pure word arithmetic stays identical in speed
  inside CPython and keeps `BitVector`'s hot paths at word/C speed.
- **Dual interpretation (tiny translation gap):** The exact same kernel function
  can run directly with Python `int`s at runtime *and* with symbolic `BV64`
  wrapper objects in Layer 2 verification, eliminating hand-copied parallel SMT
  models that drift out of sync with production code.

### 4.2 Proposed repository layout

Keep `verification/` outside `BitVector/` (and `src/BitVector/` after `P3-1`) so
it is never bundled into the built PyPI wheel:

```text
BitVector/                       # moves to src/BitVector/ in Phase 3 (P3-1)
  __init__.py
  BitVector.py                   # splits into _core.py, _gf2.py, _io.py in P3-1
  _kernels.py                    # NEW: stateless 64-bit word kernels (I7)
  protocol.py
  py.typed
tests/
  conftest.py                    # shared Hypothesis strategies (P3-16)
  test_invariants.py             # Layer 1: RuleBasedStateMachine (P1-17)
  test_model.py                  # Layer 1: ref model equivalence (P3-17)
  test_concolic.py               # Layer 1: hypothesis-crosshair targeted tests
  test_properties.py             # existing Hypothesis / HypoFuzz target
  ...
verification/
  smt/
    symbolic_word.py             # BV64 dual-interpretation wrapper (Z3/Bitwuzla)
    spec.py                      # alpha, RepInv, abstract bitlist reference ops
    verify_words.py              # Layer 2: k in {0..4} word kernel proofs
    verify_gf2.py                # Layer 2: GF(2^n) axioms, divmod, inverse proofs
  lean/
    lean-toolchain               # pinned to leanprover/lean4:v4.37.1
    lakefile.toml
    BitVectorVerify/
      Model.lean                 # Array (BitVec 64), RepInv, getBit, alpha
      WordOps.lean               # bv_decide lemmas + arbitrary-n induction
      GF2.lean                   # F_2[X] Euclidean division & Bezout inverse
      Booth.lean                 # Phase 5 O(n) min_rotation correctness
    lrat/                        # cached .lrat certificates for bv_check in CI
```

### 4.3 Layer 1 setup: stateful properties, CrossHair & mutation testing

1. **Stateful invariant machine (`tests/test_invariants.py`, `P1-17`):** Compare
   every public operation against an immutable `str` reference model and assert
   `R1`–`R5` after *every single transition* (including aliasing ops like
   `bv += bv` and `bv[:] = bv`):

   ```python
   from hypothesis import strategies as st
   from hypothesis.stateful import RuleBasedStateMachine, invariant, rule

   from BitVector import BitVector


   def assert_invariants(bv: BitVector, model: str) -> None:
       assert len(bv) == len(model)  # R1 / model
       assert len(bv.vector) == (len(bv) + 63) // 64  # R2
       rem = len(bv) & 63
       if rem:
           assert (bv.vector[-1] >> rem) == 0  # R3
       assert str(bv) == model  # alpha
       assert int(bv) == (int(model, 2) if model else 0)  # alpha_N
       assert BitVector.from_bitstring(str(bv)) == bv  # R6
       assert BitVector.from_int(int(bv), size=len(bv)) == bv  # R6


   class BitVectorModel(RuleBasedStateMachine):
       def __init__(self) -> None:
           super().__init__()
           self.bv = BitVector(size=0)
           self.model = ""

       @rule(bits=st.text(alphabet="01", max_size=200))
       def init_bitstring(self, bits: str) -> None:
           self.bv = BitVector.from_bitstring(bits)
           self.model = bits

       @rule(n=st.integers(min_value=0, max_value=140))
       def pad_right(self, n: int) -> None:
           self.bv.pad_from_right(n)
           self.model = self.model + ("0" * n)

       @rule(n=st.integers(min_value=0, max_value=140))
       def shift_left(self, n: int) -> None:
           self.bv.shift_left(n)
           if n >= len(self.model):
               self.model = "0" * len(self.model)
           else:
               self.model = self.model[n:] + ("0" * n)

       @rule()
       def self_concat(self) -> None:
           self.bv += self.bv
           self.model = self.model + self.model

       @invariant()
       def check_rep(self) -> None:
           assert_invariants(self.bv, self.model)


   TestBitVectorStateMachine = BitVectorModel.TestCase
   ```

   Extend with rules for `__setitem__`, slice assignment, `pad_from_left`,
   `shift_right`, `reset`/`fill`, bitwise ops, rotations, `copy.copy` (**R5**
   aliasing check), and Phase 1 regression cases (`shift_right_by_one` until
   removed in `P2-4`). Keep a separate `hypothesis` CI profile with higher
   `max_examples` on `main` and nightly (`P3-16`).

1. **Targeted `hypothesis-crosshair` (`tests/test_concolic.py`):** Use
   `@settings(backend="crosshair", deadline=None)` *only* on pure Python
   functions free of `array('Q').tobytes()` and `map(..., strict=False)` — e.g.,
   slice index normalization (`_resolve_slice_range`), `from_bitstring`
   validation, `permute`/`unpermute` bijection checks, and `next_set_bit` /
   `rank` boundary arithmetic.

1. **Mutation testing (`mutmut`, `P4-11`):** Measure whether your Layer 1 +
   Layer 2 oracle actually kills injected faults (e.g., changing `& 63` to
   `& 62`, dropping tail masking, shifting by `n - 1`). Record a baseline score
   and gate regressions in nightly/release CI.

### 4.4 Layer 2 setup: SMT `QF_BV` proofs via dual interpretation

#### Small-scope adequacy argument

Every 64-bit word kernel in `BitVector` operates with a **local stencil** of at
most two adjacent source words per output word (plus one optional partial tail
word). Therefore, verifying a kernel symbolically over:

- $k = 0$ words (empty vector, `size = 0`),
- $k = 1$ word (`size` $\\in {1, \\dots, 64}$ — single-word & exact boundary),
- $k = 2$ words (`size` $\\in {65, \\dots, 128}$ — cross-word carry/shift),
- $k = 3, 4$ words (`size` $\\in {129, \\dots, 256}$ — interior full words +
  head/tail boundaries)

exhaustively checks **all $2^{256}$ possible bit states** and **all shift /
slice offset pairs** across every boundary shape. (Arbitrary $k \\in
\\mathbb{N}$ generalization is handled by induction in Layer 3.)

#### (a) Dual-interpretation `BV64` wrapper (`verification/smt/symbolic_word.py`)

```python
import z3

WORD_BITS = 64
WORD_MASK = (1 << WORD_BITS) - 1


class BV64:
    """Drop-in symbolic 64-bit unsigned word for dual-interpretation kernels."""

    def __init__(self, expr: z3.BitVecRef) -> None:
        self.expr = expr

    @staticmethod
    def _coerce(other: "BV64 | int") -> z3.BitVecRef:
        if isinstance(other, BV64):
            return other.expr
        return z3.BitVecVal(other & WORD_MASK, WORD_BITS)

    def __and__(self, other: "BV64 | int") -> "BV64":
        return BV64(self.expr & self._coerce(other))

    def __or__(self, other: "BV64 | int") -> "BV64":
        return BV64(self.expr | self._coerce(other))

    def __xor__(self, other: "BV64 | int") -> "BV64":
        return BV64(self.expr ^ self._coerce(other))

    def __lshift__(self, shift: "BV64 | int") -> "BV64":
        return BV64(self.expr << self._coerce(shift))

    def __rshift__(self, shift: "BV64 | int") -> "BV64":
        # Always logical (unsigned) right shift, matching non-negative Python int.
        return BV64(z3.LShR(self.expr, self._coerce(shift)))
```

For kernels that take shift amounts, assert `0 <= shift < 64` as a precondition
so Z3 never silently wraps shift amounts mod 64 (whereas Python would allow
`x >> 64 == 0` or raise `ValueError` on negative shifts).

#### (b) Verifying `_BIT_REV_8` and word-level slice extraction (`verify_words.py`)

```python
import z3


def bitrev8(b: z3.BitVecRef) -> z3.BitVecRef:
    return z3.Concat(*[z3.Extract(i, i, b) for i in range(8)])


def verify_bitrev64_bijection() -> None:
    x = z3.BitVec("x", 64)
    rev_word = z3.Concat(*[bitrev8(z3.Extract(8 * k + 7, 8 * k, x)) for k in range(8)])
    s = z3.SolverFor("QF_BV")
    s.add(
        z3.Or(
            *[
                z3.Extract(i, i, x) != z3.Extract(63 - i, 63 - i, rev_word)
                for i in range(64)
            ]
        )
    )
    assert s.check() == z3.unsat, s.model()


def get_bit(words: list[z3.BitVecRef], idx: int) -> z3.BitVecRef:
    return z3.Extract(0, 0, z3.LShR(words[idx // 64], idx & 63))


def verify_extract_slice_2words(start: int, stop: int) -> None:
    # Run this for boundary-covering (start, stop) pairs, or symbolically with
    # a shift-offset variable using BV64 from the extracted _kernels.py.
    w0, w1 = z3.BitVecs("w0 w1", 64)
    src = [w0, w1]
    slice_len = stop - start
    w_start = start // 64
    shift = start & 63
    num_words = (slice_len + 63) // 64
    mask_shift = (1 << shift) - 1
    inv_shift = 64 - shift

    out = []
    for i in range(num_words):
        lo = z3.LShR(src[w_start + i], shift)
        if shift != 0 and w_start + i + 1 < len(src):
            hi = (src[w_start + i + 1] & mask_shift) << inv_shift
            out.append(lo | hi)
        else:
            out.append(lo)
    # Apply _mask_unused_bits
    rem = slice_len & 63
    if rem != 0:
        out[-1] = out[-1] & z3.BitVecVal((1 << rem) - 1, 64)

    s = z3.SolverFor("QF_BV")
    mismatches = [get_bit(out, j) != get_bit(src, start + j) for j in range(slice_len)]
    if rem != 0:
        mismatches.append(z3.LShR(out[-1], rem) != 0)  # R3 check
    s.add(z3.Or(*mismatches))
    assert s.check() == z3.unsat, s.model()
```

Use **cross-solver checking** when running nightly or before releases: verify
the same SMT-LIB 2 queries with both `z3` and `bitwuzla` (and optionally
`cvc5`), reducing the risk of hitting a single solver bug.

#### (c) Verifying GF($2^n$) algebra (`verify_gf2.py`)

Encode degree-$\\le n$ polynomials over $\\mathbb{F}\_2$ as `BitVec(n + 1)` and
carry-less multiply as a simple XOR-shift loop:

- **Division identity:** For all $a, m$ with $m \\ne 0$, prove
  `a == gf_mul(q, m) ^ r` and `deg(r) < deg(m)` (catches the early-exit bug in
  `gf_divide_by_modulus` immediately!).
- **Phase 5 equivalence:** Prove the carry-less integer kernel (`P5-6`) equals
  the reference polynomial loop for all $a, b$ up to $n \\le 16$ (and
  specifically for standard field moduli like AES GF($2^8$) `0x11B`, CRC-8, and
  CRC-16).
- **Field axioms:** For irreducible `mod` (e.g., `0x11B`), prove commutativity,
  associativity, distributivity, identity `1`, and
  `gf_mul_mod(a, gf_inv(a, mod), mod) == 1` for all `a != 0`.

### 4.5 Layer 3 setup: Lean 4 kernel-checked proofs

Lean `4.37.1` is already installed locally (`~/.elan/bin/lean`). Its native
`BitVec` library and `bv_decide` tactic discharge 64-bit word obligations via
CaDiCaL and validate an **LRAT proof certificate** inside Lean's kernel,
removing the SAT solver from the trusted computing base.

Minimal sketch for `verification/lean/BitVectorVerify/Model.lean`:

```lean
import Std.Tactic.BVDecide

namespace BitVectorVerify

structure PackedBV where
  size  : Nat
  words : Array (BitVec 64)

/-- Representation invariants R2 (exact packing) and R3 (zero tail padding). -/
def RepInv (bv : PackedBV) : Prop :=
  bv.words.size = (bv.size + 63) / 64 ∧
  (h : bv.size % 64 ≠ 0) →
    ∀ hne : 0 < bv.words.size,
      (bv.words[bv.words.size - 1]'hne) >>> (bv.size % 64) = 0#64

/-- LSB-first bit accessor matching BitVector.__getitem__. -/
def getBit (bv : PackedBV) (i : Nat) : Bool :=
  match bv.words[i / 64]? with
  | some w => w.getLsbD (i % 64)
  | none   => false

/-- Local 64-bit slice stencil lemma proved by SAT + verified LRAT. -/
theorem slice_word_stitch (w0 w1 : BitVec 64) (s : BitVec 6) (i : BitVec 6)
    (hs : s.toNat ≠ 0) :
    let stitched := (w0 >>> s) ||| ((w1 &&& ((1#64 <<< s) - 1#64)) <<< (64#64 - s))
    stitched.getLsbD i.toNat =
      if i.toNat + s.toNat < 64 then w0.getLsbD (i.toNat + s.toNat)
      else w1.getLsbD (i.toNat + s.toNat - 64) := by
  bv_decide

end BitVectorVerify
```

For CI speed, use `bv_decide?` once locally to emit `.lrat` certificates into
`verification/lean/lrat/` and replay them offline with `bv_check` so CI does not
even need to re-run CaDiCaL.

Reserve Lean 4 for what SMT `QF_BV` **cannot** prove on its own:

1. **Arbitrary length $n \\in \\mathbb{N}$** induction over `Array (BitVec 64)`
   (lifts the small-scope Layer 2 proof from $k \\le 4$ words to all sizes).
1. **Booth's algorithm (`min_rotation`, `P5-5`)**: termination, output is a
   cyclic rotation of input, and output is lexicographically $\\le$ every other
   rotation for all lengths $n$.
1. **General-degree $\\mathbb{F}\_2[X]$ `gf_inverse` (`P2-10`, `P5-6`)**:
   termination of Euclidean polynomial division, Bezout identity $a \\cdot x + m
   \\cdot y = \\gcd(a, m)$, and uniqueness of inverses.

### 4.6 Layer 4 setup: Phase 7 verified Rust/PyO3 backend (`P7-1` / #77)

Once `BitVectorProtocol` (`P1-19`) and `tests/conformance/` (`P3-20`) are in
place, Phase 7 evaluates alternative backends including Rust/PyO3. Because this
workstation already has `Verus`, `Kani`, and `Aeneas`/`Charon` installed, a Rust
backend unlocks **zero-translation-gap formal verification**:

- **`Verus`**: Deductive proofs directly on
  `struct RustBitVector { size: usize, words: Vec<u64> }` for unbounded length
  $n$, panic-freedom, and `RepInv` preservation.
- **`Kani`**: Fast bounded model checking for quick PR checks on Rust word
  kernels and unsafe/SIMD boundaries (if any).
- **`Aeneas` + `Charon` → `Lean 4`**: Translate safe Rust kernels into pure Lean
  4 functions and prove functional equivalence against the Layer 3 specification
  (`Model.lean`).
- **Differential conformance:** Run `tests/conformance/` + Hypothesis stateful
  tests differentially comparing the verified Rust backend against the
  pure-Python `BitVector` on identical random command streams.

### 4.7 `pyproject.toml` and CI/CD integration

Add an optional dependency group so runtime `dependencies = []` stays empty and
default `uv sync` stays fast:

```toml
[dependency-groups]
verify = [
    "bitwuzla>=0.11.1",
    "crosshair-tool>=0.0.118",
    "cvc5>=1.5.0",
    "hypothesis-crosshair",
    "z3-solver>=5.5.0.0",
]
```

Recommended 3-tier CI schedule:

| Tier             | Trigger                                                             | Jobs                                                                                                                                                      | Target Budget |
| ---------------- | ------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------- |
| **Fast PR gate** | Every PR / push                                                     | Existing tests + `tests/test_invariants.py` (`R1`–`R6`) + `tests/test_concolic.py` (narrow pure-Python checks)                                            | `< 30 s`      |
| **Proof gate**   | PRs touching `BitVector/_kernels.py`, `_gf2.py`, or `verification/` | `uv run --group verify python verification/smt/verify_words.py && ... verify_gf2.py` (Z3 + Bitwuzla) + Lean 4 `lake build` with cached `.lrat` `bv_check` | `1–5 min`     |
| **Deep audit**   | Nightly & pre-release tags                                          | Extended HypoFuzz (`scripts/fuzz.sh`), `mutmut` mutation gate (`P4-11`), extended SMT word bounds ($k$ up to 4), cross-solver `cvc5` check                | `15–60 min`   |

______________________________________________________________________

## 5. Phased Rollout Mapped to `PLAN.md` & `TASKS.md`

| Roadmap Phase         | Verification Work                                                                                                                                                                                                                                                                                   | Concrete Gate / Deliverable                                                                                               |
| --------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------- |
| **Phase 1 (`0.1.0`)** | Add `tests/test_invariants.py` (`P1-17`) checking `R1`–`R6` (including `R5` non-aliasing for `copy.copy` **B3** and `R3` catching `shift_right_by_one` **B11**). Add regression tests for newly found `gf_divide_by_modulus` bugs.                                                                  | Stateful invariant suite green on all Phase 1 fixes.                                                                      |
| **Phase 2 (`0.2.0`)** | Do **not** prove removed legacy methods (`L5`–`L10`). Extract `BitVector/_kernels.py` with `_WORD_BITS`/`_WORD_MASK` (`I7`) and unsigned masks (`_WORD_MASK ^ m`). Fix `gf_inverse` / `gf_divmod` (`P2-10`).                                                                                        | Bootstrap `verification/smt/{symbolic_word,spec,verify_words,verify_gf2}.py`; prove `R1`–`R4` and `_BIT_REV_8` bijection. |
| **Phase 3 (`0.3.0`)** | Add `tests/test_model.py` (`P3-17`) covering the final `Sequence[int]` API (**D2**, **D3**, **D10**–**D13**). Add targeted `tests/test_concolic.py` via `hypothesis-crosshair`. Add `tests/conformance/` (`P3-20`).                                                                                 | Full model-based property coverage across final API names.                                                                |
| **Phase 4 (`0.4.0`)** | Add `[dependency-groups] verify`, path-filtered proof workflow, and `mutmut` baseline (`P4-11`).                                                                                                                                                                                                    | Tiered CI gates enforced; mutation score baseline recorded.                                                               |
| **Phase 5 (`0.5.0`)** | **Use Layer 2 + Layer 3 as the merge gate for every optimization (`P5-1`–`P5-10`)**: prove equivalence of word-level `to_bytes`, `reverse`, slice assignment, carry-less GF($2^n$), single-pass rotations, `permute`, `is_power_of_2`, `rank`, and Lean 4 proof of Booth's `min_rotation` (`P5-5`). | Zero unverified bit-twiddling rewrites merged.                                                                            |
| **Phase 7 (`1.x`)**   | Prototype Rust/PyO3 backend (`P7-1` / #77) verified with `Verus`/`Kani`/`Aeneas`, cross-checked via `tests/conformance/` differential fuzzing against pure Python.                                                                                                                                  | Dual-verified reference & native backends.                                                                                |

______________________________________________________________________

## 6. Trusted Computing Base (TCB), Pitfalls & Non-Goals

### Trusted computing base by layer

- **Layer 1:** CPython 3.14 interpreter, `array` C module, Hypothesis generator
  coverage (absence of counterexample $\\ne$ proof).
- **Layer 2:** CPython `array` + `bytes.translate` wrappers outside
  `_kernels.py`, the little-endian host assumption (**D5**), fidelity of `BV64`
  dual interpretation (e.g., logical vs. arithmetic right shift, explicit shift
  bounds), and soundness of Z3/Bitwuzla (mitigated by cross-solver checking).
- **Layer 3:** Lean 4 kernel (tiny, proof-checked via LRAT certificates —
  CaDiCaL is *outside* the TCB), plus the manual correspondence between Lean
  definitions and Python `_kernels.py` (mitigated by testing Lean-extracted or
  small-scope Python vectors against Layer 2).
- **Layer 4:** `rustc`, LLVM, PyO3 FFI glue, and Verus/Aeneas toolchains (or
  Lean kernel when using Aeneas).

### Common pitfalls to avoid

- **Do not prove Python's `~x` directly in fixed-width bitvectors** without
  explicitly rewriting to `_WORD_MASK ^ x` (see `shift_right` L1258).
- **Do not ignore `array` aliasing:** Always include self-operand rules
  (`bv += bv`, `bv &= bv`, `bv[:] = bv`) in `RuleBasedStateMachine`.
- **Fixed-width `BV64` left-shift truncation vs. Python `int`:** Symbolic `BV64`
  wrappers silently truncate `<<` to 64 bits, whereas Python `int` does not.
  When `mask_last_word` is a no-op (e.g., 64-bit-aligned slice lengths), extra
  bits can raise `OverflowError` when stored into `array('Q')` (see
  `BitVector.from_bitstring("0" * 65 + "1")[1:65]`). Pair SMT proofs with
  runtime word-aligned boundary regression tests.
- **Do not rely on `CrossHair` for `QF_BV` or `array.tobytes()`:** Use it for
  path exploration on pure validation/index logic, and use Z3/Bitwuzla directly
  for bit-level word algebra.
- **Keep `verification/` out of the wheel:** Verify `uv build` contents stay
  minimal (`hatchling` `packages = ["BitVector"]` already excludes it).

### Explicit non-goals

- Formal verification of OS/filesystem semantics in `from_file_path` or
  arbitrary user-supplied stream objects in `from_stream`/`write_to_file`.
- Cryptographic entropy guarantees for `secrets.randbits` (`I5`).
- Constant-time / side-channel resistance (CPython cannot provide this).

______________________________________________________________________

## 7. Concrete First Steps

1. **Close Phase 1 invariant bugs:** Add `tests/test_invariants.py` (`P1-17`)
   with `R1`–`R6` and self-aliasing rules; add a regression test for the
   `shift_right_by_one` → `pad_from_right` `R3` leak (**B11**), `copy.copy`
   aliasing (**B3**), and `gf_divide_by_modulus` with `mod='1'` / `n=0`.
1. **Extract `BitVector/_kernels.py`:** Introduce `_WORD_BITS = 64` and
   `_WORD_MASK = (1 << 64) - 1` (`I7`), convert `shift_right`'s `~mask` to
   `_WORD_MASK ^ mask`, and avoid `map(..., strict=False)` inside kernels.
1. **Add `[dependency-groups] verify`:** Pin `z3-solver` and `bitwuzla` (plus
   `hypothesis-crosshair` if adopting `tests/test_concolic.py`) without touching
   runtime `dependencies = []`.
1. **Land `verification/smt/`:** Implement `symbolic_word.py`, `spec.py`,
   `verify_words.py` (starting with `_BIT_REV_8`, `_extract_slice_words`,
   `shift_left`, `shift_right`, `__iadd__`), and `verify_gf2.py` (starting with
   `gf_divide_by_modulus` and AES GF($2^8$) `0x11B`).
1. **Bootstrap `verification/lean/`:** Using the locally installed Lean
   `4.37.1`, create `Model.lean` and `WordOps.lean` with one end-to-end
   `bv_decide` lemma cached as an `.lrat` certificate, ready to gate Phase 5
   rewrites.

______________________________________________________________________

## 8. Baseline `mutmut` Results (`BitVector/_kernels.py`)

Measured with `mutmut 3.10.0` against unit tests, `tests/test_invariants.py`,
and `verification/smt/test_smt_kernels.py` (`pyproject.toml` `[tool.mutmut]`):

| Metric                                                       | Count / Value |
| ------------------------------------------------------------ | ------------: |
| Total mutants                                                |           399 |
| Killed                                                       |           389 |
| Survived (equivalent)                                        |             4 |
| Timeout (infinite loops in `gf2_mul_int` / `gf2_divmod_int`) |             6 |
| Non-timeout mutation score (`killed / (killed + survived)`)  |    **98.98%** |
| CI gate threshold (`verification/check_mutmut_score.py`)     |    **98.50%** |

All non-equivalent survivors were killed by targeted tests: 9 `strict=True`
checks in `bitwise_binary_words`, 2 error-message checks in `gf2_divmod_int`,
`x_extract_slice_words__mutmut_19` (real `OverflowError` on
`BitVector.from_bitstring("0" * 65 + "1")[1:65]`, caught by
`test_extract_slice_no_word_overflow`), and `x_pad_left_words__mutmut_47`
(caught by adding `size=192` to `verify_pad_left_words`). The 4 remaining
survivors are mathematically equivalent under Python semantics:

- `x_shift_right_words__mutmut_31` / `__mutmut_32`: negative wraparound read of
  `words[-1]` is masked out by the subsequent `clear_word` mask for
  `0 < n < size`.
- `x_append_words_inplace__mutmut_1`: flipping `if dst is src` to
  `if dst is not src` snapshots non-aliasing inputs unnecessarily; the
  self-aliasing path still computes the right bits because overwritten tail bits
  land past `total_size` and are masked off by `mask_last_word`.
- `x_append_words_inplace__mutmut_14`: extending `dst` with `[zero] * 0` when
  `out_len == len(dst)` is a no-op.
