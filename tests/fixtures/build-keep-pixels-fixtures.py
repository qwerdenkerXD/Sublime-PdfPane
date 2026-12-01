#!/usr/bin/env python3
"""Build the keep-pixels fixtures into <work-folder>: four pdflatex builds of
one article of about 300 pages, for tools/harness/keep_pixels_probe.py
(docs/PLAN.md, "Keep the old pages across a recompile").

    python3 tests/fixtures/build-keep-pixels-fixtures.py <work-folder>

A    296 pages, A4, hyperref links on every section's page.
B    A with a paragraph added in section 2: the same 296 pages, every later
     page's content shifted (a rebuild).
C    A with one landscape page (pdflscape: /Rotate 90, the box swapped) at
     p. 13: 297 pages.
D    A plus 12 sections: 307 pages.

Needs pdflatex (TeX Live 2023 measured) with geometry, pdflscape and
hyperref. Each document is built twice (its table of contents and its
references settle). Not committed: about 0.7 MB a PDF, and about half a
minute to build all four. Run it under a memory cap.
"""
import os
import subprocess
import sys

WORDS = ("lorem ipsum dolor sit amet consectetur adipiscing elit sed do "
         "eiusmod tempor incididunt ut labore et dolore magna aliqua").split()


def paragraph(k):
    return " ".join(WORDS[(k * 7 + i) % len(WORDS)] for i in range(120)) + "."


def document(extra_paragraph=False, landscape=False, more=0):
    out = [r"\documentclass{article}",
           r"\usepackage[a4paper,margin=2.5cm]{geometry}",
           r"\usepackage{pdflscape}", r"\usepackage{hyperref}",
           r"\begin{document}", r"\tableofcontents\clearpage"]
    k = 0
    for s in range(320 + more // 4):
        out.append(r"\section{Section %d}\label{s%d}" % (s + 1, s))
        if s > 0:
            out.append(r"See section~\ref{s%d} and "
                       r"\href{https://example.org/%d}{a link}." % (s - 1, s))
        if extra_paragraph and s == 1:
            out.append("INSERTED " + paragraph(999))
        if landscape and s == 1:
            out.append(r"\begin{landscape}" + paragraph(500)
                       + r"\end{landscape}")
        for _ in range(6):
            out.append(paragraph(k))
            k += 1
            out.append("")
    out.append(r"\end{document}")
    return "\n".join(out)


def build(folder, name, **kwargs):
    with open(os.path.join(folder, name + ".tex"), "w") as f:
        f.write(document(**kwargs))
    for _ in range(2):
        subprocess.run(["pdflatex", "-synctex=1", "-interaction=batchmode",
                        name + ".tex"], cwd=folder, check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main(folder):
    os.makedirs(folder, exist_ok=True)
    build(folder, "A")
    build(folder, "B", extra_paragraph=True)
    build(folder, "C", landscape=True)
    build(folder, "D", more=48)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
