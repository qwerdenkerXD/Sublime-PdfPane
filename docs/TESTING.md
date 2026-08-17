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

216 tests, no Sublime and no third-party packages. Many of them spawn real
`mutool` and `pdftoppm` against `tests/fixtures/`, which is the point: the
failures this suite exists to catch only appear once a real tool has read a
real document.

**The purity rule.** `renderer.py`, `layout.py`, `pdftext.py` and
`overlay.py` must never `import sublime`. `tests/run.py` refuses to run if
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

Missing, and worth adding: a text-free (image-only) page, so the
"this PDF has no text layer" path has a test.

## 2. `PdfPane: Self-check`, in the editor

Eleven sections measuring what minihtml actually does on the running build,
plus two questions no measurement can answer — whether the overlay band is
painted *over* the page, and whether a hotspot is clickable — which are asked
as pictures and a probe under the report.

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

## 3. The stubbed-Sublime harness

`tools/harness/` — see its README. This is how `viewer.py` and `pdfpane.py`
get exercised despite importing `sublime`, and it is the only layer that has
ever caught a threading or lifecycle bug in this package. Both bugs it found
were invisible to a full green suite *and* to reading the diff twice.

Rule of thumb that has held so far: for anything with state, threads or a
cache, a fifty-line probe that runs the real functions beats any amount of
careful reading. Then move whatever it proves into a pure test in `tests/`,
so it runs on every commit rather than once.
