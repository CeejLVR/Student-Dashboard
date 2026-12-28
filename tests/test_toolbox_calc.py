"""The calculator engine is JavaScript, so its tests run in node. Skipped where node isn't installed."""
import json
import random
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="node is not installed")


def test_engine_against_known_answers():
    r = subprocess.run([NODE, "--test", str(ROOT / "tests" / "toolbox_calc.test.cjs"),
                        str(ROOT / "tests" / "toolbox_mips.test.cjs")], capture_output=True, text=True,
                       encoding="utf-8")
    assert r.returncode == 0, r.stdout[-4000:]


def test_floats_match_the_real_hardware_format():
    """Random decimals must round to the same bits Python's struct module produces."""
    rng = random.Random(1)
    vals = [0.1, 1 / 3, 5e-324, 1e-45, 1.17549435e-38, 6e-8, 65504.0, 3.4e38, 2.5, -0.0]
    vals += [rng.uniform(-1, 1) * 10 ** rng.randint(-40, 38) for _ in range(300)]
    script = """
      const fs = require("fs"); (0, eval)(fs.readFileSync(process.argv[1], "utf8"));
      const T = globalThis.ToolCalc, vals = JSON.parse(fs.readFileSync(0, "utf8"));
      console.log(JSON.stringify(vals.map((v) => ["single", "double"].map((f) => T.floatFromText(v, T.FLOATS[f]).hex))));"""
    r = subprocess.run([NODE, "-e", script, str(ROOT / "features/toolbox/web/calc.js")], input=json.dumps([repr(v) for v in vals]),
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    for v, (single, double) in zip(vals, json.loads(r.stdout)):
        assert double == struct.pack(">d", v).hex().upper(), v
        # Python rounds the double, the engine rounds the decimal text; these agree except on exact ties.
        assert single == struct.pack(">f", v).hex().upper(), v
