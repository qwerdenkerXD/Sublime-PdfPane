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

Over a thousand tests, no Sublime and no third-party packages. Many of them spawn real
`mutool` and `pdftoppm` against `tests/fixtures/`, which is the point: the
failures this suite exists to catch only appear once a real tool has read a
real document.

**The purity rule.** `renderer.py`, `layout.py`, `pdftext.py`, `overlay.py`,
`synctex.py`, `decoys.py`, `scheme.py`, `viewport.py`, `printout.py` and `savenet.py` must never
`import sublime` (`tests/run.py`'s `PURE_MODULES`). `tests/run.py`
refuses to run if one of them does, and a test asserts `sublime` is not in
`sys.modules`. That is not tidiness — it is what makes the logic that can
actually be wrong testable at all. When something is hard to test, the answer
is usually to move it into one of those modules rather than to give up on
testing it.

### The find panel's logic, pure

Sublime's find panel over a PDF (`docs/PLAN.md`, item 1) is mostly decided
in three of those modules, and each has its own test file:

- `decoys.py` — the decoder: the decoy line built from a query, where a
  landing on it fell, and what the reader pressed with which options.
  `test_decoys.py` runs it against `tests/find_stand_in.py`, a stand-in for
  Sublime's find written from the probe rounds. That stand-in is unreal by
  construction: it tests the decoder's logic, and whether Sublime's engine
  agrees is a question for the editor (`docs/VERIFY.md`).
- `viewport.py` — `ViewportRestore`, which puts the view back after every
  event of the find panel's: set at +0 ms, checked at +16, set once more if
  lost, per event. `test_viewport.py` drives it with a faked clock, one test
  per rule step 0 measured, including the half of the +0 ms sets that the
  editor lost.
- `scheme.py` — the colour scheme every PDF tab wears, a function of two
  colours, and the keys a window's scheme is made of (`SCHEME_KEYS`,
  `project_keys`). `test_scheme.py`.

`test_wiring.py` holds the files that name things to the code that has
to answer them: every command a palette entry, menu or key names; the keys
README's table lists; the build number and the status messages README and
the install message quote.

Forcing one backend at a time is the only way to exercise the skip paths on a
machine that has both, and the runner prints what was skipped and why. It
also fails loudly if *no* backend was found, because a green run that
verified nothing against a real PDF is worse than a red one.

### The fixtures, and what each is for

| Fixture | Catches |
| --- | --- |
| `slides.pdf` | 4 pages, 960×540 — the ordinary case. Also the corpus's only hybrid-reference file (Word's: `/XRefStm` in its trailer): a trailer a save appends must not name its stream (`saveIncremental` in `renderer.py`). `make_hybrid` in `test_renderer.py` builds a second from `inherited-box.pdf` |
| `inherited-box.pdf` | 21 pages whose MediaBox is inherited from `/Pages`. `mutool pages` omits the box entirely here, and a naive parser lays the whole document out as US Letter. Also the only fixture with links (22 named destinations) |
| `rotated-and-large.pdf` | 338 pages; page **112** carries `/Rotate 90`. Its rendered box is the swapped one, and `pdftoppm` gets it wrong without `-scale-dimension-before-rotation` |
| `outline.pdf` | a 4-deep bookmark tree, and a document with no links |
| `scanned.pdf` | 67 KB, 2 pages, **no font anywhere in the file**: two pages of `inherited-box.pdf` rasterised at 60 dpi and drawn back as full-page images. Readable, 5.9% and 7.6% ink, and completely opaque to a text extractor — this is the only fixture that reaches the "this PDF has no text layer (probably scanned)" branch, which is otherwise indistinguishable from "no match for that word" |
| `photograph.pdf` | 54 KB, 2 pages, also font-free: one continuous-tone scene at two exposures, full bleed, no paper anywhere. Its luma histogram has no landslide band, which is the only thing the scheme appearances' polarity rule knows how to read — see below |
| `truncated.pdf` | a 39 KB head of `slides.pdf`. mutool *repairs* it silently and reports a plausible page count, so damage detection has to reject it rather than trust the count |
| `synctex/main.pdf` | 3 pages built by `pdflatex -synctex=1` from `main.tex` + an `\input`-ed `chapter.tex`, so forward search has a multi-file case and inverse search has a right answer to be wrong about |
| `synctex/cropped.pdf` | the same body with `/CropBox [30 90 520 760]` inset into an A4 MediaBox. SyncTeX coordinates are MediaBox-relative and the rasteriser draws the CropBox: skip the offset and the band is **200 px** out — still on the page, which is the failure mode that reads as a rounding error |
| `synctex/rotated.pdf` | that page plus `/Rotate 90`. synctex is blind to page attributes and returns byte-identical records, so the rotated band must be the upright one turned a quarter turn |
| `print/annot-flags.pdf` | one page, three filled squares: red has the Print flag, green no flags (must not print), blue NoView+Print (hidden on screen, must print). The paper test of the print rules on both backends |
| `print/links.pdf`, `print/links-f4.pdf` | two Link annotations with a border and no appearance; without `/F` neither may print, with `/F 4` Poppler prints both borders and MuPDF neither (a residue, pinned) |
| `print/fid.pdf` | five pages for print fidelity: overprint (green where cyan meets yellow with `/OP`), K-only black, hairlines of 0 to 0.5 pt, layers whose print state is the opposite of their view state, a CMYK transparency group |
| `print/userunit.pdf` | 100 × 50 units with `/UserUnit 10`: MuPDF reads 1000 × 500 pt, Poppler ignores it (a residue, pinned) |
| `print/noprint.pdf` | AES-256, empty user password, printing not allowed: the permission refusal |
| `pictures.pdf` | 33 pages of pictures, one case a page, for Copy ▸ Image: upright, clipped, turned, the `/Rotate 90` page, soft masks and fadings, group alpha, eight pixel formats (SMask, colour key, a stencil mask, Decode, 1-bit, indexed, CMYK, JPX with alpha), a label on a photo, an OCR'd scan, layered scans, donut clips, a letterhead, a page with no picture, and page 1 again under saved marks. `build-picture-fixtures.py` makes it, `pictures-alpha.jp2` included, and says which page is which; its photo is drawn by the builder, so a copy is checked against its own pixels |
| `slow.pdf`, `deeparr.pdf` | three pages each, for the scan's stops: page 2 of `slow.pdf` takes seconds to read (a real kill), page 2 of `deeparr.pdf` throws (a FAILED page) |
| `verify.pdf` | 70 pages, 116 KB, one edge case per page, each named by an outline entry: unpunctuated lists, German abbreviations and hyphens, ligatures, standalone accents on a page set without `fontenc`, a table, a figure, a blank page, two columns, links, annotations with authors and dates, roman-then-arabic page labels, landscape, `/Rotate 90`, A5 and dark paper. `verify.json` says which page is which. Page **69** is the only page in the corpus that `mutool draw` refuses while the pages either side of it draw — 65 `/Separation` colour spaces, one more than MuPDF keeps — and mutool stops at it for text as well — `stext` and `text` resume after it, leaving that page empty and marked `unreadable` |

The `standalone-accents` page is the newest of those and the odd one out: the rest of `verify.tex` is set with `[T1]{fontenc}`, which has a composed glyph for every accented letter, so until 2026-09-23 no fixture in the corpus carried a standalone accent at all — the same blind spot that hid the ligature bug. That page drops back to OT1 for one group, where TeX has to build “ö” with `\accent` and the text layer really contains U+00A8 followed by `o`. Eleven of the twelve accents `pdftext.for_export` composes are on it; the twelfth, the ogonek, cannot be, because `\k` is undefined in OT1. Adding it cost no page: the padding loop pads to a fixed page number, so the document is still 70 pages and the failed page is still 69.

The `.tex` sources are beside the PDFs; rebuild with
`pdflatex -synctex=1 -interaction=nonstopmode <name>.tex`, twice.
`scanned.pdf` and `photograph.pdf` have no `.tex`: they are assembled byte
by byte by `tests/fixtures/build-image-fixtures.py`, which needs python3 and
mutool and nothing else, and which rebuilds both files unchanged. Converters
were tried first and all three produce a font-free PDF quite happily; they
lose on the other two counts. pdflatex and ImageMagick each stamp a
`/CreationDate`, so a rebuild is never byte-identical, and on the same
single page they came out at 96 KB and 104 KB against 54 KB for both pages
here (`mutool convert`: 577 KB). The absence of a font is asserted against
the bytes of the file — without that, "no text came out" would be equally
consistent with a broken `stext` call.

`verify.tex` is the exception to rebuilding by hand: run
`python3 tests/fixtures/build-verify-fixture.py` instead, which needs
pdflatex and mutool and leaves `verify.pdf` and `verify.json` unchanged.
pdflatex is fine here after all — `\pdfinfoomitdate`, an empty
`\pdftrailerid` and a pinned `SOURCE_DATE_EPOCH` take every clock out of
it — and the annotations mutool adds afterwards carry a fixed author and
date. `verify.json` is read back out of the finished PDF, not written from
the source, so it cannot drift; and the script refuses a build in which the
failed page draws or has lost a neighbour. There is no encrypted page in
it: encryption is document-wide, and would put a password prompt in front of
every other case, so it needs a fixture of its own.

The print fixtures in `tests/fixtures/print/` are written by
`python3 tests/fixtures/build-print-fixtures.py`, from python3 and mutool
alone (with the raw PDF writer `tests/fixtures/mkpdf.py`). Every one comes
back byte-identical except `noprint.pdf`, whose AES salt is random; a
rebuilt one behaves the same. Their tests are `tests/test_print_render.py`,
which drives the print job's renderer half in the job's own order (and,
with a stand-in `wsl.exe` that runs its command natively, the WSL-side folder
the PNMs go to), and `tests/test_printout.py` for the page the job writes
and the sweep: no age rule, the newest done job kept by its own stamp, the
WSL-side folder its marker names, never through a link.

What the browser makes of the page is checked outside the suite, in
`tools/print/` (dev-only, never in the package): node and `playwright-core`
with Chromium from Playwright's cache. Its README says how to run the box
and pixel comparisons (T25) and the progressive page's three runs (T26).

**How the SyncTeX band is tested, and why not any other way.** Reading `y`
(the baseline) instead of `v - H` (the box top) puts the band 8 pt low —
about one line — and it looks nearly right on screen. So the test renders
the page grey with `mutool draw -F pgm`, requires ink inside the predicted
band, and requires the 4 px strip immediately above it to be clear. Measured
on the fixtures: 0–3 inked pixels there for the correct rule, 356–808 for
the wrong one. One test asserts the wrong rule *fails* that check, so the
check cannot quietly stop discriminating.

**What the photograph is for, and the defect it pins.** The scheme
appearances cannot ask a page whether it is paper or a picture, so
`renderer.py` decides per page from the modal band of a luma histogram
(Rec. 709) of a fixed, jittered 24 x 32 grid of the page, read on a 400 px
verdict raster (hue rev4; before rev3 it was the green channel on a 24-px
grid of the reading raster): band >= 8 of 15 means "light page", and a page
on the other side from the scheme's paper is luminance-inverted before the
two scheme colours are mapped on, if its modal band is a landslide (55%).
Measured on rev4's raster: text pages 85-100% in one band, slides 64-92%,
a picture page with a little text 61%, and the two exposures of the
photograph 20% and 37%, where there is no such band.

Before the landslide rule the two exposures fell on opposite sides of the
band threshold: page 1 was left alone and page 2 inverted, its sun going
from (253,250,236) to (57,63,65), a photographic negative.
`test_tint_polarity.py` pins the fix, on a dark and on a light scheme. A
photograph that is mostly ONE dark tone (a night sky) is a landslide and is
flipped like a dark slide.

The rule is duplicated inside that test file, which is normally how a test
stops testing anything. It does not here: every case asserts the duplicate's
prediction against what MuPDF actually produced, over seven pages and both
polarities, so a duplicate that drifts from `_TINT_JS` fails on the first of
them.

**How "readable" is tested, and why each row has a twin.** Readable leaves
scheme's side only when the page's TEXT reads below 4.5:1 there and at
least 1.2 times better on the other side; the text is MuPDF's structured
text, read inside the render (`_TINT_JS`). A row that says "readable keeps
scheme's bytes" passes just as well when readable never switches at all, so
every such row in `TestReadableLeavesTextPagesAlone` carries a twin that
must switch: the invisible OCR layer (Tr 3) beside the same text drawn, the
page number "12" beside a 32-character footer, and the 40 pt bold "MWMW"
that the five fixed points missed. `TestSchemeAndReadable` builds coral,
light magenta, teal and forest green pages with eight lines of Helvetica in
their ink, and pins the side each lands on for scheme and for readable on
Mariana, Monokai and Breakers, plus verify.pdf p16 and slides.pdf p1. The
bound is pinned too: 4000 two-character lines of 4000 colours walk at most
1500 characters and sample at most 200 (the script's `T` line), and a page
of 200 000 invisible characters peaks at most 48 MB above scheme's mutool
(native only: WSL cannot see a Windows process's memory). The side is read
on a fixed 400 px raster, so `TestOneVerdictAtEveryWidth` asks one page at
several widths for one verdict. Every revert of the rule in the hue design
(`~/.claude-scratch/pdfpane/hue/design.md` section 8) turns its own rows red
on 1.23.10 and on 1.28.5 (`docs/PLAN.md`, *The page appearance*).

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

Its first section also names the find UI every PDF tab uses, Sublime's
panel or PdfPane's prompt, and why: the build, a vim mode, or the signal
that sent a tab to the prompt, with that signal's evidence. The pasteable
line carries it as `find=`.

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

### And the fourth layer, which is a person

`docs/VERIFY.md` is the checklist of what none of the three layers can
answer: whether a page looks right, whether a key reaches a command, whether
a click lands where the reader aimed. It is written per session, ordered by
what costs most if it is wrong, and it exists because everything in this
package that has ever been badly wrong was wrong in the editor while the
suite was green.

## 3. The stubbed-Sublime harness

`tools/harness/` — see its README. This is how `viewer.py` and `pdfpane.py`
get exercised despite importing `sublime`, and it is the only layer that has
ever caught a threading or lifecycle bug in this package. Both bugs it found
were invisible to a full green suite *and* to reading the diff twice.

Sixty-three probes ship with it, and they are the only coverage the parts of
this package that talk to Sublime have. `example_probe.py` drives a search
with the backend faked; `nav_probe.py` holds the back/forward stack and the
remembered reading place, including the ratchet that walked it backwards one
page per reopen; `scroll_probe.py` holds the invariant that an on-screen page
carries a click target for every line of it; `lock_probe.py` drives an
encrypted document from the prompt to a rendered page; `findui_probe.py`
drives both find UIs -- Sublime's panel heard through where its find lands
on a real buffer, and the prompt that is its fallback, none of it reachable
from `tests/`; `print_probe.py` drives Print, the `html_print` it hands on
to and the print job, with a recording delegate registered as Default's
and the browser a recorder; `exit_probe.py` holds what runs at Sublime's
exit, with the API down; `find_line_probe.py` holds the find line, on
`matches_probe.py`'s fakes: the current match with the count
(`listing.count_words`: "match K of M (page N)", "... of at least N so
far", "page N, match i of n on that page; at least N in all so far")
derived from the search's cursor, its K and M checked against the
fixture's own needles, true on every view after every move;
`count_probe.py` holds the count itself on the real MuPDF backend (totals
against a brute force, the walk's K, a key killing its read, a reload, a
failed page, only the tab in front, the stall, Find All's total and cap);
its [pgf] rows need pgfmanual -- the file `PDFPANE_PGFMANUAL` names, else
TeX Live's Debian doc paths -- and print NOT RUN without it, never PASS, so
a gate's NOT RUN count shows a machine without it;
`save_text_probe.py` holds our own save of a FreeText reading the text
again, through the real note / remove and flush_pending as well;
`forward_line_probe.py` holds a forward search's answer on the `.tex` it was
pressed in as well as on the PDF -- every answer the real command can get,
kept and dropped presses, the newest press only, and when the line goes. Three drive Copy ▸ Image through the real
viewer and the real MuPDF scan: `picture_scan_probe.py` the scan's
scheduling on the text worker, `route_default_probe.py` the harness's fake
clipboard route under master's own probes, and `copy_image_probe.py` the
menu entry's gate and the copy job, onto a clipboard stub that records each
write, or onto the tests' fake xclip. No probe and no test can run the real
xclip, wl-copy or osascript: `tools/harness/clipboard_guard.py` refuses any
that is not one of the tests' fakes, because under WSLg the real ones write
your Windows clipboard.

Five drive Find All's list of every match. `listing_probe.py` holds the
Viewer's list driver: the frontier, the list's own XML queue below the
index, the cap, subscribers and the build's time. `matches_probe.py` holds
the bottom panel over a fake built from the find-all rig's R1-R6 (a
second `create_output_panel` empties a panel, every API insert fires one
selection event inside the write). `tab_probe.py` holds the results tab, on
`matches_probe.py`'s fakes plus a tab as the rig measured it (RT1-RT11:
phantoms are the buffer's and regions each view's, a Split View clone
arrives bare and is activated before its `on_clone`, a drag deactivates the
tab first, a closed view stays valid until the next tab is made, hot exit
keeps settings and drops phantoms). `include_probe.py` builds a `main.tex`
that `\include`s a chapter with the real pdflatex, reads it with the real
mutool and looks a listed match up with the real `synctex`; a missing tool
fails it. `reopen_probe.py` holds a results tab frozen because its PDF was
closed (its rows reopen the PDF through the real `open_at` -> `open_pdf` ->
`new_file` route, the load faked) and the page label's underline, on
`tab_probe.py`'s fakes. `focus_sel_probe.py` brings a hidden tab forward
behind two sheets selected side by side, on the same fakes, whose
`focus_view` collapses a group's selection to an unselected target and
keeps it for a selected one (rig UI-F): every route must keep the pair; its
`OpenWindow` models open_file as the dev rig measured it, so inverse search
and Find All's source link must end as source | PDF.

`parse_stall_probe.py` times the text worker's parses beside a thread that
ticks every 10 ms, as the plugin host's UI thread would: verify.pdf's stext
read by the real mutool and repeated to ~3 MB of JSON and ~4 MB of XML, the
worker's count and parse may leave no gap longer than 15 ms plus half of
what one plain `json.loads` or `ET.fromstring` of it takes in the same run
(the median of three runs' worst gaps; it refuses to judge if a plain parse
takes under 40 ms). The bar is a ratio against a time taken in the same
run, which absorbs a slower machine but not load: D is the best of three
parses and the gap a median, so competing work raises the gap more than D
and tightens the bar (~20 ms of margin on JSON); a FAIL on a busy machine is
rerun idle before it is believed.

`parse_convoy_probe.py` (P2) and `parse_gc_probe.py` (P3) hold parse-stall's
round 2 on the same ~3 MB of JSON. P2: a Python thread registered with
`pdftext.defer_to` plays the UI, 20 `time.sleep(0)` calls (each a stand-in
for a `sublime_api` call that gives the GIL up) every 120 ms, while a worker
loops the count and `parse_json`. With `_DEFER_TO` emptied each call waits a
whole switch interval (arm A, must be over 3 ms: the convoy formed, so the
instrument could see it); as built, the per-call MEAN must be under 2.5 ms,
half a switch interval (arm B; ~5.4 against ~0.6 ms here). B's calls form two
groups, ~0.08 ms and ~1.1 ms (the worker runs to its next YIELD_EVERY check),
about half slow, so B's median flips on tens of microseconds of timer slack and
is not the bar (`~/.claude-scratch/pdfpane/convoy/finding.md`). A Python thread always has a frame, so
P2 tests the step-aside, not the idle gate, which `test_pdftext.py`'s T5
holds. P3 counts the GC's gen-1 and gen-2 collections over ten runs of the
count and `parse_json`, keeping what the index keeps, with the plain
hand-over hook in place of `_hollow` and `_text_block` against as built: as
built must make at most 0.6 times as many (70 -> 34 on 3.14, 207 -> 102 on
3.12; the count's hook alone 0.66, `parse_json`'s alone 0.83 on 3.14 and
0.85 on 3.12). The GC counts allocations, not time, so P3's counts repeat
exactly and load cannot move them.

`synctex_probe.py` drives the whole of M4 with the backend, the PDF
and the `synctex` binary all real, and only `sublime` stubbed — index to
line boxes to phantom html to a forward search that lands on page 2 to a
click that opens `chapter.tex:7`.

`synctex_probe.py` also forces the **WSL branch** — `find_tool` patched to
report `mode="wsl"`, and a document really built under `/home` so the path
recorded inside the synctex file is one Windows cannot open. That branch is
the one this machine never takes by itself, and it is where the shipped
NameError lived.

`sublime.set_timeout(fn, delay)` in the stub keeps a delayed callback out of
`drain()`; `drain_delayed()` runs those, in the order they come due,
and `advance()` runs everything as the editor's loop would, a zero-delay
timer that a delayed one queues included, and raises rather than stop
quietly when its limit leaves timers queued. Without that split a flash that
clears itself after 1.4 s was cleared by the next drain, and the probe saw
the state after the timer rather than the state the reader sees.

**The fakes the find panel needed, and why each is as awkward as it is.**
An unreal fake lies both ways: too harsh, it invents failures; too kind, it
lets a bug pass. Every one below was made harder to pass after a bug hid
behind the kinder version.

- `buffer_view.py` is a view with a real buffer. Its `replace` moves
  phantoms, folds, the selection and named points the way the editor was
  measured moving them — including a fold whose start moves when the text
  under it is replaced (round 19: fold (3, 42) becomes (9, 42)), so a
  missing refold fails instead of passing.
- `find_resources` lists a file written under `User/` only after the probe
  calls `sublime.index_resources()`, as Sublime lists one about half a
  second after it is written. A stub that listed it at once would let a
  colour scheme applied too early pass.
- The scheme probes' fake (`scheme_fixture.py`) runs the Preferences hook
  inside the set, where every view that inherits its scheme still answers
  the old one, as measured on 4213 (36 of 36). Its first version answered
  the new scheme there, and kept a synchronous restyle in the hook green
  that the editor showed as a second of the old scheme (box 25's sweep). A
  view's own settings callbacks fire inside its set, an output panel does
  not inherit the project, and Default/ui.py's picker is modelled line by
  line on a real clock: each as measured, or modelled both ways where it
  is not.
- Views and windows reach the code as fresh wrappers, equal by id and never
  the same object (`sublime.Fresh`), because that is what Sublime hands
  out. Code comparing tabs with `is` passed three review rounds against a
  stub that reused its objects, and laid no decoys in the editor.
- Clones — `BufferView.clone()`, two views on one buffer, as *File ▸ New
  View into File* makes — with folds kept by the buffer, or in a second
  mode by each view, since which one Sublime does is unmeasured.
- When Sublime reports a selection change is unmeasured, so the checks that
  depend on it run in every delivery mode: during the call that caused it,
  on the next tick, two ticks later, and applied late.
- `findui_probe.py`'s FakeFind types close to the way the dev rig measured
  4213 and 4215 typing (2026-11-13 and -14): a first letter lands in the
  prev set, and any change that leaves two characters or more lands in the
  parked current set, a paste as the first change included. The fake keys
  the park on a typed landing rather than on the length, so the row "a
  paste as the first change" searches from the park itself. Its first
  version searched later letters from the previous hit,
  never landed in the current set, and so kept green the line that said
  "the search stayed inside the selection" on every query typed in the
  editor. The rows "typed … / pasted …: a keystroke landed in the current
  set" prove each typing route reached that set before the next row says
  it posted no such line. Since the line was deleted (his decision,
  2026-12-01) no press posts it; the "In Selection on, …" rows check a
  press's landing in the park says nothing either.

**Where the find panel's measurements came from.** Not from this
repository: a throwaway package, NativeFindProbe, put the decoy line into
the editor on Windows, build 4200, round by round, and each round's
question, what was seen and the log line that confirmed it are in
`docs/PLAN.md`, item 1. The fakes above are built from those rounds. Where
a round could not answer, the probe runs every answer, and the question is
in `docs/VERIFY.md`.

Rule of thumb that has held so far: for anything with state, threads or a
cache, a fifty-line probe that runs the real functions beats any amount of
careful reading. Then move whatever it proves into a pure test in `tests/`,
so it runs on every commit rather than once.
