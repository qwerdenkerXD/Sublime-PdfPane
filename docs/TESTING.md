# Testing PdfPane

Three layers, and each catches things the others structurally cannot.

## 1. The headless suite

```sh
python3 tests/run.py                    # everything
python3 tests/run.py pdftext            # one module
python3 tests/run.py -q                 # quiet
PDFPANE_TEST_BACKENDS=mupdf   python3 tests/run.py
PDFPANE_TEST_BACKENDS=poppler python3 tests/run.py
```

270 tests, no Sublime and no third-party packages. Many of them spawn real
`mutool` and `pdftoppm` against `tests/fixtures/`, which is the point: the
failures this suite exists to catch only appear once a real tool has read a
real document.

**The purity rule.** `renderer.py`, `layout.py`, `pdftext.py`, `overlay.py`
and `synctex.py` must never `import sublime`. `tests/run.py` refuses to run if
one of them does, and a test asserts `sublime` is not in `sys.modules`. That
is not tidiness — it is what makes the logic that can actually be wrong
testable at all. When something is hard to test, the answer is usually to
move it into one of those four modules rather than to give up on testing it.

Forcing one backend at a time is the only way to exercise the skip paths on a
machine that has both, and the runner prints what was skipped and why. It
also fails loudly if *no* backend was found, because a green run that
verified nothing against a real PDF is worse than a red one.

### The fixtures, and what each is for

| Fixture | Catches |
| --- | --- |
| `slides.pdf` | 4 pages, 960×540 — the ordinary case |
| `inherited-box.pdf` | 21 pages whose MediaBox is inherited from `/Pages`. `mutool pages` omits the box entirely here, and a naive parser lays the whole document out as US Letter. Also the only fixture with links (22 named destinations) |
| `rotated-and-large.pdf` | 338 pages; page **112** carries `/Rotate 90`. Its rendered box is the swapped one, and `pdftoppm` gets it wrong without `-scale-dimension-before-rotation` |
| `outline.pdf` | a 4-deep bookmark tree, and a document with no links |
| `truncated.pdf` | a 39 KB head of `slides.pdf`. mutool *repairs* it silently and reports a plausible page count, so damage detection has to reject it rather than trust the count |
| `synctex/main.pdf` | 3 pages built by `pdflatex -synctex=1` from `main.tex` + an `\input`-ed `chapter.tex`, so forward search has a multi-file case and inverse search has a right answer to be wrong about |
| `synctex/cropped.pdf` | the same body with `/CropBox [30 90 520 760]` inset into an A4 MediaBox. SyncTeX coordinates are MediaBox-relative and the rasteriser draws the CropBox: skip the offset and the band is **200 px** out — still on the page, which is the failure mode that reads as a rounding error |
| `synctex/rotated.pdf` | that page plus `/Rotate 90`. synctex is blind to page attributes and returns byte-identical records, so the rotated band must be the upright one turned a quarter turn |

The `.tex` sources are beside the PDFs; rebuild with
`pdflatex -synctex=1 -interaction=nonstopmode <name>.tex`, twice.

**How the SyncTeX band is tested, and why not any other way.** Reading `y`
(the baseline) instead of `v - H` (the box top) puts the band 8 pt low —
about one line — and it looks nearly right on screen. So the test renders
the page grey with `mutool draw -F pgm`, requires ink inside the predicted
band, and requires the 4 px strip immediately above it to be clear. Measured
on the fixtures: 0–3 inked pixels there for the correct rule, 356–808 for
the wrong one. One test asserts the wrong rule *fails* that check, so the
check cannot quietly stop discriminating.

Missing, and worth adding: a text-free (image-only) page, so the
"this PDF has no text layer" path has a test.

## 2. `PdfPane: Self-check`, in the editor

Fourteen sections measuring what minihtml actually does on the running
build, plus four questions no measurement can answer — whether the overlay band is
painted *over* the page, whether a hotspot is clickable, which of two
overlapping hotspots receives the click, whether forty rows on one page each answer
their own press, and whether an `<a>` can keep the pointer from becoming a
hand — which are asked as pictures and probes under the report.

The last one is what inverse search rests on, and it took five rounds in
the editor to get right. A page carries one target per line of text;
everything measured before it used one band or eight. Two things had to
hold, and only one did: each row keeps its own hit area at real size and
density, **and the rows have to be written top to bottom**. Emitted
largest-first, every row but one stopped answering — while still painting
perfectly, which is what made it invisible. The probe puts forty ordered
rows beside forty shuffled ones.

The third is not idle curiosity: every link rectangle in the fixture corpus
sits under a line of text, so the answer decides whether a SyncTeX line
hotspot may be drawn over a link. Until it is answered, the viewer refuses
to draw one there.

Run it after any change to the phantom markup. The design rests on measured
behaviour that the documentation gets wrong, and every one of those
measurements is currently from Windows/4200 only.

Two habits it enforces, both learned by getting them wrong:

- **A declared `width`/`height` reserves the box whether or not the image
  decodes.** Any measurement carrying those attributes is blind to whether
  anything was drawn. To ask "does this paint?", drop them and use a
  natural-size image.
- **Ask a picture about colour, not position.** Translucent yellow over the
  blue page composites to `#87b587`; over the editor background it is
  `#7e7729`. "Is it green or olive?" is answerable by a stranger filing a bug
  report. "Is it across or beside?" is not.

### The lint gate

`tests/run.py` runs **pyflakes** over every module of the package before it
runs a test, and refuses to continue if anything is undefined. It is
optional — the suite has no third-party dependencies and is not going to
grow one — but the runner says loudly when it is skipped, because this is
the only check that reads `viewer.py`, `pdfpane.py` and `selfcheck.py` at
all. Those are 4,000 lines the suite can never import.

    pip install pyflakes

It exists because of a one-word bug that shipped: `viewer.py` called
`wsl_distro()` without importing it. Every test passed. The headless probe
passed too — it runs where `find_tool()` reports `"native"`, and the call
sits behind `mode == "wsl"`. On Windows it was a `NameError` on a worker
thread: SyncTeX dead for the whole session, and the traceback in a console
nobody was watching.

## 3. The stubbed-Sublime harness

`tools/harness/` — see its README. This is how `viewer.py` and `pdfpane.py`
get exercised despite importing `sublime`, and it is the only layer that has
ever caught a threading or lifecycle bug in this package. Both bugs it found
were invisible to a full green suite *and* to reading the diff twice.

Two probes ship with it. `example_probe.py` drives a search with the backend
faked; `synctex_probe.py` drives the whole of M4 with the backend, the PDF
and the `synctex` binary all real, and only `sublime` stubbed — index to
line boxes to phantom html to a forward search that lands on page 2 to a
click that opens `chapter.tex:7`.

`synctex_probe.py` also forces the **WSL branch** — `find_tool` patched to
report `mode="wsl"`, and a document really built under `/home` so the path
recorded inside the synctex file is one Windows cannot open. That branch is
the one this machine never takes by itself, and it is where the shipped
NameError lived.

`sublime.set_timeout(fn, delay)` in the stub keeps a delayed callback out of
`drain()`; `drain_delayed()` runs those. Without that split a flash that
clears itself after 1.4 s was cleared by the next drain, and the probe saw
the state after the timer rather than the state the reader sees.

Rule of thumb that has held so far: for anything with state, threads or a
cache, a fifty-line probe that runs the real functions beats any amount of
careful reading. Then move whatever it proves into a pure test in `tests/`,
so it runs on every commit rather than once.
