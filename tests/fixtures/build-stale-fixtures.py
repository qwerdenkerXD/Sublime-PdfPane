#!/usr/bin/env python3
"""Rebuild tests/fixtures/stale/: real TeX Live builds, one per route, for
rule R (docs/PLAN.md, "Rule R: content proves the SyncTeX data is another
build's"). Each folder holds what the build left beside the PDF that rule R
reads -- doc.pdf, doc.synctex.gz and TeX's doc.log -- and the rows copy
them into a folder of their own, mixing builds and setting the mtimes to
the shape a matrix row measured (a copy, a rebuild in flight, a split).

    python3 tests/fixtures/build-stale-fixtures.py <work-folder>

Needs TeX Live (2023 measured): pdflatex, lualatex, xelatex and latexmk
(-pdfdvi converts with Ghostscript's dvipdf, -pdfxe with xdvipdfmx). Run it
under a memory cap. The documents hold one word a page, so every file is
small; a rerun gives other bytes (dates, /ID), the same shapes.

pdftex2    pdflatex -synctex=1, 2 pages: Output:pdf, pdfTeX's head mark,
           the log's receipt "(2 pages, B bytes)".
pdftex2b   the same route, another 2-page document: other bytes, the same
           page count (the copies of S1).
pdftex3    pdflatex, 3 pages (the pages arm).
luatex2    lualatex, 2 pages: LuaTeX's mark and receipt.
xetex2     xelatex, 2 pages: Output:pdf, xdvipdfmx's mark, no bytes in
           the log (so no receipt).
dvi2       latexmk -pdfdvi, 2 pages: Output:dvi, Ghostscript's mark, the
           log names doc.dvi.
dvi2b      latexmk -pdfdvi of the other 2-page document.
dvi3       latexmk -pdfdvi, 3 pages (a rebuild in flight to 3 pages).
xdv2       latexmk -pdfxe, 2 pages: Output:xdv, xdvipdfmx's mark.
xdv2b      latexmk -pdfxe of the other 2-page document.
xdv3       latexmk -pdfxe, 3 pages.
empty      pdflatex of one empty page: a receipt, no text.
"""

import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "stale")

BODY = {
    "two": ["Alpha", "Beta"],
    "twob": ["Gamma delta", "Epsilon"],
    "three": ["Alpha", "Beta", "Gamma"],
    "empty": None,
}

ROUTES = [
    ("pdftex2", "two", ["pdflatex", "-synctex=1"]),
    ("pdftex2b", "twob", ["pdflatex", "-synctex=1"]),
    ("pdftex3", "three", ["pdflatex", "-synctex=1"]),
    ("luatex2", "two", ["lualatex", "-synctex=1"]),
    ("xetex2", "two", ["xelatex", "-synctex=1"]),
    ("dvi2", "two", ["latexmk", "-pdfdvi", "-synctex=1"]),
    ("dvi2b", "twob", ["latexmk", "-pdfdvi", "-synctex=1"]),
    ("dvi3", "three", ["latexmk", "-pdfdvi", "-synctex=1"]),
    ("xdv2", "two", ["latexmk", "-pdfxe", "-synctex=1"]),
    ("xdv2b", "twob", ["latexmk", "-pdfxe", "-synctex=1"]),
    ("xdv3", "three", ["latexmk", "-pdfxe", "-synctex=1"]),
    ("empty", "empty", ["pdflatex", "-synctex=1"]),
]


def source(name):
    pages = BODY[name]
    if pages is None:
        text = "\\null"
    else:
        text = "\n\\newpage\n".join(pages)
    return ("\\documentclass{article}\n\\pagestyle{empty}\n"
            "\\begin{document}\n%s\n\\end{document}\n" % text)


def main(work):
    os.makedirs(OUT, exist_ok=True)
    for name, body, command in ROUTES:
        folder = os.path.join(work, name)
        shutil.rmtree(folder, ignore_errors=True)
        os.makedirs(folder)
        with open(os.path.join(folder, "doc.tex"), "w") as f:
            f.write(source(body))
        subprocess.run(command + ["-interaction=nonstopmode", "doc.tex"],
                       cwd=folder, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=True, timeout=300)
        into = os.path.join(OUT, name)
        shutil.rmtree(into, ignore_errors=True)
        os.makedirs(into)
        for leaf in ("doc.pdf", "doc.synctex.gz", "doc.log", "doc.tex"):
            shutil.copyfile(os.path.join(folder, leaf),
                            os.path.join(into, leaf))
        print(name, os.path.getsize(os.path.join(into, "doc.pdf")))


if __name__ == "__main__":
    main(os.path.abspath(sys.argv[1]))
