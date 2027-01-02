import Std.Tactic.BVDecide

namespace BitVectorVerify

/-- Concrete representation matching `BitVector` (`size`, `array('Q')`). -/
structure PackedBV where
  size  : Nat
  words : Array (BitVec 64)

/-- Exact word count formula matching `BitVector._kernels.words_needed`. -/
def wordsNeeded (size : Nat) : Nat := (size + 63) / 64

/-- Representation invariants R2 (exact packing) and R3 (zero tail padding). -/
def RepInv (bv : PackedBV) : Prop :=
  bv.words.size = wordsNeeded bv.size ∧
  ∀ (_hr : bv.size % 64 ≠ 0) (hne : 0 < bv.words.size),
    (bv.words[bv.words.size - 1]'(Nat.sub_lt hne Nat.one_pos)) >>> (bv.size % 64) = 0#64

/-- LSB-first bit accessor matching `BitVector.__getitem__`. -/
def getBit (bv : PackedBV) (i : Nat) : Bool :=
  if h : i / 64 < bv.words.size then
    (bv.words[i / 64]'h).getLsbD (i % 64)
  else
    false

/-- Unsigned mask preserving the lowest `rem` bits (all ones when `rem = 0`). -/
def tailMask (rem : Nat) : BitVec 64 :=
  if rem = 0 then BitVec.allOnes 64 else (1#64 <<< rem) - 1#64

/-- Pure model of `BitVector._kernels.mask_last_word`. -/
def maskLastWord (size : Nat) (words : Array (BitVec 64)) : Array (BitVec 64) :=
  if h : size % 64 ≠ 0 ∧ 0 < words.size then
    words.set
      (words.size - 1)
      ((words[words.size - 1]'(Nat.sub_lt h.2 Nat.one_pos)) &&& tailMask (size % 64))
      (Nat.sub_lt h.2 Nat.one_pos)
  else
    words

theorem tailMask_clears_high_bv (w : BitVec 64) (r : BitVec 6) (hr : r ≠ 0#6) :
    (w &&& ((1#64 <<< r.zeroExtend 64) - 1#64)) >>> r.zeroExtend 64 = 0#64 := by
  bv_check "../lrat/Model_tailMask_clears_high_bv.lrat"

theorem shift_nat_eq_bv (w : BitVec 64) (r : Nat) (hr : r < 64) :
    w >>> r = w >>> (BitVec.ofNat 6 r).zeroExtend 64 := by
  simp [BitVec.toNat_ofNat, Nat.mod_eq_of_lt hr,
    Nat.mod_eq_of_lt (show r < 18446744073709551616 by omega)]

theorem shl_nat_eq_bv (w : BitVec 64) (r : Nat) (hr : r < 64) :
    w <<< r = w <<< (BitVec.ofNat 6 r).zeroExtend 64 := by
  simp [BitVec.toNat_ofNat, Nat.mod_eq_of_lt hr,
    Nat.mod_eq_of_lt (show r < 18446744073709551616 by omega)]

theorem tailMask_clears_high (w : BitVec 64) (r : Nat) (hr1 : 0 < r) (hr2 : r < 64) :
    (w &&& ((1#64 <<< r) - 1#64)) >>> r = 0#64 := by
  rw [shl_nat_eq_bv 1#64 r hr2, shift_nat_eq_bv _ r hr2]
  apply tailMask_clears_high_bv
  intro h
  have h0 : (BitVec.ofNat 6 r).toNat = 0 := congrArg BitVec.toNat h
  simp [BitVec.toNat_ofNat, Nat.mod_eq_of_lt hr2] at h0
  omega

theorem maskLastWord_size (size : Nat) (words : Array (BitVec 64)) :
    (maskLastWord size words).size = words.size := by
  unfold maskLastWord
  split <;> simp

theorem maskLastWord_repInv (size : Nat) (words : Array (BitVec 64))
    (hlen : words.size = wordsNeeded size) :
    RepInv ⟨size, maskLastWord size words⟩ := by
  refine ⟨by rw [maskLastWord_size]; exact hlen, ?_⟩
  intro hr hne
  have hne0 : 0 < words.size := by
    rw [← maskLastWord_size size words]
    exact hne
  have hlast : words.size - 1 < words.size := Nat.sub_lt hne0 Nat.one_pos
  have heq : maskLastWord size words =
      words.set (words.size - 1) ((words[words.size - 1]'hlast) &&& tailMask (size % 64)) hlast := by
    simp [maskLastWord, hr, hne0]
  simp only [heq, Array.size_set, Array.getElem_set_self, tailMask, hr, ↓reduceIte]
  exact tailMask_clears_high (words[words.size - 1]'hlast) (size % 64)
    (Nat.pos_of_ne_zero hr) (Nat.mod_lt size (by decide))

private theorem tailMask_getLsbD_true_bv (r k : BitVec 6) (hkr : k < r) :
    ((1#64 <<< r.zeroExtend 64) - 1#64).getLsbD k.toNat = true := by
  bv_check "../lrat/Model_tailMask_getLsbD_true_bv.lrat"

theorem getBit_maskLastWord_lt (size : Nat) (words : Array (BitVec 64))
    (hlen : words.size = wordsNeeded size) (i : Nat) (hi : i < size) :
    getBit ⟨size, maskLastWord size words⟩ i = getBit ⟨size, words⟩ i := by
  have hdiv : i / 64 < words.size := by
    rw [hlen]; unfold wordsNeeded; omega
  have hdiv' : i / 64 < (maskLastWord size words).size := by
    rw [maskLastWord_size]; exact hdiv
  unfold getBit
  simp only [hdiv, hdiv', ↓reduceDIte]
  unfold maskLastWord
  split
  · rename_i hc
    by_cases hlast : i / 64 = words.size - 1
    · simp only [Array.getElem_set, hlast, ↓reduceIte, tailMask, hc.1, BitVec.getLsbD_and]
      have hmod : i % 64 < size % 64 := by
        rw [hlen] at hlast
        unfold wordsNeeded at hlast
        omega
      have hr2 : size % 64 < 64 := Nat.mod_lt size (by decide)
      have hi2 : i % 64 < 64 := Nat.mod_lt i (by decide)
      have hbit : (((1#64 <<< (size % 64)) - 1#64)).getLsbD (i % 64) = true := by
        rw [shl_nat_eq_bv 1#64 (size % 64) hr2]
        have hlt : BitVec.ofNat 6 (i % 64) < BitVec.ofNat 6 (size % 64) := by
          simp [BitVec.lt_def, BitVec.toNat_ofNat,
            Nat.mod_eq_of_lt hi2, Nat.mod_eq_of_lt hr2, hmod]
        have := tailMask_getLsbD_true_bv (BitVec.ofNat 6 (size % 64)) (BitVec.ofNat 6 (i % 64)) hlt
        simpa [BitVec.toNat_ofNat, Nat.mod_eq_of_lt hi2] using this
      simp [hbit]
    · have hne : ¬ (words.size - 1 = i / 64) := fun h => hlast h.symm
      simp [Array.getElem_set, hne]
  · rfl

end BitVectorVerify
