"""Generate a small fake course library of PDFs (two courses, five files) for tests and the demo."""
from __future__ import annotations

from pathlib import Path

import pymupdf

LIBRARY = {
    "CSE 341 Computer Organization": {
        "Lecture 03 - Pipelining.pdf": [
            "Lecture 3: Pipelining\nA five-stage pipeline splits each instruction into fetch, decode, "
            "execute, memory access and write back. Ideal speedup equals the number of stages.",
            "Hazards\nA data hazard occurs when an instruction depends on the result of a previous "
            "instruction still in the pipeline. Forwarding (bypassing) passes the ALU result directly "
            "to the next instruction. A load-use hazard still needs one stall cycle.",
            "Control hazards\nBranches change the program counter. Branch prediction guesses the outcome; "
            "a misprediction flushes the instructions fetched after the branch.",
        ],
        "Lecture 05 - Caches.pdf": [
            "Lecture 5: Caches\nCaches exploit temporal locality and spatial locality. A direct-mapped "
            "cache maps each block to exactly one line using the index bits of the address.",
            "Average memory access time\nAMAT = hit time + miss rate x miss penalty. Increasing "
            "associativity lowers conflict misses but can raise the hit time.",
        ],
        "Homework 2.pdf": [
            "Homework 2\nProblem 1: Compute the AMAT for a cache with a 1 cycle hit time, 5% miss rate "
            "and 100 cycle miss penalty. Problem 2: Identify every data hazard in the code below.",
        ],
    },
    "MTH 306 Differential Equations": {
        "Week 2 Notes.pdf": [
            "Separable equations\nAn equation dy/dx = g(x)h(y) is separable. Divide by h(y) and "
            "integrate both sides. Check for equilibrium solutions where h(y) = 0.",
            "",  # blank page: simulates a scanned page with no text layer
        ],
        "Week 3 Notes.pdf": [
            "Integrating factors\nFor a linear first-order equation y' + p(x)y = q(x), multiply by the "
            "integrating factor mu(x) = exp(integral of p(x) dx) so the left side becomes (mu y)'.",
        ],
    },
}


def make_pdf(path: Path, pages: list[str]) -> None:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        if text:
            page.insert_textbox(pymupdf.Rect(54, 54, 558, 760), text, fontsize=12)
    doc.save(path)
    doc.close()


def build_library(root: Path) -> Path:
    """Write the fixture library under root/<course>/<file>.pdf and return root."""
    for course, files in LIBRARY.items():
        folder = root / course
        folder.mkdir(parents=True, exist_ok=True)
        for name, pages in files.items():
            make_pdf(folder / name, pages)
    return root
