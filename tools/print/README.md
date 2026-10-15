# The browser half of Print's checks

Dev-only: `.gitattributes` keeps `tools/` out of the package, and the suite
never needs any of it. What a print looks like once Chromium has it --
the page boxes, the pixels, the image types, and the progressive page that
prints only when every page is in -- cannot be checked from `tests/`.

## Setup

node (v26 here) and `playwright-core` from this folder's `package.json`
(`npm i` in `tools/print`; `node_modules/` is git-ignored), with Chromium
from Playwright's cache (`~/.cache/ms-playwright/chromium_headless_shell-1243`;
`PDFPANE_CHROMIUM` names another). Headless, in WSL or Linux: nothing here
opens a window or a printer.

## Run

    python3 -I tools/print/run_checks.py            # everything, ~25 min
    python3 -I tools/print/run_checks.py --quick    # verify.pdf, MuPDF only

Put it under the memory cap. It prints one line per check and exits 0 when
all hold:

- **T25**, for `verify.pdf` and the 338-page `rotated-and-large.pdf`, on
  both backends: Chromium's PDF has every page within 0.75 pt of the
  source's box (`compare.py`), and its pixels differ from the source's less
  than the source shifted by 3 px does (`pixdiff.py`); `pdfimages -list`
  shows JPEG (MuPDF) or Flate-coded images (Poppler's PNG) at
  `print_scale`'s ppi, one per drawn page; and the one-size control -- every
  sheet at the first page's size -- is caught by the same comparison.
- **T26**, three runs of each: the progressive page calls `print()` only
  after its last page (`prog.mjs` with `prog_writer.py` writing the job
  as `printing.Job` does), also with a page that could not be drawn; a
  cancelled and a failed job never print; and a cleared folder, reloaded,
  shows its line and never prints (`cleared.mjs`).

`check_find_unchanged.py` is T23: print left `findui.py` and the four find
entry points in `pdfpane.py` as they were at the commit it was built on.

## The pieces

| file | what |
|---|---|
| `make_job.py` | a job's folder, without Sublime: the job's renderer half in its order |
| `print.mjs` | opens `print.html` by `file:` URL, waits for load, prints to PDF at the CSS page sizes |
| `compare.py`, `pixdiff.py`, `pngpx.py` | boxes and pixels against the source |
| `prog.mjs`, `prog_writer.py`, `cleared.mjs` | the progressive page: pages arrive, cancel, fail, cleared |
| `cmpdoc.py`, `cmp.js`, `colours.py` | Poppler's cairo pass against the source, and colour pixel counts (T4 counts the same way) |
