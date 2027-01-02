import Std.Tactic.BVDecide

namespace BitVectorVerify

/-- Carry-less multiplication of degree-≤7 polynomials over GF(2). -/
def clmul8 (a b : BitVec 8) : BitVec 16 :=
  let a16 := a.zeroExtend 16
  (List.range 8).foldl
    (fun acc i => if b.getLsbD i then acc ^^^ (a16 <<< i) else acc)
    0#16

/-- Reduction of a 16-bit GF(2) polynomial modulo the AES polynomial `0x11B`. -/
def aesReduce (p : BitVec 16) : BitVec 8 :=
  let mod16 : BitVec 16 := 0x11B#16
  let rem := [15, 14, 13, 12, 11, 10, 9, 8].foldl
    (fun acc deg => if acc.getLsbD deg then acc ^^^ (mod16 <<< (deg - 8)) else acc)
    p
  rem.truncate 8

/-- AES GF(2^8) multiplication modulo `x^8 + x^4 + x^3 + x + 1` (`0x11B`). -/
def aesMul (a b : BitVec 8) : BitVec 8 :=
  aesReduce (clmul8 a b)

theorem clmul8_comm (a b : BitVec 8) : clmul8 a b = clmul8 b a := by
  unfold clmul8
  simp only [List.range_succ, List.range_zero, List.foldl_append, List.foldl_cons, List.foldl_nil]
  bv_check "../lrat/GF2_clmul8_comm.lrat"

theorem clmul8_distrib (a b c : BitVec 8) :
    clmul8 a (b ^^^ c) = clmul8 a b ^^^ clmul8 a c := by
  unfold clmul8
  simp only [List.range_succ, List.range_zero, List.foldl_append, List.foldl_cons, List.foldl_nil]
  bv_check "../lrat/GF2_clmul8_distrib.lrat"

theorem clmul8_zero_left (b : BitVec 8) : clmul8 0#8 b = 0#16 := by
  unfold clmul8
  simp only [List.range_succ, List.range_zero, List.foldl_append, List.foldl_cons, List.foldl_nil]
  bv_normalize

theorem clmul8_one_left (b : BitVec 8) : clmul8 1#8 b = b.zeroExtend 16 := by
  unfold clmul8
  simp only [List.range_succ, List.range_zero, List.foldl_append, List.foldl_cons, List.foldl_nil]
  bv_check "../lrat/GF2_clmul8_one_left.lrat"

theorem aesReduce_xor (x y : BitVec 16) :
    aesReduce (x ^^^ y) = aesReduce x ^^^ aesReduce y := by
  unfold aesReduce
  simp only [List.foldl_cons, List.foldl_nil]
  bv_check "../lrat/GF2_aesReduce_xor.lrat"

theorem aesMul_comm (a b : BitVec 8) : aesMul a b = aesMul b a := by
  unfold aesMul
  rw [clmul8_comm]

theorem aesMul_distrib (a b c : BitVec 8) :
    aesMul a (b ^^^ c) = aesMul a b ^^^ aesMul a c := by
  unfold aesMul
  rw [clmul8_distrib, aesReduce_xor]

theorem aesMul_one_left (b : BitVec 8) : aesMul 1#8 b = b := by
  unfold aesMul aesReduce clmul8
  simp only [List.range_succ, List.range_zero, List.foldl_append, List.foldl_cons, List.foldl_nil]
  bv_check "../lrat/GF2_aesMul_one_left.lrat"

end BitVectorVerify
