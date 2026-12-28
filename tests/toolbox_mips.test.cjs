/* MIPS encoder against textbook encodings, then every instruction there and back. */
const test = require("node:test"), assert = require("node:assert/strict"), fs = require("node:fs"), path = require("node:path");
(0, eval)(fs.readFileSync(path.join(__dirname, "../features/toolbox/web/mips.js"), "utf8"));
const M = globalThis.Mips;

test("known encodings", () => {
  const known = [["add $t0, $s1, $s2", "02324020"], ["lw $t0, 32($s3)", "8e680020"], ["sw $t0, 48($s3)", "ae680030"],
    ["addi $sp, $sp, -4", "23bdfffc"], ["sll $t2, $s0, 4", "00105100"], ["beq $t0, $zero, -2", "1100fffe"], ["jr $ra", "03e00008"],
    ["j 0x00400000", "08100000"], ["lui $t0, 0x1001", "3c081001"], ["ori $t0, $t0, 0xFFFF", "3508ffff"], ["nop", "00000000"]];
  for (const [text, hex] of known) assert.equal(M.assemble(text).toString(16).padStart(8, "0"), hex, text);
});
test("round trip for every instruction", () => {
  const forms = ["$t0, $s1, $a2", "$t0, $s1, 5", "$t0, 5($s1)", "$t0, 5", "$t0, $s1", "$t0", "0x40"];
  const works = (s) => { try { M.assemble(s); return true; } catch { return false; } };
  for (const n of M.names) {
    const s = forms.map((f) => `${n} ${f}`).find(works);
    assert.equal(M.disassemble(M.assemble(s)).text, s);
  }
});
test("mistakes are explained", () => {
  for (const s of ["addi $t0, $t1, 40000", "add $t0, $t1", "lw $t0, $t1", "add $x, $t1, $t2", "", "foo $t0"]) assert.throws(() => M.assemble(s), Error, s);
});
