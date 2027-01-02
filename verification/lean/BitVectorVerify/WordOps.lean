import Std.Tactic.BVDecide
import BitVectorVerify.Model

namespace BitVectorVerify

/-- Cross-word stitch lemma matching `extract_slice_words` and `shift_left_words`. -/
theorem slice_word_stitch (w0 w1 : BitVec 64) (s : BitVec 6) (hs : s ≠ 0#6) :
    let s64 : BitVec 64 := s.zeroExtend 64
    let mask : BitVec 64 := (1#64 <<< s64) - 1#64
    let stitched : BitVec 64 := (w0 >>> s64) ||| ((w1 &&& mask) <<< (64#64 - s64))
    let combined : BitVec 128 := w1 ++ w0
    stitched = (combined >>> s.zeroExtend 128).truncate 64 := by
  -- Trimmed LRAT certificate (~538 KB) exceeds the 500 KB check-added-large-files limit.
  bv_decide

/-- Cross-word stitch lemma matching `shift_right_words`, `pad_left_words`, and `concat_words`. -/
theorem shift_right_word_stitch (wPrev wCur : BitVec 64) (s : BitVec 6) (hs : s ≠ 0#6) :
    let s64 : BitVec 64 := s.zeroExtend 64
    let stitched : BitVec 64 := (wCur <<< s64) ||| (wPrev >>> (64#64 - s64))
    let combined : BitVec 128 := wCur ++ wPrev
    stitched = ((combined <<< s.zeroExtend 128) >>> 64#128).truncate 64 := by
  bv_check "../lrat/WordOps_shift_right_word_stitch.lrat"

/-- Single-byte bit reversal matching `BitVector._kernels.BIT_REV_8`. -/
def rev8 (b : BitVec 8) : BitVec 8 :=
  BitVec.ofBool (b.getLsbD 0) ++ BitVec.ofBool (b.getLsbD 1) ++
  BitVec.ofBool (b.getLsbD 2) ++ BitVec.ofBool (b.getLsbD 3) ++
  BitVec.ofBool (b.getLsbD 4) ++ BitVec.ofBool (b.getLsbD 5) ++
  BitVec.ofBool (b.getLsbD 6) ++ BitVec.ofBool (b.getLsbD 7)

/-- 64-bit word reversal via byte translation and big-endian concatenation. -/
def bitrevWord64 (x : BitVec 64) : BitVec 64 :=
  rev8 (x.extractLsb' 0 8) ++ rev8 (x.extractLsb' 8 8) ++
  rev8 (x.extractLsb' 16 8) ++ rev8 (x.extractLsb' 24 8) ++
  rev8 (x.extractLsb' 32 8) ++ rev8 (x.extractLsb' 40 8) ++
  rev8 (x.extractLsb' 48 8) ++ rev8 (x.extractLsb' 56 8)

theorem bitrevWord64_involutive (x : BitVec 64) :
    bitrevWord64 (bitrevWord64 x) = x := by
  unfold bitrevWord64 rev8
  bv_normalize

theorem bitrevWord64_reverses_bits (x : BitVec 64) :
    bitrevWord64 x = BitVec.reverse x := by
  unfold bitrevWord64 rev8
  bv_check "../lrat/WordOps_bitrevWord64_reverses_bits.lrat"

/-- Unsigned low-bit clearing matching `shift_right_words` (`WORD_MASK ^ ((1 << k) - 1)`). -/
theorem clear_low_bits_unsigned (w : BitVec 64) (k : BitVec 6) :
    let k64 : BitVec 64 := k.zeroExtend 64
    let mask : BitVec 64 := (1#64 <<< k64) - 1#64
    let cleared : BitVec 64 := w &&& (BitVec.allOnes 64 ^^^ mask)
    cleared &&& mask = 0#64 ∧ (cleared >>> k64) = (w >>> k64) := by
  -- Trimmed LRAT certificate (~767 KB) exceeds the 500 KB check-added-large-files limit.
  bv_decide

/-- Lowest set bit isolation used in `BitVector.next_set_bit`. -/
theorem lowest_set_bit_isolated (w : BitVec 64) (hw : w ≠ 0#64) :
    let lsb := w &&& (0#64 - w)
    lsb ≠ 0#64 ∧ (lsb &&& (lsb - 1#64)) = 0#64 ∧ (w &&& lsb) = lsb := by
  bv_check "../lrat/WordOps_lowest_set_bit_isolated.lrat"

/-- Unbounded-length packed bitwise inversion matching `BitVector._kernels.invert_words`. -/
def invertBV (bv : PackedBV) : PackedBV :=
  ⟨bv.size, maskLastWord bv.size (bv.words.map (· ^^^ BitVec.allOnes 64))⟩

theorem invertBV_repInv (bv : PackedBV) (hinv : RepInv bv) : RepInv (invertBV bv) := by
  unfold invertBV
  apply maskLastWord_repInv
  simp [hinv.1]

theorem getBit_invertBV (bv : PackedBV) (hinv : RepInv bv) (i : Nat) (hi : i < bv.size) :
    getBit (invertBV bv) i = !(getBit bv i) := by
  unfold invertBV
  have hlen : (bv.words.map (· ^^^ BitVec.allOnes 64)).size = wordsNeeded bv.size := by
    simp [hinv.1]
  rw [getBit_maskLastWord_lt bv.size _ hlen i hi]
  have hdiv : i / 64 < bv.words.size := by
    rw [hinv.1]; unfold wordsNeeded; omega
  have hdiv_map : i / 64 < (bv.words.map (· ^^^ BitVec.allOnes 64)).size := by
    simpa using hdiv
  have hmod : i % 64 < 64 := Nat.mod_lt i (by decide)
  unfold getBit
  simp only [hdiv, hdiv_map, ↓reduceDIte, Array.getElem_map, BitVec.getLsbD_xor,
    BitVec.getLsbD_allOnes, hmod, decide_true, Bool.xor_true]

/-- Unbounded-length packed XOR matching `BitVector._kernels.bitwise_binary_words` (`"xor"`). -/
def xorBV (left right : PackedBV) : PackedBV :=
  ⟨left.size, maskLastWord left.size (Array.zipWith (· ^^^ ·) left.words right.words)⟩

theorem xorBV_repInv (left right : PackedBV)
    (hl : RepInv left) (hr : RepInv right) (heq : left.size = right.size) :
    RepInv (xorBV left right) := by
  unfold xorBV
  apply maskLastWord_repInv
  simp [hl.1, hr.1, heq]

theorem getBit_xorBV (left right : PackedBV)
    (hl : RepInv left) (hr : RepInv right) (heq : left.size = right.size)
    (i : Nat) (hi : i < left.size) :
    getBit (xorBV left right) i = xor (getBit left i) (getBit right i) := by
  unfold xorBV
  have hlen : (Array.zipWith (· ^^^ ·) left.words right.words).size = wordsNeeded left.size := by
    simp [hl.1, hr.1, heq]
  rw [getBit_maskLastWord_lt left.size _ hlen i hi]
  have hdiv_l : i / 64 < left.words.size := by
    rw [hl.1]; unfold wordsNeeded; omega
  have hdiv_r : i / 64 < right.words.size := by
    rw [hr.1, ← heq]; unfold wordsNeeded; omega
  have hdiv_z : i / 64 < (Array.zipWith (· ^^^ ·) left.words right.words).size := by
    simp only [Array.size_zipWith]
    exact Nat.lt_min.mpr ⟨hdiv_l, hdiv_r⟩
  unfold getBit
  simp only [hdiv_l, hdiv_r, hdiv_z, ↓reduceDIte, Array.getElem_zipWith, BitVec.getLsbD_xor]

end BitVectorVerify
