# PdfPane — a PDF reader for Sublime Text: project plan

*Revised 2026-08-17, after M0–M2 shipped and the self-check answered the
questions the first version of this plan could only list.*

## The goal

**Features, every one of them correct and seamless.** Features are wanted —
that is what the package is for. What is not wanted is a feature that does
not integrate, and the reason is an asymmetry worth stating exactly, because
it decides what ships:

| the reader wants something | what happens | what it costs |
| --- | --- | --- |
| the feature is **missing** | he opens a program built for PDFs | nothing. This is a text editor; nobody judges it for not being Acrobat |
| the feature is **there but ugly or out of place** | he opens the program built for PDFs *anyway* | **the package's reputation.** He judges it for the bad feature |

Both roads end at the external viewer. Only one of them damages PdfPane. So a
feature that cannot be made to look like it belongs is **worse than its own
absence**, and the honest move is to say so and not ship it — not because
features are unwelcome, but because that one is not ready to be one.

Seamless means a page that belongs to the window rather than sitting in a
hole in it: no editor furniture over the paper, nothing that ignores the
colour scheme, nothing that reads as "a plugin drew this". Correct means the
document is never damaged and never lied about — including when the reader is
doing something nobody tried during development.

**Never underestimate UX.** It is not the finish on top of the work; it is
the thing that decides whether the work gets used.

The rule that keeps it, written down 2026-08-28 at the owner's instruction
after a UX review found a shipped default that made the flagship feature
unusable:

> When a fix starts growing beyond what the current plan names: stop, finish
> only what is safely finishable, and say so explicitly — naming what the
> goal was and how the overrun threatens it — before building anything the
> plan does not name. **"It works" is not the finish line. "It works, and it
> is still the thing we set out to build" is.**

### Save As — confirmed in the editor, 2026-08-29

Three faults, found in order, each hidden by the one before it.

1. **The tab kept the original's caption.** `_open_pdf` names a tab with
   `set_name`, and an explicit name does not follow a `retarget` — so the
   next Save As dialog offered the file the reader had just chosen not to
   write to. The dialog prefills from the CAPTION, not from `file_name()`,
   which is how this was told apart from the two below.
2. **`Unable to save <path>`, with an empty error string.** `_divert`
   retargets the view during `on_pre_save` so Sublime's write misses the
   PDF. Right for `save`; fatal for `prompt_save_as`, which has already
   committed to a destination. The order is inverted now: Sublime writes to
   the chosen path, and the copy goes over it in `on_post_save`. The empty
   error is the signature — an OS failure carries an errno.
3. **`file_name()` became `None`**, and SublimeLinter's
   `on_post_save_async` died on `open(None)`. Only visible once (2) was
   fixed, because that hook runs only when a save completes. The adopt step
   now retargets after naming, which is the order `_open_pdf` always used.

The trade this design accepts, stated once: the file the reader names holds
223 bytes of the page-number buffer between Sublime's write and ours. The
ORIGINAL is never opened for writing at any point, which is the guarantee
the package exists for.

### The swallowed keystroke after a save — fixed 2026-08-29

A command pressed within about a second of a `ctrl+s` did nothing at all.
Found on Save As, but it was never specific to it: an outline press went the
same way. Sublime WATCHES the file a view is pointed at, and `on_pre_save`
wrote the marks into the PDF while the tab still named it, so the watcher
reloaded about a second later and took the command with it.

The discriminator, which is worth keeping: **a retarget's load does not
report as a reload** (`on_reload` never fires, measured 2026-08-26) and the
watcher's load **logs `reloading <path>`**. That is how the two were told
apart after a `revert` failed to close the window.

The divert now happens BEFORE the write. The reload still comes — the
watcher follows the file, not the view — but it no longer swallows
anything: `pdf_pane_outline` and `prompt_save_as` both dispatched inside
the window and both ran.

**Left as-is, on purpose:** every save is still followed by a full re-read
of the document and a buffer rebuild (`poll()` catches it, one line per
page again). On a 2.8 MB file that is real work for nothing. Not a defect
and nothing depends on it, but if saves ever feel heavy, this is where it
is going.

### To measure in the editor: does `set_name` clear `file_name()`?

Inferred, not measured, 2026-08-29. After a Save As the view answered
`file_name()` with `None`; the only naming call in that path is `set_name`,
and `_open_pdf` has always run `new_file` → `set_name` → `retarget`, which
would hide it everywhere else. The adopt step now retargets after naming,
which is correct either way — but the mechanism is an inference from one
traceback. Two lines in the Sublime console, on any ORDINARY file, settle it:

    v = sublime.active_window().active_view()
    print(repr(v.file_name()), repr(v.name()))
    v.set_name("zzz"); print(repr(v.file_name()), repr(v.name()))

If `file_name()` survives, something else nulls it and this is not finished.
Belongs in `sublime-phantom-facts` once measured.


## Status

**Built and committed** (`348916e` … `21ad8e5`, no remote yet):

- **M0** rename, entry points, keymap policy, `messages.json`, MIT licence.
- **M1** `renderer.py` — dual MuPDF/Poppler backends over stdout, strict
  `find_tool`, geometry via `mutool run` `getBounds()`, both path
  translations.
- **M1b** lifecycle — `plugin_loaded()` rebuilds PdfPane tabs after a restart
  or a Package Control upgrade; `on_load_async` checks for a renderer
  *before* touching the user's tab.
- **M2** `layout.py` — the pure page model, no `sublime` import; `viewer.py`
  holds the scheduler, byte-budgeted eviction, damage detection and a
  `failed` set.

- **M3** search with on-page highlighting, clickable link hotspots, centring,
  printing. See the M3 status section below.
- **M3a** a dark mode that matches the colour scheme, hue-preserving, off by
  default. Confirmed in the editor.
- **M4** SyncTeX both ways: forward search with a flash, inverse search by
  clicking a line. See the M4 section below for what the measurements
  changed. Confirmed in the editor 2026-08-19, which found five bugs; see
  "The first editor pass".
- **M4b** the tab reports the PDF as its file name. Behind
  `report_file_name` until 2026-08-28; unconditional since.

**428 headless tests**, both backends live (mutool 1.23.10, poppler 24.02.0,
synctex 1.5, no skips). `python3 tests/run.py`; seventeen probes in
`tools/harness/`; see `docs/TESTING.md` for the other two layers.

- **M7** the find UI. Sublime's own panel, adopted and driven, with what it
  cannot do saying so; `find_ui` also offers a bar of ours and the plain
  prompt. Built 2026-08-19 — the bar first, on four facts section 14
  measured, then reversed on how it felt. In the editor since; the third
  pass found the one-input-panel-per-window bug through it.
- **The save guard** closed 2026-08-26: every save route diverted, the
  buffer repaired at the scroll position it was at. See "The save guard,
  and why the buffer is not the file".

**Remaining, in the order they will be done — release is last. M6 and M5
sit below in the order this file grew; M8 was written last and sits after
the measurements it rests on:**

0. **A table-of-contents pane** — the next thing, and the first PdfPane
   feature that is a second view rather than a change to the page. The
   outline is already read (`renderer.outline()`, MuPDF-only) and shown in
   a quick panel; a pane is about where it lives, not about getting it.

1. **M8 — done, 2026-08-27.** A press on a phantom can report its own
   position, which deleted the arming machine (767 lines) and unlocked
   annotations: a page draws the document's own links and nothing else,
   inverse search is a right-click, and a reader can highlight a word,
   write and edit notes, remove any of it, and undo the lot. Confirmed in
   the editor across five rounds; see the M8 section and `docs/VERIFY.md`
   §0–§0d.
2. **Save As writes an annotated copy** *(built 2026-08-29)*. File > Save
   commits pending marks into the document, as `ctrl+s` does. File > Save As
   copies the document to the chosen path, writes the marks into the COPY,
   and moves the tab onto it -- which is what Save As means for every other
   file type, so it needs no explaining. The original keeps whatever it had.

   `flush_pending(into=...)` does the work: the copy happens first and
   everything follows it, so a failure leaves the original untouched, the
   marks still pending and the tab where it was. Sublime's own write is
   diverted throughout, because what it would put at that path is the
   page-number buffer.

   Two faults found while building it, both by probes and neither obvious:

   - **A divert in flight is not a Save As.** `_is_save_as` compares
     `file_name()` to `pdf_pane_path`, and during a save the name on the tab
     is the throwaway `_divert` retargeted to -- ours, not the reader's. A
     second `on_pre_save` would have read that as a target and copied the
     document onto our own temp file.
   - **The tab must follow the copy only once there is one.** The first
     version diverted onto the target before writing, so `_undivert` put the
     reader on a file that was never created. It passed anyway: the fake
     viewer could not take the new argument, so the write failed for real
     and the check measured the failure path while reading as the success
     one. Both paths are asserted now.

3. **Say what the format can do, not only what we can** *(README fixed
   2026-08-28; the lesson is the item)*. He built the annotation feature,
   used it for a week, and then said: *"I've learned something new:
   Highlights can get notes. I didn't know that"* -- and, asked, *"It's just
   that I didn't know it's possible in PDFs in general. I've only ever seen
   the note boxes."*

   Which is a sharper finding than a documentation gap. It is not that our
   README hid our feature; it is that **the capability is unfamiliar in the
   format**, because most readers surface a comment only as a separate
   sticky-note icon. A highlighted passage with a remark attached looks like
   plain highlighting until something offers to open it. So a reader meeting
   his own reviewer's comments would not know to look, and neither did the
   person who wrote the code to show them.

   Two consequences worth keeping:

   - **Where a feature exposes something the format can do but its usual
     tools do not show, say so explicitly.** Listing our commands is not
     enough -- the reader has to be told the thing exists at all. The
     annotations section says it now.
   - The README had annotations under **"What it cannot do"**, whose
     preamble reads *"These are limits of Sublime's minihtml engine... not
     going to be fixed"*. Twenty-seven lines describing a working feature,
     filed as a limitation, because the section was written before it was
     built and nobody moved it. Worth a pass over the other headings before
     release: `M5` is where that belongs.

4. **PyMuPDF: checked and refused** *(2026-08-28, and the reason is worth
   keeping)*. Asked before release, because the README implied WSL was
   required on Windows and a Python binding would remove the subprocess
   entirely. It cannot be used, on two independent grounds:

   - **Licence.** PyPI gives PyMuPDF as *"Dual Licensed - GNU AFFERO GPL
     3.0 or Artifex Commercial License"*. PdfPane is MIT. Importing it makes
     a combined work and takes the whole package AGPL.
   - **Python.** `requires_python: ">=3.10"`, no cp38 wheels. Sublime's
     plugin host is 3.8 -- `.python-version` says so -- so it cannot be
     imported at all.

   **The licence point is why the present design is right rather than a
   workaround.** mutool is AGPL too; PdfPane stays MIT only because it runs
   it as a separate program, and invoking is not linking. The subprocess
   boundary is a licence boundary as much as an engineering one, and any
   future proposal to bind a renderer in-process runs into the same wall.
   Worth stating before somebody reads "we shell out to a binary" as a thing
   to clean up.

   And the premise was soft anyway: **WSL was never required, for either
   backend.** A native `mutool.exe` on PATH has always worked, and both
   tools are one line on Windows -- `winget install ArtifexSoftware.mutool`
   and `winget install oschwartz10612.Poppler`, winget being part of the
   system. README corrected twice over: its table sent every Windows reader
   to WSL, and the first correction then asserted Poppler had no Windows
   package, which it does. **Both of those came from a search returning
   nothing, which is not the same as checking** -- he settled each in
   seconds with `winget search`. A negative from a search engine is not a
   measurement; the tool that would install it is.

   **A minimum mutool version is still open, and the way to get it is not a
   comparison.** winget carries 1.23.0, scoop 1.28.0, the suite runs against
   1.23.10 -- so the version a Windows reader gets by following our own
   instructions is a patch BELOW the one `setAuthor` and
   `setModificationDate` were measured on. His framing is the right one:
   settle it at M5, *"when we know which features are all needed"*. The
   floor should be derived from the calls this package actually makes --
   every `mutool run` script in renderer.py, and every flag passed to
   `mutool draw` -- and then checked against a real install, rather than
   guessed from the newest version that happens to work here.

5. **Signing, revisited** *(works, 2026-08-28; added mid-flight and wants a
   second look)*. `annotation_author` and `annotation_edit` ship, marks
   carry `/T` and `/M`, and an edit either claims a note or leaves a
   `Edited by: … On: …` line in it. It works and it is not finished being
   designed, which is the cost of building it on the way past rather than
   planning it — his words: *"exactly why adding features on the go is
   bad"*. What to weigh when it is looked at again:

   - **The edit line changes the reader's own text**, which is a heavier
     intervention than metadata. It is the only place this package writes
     words of its own into somebody's document. Worth asking whether the
     information belongs in `/T`/`/M` after all, or in a Popup, or nowhere.
   - **The author is only reachable through a settings file.** No command,
     no prompt on first mark, no way to see whose marks are whose beyond
     hovering them one at a time. The review's *annotation index* would
     want exactly that, and the two should be designed together.
   - **Two byline formats** exist — `PageAnnotation.byline()` for the
     tooltip and `_annot_byline_long()` for the panel. Fine while there are
     two surfaces; a third would make it a formatter.
   - `"keep"` silently behaves as `"claim"` when no author is set. Correct,
     and it is the sort of implicit rule that wants saying in the UI rather
     than only in a comment.

6. **M6** — one document, several views. The `Viewer`/`Document` split, so
   opening a PDF in a second window mirrors the tab instead of refusing.
   The *read* half of the API clears the 4107 floor (`View.clones()`,
   `Buffer.views()`, `is_primary()`); clone creation does not —
   `force_clone` is 4135/4151 — so that is the first thing to settle.
7. **M5** — tests and release, now at the end of this file. It is smaller
   than it was: the self-check it wanted already ships at fourteen sections.

## What minihtml actually does here

Measured on ST 4200 (Windows x64, py3.8) by `PdfPane: Self-check`, sections
1–10. Not read from the documentation, which is wrong about the first row.

| Measured | Consequence |
| --- | --- |
| Phantom `<img>` loads from `data:` URLs only; `file://` and `res://` are silently ignored | Pages inline as base64; only a window of pages can be resident |
| A declared `width`+`height` reserves the box exactly, decoded or not — 400 px for a declared 400 | Non-resident pages hold their height via a 1×1 placeholder; the document height is constant and the scrollbar never jumps |
| Image px map 1:1 to layout units (slope 1.0000), chrome 5.00 units | Rasterise to exactly `viewport_extent()[0]` |
| `PhantomSet.update()` drift: **0.0** layout units | Pages stream in under the scroll; a recompiled PDF refreshes in place |
| `layout_extent()[0]` grows with an over-wide phantom (44 → 2825), and `set_viewport_position` honours x | **Zoom past fit-width is usable** |
| `text-align:center` is a no-op: `LAYOUT_BLOCK` shrink-wraps to the image | Centre with a computed `padding-left` |
| **`display:block` on an `<img>` reserves its box and paints nothing** | Never style the image; use a `<div>` row around it |
| A `<div>` row with `position:relative; top:-Npx; margin-bottom:-Npx` draws over the page at **zero** width and height cost | **On-page overlays work** |
| **`cursor` works on a bare `<a>` and not inside an overlay row** — `default` gives an arrow on a plain link; on a lifted row it is ignored wherever it is declared. Not a property the reference lists | A whole page can be clickable, for focus, without claiming to be a hyperlink |
| A press that lands on a phantom reaches neither a mousemap nor Sublime's own focus handling | Anything a click on the page must do has to be an `<a>` and an `on_navigate` |
| Eight such rows each keep their own hit area, and of two on the same pixels the **later** one takes the press | A page can be tiled with one target per line; overlap is resolved by emission order |
| An inline `<img>` keeps descender space its negative margin does not cancel | Overlay rows need `line-height:0`, or the page grows as it gains overlays |
| **An `<a>` around an overlay is clickable**; `on_navigate` fires | **Hotspots work** |
| The href is rewritten in transit: `?` arrives as `/` (`&amp;` decodes correctly) | Encode hotspot targets as path segments, never a query string |
| 1000 phantoms: 16 ms to build, 200 ms to lay out. Steady state (8 replaced) **7.1 ms** | Rebuilding on every scroll tick is affordable |
| 800 overlay bands on one page: 175 KB html, **1.4 ms** | One hotspot per word is affordable |
| `wsl mutool`: ~134 ms first page, ~42 ms/batched page, ~0.4 ms/page to base64 | Batch contiguous runs, render off the UI thread |

## How this plan was wrong, and the rule that follows

The first version listed four unsettled measurements and treated the answers
as a formality. Getting them took three self-check runs, and the check
returned **four wrong verdicts** along the way — a false FAIL on box
reservation, and three false PASSes on overlays and density. Each one was
internally consistent and each was caught by looking at something outside
the verdict: a number printed four lines above it, or a picture.

The specific traps, because M3 and M5 will write more checks like these:

1. **A declared `width`/`height` blinds a measurement to whether anything
   was drawn.** The box is reserved either way. To ask "does this construct
   still paint?", drop the attributes and use a natural-size image: drawn
   contributes its own height, dropped contributes a line box.
2. **Height cannot distinguish "stacked" from "side by side."** `<img>` is
   inline, and `max(tall, short) == tall` is exactly what a working overlay
   produces. Assert width too.
3. **Nothing measurable sees z-order.** Ask the picture — and ask it about
   *colour*, not position. Translucent yellow over the blue page composites
   to `#87b587`; over the editor background it is `#7e7729`. "Is it green or
   olive?" is answerable by a stranger filing a bug report. "Is it across or
   beside?" is not.
4. **Judge independent failure modes separately.** One predicate ANDing
   cheap-enough with free-of-height emitted `FAIL — even 50 bands exceed
   2.0 ms` directly beneath its own table reading 1.5 ms for 800.

## The headline: overlays and hotspots

The construct, in full, since three variants of it do not work:

```html
<div><img src="PAGE"  width="W" height="H"></div>
<div style="line-height:0; position:relative; top:-Ypx; margin-bottom:-Bpx;">
  <a href="pdfpane:hit/PAGE/LINE"><img src="BAND" width="W" height="B"></a>
</div>
```

The `<img>` tags carry no styling of their own; the row is what positions
them. `top` is measured from the bottom of the page, so a band at page-y
`y` needs `top:-(H - y)px`. `margin-bottom:-B` gives back the space, which
leaves every subsequent row's flow origin unchanged — so N bands compose
without arithmetic between them. `line-height:0` removes the descender gap.

This is load-bearing for three features that the previous plan listed as
impossible or coarse:

- **On-page search highlighting** — all hits, plus a distinct current hit.
- **Clickable link rectangles** — hyperref destinations, `\ref`, `\cite`,
  external URLs.
- **Precise inverse search** — one hotspot per text line, so a click maps to
  a `.tex` line directly instead of being inferred from the viewport top.

## M3 — Making it a reader people can publish

**Already built, contrary to the first draft of this plan.** Checked against
the code rather than the milestone list:

- *Keyboard scrolling* — `pdf_pane_scroll` with `by: viewport | page` and
  `to: start | end`, bound to up/down/pageup/pagedown/space/home/end under
  `setting.pdf_pane`, so `move` never drives the caret.
- *Escape hatches* — `PdfPane: Open in external viewer` and
  `PdfPane: Export page as PNG` both ship. **Printing does not**, and that
  is the one real gap left in this group.
- *Viewport x* — every `set_viewport_position` already reads x from
  `viewport_position()` and preserves it. The "hard-codes x to 0" note
  described the prototype, not this code. Nothing to fix.

Remaining:

- **Text search, with real highlighting.** *The model is built and tested:
  `pdftext.py`, plus `Backend.stext()`. See the appendix for what the
  measurements changed.* What is left is the wiring: run the index in the
  background, fetch XML per drawn page, and emit a band per hit through the
  overlay construct. Budget: 2.0 ms per page across 8 resident pages, and
  800 bands cost 1.4 ms, so hits are never the constraint.
- **Print.** `os.startfile(path, "print")` on Windows, `lpr` elsewhere, or
  hand off to the external viewer. A reader that cannot print is not
  finished.
- **Link hotspots.** `mutool run` can enumerate link rectangles; wrap each in
  an `<a href="pdfpane:goto/<page>">` or an external-URL target. Targets are
  path segments — `?` does not survive.
- **Centering** via computed `padding-left` — `(viewport_width - page_width) / 2`,
  recomputed on resize. `text-align:center` does nothing.
- **Dark mode — see the dedicated section below.** `mutool draw -I` is what
  exists today and it is not good enough to ship as the default.
- **Deferred, with reasons**: *two-page spread* breaks the one-line-per-page
  invariant across `write_buffer`, `measure_offsets`, `visible_pages`, `goto`
  and `apply_phantoms` — it needs a row model, so it is its own milestone.
  *Fit-height* needs `self.width` generalised to per-page widths first.

## M3 status (2026-08-17)

**Done and committed**: search with on-page highlighting (`ctrl+f`, `f3`,
`shift+f3`, `escape`), link hotspots, centring, printing. 216 headless tests.
Two adversarial review rounds over the real diffs produced one blocker and
nine majors/minors; every one that survived refutation is fixed, and the four
from the second round were each reproduced first.

**What the reviews caught that reading did not**, worth remembering because
both were invisible to the test suite and to me:

1. *Search worked exactly once per tab.* The index lived only inside the
   SearchSession, and a second query built a fresh one, found nothing
   indexed, and parked on PENDING with no job outstanding. A comment of mine
   asserted the rebuild that no code performed.
2. *A search started or cleared during the link pass destroyed every hotspot
   for the life of the tab.* The links job was stamped with `search_gen`,
   which means nothing to a payload with no query in it.

Both were found by agents that **reproduced** them with a stubbed-Sublime
harness rather than by reading. `viewer.py` can be driven headlessly:
symlink the repo as `PdfPane/`, stub `sublime.py` with a drainable
`set_timeout` queue, import it. That harness is worth keeping.

**Still open in M3**: nothing blocking. Worth doing before release —
per-line hotspots for precise inverse search (M4 depends on them), and a
text-free fixture so the scanned-PDF path has a headless test.

## M3a — Dark mode that belongs in the window  *(done, 2026-08-17)*

**Shipped and confirmed in the editor**, including on a dark slide deck and a
document with figures. `"invert"` defaults to `"off"` — a remapped page is a
change to someone else's document and is asked for, not assumed.
`"invert_style"` is `"scheme"` (this) or `"simple"` (the old exact inversion,
no overhead). The reader's verdict on the residual 14 degrees: it "fits the
dark mode quite well".

Standing requirement, not a polish item: **if PdfPane offers a dark
appearance, the page has to look like it belongs to the colour scheme.** The
current `mutool draw -I` output is ugly and does not sit well next to a
Mariana editor — a per-channel inversion turns paper into pure black
(`#000`) against a `#303841` window, so the page reads as a hole rather than
a document, and every figure and photograph comes back as a negative.

The target: paper renders as the scheme's background, ink as its foreground,
and coloured content keeps its hue rather than being complemented.

**Built, 2026-08-17** — `renderer.render_tinted()`, `"invert_style"` setting,
default `"scheme"`. What the measurements changed:

- MuPDF has the remap in C: `Pixmap.tint(ink, paper)` via `mutool run`.
  `mutool draw` has `-I` and `-G` but no tint, so the JS binding is the only
  route, and its Buffer can only `save()` to a path — `saveAsPNG` unlinks its
  target first, so `/dev/stdout` is refused. Dark mode is therefore the one
  render path that uses a temp directory, created and removed per call.
- **Polarity has to be decided per page.** A fixed mapping turns an
  already-dark slide deck *light*. Measured: a text page sits at modal
  luminance band 15/15, a dark slide at 1/15 — not close, so a sparse grid
  settles it. An already-dark page gets the same two colours swapped, which
  lands its background on the editor's.
- Sampling every pixel of a separate 64 px thumbnail cost 15 ms/page — five
  seconds for a 338-page document. Sampling a coarse grid of the page already
  being rendered brings the whole batch to **8% over a plain render**.
- **tint alone complements hues**, exactly as `-I` does: measured on a
  pstricks diagram, yellow (255,255,0) becomes (48,56,233), a 177 degree
  shift. `invertLuminance()` flips light and dark and leaves hue alone (14
  degrees on the same pixel). The shipped pipeline is therefore: detect
  polarity, `invertLuminance()` a light page only, then `tint(background,
  foreground)` for both. A page already dark must not be flipped at all.
- The map is linear from the source's black and white points, so only *pure*
  white paper lands on the editor background exactly. slides.pdf's background
  is (30,30,30) and maps to (68,76,85) — close, and approved by eye. Making
  the page's own background land exactly on the editor background is possible
  (solve for the endpoint from the measured modal luminance) and is **not**
  done, because what was reviewed and approved was this.
- A grayscale-plus-palette rewrite was the other candidate: 0.44 ms per page,
  half the PNG size, no temp files, and it keeps the batched stdout pipeline.
  Rejected on looks — everything becomes duotone, and colour figures lose
  their hue. Worth remembering if the temp files ever become a problem.

**Still open:** a full-page photograph has no dominant light or dark band, so
the modal rule may tint it as though it were paper. Wanted: a cheap
measurement that distinguishes pictorial pages from text on paper.

**Decided: per-pixel remap.** The tint overlay is rejected — it tints ink
and paper alike, and losing contrast is not an acceptable price for a
cheaper implementation. The remap is what gives a native-looking page, so
the work goes into finding it a fast path rather than into a shortcut that
looks wrong.

- **Detect the theme from the colour scheme's background luminance**, never
  `ui_info()['theme']['style']` — that reported `'light'` on a Mariana setup
  whose background is `#303841`. `view.style()` gives `background` and
  `foreground` directly, which are also the two colours to map onto.
- ~~**Tint overlay.**~~ Rejected: a translucent scheme-coloured rectangle
  over an inverted page is nearly free and shifts black toward `#303841`,
  but it tints ink and paper alike and the contrast loss is the whole
  problem it was meant to solve.
- **Per-pixel remap — the chosen approach.** Map luminance onto
  the background→foreground ramp so paper *becomes* `#303841` and ink
  becomes `#d8dee9`, leaving saturated content alone. Doing this in the
  plugin host is the problem: a fit-width page is ~1384×1791, about 2.5 M
  pixels, and there is no numpy in ST's Python 3.8 host. Check whether it
  can be pushed into the renderer instead — a MuPDF `-c` colourspace or a
  tint option on `mutool draw`, or a `mutool run` script that walks the
  display list. **Verify what `mutool draw` actually exposes before
  designing around it**; mupdf-gl has a tint feature, which does not mean
  the CLI does.
- **Whichever wins, the placeholder colour has to follow.** It is set once
  in `load()` today and must be rebuilt on toggle, or non-resident pages
  flash the wrong colour as they stream in.
- **Do not invert photographs.** Whatever the mechanism, a scanned page and
  a figure need different treatment from a text page, or the reader looks
  broken on exactly the documents people scroll fastest through.

## M4 — LaTeX integration  *(built, 2026-08-18; not yet confirmed in the editor)*

Everything below was measured against synctex 1.5 and the new
`tests/fixtures/synctex/` before it was written, and the coordinate rule was
then re-measured by a pass told to refute it.

**The transform** — `synctex.py`, pure, tested against pixels:

- `v - H` is the box **top**, `v` the bottom, and **`y` is the baseline**.
  Predicted band top against the first inked pixel row, six lines on three
  pages: 0.04–1.2 px. From `y`: 28–41 px out. This plan carried the `y` rule
  until the pixels were looked at.
- Units are big points, origin **top-left**, y downward. No page-height flip.
- Records are **blind to `/CropBox`, `/Rotate` and the MediaBox origin**:
  five PDFs built from one body with different page attributes returned
  byte-identical records. So `PageBox.ox_pt/oy_pt` is mandatory — skipping it
  is 200 px on a modestly cropped A4 page, still on the page — and `/Rotate`
  had to be added to `PageBox`. The geometry probe had been printing it since
  M1 and nothing read it.
- `W` is the width of the whole text block, not of the matched text, so the
  flash is a full-width band. `x` is a tight caret anchor (0.0003 pt).
- 180° and 270° follow the same construction as 90° and have no fixture.

**What synctex will not tell you**, all measured, all silent:

- `view` returns **exit 0 with an empty result** for a missing sidecar —
  byte-identical to "this line produced no output". So PdfPane stats the
  `.synctex.gz`/`.synctex` sibling itself. Both forms work; it takes the
  newer, as synctex does.
- `view` **never reports a miss**: a comment line, a blank line and a line
  past EOF all return a record, snapped to the nearest thing it knows.
- **Staleness is ignored entirely.** A synctex file four years older than its
  PDF answered with the wrong page, exit 0, no warning. PdfPane compares the
  mtimes and says so, and jumps anyway.
- The `Input:` path is the one recorded at build time, complete with a `/./`
  segment, and does not follow a moved PDF — so it is normalised, checked for
  existence, and falls back to the basename beside the PDF.
- `-d` selects a synctex file by recency across four candidate paths **and
  deletes the losers**. Never passed.
- There is no `--version`; the banner is on stdout and precedes every result,
  including the failures. `find_tool` already parsed it, unchanged.
- The documented page hint in `-i line:column:page:file` is **not
  implemented** in 1.5: a fourth field silently becomes part of the filename.
  Exactly three are sent.

**Inverse search** — one transparent hotspot per unmerged text span, built
from the line boxes the index was already parsing and discarding, packed as
`array('f')` (19 bytes a span against 186 as tuples):

- The probe point is the span's **midpoint**, and that is measured, not
  aesthetic: probing at the box origin resolved 6 of 9 fixture rows correctly
  and named the wrong *file* for two of them, because the left edge lies in
  the margin where the enclosing box belongs to another `\input`. The
  midpoint was 9 of 9.
- Spans, not merged rows. Merging is deliberately over-inclusive for search,
  and every point it gains costs the horizontal resolution that separates two
  source lines set on one typeset line. 89 spans on a median page against 38
  rows, 513 at the worst — inside the 800-band budget M3 measured.
- **Of two `<a>` rows on the same pixels, the one emitted later takes the
  press** — measured in the editor, self-check section 12, 2026-08-18. So
  the overlap policy is emission order: line targets first, the document's
  own links last, and a `\ref` keeps its click while the line carrying it
  is still a target everywhere else. Before that was measured, a span
  touching a link was given no target at all, which cost those lines
  entirely — and all 385 link rectangles in the fixture corpus sit under a
  text line.
- **Every row of a tiled page gets its own hit area** — section 13, at the
  size and density a real page uses. minihtml hit-tests a row where
  `position:relative` painted it, not where the flow left it, so a page can
  be tiled with one target per line.
- **A click on the page focuses the tab** *(from the editor, 2026-08-18)*.
  Sublime focuses a view when a press lands on buffer space — the gaps
  between pages, the margin beside them — but not when it lands on a
  phantom, and a PdfPane tab is almost entirely phantom. In a split window
  that left the editor focused while the reader was looking at the PDF, so
  `ctrl+shift+j` went to the `.tex`, where it is `join_lines` and silently
  edits their source.
  A **mouse binding** (`button1` in the `setting.pdf_pane` context) was
  tried and never fired, which was read as "the phantom takes the press
  before any mousemap sees it". *(Doubtful since 2026-08-27: a right-click
  over a page opens the menu and focuses the tab, so a phantom does not
  swallow mouse input as such — and that test ran with a transparent anchor
  over every pixel, so minihtml always had a link to activate. VERIFY 0b
  asks it again.)* So the page was a transparent `<a>` covering itself,
  always, and therefore showed the **hand** pointer, which was chosen in the
  editor over the alternatives. The reason recorded for that choice —
  `cursor` is honoured by minihtml on a bare `<a>` but ignored inside this
  construct — *is wrong in both halves: `cursor` is not a minihtml property
  at all, and the hand is the anchor rather than anything CSS could style.
  See "The pointer over a page".* So the choice was a hand over
  the page, no click-to-focus, or a focus strip confined to the paper
  margins. Clicking a pane to focus it is what every other tab in
  the editor already does and needs no visual hint; the line targets keep
  the hand, because those do something.
- **Every band on a page is emitted in one vertical order, whatever kind it
  is** — flash, search highlight, line target, link. A page carrying one
  ordered column and one shuffled column answered three presses out of
  eighty, so a handful of link rectangles in mutool's order could cost a
  page of line targets that were themselves perfectly sorted. Kind only
  breaks a tie at the same top edge, and that tie is the overlap policy: a
  link is written after the line it covers, so it takes the press.
- **Overlay rows must be emitted top to bottom, or only the first one can
  be pressed.** Four crowds of rows answered every press and all four were
  written in vertical order; the one crowd written in order of decreasing
  area answered only its first. It cost five rounds in the editor, because
  the rows all *paint* correctly whatever order they are in -- the failure
  is invisible until someone presses one. Self-check section 13 measures it
  directly: forty rows in order beside forty shuffled ones.
- **A rebuild has to rebuild the index too.** `_reloaded` asked
  `hotspots_wanted()` — are targets on the page right now — where it meant
  `sync_usable()`. In armed mode nothing is armed when a rebuild lands, so
  the index was never rebuilt, `line_boxes` stayed empty from `_drop_text`,
  and inverse search silently stopped working for the life of the tab. It
  reads as "it worked once and I cannot reproduce it", and a LaTeX rebuild
  is exactly when someone reaches for it.
- **The click is armed, not permanent** *(changed 2026-08-18, from the
  editor)*. `ctrl+shift+j`, then one click, and **the armed targets are
  drawn** — a light blue wash over every clickable line. Invisible targets
  made "click a line" unanswerable: a reader who clicks and gets nothing
  cannot tell an inert page from a missed line, which is how two rounds of
  "it does not work" started. Permanent hotspots shipped
  first and were wrong twice over: a click meant to focus the pane jumped
  the editor somewhere, and every line of text was a second clickable thing
  over the document's own links — which is the overlap question above,
  re-entering through the front door. Armed, the page is inert until asked,
  so links keep every press that lands on them and the overlap never
  arises. `"synctex_click"` takes `"armed"` (default), `"always"` or
  `"off"`. *(All of that is gone as of M8, 2026-08-27: a press reports its
  own position, so a right-click can act on the line under it and the page
  needs no targets at all. The setting, the modes and the arming are
  deleted; see the M8 section.)*
- The index therefore starts at **load** for a document that has synctex
  data: a phantom has to exist before it can be clicked. A PDF without
  synctex data still indexes lazily, on its first search.

**Integration**, measured on this machine rather than recalled:

- **LaTeXTools is not installed here.** Its `BaseViewer` was therefore *not*
  written against memory — that is left undone deliberately, and doing it
  means reading the upstream source first.
- **LaTeXYZ is installed**, and its jump hook delegates to a command named
  `jump_to_pdf` taking `from_keybinding` and `keep_focus` and supplying no
  file and no line. Nothing installed provides that command, so its
  ctrl+shift+click mousebinding does nothing today. PdfPane answers it — the
  one un-namespaced command in the package, for that reason.
- No package on this machine parses `%!TEX root`, so there was no local
  dialect to match. PdfPane's own is documented rather than claimed to be
  anyone else's.
- PDF resolution follows the order this plan set, with one addition: among
  candidates that exist on disk, a tab already showing one wins.

**Confirmed in the editor, 2026-08-18** — forward search, inverse search,
the flash, the link hotspots, click-to-focus, and the guards around
`report_file_name`. What it cost is in the table above: five rounds, of
which four were spent on one unmeasured platform behaviour (rows must be
written top to bottom) and one on a fix for a cause that turned out wrong.

## M4b — a tab that *is* the file  *(built 2026-08-18, needs the editor)*

A PdfPane tab was a `new_file()` scratch buffer carrying the path in a view
setting, so `view.file_name()` was `None` and every key binding built on
`${file}` / `${file_path}` — open with the default application, reveal the
parent directory — silently did nothing. `prepare_view` now calls
`View.retarget(path)`, behind `"report_file_name"` (on).

**The setting was deleted on 2026-08-28, and the retarget is unconditional.**
Shipping it `false` did not buy the caution it was meant to. `_pdf_of`
answers `None` for a tab with no file name, and it gates the annotation
flush (`on_pre_save` holds the only production call of `flush_pending`), the
mark undo, and the listener-level save refusal — so the shipped default
meant annotations could be made and never written, and `ctrl+s` over a
pending mark opened a Save As dialog. The guards below were written with
this milestone and proven in the editor on 2026-08-18 and again on
2026-08-26; they were simply not being reached. Every harness probe already
built its `FakeView` with a file name, so the probes had always tested this
world and the shipped default was the one configuration nothing covered.

That is one line. The rest is the two hazards it opens, and **neither is
verified outside the editor**:

- **Saving.** A retargeted buffer saves to that path, and this buffer holds
  one newline per page: `ctrl+s` would truncate the reader's PDF. `save` and
  `prompt_save_as` are intercepted in both `on_text_command` and
  `on_window_command`, the way the font-size commands already are, and
  replaced with a command that says there is nothing to save. `save_all` is
  deliberately not intercepted — it saves dirty views, a scratch view is
  never dirty, and blocking it would refuse to save someone's real work
  because a PDF tab had focus.
  Behind that, a net: `on_pre_save` keeps the file's bytes and `on_post_save`
  puts them back if what is on disk stopped being a PDF. It should never run.
  It exists because the interception is an assumption about dispatch, and the
  cost of that assumption being wrong is somebody's document.
- **Reloading.** Sublime watches a file it believes is open, and a LaTeX
  build rewriting the PDF is the case this package exists for. If Sublime
  reloads it into the buffer, one-line-per-page — which every offset in
  `layout.py` is derived from — becomes the document's own bytes.
  `on_reload` / `on_revert` call `rebuild_buffer()`, which writes the buffer
  again and re-applies the phantoms.

**To check in the editor**: `ctrl+s` in a PdfPane tab says "nothing to save"
and leaves the file byte-identical; `${file}` bindings work; a recompile
still refreshes in place without the buffer filling with `%PDF-1.5`.

## The pre-release review  *(2026-08-18)*

Seven lenses over the whole package -- lifecycle and threading, the
subprocess layer, search and text, commands and settings, efficiency,
missing features and Package Control readiness, adversarial edge cases --
then a reproduce-or-refute pass, then a completeness critic. **54 findings,
14 serious ones verified, all 14 confirmed.** Fixed in four batches:
`b86e51d`, `c6ee52e`, `03cbf7b`, `4f1fee9`, `30d2dd0`.

What it says about the package, in the critic's words and I think fairly:
**derived state is invalidated by remembering to.** Where that discipline
was applied to *asynchronous* results it works -- five generation counters
and an mtime stamp catch every stale delivery at the boundary, and the
review found them doing it. Where it was not, `Viewer._html` is a per-page
cache whose value depends on a dozen inputs with a hand-written
`self._html.pop(page)` at each writer, and the critic found the same bug
twice from that one root: a page indexed off screen kept a target-free
phantom, that entry point was patched, and the later fix for a different
problem reintroduced it through the visibility door.

The other half is structural: the purity rule bought 287 tests for the
arithmetic and left the coordination testable only by hand. Every
regression test in the fix commits is for a pure module; the 174 lines of
production fixes in `viewer.py` and `pdfpane.py` came with probes, not
tests. `tools/harness/` now carries five: `example_probe`, `synctex_probe`,
`windows_probe`, `nav_probe`, `scroll_probe`.

**Then all of it was addressed** (`d0ffd58`), four agents working one file
group each and the seams between them merged by hand. Of the things this
section previously listed as open: the second window now focuses the tab
that exists rather than building a second Viewer; encrypted PDFs have a
password prompt, and the Viewer holds the password because the backends are
stateless about it; there is a text-free fixture (`scanned.pdf`, no font in
the file at all); and dark mode's polarity rule turned out to be **wrong** on
a photograph -- deciding on a plurality, it inverted a sunlit scene into a
negative -- so it now requires a landslide, 55%, which the corpus separates
cleanly at 81-100% for document pages against 18-34% for a photograph.

**Still open, deliberately:** `selfcheck.py` has no automated coverage,
although it imports cleanly under the harness stub and its pure helpers are
directly testable. The "Open PDF" item lands at the end of the File menu
because Sublime's own File children carry no `id` to anchor against.

**And one thing worth remembering about how this went.** Commit `30d2dd0`
claimed to delete one command and deleted 291 lines, taking four commands
with it -- `ctrl+shift+j`, its escape, the click test and the SyncTeX status
report -- while every keymap, menu and palette entry went on naming them.
Nothing noticed for two commits. `tests/test_wiring.py` now asserts that
every `pdf_pane_*` command any keymap, menu or palette file names is defined
somewhere in the package, which is the check that would have caught it in
the same minute.

## The first editor pass  *(2026-08-19)*

`docs/VERIFY.md` came back with five real failures, and the shape of them is
worth keeping, because four of the five are the *same* shape: something that
was never exercised on the path a person actually takes.

- **Inverse-search targets were built for the visible slice of a page, and
  the html is memoised per page.** Scrolling *within* a page changes neither
  the first nor the last visible page, so nothing dropped the memo, and the
  slice frozen in when the page appeared stayed the only clickable part of
  it. This is the third appearance of the root the review named -- derived
  state invalidated by remembering to -- and this time the fix removes the
  dependency instead of adding another invalidation: an on-screen page now
  carries targets for all of itself, which is bounded by the viewport rather
  than by the document. `scroll_probe.py` fails if a page carries fewer
  targets than the index knows spans for it.
- **`unlock()` read `V.backend()` directly, and discovery is asynchronous.**
  For the first second of a session it is `None`, so the probe was skipped
  and an encrypted PDF opened without a password and failed inside the
  Viewer, where the report is a console line. The first PDF of a session is
  exactly when someone opens one. `unlock()` now waits for discovery, and
  `_open_failed` asks rather than printing when the document turned out to
  be locked -- which also covers a tab restored with the session, a path
  that had no prompt at all.
- **The remembered page lived in the view's settings.** Sublime persists
  those with the session, so it survived a restart with the tab open and
  died with the tab -- and closing a document and opening it again landed on
  page 1, which is the thing every reader is expected to remember. There is
  now a `places.json` in the cache directory, 250 documents deep.
- **`pdf_pane_click_test` was in no palette file**, so the diagnostic that
  exists for "a press reaches nothing" could not be reached.
- **File > Print printed the buffer**, which is one line per page holding
  the page number. It is intercepted now, the way save and the font-size
  commands already were.

And one that is not a bug: `alt+left` does nothing for him although
`nav_probe.py` exercises the whole stack. `Packages/User` loads last, and an
uncontexted binding there beats a package's contexted one. Documented under
"If something does not work" rather than worked around.

**German search gained a second fold form.** `Größe`/`Grösse`/`Grosse`
already met; `Groesse` now does too, both ways. The first attempt collapsed
the digraph in `squash()` and broke the index filter -- 12 of 15,322 probes
in the sweep stopped matching -- because a substring filter cannot survive a
transformation that depends on context: `"ue. In"` collapses to `"u. In"`
while the probe `"e. In "` taken from the same text collapses to itself. The
rule that follows: **a filter may only be widened by transformations that
commute with taking a substring.** Two parallel forms, compared like with
like, instead of one collapsed form.

## M6 — one document, several views  *(not started)*

**The build floor is settled and does not have to move** (`changelog.txt`,
2026-08-26). Everything M6 reads is at or below the declared 4107 floor —
`View.clones()`, `Buffer.id()`, `Buffer.file_name()` all arrived **in 4107**,
`is_primary()` predates ST4, and `on_clone`/`on_clone_async` are listener
hooks, not versioned API. Creating the second view does **not** need
`force_clone` (4151): that is an argument to `open_file`, and the route
that matters is Sublime's own `clone_file` — the command behind File >
Split View — which predates ST4. The only 4151 thing left in the package is
the mousemap `"context"` key, in a file meant to be copied, which says so
in a comment.

So the blocker recorded here was a wrong reading of which API creates a
clone. M6 is unblocked at 4107.


Opening a PDF that is already open focuses the tab that exists, in whichever
window it lives. That is right for the machinery -- a second `Viewer` is a
second render worker, a second whole-document text index and a second poll
loop over the same file -- and wrong for the editor, where opening a file in
a second window gives you a second view of one buffer for nothing.

The fix is the split the class has been asking for: a `Document` owning the
rasters, the text index, the links and the SyncTeX data, and a `View` owning
the phantoms, the viewport and the zoom. It also happens to be what would
make `Viewer` testable without the harness. After release, not before.

## The second editor pass  *(2026-08-19)*

Four more, and one of them is the nastiest kind: a **ratchet**, a bug whose
own output is its next input.

- **Reopening a document walked the page backwards, one per open.** The
  restore scrolled to `offsets[i]` — the *boundary* between page i-1 and
  page i. `chrome` is an estimate until `calibrate()` corrects it from the
  first real `layout_extent()` reading, and when it does every offset after
  page 0 moves; a viewport parked on the boundary is then inside the page
  before. That page is what `remember_place()` then stores, so the next open
  starts one lower, forever. `Layout.page_top(i)` returns the top of the
  page's *image* instead — a whole page height from either edge, which
  absorbs both the rounding and the recalibration — and `goto()` uses it too,
  so every jump benefits. `nav_probe.py` reproduces the countdown; four
  tests in `test_layout.py` pin it.

  **The general shape is worth naming: never park state on a boundary you
  will read back through a value that can drift.**
- **"PdfPane: Forward" was missing from the palette exactly when it was
  useful.** `PdfPaneBase.is_visible()` means `is_enabled()`, and the base
  signature takes no `forward`, so Sublime called it without one and the
  Forward entry was shown according to the BACK stack — which going back
  empties.
- **The click test drew one band, not four.** The four-band variant is
  `on_a_line`, the palette entry ran the plain one, and `on_a_line` refused
  outright when the page had no text index — which an ordinary PDF has none
  of until something searches it. It starts the index and degrades with a
  message now. A diagnostic that answers nothing reads as a broken
  diagnostic.
- **The save rescue net compared paths as strings.** `retarget()` is given an
  abspath and `file_name()` gives back whatever Sublime made of it; on
  Windows those differ by case. `normcase(abspath(...))` on both sides, and
  it prints both paths when it declines rather than staying silent — a net
  that quietly turns itself off is worse than no net.

Still unresolved: an encrypted PDF does not prompt on his machine although
`lock_probe.py` now drives the whole chain — discovery unanswered, prompt,
wrong password, right password — and passes. `unlock()` prints every hop now;
which line is missing will say which one drops it.

## M7 — the find UI  *(done, 2026-08-19)*

**Where it landed, before the four attempts that got there.** `ctrl+f` opens
`show_input_panel` and nothing else: one native line that searches as you
type, walks on enter/shift+enter and f3/shift+f3 **without closing**,
reopens on ctrl+f with the query selected, and clears on escape. `alt+r`,
`alt+c` and `alt+w` switch regular expressions, case sensitivity and whole
word — the same three keys Sublime uses — and the label names what is on:
`Find in PDF [regex]  (alt+r/c/w):`. `find_ui: "native"` still gives
Sublime's panel to anyone who works from the keyboard.

**Four attempts, and each was killed by a different kind of fact. That is
the value of this section: three of the four could not have been reasoned
out.**

| Attempt | Killed by | Kind of fact |
| --- | --- | --- |
| Sublime's panel, adopted | its **buttons dispatch no command** — nothing prints under `log_commands` — and no API reaches panel chrome to hide one | measurable, and only in the editor |
| An output panel of ours with minihtml controls | *"a Terminal feeling inside a GUI"* | taste; no measurement could have said it |
| The same, widget-styled, with `create_io_panel` | the input was right, the panel half was not | taste again, but narrower |
| A multi-line caption listing the modes | **a newline in a caption is not honoured**; the label is one line and the string widens it | measurable, and only in the editor |

**The rule underneath all four: a measurement can say a UI is possible and
never that it is right.** Section 14 of the self-check proved a panel could
carry clickable controls — four separate facts, all favourable — and the
thing it proved possible was rejected on sight. Build what the platform
makes native; treat a control surface of your own as the fallback rather
than the goal.

**And one that is not about UI at all.** The search modes had a fallback
that read the flags out of the widget's and the window's settings, kept
because it "had never answered anything and so was harmless". It was not:
something on the window answered `regex` truthy, the prompt opened claiming
regex before a key was pressed, and `alt+r` could not clear it, because the
toggle flipped the *tracked* value while the reader read the *fallback* —
two variables wearing one name. **A fallback that can only be wrong is
worse than no fallback.** Deleted, with the twenty-three lines behind it.

---

### How it got there  *(kept for the API facts, which are reusable)*

Asked for directly: use the editor's own search UI instead of an input panel.

**The buttons cannot be disabled.** There is no API that reaches panel
chrome — no way to hide, grey or relabel a control on the find panel. That
part is simply not available.

**The panel itself can be adopted**, and the route is short, because
everything it does funnels through three commands. From Sublime's own
`Default (Windows).sublime-keymap`: Enter is `find_next`, shift+Enter is
`find_prev`, alt+Enter is `find_all {"close_panel": true}`, and the buttons
run the same. So:

1. Let `show_panel {"panel": "find"}` through in a PdfPane tab instead of
   answering it with `pdf_pane_find`.
2. Read the query from the panel's own view. Sublime's `history_list.py`
   does exactly this: `view.element()` returns `"find:input"`, and its
   content is `view.substr(...)`, tracked with `on_modified`.
3. Replace `find_next`/`find_prev` with `pdf_pane_find_next`, the way
   `save`, `print` and the font-size commands are already replaced. In
   `on_window_command`, `window.active_view()` is still the PDF tab while
   the panel has focus — `history_list.py` relies on that.
4. `find_all`, `find_under_expand` (`ctrl+d`), `find_all_under` and
   `slurp_find_string` (`ctrl+e`) have no meaning over a buffer of page
   numbers: intercept and say so.
5. The toggles live in the panel view's settings. Case, whole word and wrap
   are cheap to honour in `search_page`; regex is a separate job. Whichever
   are not honoured must **report**, since they cannot be greyed.

**The risk is completeness, and it is the whole risk.** Anything not
intercepted runs Sublime's own search over the buffer — one line per page —
selecting a page-number line and moving the caret; with the panel's
`highlight` option on it does that on every keystroke. There is no headless
coverage for any of it: `on_query_context`, panel focus and widget elements
are all editor-only.

### Or our own panel, with only the controls we support

Asked next, and it is the better shape if it measures out: build the panel
rather than adopt one, so nothing unsupported is on it to disable.

**There is no button in the API.** Not in a panel, not in a view, not
anywhere — the only clickable thing a package can draw is minihtml, in a
phantom or a popup. Which is the one construct this package has already
measured to death, so it is not a new risk so much as the existing one in a
new place.

Three ways to get a panel, all of them `View`s:

- **`window.show_input_panel(caption, initial, on_done, on_change,
  on_cancel)`** returns the input widget's View. `on_change` is incremental
  search for free, `on_done` is Enter, `on_cancel` is escape. Available since
  ST3. Against it: one line tall, and dismissed when it loses focus.
- **`window.create_output_panel(name, unlisted=True)`** returns an ordinary
  View. Not read-only unless we say so, does not auto-hide, and has room for
  a block phantom. Against it: the input behaviour is ours to build — Enter
  and escape need key bindings under a context of our own.
- **`window.create_io_panel(name, on_input, unlisted=True)`** returns
  *(output, input)*: an output panel with an input box, in one call. Exactly
  the shape wanted. Against it: **added in build 4200**, and the package
  declares `>=4107`. Using it means raising the floor or writing a fallback.

### Measured, 2026-08-19, and then built

Section 14 of the self-check asked the four things the design turned on, and
all four came back yes on Windows/4200:

1. **a panel view accepts a phantom**;
2. **the panel gives a `LAYOUT_BLOCK` phantom room** to draw;
3. **a press on an `<a>` inside it is delivered** to `on_navigate`;
4. **the panel stays open under the press**, and the caret stays where it was.

The fourth is the one that decides it, and it follows from the M4 fact that a
press landing on a phantom reaches neither a mousemap nor Sublime's own focus
handling — which is *why* nothing dismisses the panel. It also settles the
route: an **output panel**, which is what was measured, rather than the
one-line input widget, which is dismissed the moment focus moves and was
never pressed.

So `findui.py` grew a bar rather than an adoption of Sublime's, and it
carries only what the viewer can do — previous, next, close. There is no case
toggle because `fold()` lowercases unconditionally, no regex because
`search_page` matches literally, and no "find all" because a total means
reading the text of every page that might match. Nothing is on it to disable.

The parts that had to be got right, and are in `findui_probe.py` because
each is a shape that has gone wrong in this package before:

- **Typing coalesces.** A search per keystroke queues an XML fetch per
  candidate page at 0.117 s each, so a five-letter word typed at speed is
  five searches racing and four of them wasted. 180 ms, and pressing enter
  before the timer fires runs the search once, not twice.
- **The status arrives later than the keystroke.** "searching page 12...",
  then the answer, both from wherever the search happens to be. `Viewer`
  grew a `status_sink` so the bar shows the answer to the current question
  rather than the previous one.
- **The tab can go away under the bar.** `on_pre_close` takes the bar with
  it, closing hands the focus back, and the sink is dropped both ways —
  a sink that raises drops itself rather than taking the search down.
- **The panel is a real buffer**, so a pasted newline is a second line of
  query. It is taken back out.

### And then it was rejected, on how it felt

*"It doesn't look well. It is a Terminal feeling inside a GUI."* Which is
fair and was not something a measurement was ever going to say: underneath
the controls it is a text buffer with a caret in it, and no amount of
styling changes that. He also asked for the control glyphs to be
platform-independent, which they were not -- `◀` and `✕` are arrowheads on
one machine and empty boxes on the next.

Both answers are in the current shape:

- **`find_ui` ships `"native"`.** Sublime's own panel, adopted after all.
  It looks like the editor because it is the editor, and its buttons are
  Sublime's rather than glyphs of ours. Its Enter, shift+Enter and two arrow
  buttons run `find_next`/`find_prev`, which `PdfPaneListener` answers; its
  query is read from the widget (`element() == "find:input"`) and searched
  incrementally; and the nine commands it can start that mean nothing over a
  buffer of page numbers -- Find All, Quick Add Next, replace and the rest --
  are replaced by a sentence saying why. That is the closest thing to a
  disabled button that exists here.
- **The controls are bitmaps now, not characters.** `renderer.glyph_png`
  draws a 9x9 bitmap into an RGBA PNG data: URL and `overlay.CONTROL_SHAPES`
  holds the shapes, in the pure module because `tests/` may not import
  anything that imports `sublime`. A package cannot ship a font; it can ship
  the shape.
- **`"bar"` and `"prompt"` stay reachable.** This is a judgement about how
  something feels, made on one machine, and a setting is cheaper than being
  wrong. The plain prompt is incremental now too -- `on_change` is a callback
  it always had and never used.

**The rule worth keeping**: four measurements said the bar was *possible* and
none of them could say it was *right*. A measurement answers "does this
work"; only a person answers "does this belong here". Build the thing the
platform makes native unless there is a reason not to, and treat a custom
control surface as the fallback rather than the goal.

### Adopting it properly, which took two more things

**The hooks were not enough, and this is the second time.** Returning a
replacement from `on_text_command`/`on_window_command` drives the font-size
commands and does *not* drive `find_next`: it reported "could not find",
which is Sublime's own search running over a buffer of one line per page.
`save` behaved exactly this way in M4b, and the fix is the same one -- **a
key binding in a matching context has never lost here**. `pdfpane_find_target`
is the context key ("a find panel is open over a PdfPane tab"), because the
panel's own view is what has the focus and `setting.pdf_pane` cannot match
it.

The buttons on the panel cannot be reached by a key binding, so they get a
net instead: `on_post_window_command` fires with the ORIGINAL name only when
the replacement did not take, which is a clean discriminator. It restores
the tab's selection -- snapshotted in the pre-hook, because Sublime's search
can drag the caret to a page NUMBER that happens to match -- and then answers
the press properly.

**The toggles are honoured, not reported.** regex, case sensitivity and
whole word now reach `search_page` as a `Flags` value that travels with the
query through the session and every delivery, because the same words with
"regex" newly on is a different search and a delivery carrying the old flags
would record the wrong hits.

- **Case sensitivity is one argument to `fold()`**: `lower=False`. Everything
  else folding does is typography rather than case, so "Grosse" still finds
  "Größe" with the capital kept.
- **Whole word is a bounds check on the folded string**, after the match, so
  it composes with the digraph forms.
- **A regex matches the RAW line text.** Folding is for a reader typing a
  word; someone writing `Gr.+e` is working at the level of characters, and
  folding their pattern would rewrite their character classes underneath
  them. It also means the offsets need no index_map, and that `Grosse` as a
  pattern does not find `Größe` although `Grosse` as a literal does. Both
  are right, for different reasons.
- **A regex has no filter.** The index proposes candidates by substring and
  there is no substring, so every page with text is a candidate -- the honest
  answer and the slow one. A filter may only ever be wrong by proposing too
  much.

**And there is no API that reports the toggles, because they are commands.**
The first attempt read them out of the settings objects they might live on;
that came back empty on both, with the toggles on, and the sweep found why:
`case_sensitive`, `whole_word`, `preserve_case` and `in_selection` appear
**zero times** in `sublime.py`. Sublime binds `alt+r`/`alt+c`/`alt+w` to
`toggle_regex`/`toggle_case_sensitive`/`toggle_whole_word` under a find-panel
context and the buttons run the same commands, so the state is tracked by
watching those go past -- watched, never replaced, so the toggle still
happens. What a panel OPENS with is remembered by Sublime and told to nobody;
that half is genuinely impossible, so tracking starts from off and says out
loud what it now believes each time one is flipped.

### And the reason nothing worked: is_enabled  *(2026-08-19)*

`PdfPaneFindStepCommand.is_enabled` answered
`findui.viewer_of(self.view.window())`, and over Sublime's find panel
`self.view` is the WIDGET, whose `window()` may be None -- `run()` carries an
`or sublime.active_window()` fallback for exactly that and `is_enabled` did
not. **A disabled command is a binding Sublime skips**, which from inside
looks exactly like a binding that is never chosen.

`sublime.py`, `sublime_plugin.py` and `changelog.txt` say nothing about
whether key dispatch consults `is_enabled` -- but two of Sublime's own
commands are written as though it does and would raise if it did not:
`Default/history_list.py:633` gates on a window while its `run()` indexes an
empty list, and `Default/kill_ring.py:92` gates on a non-empty ring while its
`run()` splits `None`. Both are bound context-free.

Confirmed in the editor the same day: with `is_enabled` returning True,
`enter`, `shift+enter`, `f3` and `shift+f3` all dispatch `pdf_pane_find_step`
with the right argument and nothing falls through to `find_next`.

**The rule, and it corrects one this project had written down:** a command
reached by a key binding has TWO gates, the context and `is_enabled`. This
file previously asserted that Sublime never consults `is_enabled`; it does.
Context is the right place for "when does this apply"; `is_enabled` should
answer True and let `run()` decide, or the fall-through `run()` was written
for becomes unreachable in the one case it exists for.

### What the API sweep found elsewhere  *(2026-08-19)*

Read against the real ST4 sources on the machine -- `sublime.py`,
`sublime_plugin.py`, `Default.sublime-package` and `changelog.txt`, build
4200. The declared floor is `>=4107`.

**Impossible, proved:**

- **No API reads or writes the find panel's query or its toggles.** The only
  find-named callables in `sublime.py` are `find_resources`,
  `find_open_file`, `find_output_panel`, `find_io_panel`, `View.find`,
  `find_all`, `find_by_selector`, `find_by_class`, `find_all_results` and
  `find_syntax_*`. The query is reachable only by being handed the widget and
  reading its buffer, which is what `findui.widget_query` does.
- **No API returns the find panel's view.** `find_output_panel` and
  `find_io_panel` are for plugin-created panels; `active_panel` returns a
  name; `Window.views()` returns sheets. The widget can only be caught as it
  passes a listener.
- **A plugin can never veto another package's binding.** `on_query_context`
  (`sublime_plugin.py:984-994`) takes the first truthy answer and treats
  `False` and `None` alike; an unanswered key is False. A plugin key can only
  assert True. You can out-rank a binding, never suppress one.
- **The find panel's arrow buttons cannot be bound.** All six shipped
  mousemaps contain zero occurrences of "find". They are reachable only if
  they dispatch `find_next`/`find_prev` by name.

**Worth acting on, with build numbers:**

| Finding | Build | Clears 4107 |
| --- | --- | --- |
| `Example.sublime-mousemap` uses a `"context"` key; mousemaps did not support one before 4151, so on an older build the gesture is taken in every file, not only a `.tex` | 4151 | no -- said so in the file |
| `show_quick_panel` `WANT_EVENT` gives modifier keys on selection: the outline could open a page in a split, or without closing | 4096 | yes |
| Gutter icons from `add_regions` are available but invisible -- `viewer.py` sets `"gutter": false`. A per-page match marker would cost nothing | <=4107 | yes |
| `show_panel` takes a `"pattern"` for the find panel -- seeds the query, closing the gap in the write direction | 4126 | no, guard it |
| Commands can be run without the find panel having input focus | 4113 | no, guard it |
| M6: `View.clones()`, `Buffer.views()`, `View.is_primary()`, `applies_to_primary_view_only` -- the read half of one document, several views | 4081 | read yes; `force_clone` is 4135/4151 |
| `Window.create_io_panel` | 4200 | no |

**Dead ends, do not spend time on them:** `View.export_to_html` and
`set_reference_document` both work on the buffer, which is page numbers;
`ImageSheet` cannot be constructed, since `make_sheet` types by
`sheet_id & 3` and no API creates one.

## The third editor pass  *(2026-08-26)*

Two bugs, and the same shape twice: **a thing that is true at one moment,
recorded somewhere that cannot say "now".**

**An encrypted PDF opened without ever asking.** The console line was
`the probe failed for another reason (… is encrypted and needs a
password)` — an `except Exception` catching a `PasswordRequired`, from a
clause sitting after `except PasswordRequired`. Two class objects, one
source: Sublime reloads plugin modules one at a time, `importlib.reload`
re-executes a module in its existing namespace with new classes, and
`from .renderer import PasswordRequired` keeps the class it bound at *its*
import — the previous one — while the backend, resolving through the
reloaded module dict, raises the new one. Package Control's upgrade does
exactly this to a user who never edits a file. Fix: name every
cross-module exception through the module (`R.PasswordRequired`); the
module object survives a reload, its attributes do not go stale.
`test_wiring.py` now fails the build on a bare cross-module `except`.

**Go to page asked for a number and never heard its enter.** Sublime keeps
**one input-panel view per window** and hands the same one to every
`show_input_panel` — ours, Go to page, Go to line, New Name. The find
prompt's keys hang on a *setting* of that view, and nothing took it off
when the prompt closed, so the next panel in that window was still wearing
it: `enter` matched the prompt's binding, walked a search in a PDF tab
that was not in front, and Go to page never saw its own key. Fix in three
layers, because a setting cannot say *right now*: the mark comes off every
way the prompt can close; the commands ask the live prompt whether it owns
*this* widget; and a mark on a widget nobody owns is erased when that
widget takes focus.

**And what both of them cost was in the harness, not the code.** Thirteen
green probes could not see either one:

| the fixture said | the editor said | why |
| --- | --- | --- |
| `show_input_panel` returns a fresh view each call | one view, reused for the life of the window | the stub was written from the signature, not from the behaviour |
| modules are imported once | modules are reloaded, one at a time, in no fixed order | nothing headless ever reloads anything |

A fixture cleaner than the real thing reports a pass the real thing has not
earned. This is the mirror of the false-failure rule and it is the more
dangerous half: a fixture that is too harsh fails loudly and gets fixed,
one that is too kind is indistinguishable from working code. Both stubs
now do what Sublime does, and both probes fail without the fix — checked
by reverting it, which is the only thing that makes a regression test a
regression test.

### The save guard, and why the buffer is not the file  *(2026-08-26)*

From the editor: **File > Save gets past the refusal.** Two causes, one
settled and one still open.

*Settled.* The refusal asked `V.for_view(view)` — the runtime Viewer —
while the rescue net asks the `pdf_pane_path` **setting**. `VIEWERS` is a
module dict and a plugin reload empties it, so between a Package Control
upgrade and `rebuild_views()` (which waits on renderer discovery) every
PdfPane tab looked like an ordinary file to the refusal while still
reporting the PDF as its name — and that is precisely when Sublime is
restoring a session and a *Save All* is likeliest. `_pdf_of` already
carried this reasoning in its docstring; only the net had read it. Both
gates key off the setting now, and `save_probe.py` fails if that regresses.

*Open.* Whether a menu dispatch reaches `on_text_command` at all. File >
Save is `save` with `{"async": true}` where `ctrl+s` is `save` with no
args. Both layers now print what they did, so one log settles it.

*Settled too, 2026-08-26, from his log:* **a menu dispatch does not reach
the command hooks.** `command: save {"async": true}` was logged and the
refusal — which prints when it fires — never fired. So no gate fixes File >
Save. **The refusal is a blacklist of command names and can never be the
guarantee.** It covers the routes it enumerates; `on_pre_save`/`on_post_save`
run for every route whatever started it. The refusal is the message; the net
is the guard.

**And "restore afterwards" is second best**, which the same log shows: the
document really is overwritten first, Sublime sees its own write and reloads
the file into the tab (his log has the `reloading …` line and the
encoding-fallback line under it — the raw PDF text briefly *was* the
buffer), a crash in between would take the PDF, and a document over
`RESCUE_LIMIT` has no snapshot at all. So `on_pre_save` now **retargets the
tab to a throwaway file** and `on_post_save` puts the name back: the write
lands somewhere else and the PDF is never opened for writing. Whether
Sublime resolves the destination before or after that hook is undocumented
and cannot be measured headlessly, so it is written to be harmless if it is
ignored — the snapshot still stands behind it, and the console says which of
the two happened.

**Rejected: making the buffer hold the file's real bytes** so that a save
writes the document back unchanged, with the phantoms on top. The idea is
right in spirit and the objection is not the one it looks like.

*Not the reason (measured, and I had it wrong first time):* the encoding
round trip is fine. Python's `cp1252` codec leaves five slots undefined and
raises on every PDF here; the browser/WHATWG table maps them to U+0081 and
friends and **all three fixtures round-trip byte for byte**. That was a
fact about Python, not about Sublime.

*The reason:* **a phantom is not an overlay.** `LAYOUT_BLOCK` gives it its
own block *between* two lines — it pushes the text apart, it does not cover
it, and nothing in the API hides text (`fold()` leaves a clickable marker;
painting foreground as background keeps the height and the selection). The
buffer is one line per page precisely so that there is nothing to see
beside the page. With the file's own content in it, `rotated-and-large.pdf`
is 338 pages anchored in **38,398 lines** of PDF source — about 730,000
layout units of visible binary between the pages.

*And the buffer is the coordinate system, not just a save target.* Page ↔
row is the whole navigation: one `text_point(i, 0)` per page to place the
phantoms, `Layout.page_top(i)`, `pdf_pane_page`, the scroll-to-page
mapping, outline jumps, forward search, the SyncTeX click targets. Real
content breaks that mapping before anything is rendered.

*The save premise would not hold either*, though it is the weakest of the
three: every fixture carries **all three line-ending kinds at once**
(`slides.pdf`: 942 CRLF, 285 lone CR, 351 lone LF), Sublime keeps one
`line_endings` per file and normalises on load, so a save rewrites every
one of them — inside binary streams. Plus 959 to 17,884 NUL bytes per file.

**The rule worth keeping from it:** a lossy round trip would replace a
**loud** failure with a **silent** one. A save that lands today leaves
whitespace, the file stops being a PDF, and the net puts it back — its test
is literally `head.startswith(b"%PDF")`. A round-tripped file still starts
with `%PDF`, so the net would report "the save did not reach the file" and
leave the damage in place. **A guard that tests for a catastrophic failure
cannot see a subtle one, so do not trade the catastrophe for the
subtlety.**

**And the diversion found an older bug on its first run.** Retargeting the
tab back onto its PDF makes Sublime read the file into the buffer, and it
does **not** report that as a reload — `on_reload`, where
`rebuild_buffer()` has always been wired, never fires. The tab showed the
document's own bytes with the phantoms laid over them. The part that was
already broken: **`PdfPane: Reload` rewrote the buffer only when the page
count had changed**, and a clobbered buffer has the same page count, so the
reader's one escape hatch came back with the pages embedded in PDF source.

One-line-per-page is now an invariant with a name — `buffer_is_ours()`, a
line count plus one line's text — and three holders: the diversion repairs
after the retarget, Reload rebuilds whenever the shape is wrong, and a tab
repairs itself on activation. **The lesson is the one this file keeps
learning: a repair keyed to the cause it was written for (`on_reload`, "the
page count changed") does not fire for the next cause. Key it to the
INVARIANT instead, and every cause is covered, including the ones not
thought of yet.**

*And the same mistake once more, in the repair itself:* the first version
fired immediately and 300 ms later, which is a guess about when Sublime
reads the file — measured, it is about a **second**. So the check moved to
`poll()`, which already runs eight times a second: twice a line count per
tick is cheaper than being wrong about when. It runs **before** the
calibration below it, because a buffer holding the document's own bytes has
a layout height with nothing to do with the pages, and `calibrate()` was
being fed that height — which poisons the per-page chrome for the rest of
the session, and is what "scrolling through it loads pages into the source"
was. poll() is on Sublime's async thread, so it schedules the repair rather
than doing it.

*And the repair then landed on page one*, while `PdfPane: Reload` came back
exactly where it was — which is the diagnosis, not a coincidence: `reload()`
takes its anchor **before** it drops anything, and the repair cannot,
because by the time it runs the buffer has already been replaced. It was
not even finding a stale anchor of its own; between the clobber and the
repair, anything that takes an anchor for its own reasons — a refit, a
calibration — computes one from a viewport sitting over somebody else's
lines and leaves `(0, 0.0)` behind. So `poll()` records the anchor on every
tick at which the buffer still describes pages, and the repair restores
that, overriding whatever has been written since. **A value captured after
the damage is not a fallback, it is a wrong answer with a plausible type.**

## Two questions asked on 2026-08-26, and what the measurements say

### The minimap in a PdfPane tab

It shows one tiny line per page and nothing of the document, because the
minimap renders the BUFFER and the pages are phantoms.

**There is no per-view control.** `set_minimap_visible` is a method of
`Window`, and it moves a window UI element (`window_set_ui_element_visible`,
`UIElement.MINIMAP`) — the same thing View > Hide Minimap moves. Nothing in
the API scopes it to a view, a syntax or a setting. So "hide it for this
view only" can only be done by toggling it as focus enters and leaves a
PdfPane tab, and the honest cost is that a window showing a `.tex` beside a
PDF loses its minimap for the `.tex` too while the PDF has focus.

**Regions ARE drawn on it — MEASURED 2026-08-28, not inferred.** The
paragraph that stood here reasoned from `HIDE_ON_MINIMAP` existing as an
opt-out, which is an inference from an API constant. `PdfPane: Probe the
minimap` draws four sets, one of them carrying that flag as a control. All
three ordinary sets appeared; the flagged one did not. `DRAW_NO_FILL` leaves
an outline, and a second scope reads as a different colour.

One buffer line is one page, and pages are near enough equal height that
line N of M sits at the same fraction of the minimap as page N of M does of
the document. So `add_regions` over page lines is a document map for
nothing, and `region.*` scopes make it theme-correct for nothing too.

**And it cannot carry a useful mark, which closes the idea.** The minimap
renders the BUFFER, and a phantom is not buffer content -- it is drawn
between two lines and never appears there. So the only thing a PdfPane tab
has in its minimap is the column of `xx / xx` lines, and a region can mark
one of those and nothing else: a dash the width of nine characters, one line
tall out of three hundred and thirty-eight. Built and reverted 2026-08-28
(`7f69d9b`), on his verdict: *"the marker only marks text here, so always
the 'xx / xx' page. If it is not possible to have the marker on the
phantoms, the feature does not really make sense."*

The position is proportionally right -- line N of M really does sit where
page N of M does -- and that is the whole of what survives. Widening the mark
would mean widening the buffer text, which is visible in the gap between
pages and whose exact format `buffer_is_ours` compares against; growing the
gap was refused long before this for its own reasons.

**And it cannot be navigation, which was the other half.** Measured in the same pass: *"Clicking on the marks on the minimap
doesn't move me there. The minimap works more as a slider of the current
view. Clicking somewhere moves the view a step into the direction. Dragging
like a scroll bar is the other way."* So a mark is an INDICATOR and never a
target — the reader sees where something is and scrolls to it themselves.
Anything designed as "click your comment to reach it" is designed against
the platform. His other note bounds it further: *"it is tiny (minimap,
imagine)"*.

### Annotations — comments, notes, highlights, drawings

**Possible, and more cheaply than expected.** Measured against the shipped
`mutool` (1.23.10):

| measured | |
| --- | --- |
| `page.createAnnotation(kind)` accepts **all sixteen** PDF kinds — Text, FreeText, Highlight, Underline, StrikeOut, Squiggly, Ink, Square, Circle, Line, Polygon, PolyLine, Stamp, Caret, FileAttachment, Redact | none refused |
| `doc.save(path, "incremental")` | the original bytes are **byte-for-byte the first 116,140 of the new file** — append-only, non-destructive |
| a Highlight written over the title of `inherited-box.pdf` renders at image rows 106-127, x 104-340, where `stext` puts that line at 106-128, x 108-337 | annotations **render for free**, on the right words |
| the same write with the rect **flipped** to PDF user space lands 630 points down the page | **mupdf's annotation API takes stext units, origin top-left, y down** -- the space `pdftext` already works in. No flip, no offset, no scale: the conversion is the identity |
| `page.getAnnotations()` reads them back, with type and contents | round trip works (`getRect` throws on a Highlight, which carries QuadPoints instead — an API detail, not a limit) |

**ANSWERED, 2026-08-26, and it changes the design.** Section 15 of the
self-check put a `subl:` link on a phantom and gave the command it runs a
`want_event()`. What came back:

    {'button': 1, 'modifier_keys': {},              'x': 353.5, 'y': 462.5}
    {'button': 1, 'modifier_keys': {},              'x': 575.5, 'y': 527.5}
    {'button': 1, 'modifier_keys': {'shift': True}, 'x': 491.5, 'y': 499.5}

**Position, button and held modifiers, all of them.** So the older note in
this file — that a press on a phantom reaches neither a mousemap nor
Sublime's own focus handling — is true of the press as an *event* and
irrelevant the moment the link runs a command instead of calling
`on_navigate`. Three consequences:

- **The grid of word-sized bands is not needed.** An anchor reports the
  pixel and `view.window_to_layout((x, y))` converts; layout units map 1:1
  to image pixels here (measured at M2), and `Layout` already turns a layout
  y into a page and an offset within it. *This first read as "one hotspot
  per page", covering the whole paper — and that was rejected, because an
  anchor is exactly where the hand pointer appears and nothing else can
  separate them. What replaces the grid is one anchor per merged text row,
  which is a twentieth of the html and puts the hand only on things worth
  clicking. See M8 below.*
- **Shift-click is distinguishable**, so word / line / block granularity is
  one gesture apart rather than a mode to arm.
- **`button` is in there too**, which is a right-click gesture for free if
  one is ever wanted.

The one thing still open is which space `x`/`y` are in — window
coordinates, almost certainly, since that is the idiom everywhere else a
command receives a mouse event, and `window_to_layout` is then the
conversion. The probe now prints the conversion, the scroll offset and the
layout extent beside the raw event, so clicking the same spot at two scroll
positions says which number stays put.

So display and storage are solved, and input is now a matter of arithmetic
this package already does. What is left, in order:

- **Highlight / underline / strikeout over found text — nearly free**, and
  literally so: the search already computes the rects and they go into
  `setQuadPoints` unchanged. Measured 2026-08-26, after getting it wrong
  first. Flipping y to PDF user space put the highlight 630 points down the
  page, and checking the band where it was *expected* -- rather than where
  the numbers said it went -- produced a confident "annotations do not
  render" across `mutool draw`, `pdftoppm` and our own renderer, under both
  save modes. The written object had the answer in it the whole time: `736`
  in, `/QuadPoints[108 106 ...]` out, which is 842-736. **A verdict checked
  against a region chosen by an assumption is not a measurement.**
- **A sticky note or a FreeText box at a point — one hotspot and one
  conversion.** No grid, no arming, no per-word bands: the click reports the
  pixel and `Layout` already knows which page a layout y belongs to.
- **Freehand drawing — still no.** The event says where a click landed, not
  where the pointer went: there is no press, no move, no release, so no
  drag. Ink annotations can be built from clicked points (a polyline),
  which is a different feature wearing the same name.

**And the product question this raises is bigger than the API one: it would
make PdfPane a writer.** Everything about this package says the opposite —
the tab refuses saves, the buffer is not the file, and today's whole save
guard exists to keep a write off the document. Annotations are still worth
doing, but they need to be an explicit act with an explicit command, never
a side effect, and the incremental save is what makes that defensible: the
original bytes stay where they are and the change is appended. Creation is
**mupdf-only**; Poppler renders annotations but cannot write them.

## The pointer over a page  *(2026-08-26)*

*"One whole page with only the hand as a cursor is not something I'd like."*
The recorded answer was that `cursor` is ignored in this construct and the
hand is the price of click-to-focus. **That answer was wrong, and the thing
he asked for is available today.**

`cursor` is not a minihtml property **at all**. In the 7.4 MB
`sublime_text.exe` of build 4200 the byte run appears exactly once — inside
the setting name `inverse_cursor_state` — with no reference from minihtml's
CSS property chain, and no cursor *value* keyword (`pointer`, `hand`,
`arrow`, `ibeam`, `crosshair`) occurs anywhere. `changelog.txt` names every
minihtml CSS addition and never adds it. So the arrow observed on
2026-08-18 was not the declaration being honoured; the likeliest reading is
that the pointer was off the 300×22 band.

What the disassembly says instead — found twice, independently, agreeing
instruction for instruction. minihtml has one function that hit-tests a
point, walks up for an `<a>`, and looks for an `href`. It has exactly two
callers: the mouse handler, and the cursor callback, whose whole body is
*call it, and only if true ask for cursor kind 3* — `IDC_HAND`. The
non-link default writes `0`, the arrow.

**So the hand and the click are the same fact, not two things CSS could
separate — and that is the good news: a hand is never paid for nothing.**
The hand over the whole page comes from one band of ours, the full-page
focus anchor at `viewer.py:2762`, covering `(0, 0, w_pt, h_pt)`. Shrink it
and the page is arrow by default with the hand only on real targets.

Also settled, and worth not re-asking: no `pointer-events`, no `:hover`, no
`z-index`, `visibility`, `opacity`, `overflow` or `position:absolute`; no
click target that is not an `<a href>`; and one pointer callback in the
whole API, `on_hover`.

**And one thing that may be new: `title`.** It is one of only seven
attributes minihtml interns (`class, height, href, id, src, title, width`),
and the disassembly has it reaching the real tooltip control after a
~618 ms dwell, splitting on newlines into one label per line — on any
element, anchor or not. A hover affordance that costs neither an anchor nor
a hand would be worth having for annotations, where hovering a highlight to
read its comment is the obvious gesture. Untested in the editor; **section
16 of the self-check** asks it, along with the pointer questions above.

### Answered in the editor, 2026-08-26

| | result |
| --- | --- |
| **A** hand on three identical-looking bands | **hand on the `<a href>` only.** Arrow on the href-less `<a>`, on the bare `<img>`, on the page itself and beside it. The predicate is confirmed |
| **B** a 40 px link | **the hand stops at the anchor's own width.** Confinement holds in x as well as y, so a strip is possible |
| **C** `cursor: default` and a nonsense declaration | **three hands, three clicks.** An unknown declaration does *not* cost an element its href — which every styled row here was quietly risking |
| **D** `title` | **tooltips on all of them except the anchor with no title** — including **a bare `<img>` with no anchor at all**, and a title carrying newlines renders **one label per line** (2026-08-27) |
| **G** the shipped `band_row`, and the title on the anchor / the image / both / neither *(2026-08-27)* | **all four fire; only the untitled row does not.** So the wrapped case works too, and the missing tooltip in a real tab was never about placement — it was a row anchor lying over the link and taking the pointer. See the tooltip note in M8 |
| **E** the space beside the paper | arrow, **but a *left* click there does not focus the pane**. A right-click does — see below |
| **F** right-click on a page | **the context menu opens.** A phantom does NOT swallow button 2 |
| **H** a `button1` mousemap over anchor-free paper *(2026-08-27)* | **still never fires.** The M4 reading was right and the anchor was never the reason: minihtml takes button 1 over a phantom whether or not there is a link under it |
| **I** where a right-click focuses *(2026-08-27)* | **everywhere** — on the page, and in the grey space beside it, which is not phantom at all. Button 2 focuses this tab from any pixel of it |
| **K** a left click in the CHROME between two pages *(2026-08-27)* | **it focuses the pane.** That band is the buffer line each phantom hangs off, and it is real buffer space — the one place in a PdfPane tab where button 1 reaches Sublime at all. Small, though: one line height, ~24 px |
| **J** a `button2` mousemap over a page *(2026-08-27)* | **it fires, with coordinates — and the context menu does not open.** So mousemaps DO see button 2 over a phantom, and a `press_command` on it pre-empts the menu: Sublime binds `{"button": "button2", "modifiers": [], "command": "context_menu"}`, a `command` rather than a `press_command`, so ours takes the gesture first |

**J is a second click route, and it needs no anchor.** Everything M8 does
with a press — page, point, snap to a span, act — is reachable from a
mousemap without drawing anything on the page at all. Which means a
point-based action does not have to pay for a hand: `ctrl+button2` and
`alt+button2` are unbound in Sublime's own mousemap (`shift`, `shift+ctrl`
and `shift+alt` variants are taken), and `pdf_pane_page_click` already takes
exactly the event shape a mousemap delivers.

The cost of using **plain** button 2 is the context menu, which is where the
actions are meant to live — so the plain gesture stays Sublime's, and
anything of ours takes a modifier.

**Built, 2026-08-27.** `pdf_pane_page_click` takes an `action` argument —
`"auto"` (dispatch on the modifiers, which is what a press on an anchor
does), `"focus"`, `"source"` — because with a binding the gesture *is* the
instruction, and reading modifiers off it would be reading the binding back
to itself. An unknown value says so in the status bar rather than quietly
doing the default thing for the life of the binding.
`Example.sublime-mousemap` carries `ctrl`+button2 → `{"action": "source"}`,
opt-in like the forward-search gesture beside it and for the same reason:
mousemaps have no `context` key before 4151 and this package declares
`>=4107`.

**D is the one that changes a design decision.** A tooltip needs neither an
anchor nor a hand, so *"which of these can I click, and what happens if I
do"* can be answered by resting the pointer on the thing — per element,
with no wash over the page, no mode to arm, and no clutter. That is a
better affordance than the blue arming wash it replaces, and it removes the
one real objection to deleting the arming machine: the wash existed because
"click a line" is not a usable instruction if the lines are invisible.

**E closes the cheap escape.** There is no free focus region beside the
paper — the pointer is an arrow there and a click does nothing. So
shrinking the focus band really does cost click-to-focus on inert paper,
and the replacement has to be the text itself: with line anchors always
present, clicking any text focuses the pane (`take_focus()` runs on every
navigate), and only margins, figures and page background are inert. Hand
over text and links, arrow elsewhere — which is what was asked for.

**F is not a footnote.** "A press on a phantom reaches neither a mousemap
nor Sublime's own focus handling" has been in this file since M4, and it is
now known to be about **button 1 only**: button 2 goes straight past the
phantom to Sublime's own handling. `context_menu` is bound in the Default
mousemaps as a `press_command`, so either mousemaps do see button 2 over a
phantom — which would be a second click route, with modifiers and
coordinates through `want_event()` — or the context menu is raised natively
below the mousemap layer. Those are very different, and one command with a
`want_event()` in a `Context.sublime-menu` distinguishes them.

Either way it is a UI opening rather than a curiosity. Sublime's own
Cut/Copy/Paste is meaningless over a PDF, and a package may supply
`Context.sublime-menu` gated on `setting.pdf_pane` — so a right-click on a
page could raise PdfPane's own menu (highlight this line, add a note, copy
the text, go to source) instead of three dead items. That is a discoverable
affordance where a modifier gesture is not.

**And it knows where it was raised. Measured 2026-08-26**, through a
`Context.sublime-menu` item whose command declares `want_event()`:

    {'modifier_keys': {}, 'text_point': 104, 'x': 563.5, 'y': 333.5}
    window_to_layout  -> (220.5, 18999.5)
    viewport_position -> (0.0, 18700.0)

Three things, one of them unadvertised:

- **A menu invocation carries the press's coordinates**, so a menu item can
  act on the word that was right-clicked, not merely on the page.
- **`x`/`y` are WINDOW coordinates and `window_to_layout` is exact.** Layout
  y 18999.5 against a viewport at 18700.0 puts the press 299.5 units below
  the top of the visible area for a window y of 333.5 — the difference is
  the chrome above the view. This also settles, by strong inference, the
  space question left open for the phantom-link route in section 15: the
  same mouse path, the same space.
- **It also carries `text_point`, which `changelog.txt` never mentions** —
  the nearest buffer position to the press. Here the buffer is one line per
  page, so its *row* is the page under the pointer, handed over with no
  arithmetic at all.

That last is a second, independent route to the page, and section 16's
probe now prints both to be compared: `text_point` → row → page, beside
`window_to_layout` → `Layout.anchor_from` → page and offset. Phase 1's
click design rests on the arithmetic one being right, and a free
cross-check is worth having.

The layer question is answered by implication: an event carrying
coordinates came through the mouse path, so **mousemaps very likely do see
button 2 over a phantom** — a second click route, with modifiers. Evidence,
not proof; one mousemap binding of our own would settle it.

**Answered 2026-08-27, and it stopped being minor.** A `title` carrying
newlines renders as one label per line, exactly as the disassembly said.
That is what lets a tooltip hold a whole annotation: Sublime wraps nothing
itself, so without the split a note would be one enormously wide line. It
is also the only text this package can place near the pointer — see
"The note goes to the tooltip" under phase 2 for why a popup cannot be.

### An input widget is a surface  *(2026-08-26)*

The `Prompt` docstring has carried this since M7: *"What is lost with the
panel is the clickable previous/next, and there is nowhere left to put
them: the API has no button, and minihtml needs a surface."* That is no
longer true, and the way in was his:

- Sublime's context menu appears on the find panel's **input field**, so an
  input is a real **view** — where a button is chrome.
- A view can carry phantoms. **Measured in the editor:** an input widget
  accepts them, and the two layouts differ exactly as the design needs.
  **`LAYOUT_INLINE` renders on the same line as the query and the input
  stays one line tall; `LAYOUT_BLOCK` grows it.**

So the one-line prompt can have controls beside the text — previous, next,
and the three modes — without becoming the two-line thing that was rejected
in M7 on sight. Two rules from earlier apply directly: **never draw a
control with a character** (`◀` and `✕` are arrowheads on one machine and
empty boxes on the next; a 9×9 bitmap in an RGBA PNG data URL is ~140
characters and works everywhere), and the phantom hangs off a region at the
end of the widget's text, so it has to be re-placed as the query changes.

If the modes become clickable, the caption can shrink back to `Find in PDF:`
— the legend exists only because a one-line label was the sole place left
to show state.

**Confirmed in the editor, the whole chain:** the control renders inline,
the input stays one line, a click on it reaches us, typing is unaffected,
and `enter` still walks the matches. A one-line prompt with working mouse
controls is a decision now, not a question.

**And his standing preference, which this does not satisfy:** *"the truly
native way would still be better."* It should not be argued away. Note the
inversion it leaves, because it is the honest summary of M7 and of today:
**Sublime's own panel is keyboard-complete and mouse-dead** — every key
works, no button does, and its chrome is beyond reach — while **ours can be
both.** Whoever picks this up should read that as a reason to keep asking
about the native panel, not as permission to stop.

**Sublime's own panel is a different matter** and gains much less: its dead
buttons cannot be hidden, so controls of ours would sit beside three inert
ones. Ours has no such problem.

## M8 — the click, and the annotations it unlocks  *(planned 2026-08-26)*

Approved as a plan on 2026-08-26. It lives here rather than in the plan file
it was written in, because that file sits outside the repository under a
generated name, and the deletion list below is an audit result nobody should
have to reconstruct.

Two measurements make this milestone possible. Both are recorded above and
are not repeated here: **a click on a phantom can report itself** — the three
`want_event()` dicts in "Annotations", carrying position, button and held
modifiers — and **`mutool` can write real annotations without disturbing the
original bytes**, the `incremental` save in the same table.

The first is the larger finding, and not only for annotations. **Roughly a
third of the click machinery in `viewer.py` exists solely because a press
could not say where it landed.** It can now be deleted rather than worked
around, and that is Phase 1.

### Phase 0 — two measurements, in the editor, before any code

- **Which space `x`/`y` are in.** **Answered by the right-click probe, for
  the menu route at least:** a press at (563.5, 333.5) converted to layout
  (220.5, 18999.5) against a viewport at y 18700.0, and 18999.5 − 18700.0
  plus the chrome above the buffer is 333.5. So they are WINDOW coordinates
  and `view.window_to_layout` is exact. Section 15 prints all three numbers
  beside the raw event, so one press on a phantom's own link confirms the
  same for that route -- click the same spot at two scroll positions and
  whichever number stays put is the answer.
- **Whether a written annotation is visible to anyone else.** Write one into
  a copy and open it in Acrobat, Edge or Okular. If none of them shows it,
  what we create lacks a usable appearance stream and Phase 3 has to build
  the `/AP` itself instead of trusting `annot.update()`. **That is the fork
  worth knowing about before building a UI on top of it.**

### Phase 1 — content-shaped anchors, one click command, and the deletions

**Add:** `subl:` links shaped like the content — one per **merged text row**
plus one per link rect — and `PdfPanePageClickCommand` in `pdfpane.py` with
`want_event()`. The command turns the event into a page and a point in stext
units — `window_to_layout`, then `Layout.point_at()` (already built and
tested against its inverse), then one division by the scale factor
`pdftext.scale_rects` uses — and dispatches on `modifier_keys`:

| gesture | meaning |
| --- | --- |
| click | focus the pane, which is what a click does today |
| click on a link rect | follow it, hit-tested in Python rather than by emission order |
| `ctrl+shift`+click | inverse search to the source line, snapping to the nearest span |

The hit test is the part worth getting right, and it is pure arithmetic over
`line_boxes[page]`: inside a span wins; otherwise the nearest span within a
tolerance; otherwise nothing happened.

**Built, 2026-08-27, and the anchors with it.** `Layout.point_pt` is the one division into stext units, checked
against `pdftext.scale_rects` which does the multiplication on the way out.
`pdftext.span_at` is the hit test, with `SNAP` at 0.6 of a span's own height
-- normalised per candidate, so a subscript beside a fraction competes with
the fraction instead of losing to it for being small. `synctex.probe_point_at`
places the synctex query: the reader's x, kept off both edges because the
left one resolved 2 of 9 fixture rows to the wrong `\input`, and the row's
middle in y, which was the 9-of-9 value. `Viewer.click`, `_link_at` and
`inverse_search_at` dispatch it, and `PdfPanePageClickCommand` converts the
window coordinates because only a command has a view. `click_probe.py`
drives the whole chain headlessly and lands on `chapter.tex:3:1` from a
synthetic ctrl+shift press; every rule above was checked by breaking it and
watching a named test or check fail.

The anchors themselves are `pdftext.row_boxes` -- the merged rows, kept
beside the unmerged spans that the hit test resolves against -- emitted with
`CLICK_HREF` and padded by a quarter of each row's height, which is what
makes consecutive rows meet. The page-sized band survives only where there
are no rows to anchor: a page not indexed yet, or a scan with no text in it.

**And then the gating was decided, twice.** The first answer was to drop it
-- anchors on every line, always, on the reasoning that always-on targets
were only ever rejected because *"an ordinary click on the page teleports
the editor"*, which a press carrying its own modifiers dissolves. It shipped
that way for a day.

**His answer is better and it is the one that stands: the text is inert
until asked.** A hand is a promise that a press will act, and on a line of
body text that promise is mostly false -- a plain press only focuses. So the
page reads like paper, `ctrl+shift+j` puts the anchors on deliberately, and
the hand appears over the text only while they are there. The document's own
links are emitted outside the gate, always, because there the promise is
true: a link has a hand, a tooltip and a click whether or not anything is
armed. That is the part the old arrangement could not do -- arming used to
be all or nothing.

What it costs is that `ctrl+shift`+click cannot work on unarmed text: with
no anchor there, the press never arrives at all. The gesture is therefore
arm-then-click, as it was before M8. **What the coordinates buy is not a new
gesture -- it is the accuracy and the deletions**: merged rows instead of a
per-span grid, snapping instead of dead gaps, no identity in the href, no
ceiling on targets, and links unaffected by the mode.

**The page-sized focus band is replaced by a strip.** A hit area and a hand
are one fact, so a focus anchor covering the paper told the reader the whole
sheet was a link. `FOCUS_STRIP_PT` is 8 pt down the left edge, on every
rendered page, armed or not -- the hand on a sliver at the margin, an honest
arrow everywhere else, and a `title` on it because an invisible 8 pt target
that nothing explains is a secret rather than a feature.

**And the one thing it rested on is measured.** Section 15's `subl:` link
was on a phantom with no `on_navigate`; the page phantoms have one, and
whether minihtml would hand such an href to the command, to the callback, or
to both was unknown. From the editor, 2026-08-27, one press on page 13:

    PdfPane: click -> page 13 at (298.7, 191.5) pt
    PdfPane: click -> subl:pdf_pane_page_click
    PdfPane: ...through on_navigate, so the press carried no position

**Both, in that order.** minihtml runs the command *and* calls the callback.
So the design stands -- the command is handed the press, with the position,
the button and the modifiers, and the whole conversion from window
coordinates to a point on page 13 works in the editor rather than only in
the probe. What it costs is that every press is dispatched twice, which is
why `_navigate`'s branch for this href does `take_focus()` and nothing
else: idempotent, already done by the command, and the difference between a
focusing page and a dead one on any build where the command does not run.

**A phantom with an `on_navigate` therefore has two dispatch routes at
once**, and only one of them can carry an event. Worth remembering before
putting a `subl:` link anywhere else in this package.

**Why the anchors are content-shaped rather than one page-sized rectangle.**
Because of the hand — see "The pointer over a page" above. The hand appears
inside an `<a href>` and nowhere else, it is confined to the anchor's own box
in x as well as y, and the same minihtml function answers both the cursor
callback and the mouse handler. The hand and the click are one fact, so **a
hand is never paid for nothing** — and today's page-wide hand comes from one
band of ours, the full-page focus anchor at `viewer.py:2758-2765`, not from
the API.

The click event removes the reason the anchors had to cover everything,
because **identity no longer comes from which anchor was hit — it comes from
the coordinates.** So the anchors stop being a lookup table and become purely
a hit area and a cursor affordance, which means they can be coarse *and*
overlapping:

| | per page, measured |
| --- | --- |
| words — never needed; that was an error in an earlier round | 356–443 |
| unmerged spans, what the targets use today | 76–103, ~23–31 KB of html |
| **merged text rows, what this needs** | **40–56, about half** |

(Re-measured 2026-08-27 on the JSON index path, which is the one that
retains the unmerged spans: `inherited-box.pdf` 76 → 40, `rotated-and-large`
100 → 56, `outline.pdf` 12 → 8. About half, not the third an earlier note
claimed — that figure came from counting words, which were never the
alternative.)

Because overlap no longer steals anything, merged rows can be padded
generously. The `pad=0.0` rule at `viewer.py:2874` exists only because a
fatter rectangle used to eat its neighbour's clicks:

> `# No padding: a hotspot grown by half a point would reach into the line
> below it and take its clicks.`

A pre-drawn target cannot be grown without stealing from its neighbour, so
the space between spans — conspicuous in a math display, where the spans are
small and many — has to stay dead. **A click point has no such constraint.**
Padded rows plus nearest-span snapping, with distance resolved in Python
instead of geometry in html, is what turns an equation from a field of holes
into something uniformly clickable. That is a behaviour change the drawn
version could never have.

**The one regression, and the cheap escape is closed.** With no page-sized
anchor, a click on inert paper no longer focuses the pane in a split window.
Section 16E checked whether the space *beside* the paper could carry that
instead: the pointer is an arrow there and a click does not focus. So the
text has to carry it — `take_focus()` runs on every navigate, so with line
anchors always present, clicking any text focuses the pane, and only margins,
figures and page background are inert. Hand over text and links, arrow
elsewhere.

**Two affordances replace the arming wash, and both are better than it.**

*A tooltip, per element, with no anchor and no hand.* `title` is one of the
seven attributes minihtml interns, and section 16D confirmed it raises
Sublime's real tooltip after a short dwell — **including on a bare `<img>`
with no anchor at all**. (2026-08-27: no tooltip appeared in a real
tab. **Cause found: emission order, which is retired for presses and is not
retired for hover** -- see below. The first theory was wrong. That theory — that a title on an
`<img>` *inside* an `<a>` is not the case 16D measured — was checked by
putting all four placements on one page as section 16G, the shipped
`band_row` among them: **all four fire**, and only the untitled row does
not. So the construct is fine and something else is missing. The second theory —
that the document simply had no links — was wrong too: **a PDF *without*
synctex showed its tooltips**, and that is the observation that named the
cause. A document with no text index has no row anchors, so its links win
the pointer by default. A document with rows has anchors lying over them.

A tooltip belongs to the element the pointer is over, so where a row and a
link overlap, the one minihtml hit-tests to is the later of the two — and a
`hyperref` box reaches a little above the text it marks, so the link sorted
*before* its row, the row was written after it, and the row's title is None.
Reproduced headlessly at 0, −2 and +2 pt: only the link 2 pt above its row
loses. A link now takes the **sort position of the row it lies on**, and the
rank tiebreak puts it after that row; the band itself does not move.

**So the overlap policy is not retired. It moved.** It no longer decides
which target was hit — the coordinates do, and `_link_at` finds the link
whatever the order — it decides which tooltip is shown. That is a smaller
job than it had, and it is not nothing.

The title stays on the outermost element, which is where it belongs whether
or not it was ever the cause.) So "what is this, and what happens if I click it"
is answered by resting the pointer on the thing, with nothing drawn over the
page and no mode to arm. That was the one real objection to deleting the
arming machine: the blue wash existed because *"click a line" is not a usable
instruction if the lines are invisible*. A tooltip says it on demand instead.

*A right-click menu.* Section 16F: **button 2 passes straight through a
phantom**, so the context menu opens over a page where a left click is
swallowed. The rule stated at M4 — that a press on a phantom reaches neither
a mousemap nor Sublime's own handling — is about button 1 only. Sublime's
Cut/Copy/Paste is meaningless over a PDF, so a `Context.sublime-menu` gated
by `is_visible()` turns a right-click into the package's own menu, and that
is where the annotation commands belong: discoverable in a way a modifier
gesture never is.

**And the menu knows where it was invoked.** Measured 2026-08-26: a menu
invocation carries `x`, `y` **and an undocumented `text_point`**, so
"Highlight this" can act on the word that was right-clicked rather than on
the page. See "Answered in the editor" above for the dict and the
cross-check that `text_point` and the layout y name the same page.

**Delete**, all of it justified by "a press tells you nothing":

- the per-span `<a>` grid as a *lookup table*, `viewer.py:2802-2880` — 76–103
  anchors a page, each carrying an index into `line_boxes`, with its
  `DEFAULT_MAX_TARGETS` ceiling (`viewer.py:179`) and its two hard-won
  emission-order rules, biggest-first and top-to-bottom. Replaced by ~32–40
  padded merged rows that carry no identity at all
- the whole arming state machine — `sync_armed` and `sync_arm_gen`,
  `arm_hotspots`, `arm_click`, `disarm_click`, `repaint_all`, `ARM_MS`,
  `BAND_TEX_ARMED`, `PdfPaneSyncCancelCommand`, `PdfPaneSyncSourceCommand`,
  the `pdfpane_sync_armed` context key, the `ctrl+shift+j` and escape
  bindings in all three keymaps, the palette entry, and the three-mode
  `synctex_click` setting
- the href encoding scheme and its `'?' → '/'` workaround
  (`viewer.py:1656`): the href becomes a bare command name
- the overlap policy expressed as document order (`viewer.py:2793`, `:2898`).
  The rank ladder survives as a Python sort key; the *ordering requirement*
  does not
- **five html-memo invalidation paths** — `viewer.py:1093` (scroll),
  `:1542` (index delivery), `:2284` (arming), `:3136`/`:3182` (the index
  cancel path) and `:3352` (a settings change flipping `hotspots_wanted`).
  Each has produced a reported bug, and none needs to exist once clickability
  is not baked into memoised html. The invariant stated at `viewer.py:1099`
  — *anything the html depends on that changes must drop the pages it changed
  for* — stops having anything to guard
- the inference apparatus built to debug clicks: `_report_targets`,
  `_span_near`, `click_test`'s `crowd` mode, and the per-page target census
  in `PdfPaneSynctexStatusCommand`
- the comment at `viewer.py:133-140`, which still records `cursor` as
  *"honoured on a bare `<a>` and ignored inside this construct"*. It is not a
  minihtml property at all; the correction is in "The pointer over a page"
  and the code has not caught up

**Keep:** `line_boxes`, but **lazily and per page**, only to answer "did this
click land on text?" — the rule at `pdfpane.py:1902`, *"targets are the text
itself, so blank paper, margins and figures do nothing"*. The eager
whole-document index that `start_index` forces today for every document with
a synctex sidecar (`viewer.py:1830`) stops being a precondition for clicking.
`synctex.probe_point`'s midpoint rule (`synctex.py:304`) is superseded: a
real click is already inside the glyph box.

**Keep unchanged:** `MAX_HIT_BANDS` — highlights are painted, never clicked;
`Example.sublime-mousemap`, a real buffer where modifiers always worked; and
self-check §12, which measures a platform rather than this package.

### Done, 2026-08-27 — and the row anchors went with it

All of the above, and more than the plan asked for: **the row anchors are
gone too.** The plan had them permanent, on the reasoning that a press needs
one to arrive. A right-click does not — measured in the editor, button 2
reaches Sublime *and* a mousemap over a phantom, where button 1 is taken by
minihtml whether or not a link is under it — so inverse search became a
context-menu item acting on the line that was right-clicked, and nothing has
to be drawn for it at all.

What a page draws now: **the document's own links. Nothing else at all.**
The text is arrow throughout.

**And the gap between pages is where a left click still lands.** The chrome
above each page image is the buffer line its phantom hangs off — real
buffer space, and the only place in the tab button 1 reaches Sublime, which
is why a click there focuses the pane natively with no anchor and no hand.

It is one line height, so it takes aiming. `line_padding_top` on the view
would widen it into a comfortable target and `calibrate()` would follow the
new measurement without any other change — **and it is not being done**:
*"we want a pdf view, not a gap view"*. The band is a consequence of the
layout, not a control surface, and growing the space between pages to make
a click target out of it would cost every reader margin they did not ask
for to serve the one who left-clicks in a split window. Right-click focuses
from anywhere; that is the answer.

The focus strip lasted a day. *"Why the left margin strip for focussing?
nobody will notice it anyway"* — which is the whole case against it. An
affordance that cannot be found does not deliver the thing it is justified
by, and it still cost a hand where the pointer had just been made honest.
**A right-click focuses the tab from any pixel of it**, page or grey margin,
measured 2026-08-27, so the affordance exists; it is only the LEFT button
that cannot reach us. That is a property of how a phantom takes the mouse,
not a choice, and pretending otherwise with a secret 8 pt target was the
wrong trade.

Three more things fell out with the anchors, none of them planned:

- **`hotspots_wanted()`**, and with it the last reason a page's html
  depended on the visible range. `poll()` dropped memos on every scroll for
  that and does not any more. `scroll_probe` was inverted to guard the
  invariant from the other side: it fails if any cached page's html moves as
  the reader scrolls.
- **`synctex_max_targets`**, whose whole job was a ceiling on a crowd of
  targets. There is no crowd.
- **`inverse_search(page, index)`**, superseded by `inverse_search_at`, and
  with it `synctex.probe_point`'s midpoint rule — a press is already inside
  the glyph box, and `probe_point_at` keeps the reader's x.

`arm_hotspots` survives under an honest name, **`prepare_sync`** — it never
armed anything, it readies the geometry a press is resolved against — and
its two gates turned out to be load-bearing. Deleting it outright made every
ordinary PDF pay a whole-document text index, which `synctex_probe` caught
in one line: *"and indexes nothing — FAIL: complete"*.

**Net: 767 lines out, 300 in.**

### Phase 2 — show the annotations a file already has  *(done 2026-08-27)*

PdfPane shows **nothing** of annotations made in other readers. Independent
of writing, that is a gap worth closing, and it builds the model Phase 3
writes into.

- `renderer.py`: `annotations(pdf, password=None)` returning
  `(page, kind, rects, contents, colour)`, following the `links()` idiom
  exactly — `_ANNOTS_JS = _OPEN_JS + ...`, arguments from `scriptArgs[2]`,
  then `_raise_for_stderr` → `_raise_for_lock` → `rc`, the sequence
  `geometry()` uses at `renderer.py:1188`. Base class returns `[]`; add
  `supports_annotations = False` on `Backend`, `True` on `MuPdfBackend`, and
  leave `PopplerBackend` untouched — that is how every other capability
  declines here.
- `viewer.py`: one whole-document pass on load, exactly like `start_links()`
  (`viewer.py:1626`), delivered through the existing text-worker queue;
  store `annots_by_page`; draw as overlay bands through `page_bands` with a
  new `BAND_RANK_ANNOT`; a click on one shows its contents.

**Built, and one thing about it is different from the plan.** The plan said
"draw as overlay bands", and the bands are **transparent**: mutool renders
annotations into the page image already, so painting them again would double
the ink and shift the colour of every highlight in the document. What is
missing is not the picture, it is the words — a sticky note is a small icon
whose text is unreachable, and a highlight says nothing about the comment
attached to it. So an annotation gets a hit area and a `title`, and **only
if it has contents**: one with nothing to say is completely drawn already
and an anchor would cost a hand pointer for nothing.

**The note is shown on HOVER, and that is forced.** A popup was the obvious
place for it and was built first; from the editor: *"the popup appears in
the top-left corner of the page, invisible if I'm at the bottom."* That is
not a placement bug. `show_popup` is given a TEXT POINT, and this buffer is
one line per page, so the only anchor it can ever be handed is the page's
top line — off screen exactly when the reader is deep in a long page. The
tooltip is the one thing this package can put near the pointer, so it
carries the whole note, wrapped here because Sublime splits a title on
newlines and wraps nothing itself.

A note too long for the tooltip is cut with *"click to read the rest"*, and
**every** annotation carrying a comment opens on a press — **in a panel**.
Three surfaces were tried and the order is the argument:

| | why not |
| --- | --- |
| a popup | placed at a TEXT POINT, and this buffer is one line per page, so its only anchor is the page top — off screen exactly when the reader is deep in a page |
| a tab | placed nowhere, so always visible — but a note is transient, and twenty annotations leave twenty tabs to close |
| **a panel** | placed nowhere either, dismissed with escape, **reused by name** so twenty notes leave one, and its text can be selected, which a tooltip's cannot |

*Every*, including one the hover showed completely, and that is the
hand-keeps-its-promise rule applied to itself. The first version opened a
tab only for notes that did not fit, on the reasoning that repeating one
would punish the reader for pressing — which left a hand pointer over
something a press did nothing with, the page-sized focus band's
over-promise in miniature. It is not a repetition either: a tab's text can
be selected and copied, and a tooltip's cannot.

**The road not taken, recorded because it is real:** a `title` works on a
bare `<img>` with no anchor (16D), so a short note could have a tooltip and
*no* hand, leaving only long ones clickable. Rejected because a reader
cannot see how long a note is before hovering it, so the pointer would be
unpredictable rather than honest.

**And the coordinate rule is the opposite of the convenient one.**
`getRect()` throws on a Highlight -- *"Highlight annotations have no Rect
property"* -- while **`getBounds()` answers for every kind**, which makes it
the obvious uniform accessor. It is wrong. Measured on
`synctex/rotated.pdf` (CropBox inset into A4, /Rotate 90): a highlight
written at the stext box of its first line, `[152.7, 41.6, 162.7, 186.0]`,
read back from `getQuadPoints()` **exactly** and from `getBounds()` as
`[118.7, 32.6, 196.7, 195.0]`. On an unrotated page the two agree to within
mupdf's own padding, so the wrong accessor works everywhere except rotated
pages — and `cropped.pdf` is 2.3 pt out, which nothing would notice. The
parser reads quads, then rect, and never bounds; `tests/test_renderer.py`
fails if that order changes.

`inherited-box.pdf` turned out to carry a real `/Text` note on page 6 all
along, so the read path is tested against a document nobody wrote for the
purpose.

### Phase 3 — create annotations  *(done 2026-08-27)*

**Gesture**, which Phase 1 makes one line: click a word to highlight it,
`shift`+click for the line or the block. Word geometry is the one thing not
cached today — `Line.chars` (`pdftext.py:159-164`) is populated by the XML
parse and then dropped on the floor by `_read_hits`, which returns only
`(width, hits, rects)` (`viewer.py:1423-1450`). One XML `stext` call for the
clicked page (~7.5 KB, ~0.117 s) gives the character quads back; word boxes
come from the same same-baseline run logic `pdftext.hit_rects` already
implements.

**Pending state and the dirty dot.** `is_dirty()` is read-only and nothing
clears a modified flag, but `set_scratch` is exactly the switch, confirmed in
the editor:

| state | scratch | effect |
| --- | --- | --- |
| nothing pending | `True` | no dot, no prompt on close — today's behaviour |
| annotations pending | `False` | the dot appears; closing prompts |
| flushed | `True` | the dot goes |

**The write, on save.** In `on_pre_save` — the one hook every save route runs
through, which is what the save work of 2026-08-26 established. Sublime's own
write is still diverted to the throwaway file by `_divert`; ours is a
separate `mutool run` that appends to the PDF. Then claim the new mtime on
the Viewer *before* returning, so the `mtime > self.mtime` check at
`viewer.py:3302` does not fire a full reload against our own write.

**Built.** `pdftext.word_at` turns a point into the word under it, which is
what a highlight is written over -- the line would be a different request.
`renderer.write_annotations` appends through an incremental save, so the
original bytes stay at the head of the file, and `tests/test_renderer.py`
asserts exactly that. The gesture is a context-menu item beside "Open the
source of this line"; the mark is PENDING, painted by us because mutool has
not drawn it, and carrying no anchor because a press on it does nothing.

**Undo and redo, added the same day on his ask.** `ctrl+z` and `ctrl+y`
mean the reader's own marks in a PdfPane tab, and are intercepted there
**whatever the stacks hold** -- that is a guard as much as a feature, since
Sublime's own undo would take the page-number buffer back to whatever it
was before, and the phantoms hang off its lines. "Discard unsaved marks"
goes onto the undo stack rather than into the bin: it is the most
destructive thing this feature offers and it is one menu click from making
a mark. A save clears both stacks, because a redo afterwards would append a
second copy of a mark the document already has.

**And then removal, on his question:** *"removing a highlight does not
work? If it works, the undo on a saved one should be applicable."* It
works, and he is right that it makes undo's limit arbitrary. Measured
2026-08-27: `page.deleteAnnotation` plus an incremental save **grows** the
file by 186 bytes, so taking a mark out is as non-destructive as putting
one in -- the document that was there is still at the head of it.

So the pending list became one ordered list of ACTIONS, `add` and `remove`
alike, and undo walks back along it without caring which. Undoing a mark
already saved queues its removal rather than pretending the file never
changed; the mark is struck through in red until the save carries it out,
and `ctrl+z` again calls it off. A removal is matched by kind, contents and
rectangle rather than by index -- an index means nothing against a file
that has changed since it was read, and deleting the wrong annotation is
worse than deleting none, so a stale mark removes nothing and says so.

**Notes, on his next question** -- *"what about adding/editing/removing
notes?"*. Measured first, as with the other two: `setContents` + `update` +
an incremental save changes an annotation's text **in place** and grows the
file by 690 bytes. So an edit is its own operation rather than a removal
and an addition -- those would give the annotation a new identity and drop
its author, its date and the appearance mupdf built for it.

A third action joins `add` and `remove`: `note`, carrying the new text. One
menu entry covers both making and editing, because from the reader's side
they are one thing -- put words on this spot -- and what is under the
pointer decides which, with the caption saying so. Editing something still
pending changes it where it sits rather than queueing an update against a
document that does not have it yet; editing twice before a save amends the
queued edit rather than stacking two.

**One thing the flush has to do that is easy to miss:** after an edit
lands, the in-memory annotation is updated to say what the file now says.
The match is on the annotation's OLD contents, so a model left stale
matches nothing the second time -- and a reader editing the same note twice
is the ordinary case, not an edge one.

**Three faults from the editor, 2026-08-27, all of the same family: the
package knowing something the reader could not see.**

1. **A word could be highlighted twice**, writing two annotations on the
   same quad — indistinguishable from one until something removed it.
   `_already_highlighted` now refuses, counting marks queued but not saved,
   and *not* counting ones queued for removal: a reader who has just asked
   for a highlight to go must be able to put it back.
2. **An edited note showed the old text everywhere until a save** — in the
   tooltip, in the panel, and in the prompt that came back prefilled. The
   text was in the queued action and everything that displays an annotation
   read `contents` instead. `Viewer.text_of` is the one answer to "what
   does this say", and the display now asks it. Which also means an
   annotation whose *only* text is an unsaved edit becomes hoverable, where
   before it was silent.
3. **The menu said "Add a note here" over an annotation that had one**, and
   the first fix did not fix it — the caption still never changed. The
   cause is not that `description()` is starved of the event: **a
   `"caption"` in the `.sublime-menu` wins over `description()` outright**,
   so an entry carrying both is named the same thing forever. Sublime's own
   `Context.sublime-menu` leaves the caption out for `open_context_url` and
   `toggle_inline_diff`, whose commands are written `def description(self,
   event)` with the event required and no default. So the three entries
   whose wording depends on what was pressed carry no caption now, and
   `tests/test_wiring.py` fails if one gains a caption or loses its
   `description()`. The remembered target from the first attempt stays as
   the belt to that braces.

**Three more from the editor, and the second is a hole in the model rather
than a slip.**

4. **The highlight entry now toggles.** Over a word already highlighted it
   said "Highlight this word" and then refused, which is a menu offering
   something it will not do. It reads *"Remove this highlight"* there — or
   *"Take this highlight back"* when the mark has never been saved, because
   those are different acts and the wording should say which.
5. **A mark not yet saved was invisible to the menu.** `annot_at` searched
   only what was in the FILE, so over a note the reader had just made the
   menu offered to add one and gave no way to remove it. Pending marks are
   searched too now — and searched *after* the saved ones, being the newer
   — while a mark queued for removal is no longer found, because it is on
   its way out. Removing a pending mark **drops the action** rather than
   queueing a write: there is nothing in the document to take out, and
   `ctrl+z` brings it back.
6. **A note's line breaks never arrived at all, and the prompt was the
   least of it.** The first fix escaped them for the one-line input panel,
   which was right and irrelevant: `_ANNOTS_JS` flattened `[\r\n\t]+` to
   spaces on the way out of mutool, because the transport is
   tab-separated lines. So **every note in every document lost its breaks
   at read time** — and worse, every edit and every removal of such a note
   silently matched nothing, since both identify an annotation by its
   contents and the text being compared was not the text in the file.

   Found by opening a real thesis: **69 of its 150 reviewer notes carry
   breaks.** The contents travel as JSON now. The tooltip keeps the note's
   own paragraphs and wraps only inside them, and a blank line between two
   remarks survives, because that is how a reviewer separates them.

   *And the measurement that hid it is worth naming: the first count of
   "notes with line breaks" was taken with our own reader, which is the
   thing that destroys them. It said zero. `mutool` said three, six and
   eleven.*

   **The prompt has a real answer too, and it is his:** *"shift+enter
   appears as a linebreak in the prompt."* The input panel's widget takes a
   genuine newline, so the note goes in as it is and comes back as it is —
   no notation, nothing to teach, and a literal backslash-n stays typable.
   Two worse versions preceded it: collapsing the whitespace for display,
   which rewrote a multi-line note the moment it was edited, and escaping
   the breaks as `\n`, which worked and invented a notation for a widget
   that did not need one. `tests/test_wiring.py` holds the rule the first
   two broke: nothing on the way into that prompt may flatten the text.

7. **An edit that changes nothing was still an edit.** Opening the prompt
   on a note and pressing enter marked it changed, dirtied the tab and
   struck the mark as edited, for a change nobody made. Text equal to what
   the annotation already says is now nothing at all -- and text that goes
   back to what the FILE says *cancels* the queued edit rather than
   queueing a second one to undo the first, so a reader who changes their
   mind ends with a clean tab rather than two writes that net to zero.

One limit remains, stated rather than papered over: **Edit > Undo does not
come through**, because a menu dispatch does not reach `on_text_command`
(measured for File > Save). `ctrl+z` does.

**Four assumptions that must be rewritten with it**, not left standing:

- the `_SAVE_COMMANDS` comment (`pdfpane.py:425-427`), `save_probe.py:112`
  and `docs/PLAN.md:448` all justify leaving `save_all` uncovered with *"a
  scratch view never reports as dirty"*. A tab that goes modified is exactly
  what `save_all` picks up. The behaviour stays right — the flush is in
  `on_pre_save` — but the reasoning becomes false, and a stale comment is how
  the `is_enabled` round started.
- `ctrl+s` is **hard-bound** to `pdf_pane_refuse_save` in all three keymaps,
  so it never reaches Sublime's save. It has to become "flush if there is
  something pending, refuse otherwise".
- `PdfPaneRefuseSaveCommand`'s *"the document on disk is the document"* stops
  being true.
- `rebuild_views()` re-runs `prepare_view()`, which re-applies
  `set_scratch(True)` — so a plugin reload would silently discard pending
  annotations. Either persist them in the view's settings, where they are
  small, or refuse to lose them silently.

### Files

| file | change |
| --- | --- |
| `pdfpane.py` | `PdfPanePageClickCommand` (+`want_event`); the save path; delete `PdfPaneSyncCancelCommand` and the arming commands |
| `viewer.py` | the click dispatch and hit test; delete the per-span target emission and the arming machine; `annots_by_page`; pending-annotation state |
| `renderer.py` | `annotations()` and `write_annotations()`, `supports_annotations`, two `_OPEN_JS`-based scripts. **Must not import `sublime`** — `tests/run.py:36` enforces it |
| `pdftext.py` | word boxes from `Line.chars`, reusing `hit_rects`' same-baseline runs. Pure module |
| `overlay.py` | nothing structural: annotation bands are bands |
| 3 × `Default (*).sublime-keymap` | `ctrl+s`; drop the escape and arming bindings. Kept in lockstep |
| `Default.sublime-commands`, `README.md`, `PdfPane.sublime-settings` | the new commands and settings; `README.md:291` says *"No annotations, no forms"* and stops being true at Phase 3 |

### Verifying M8

- `python3 tests/run.py` — pure-module tests for word boxes and for the
  click-point arithmetic in both directions, which is where a subtle error
  will live.
- `tools/harness/` — extend `save_probe.py`, whose four assertions above will
  change; add a click probe driving `PdfPanePageClickCommand` with synthetic
  event dicts, and an annotation probe writing into a copied fixture and
  reading it back. **Every probe checked by reverting the fix and watching it
  fail**, the way this round's were.
- In the editor: Phase 0's two measurements; then inverse search by
  `ctrl+shift`+click on a `.tex`-built PDF; a highlight surviving a save, a
  reload and a reopen; and the annotated file opened in another PDF reader.

### Decided

**Order: Phase 1 first**, then annotations on the simplified foundation, then
a table-of-contents pane, planned carefully — it had never been taken into
account, and the right-click menu is where it would be reached.

**Affordance: the gesture alone, because the gaps close.** Two objections
were raised to losing the blue wash and both have measured answers. *Can the
pointer be a hand only over clickable places?* Not by asking for it — there
is no pointer-move event and `cursor` does not exist — but yes, by shaping
the anchors, which the click event frees from having to encode identity.
*Can the gaps be closed?* Yes, and only this way: a drawn target cannot be
grown without stealing its neighbour's clicks, and a click point has no such
constraint.

Seeing the targets stays available on demand rather than as a mode:
`pdf_pane_click_test` already draws them and costs nothing when it is not
run.

## Verification

1. **Headless** — `python3 tests/run.py` in WSL, forcing each backend in turn
   via `PDFPANE_TEST_BACKENDS`.
2. **In-editor** — `PdfPane: Self-check`, all sections OK, plus the two
   human answers: the band is green, and the click probe fires.
3. **Manual matrix** — (a) the 4-page deck, (b) 500+ pages, (c) CropBox ≠
   MediaBox, (d) rotated pages, (e) encrypted, (f) a scanned/photographic PDF
   (the class that breaks the memory budget), (g) the same at max zoom,
   (h) a truncated/corrupt PDF, (i) inherited page box. For each: scroll end
   to end watching for layout shift, zoom, go-to-page, outline.
4. **Overlay matrix** — a page with hundreds of search hits; hits on a
   rotated page and on a CropBox ≠ MediaBox page (the offset is where this
   will break); highlights surviving a re-render and a zoom change.
5. **LaTeX loop** — recompile with the PDF open; confirm in-place refresh
   with scroll held; forward-search from a cursor and land on the right line
   with a visible flash; click a line and land back on it in the `.tex`.
6. **Cross-platform** — the one thing unverifiable from here.

## Known risks

- **minihtml behaviour may vary by platform.** Everything rests on `data:`
  URLs, box reservation, overlay positioning and `<a>` hit regions, all
  measured on Windows/4200 only. The self-check plus the M5 gate is the
  response.
- **Windows users without WSL have no renderer.** Bundling binaries conflicts
  with Package Control norms; the Poppler backend, an actionable install
  message and non-destructive failure are the mitigation.
- **Overlay alignment is unproven at the pixel level.** Zero layout cost is
  measured; whether a band lands on the right *word* depends on the
  stext-to-page-pixel conversion, and rotation and CropBox offsets are where
  that will be wrong.
- **Permanent limitations** for the README: no text selection by dragging —
  there is no mouse-position or drag event, so selection can only ever be
  click-a-word / shift-click-a-word; no annotations or forms; discrete zoom.
  On-page highlighting and clickable links are **no longer** on this list.

---

## Appendix: what M0–M2 settled

Implemented, and recorded here because the reasons are not obvious from the
code that resulted.

- **Naming.** `PdfViewer` is not in the Package Control channel (GitHub-only,
  ST3-era), so the namespace was open. `pdfly` is an active PDF CLI and was
  ruled out. Criteria: contains "pdf" for quick-panel matching, reads as
  *reader* not *converter*, no collision.
- **Build floor `>=4107`** (first stable ST4). M3 needs 4085 for
  `inline-block`/`text-align`, and every measured fact covers ST4 only.
- **Entry points.** Sublime ships `*.pdf` in its default
  `binary_file_patterns`, so Goto Anything cannot reach a PDF at all. Side
  bar, File menu and tab context are the only ways in.
- **Keymaps.** Bare `n`/`p`/`o`/`r` bindings violate the Package Control PR
  checklist; only context-gated bindings ship, the rest are commented in
  `Example.sublime-keymap`. `ctrl+*` does not fire on macOS, hence
  per-platform files.
- **Geometry via `mutool run` `getBounds()`**, not `mutool pages`: the latter
  emits an empty `<page>` element when a page inherits its box from `/Pages`,
  and a naive parser then defaults to 612×792 — a real A4 fixture silently
  became US Letter. `getBounds()` resolves inheritance, applies rotation, and
  does 338 pages in 25 ms. `mutool draw` renders the CropBox while the old
  code parsed only the MediaBox.
- **Poppler invocation is pinned**: `pdftoppm -png -cropbox
  -scale-dimension-before-rotation -scale-to-x W -scale-to-y -1`. Without
  `-cropbox` the backends disagree on which box they render; without
  `-scale-dimension-before-rotation` a `/Rotate 90` page comes back 1036×800
  instead of 800×619. It has no page-list syntax and writes `out-001.png`,
  not `p1.png` — which is why both backends stream PNG over **stdout**,
  deleting the temp directory, the output path translation, the stale-PNG
  hazard and the unbounded disk growth in one move.
- **`find_tool` validates strictly** — `rc == 0` *and* a version regex. The
  old `"mutool" in output` test matched wsl.exe's own *not-found* error, so
  the actionable-failure path was unreachable in the commonest Windows case.
  Both tools print their banner on stderr with rc 0. Discovery runs async at
  `plugin_loaded()`; on macOS Sublime does not inherit the login shell's
  PATH, so it uses `/usr/bin/env bash -l -c`, a 5 s timeout,
  `start_new_session=True`, and kills the process *group*.
- **Damaged PDFs fail silently, not loudly**: mutool repairs a truncated file
  and reports a plausible-but-wrong page count, emitting
  `<page pagenum="0">`. Both are rejected, and a page count disagreeing with
  the pagenum sequence is treated as failure. Partial writes are caught by a
  tail-check for `%%EOF` in the last 2 KB, not by timing.
- **Encrypted PDFs** are detected on stderr `cannot authenticate password`,
  not on rc: mutool writes the filename to stdout, so the old `rc != 0 and
  not out` guard never fired.
- **Scheduler**: one long-lived worker thread on a `Condition`, recomputing
  the wanted set from the live viewport at dequeue time. `queue.Queue` is
  FIFO and `PriorityQueue` fixes priority at insert, so neither reprioritises
  on a jump to page 500. Eviction is byte-budgeted, not count-based — the old
  settings comment (~100 KB/page) was ~2.5× low, and a scanned PDF is heavier
  still.
- **Path translation both ways.** `win_to_wsl` had mangled `\\wsl$`,
  `\\wsl.localhost`, other UNC, `\\?\` and mapped drives — which a user who
  writes LaTeX inside WSL hits on day one. `wsl_to_win` exists for M4's
  synctex output.

## Appendix: what the search measurements changed

Written after building `pdftext.py`, because the plan above assumed a design
that does not survive contact with mutool's output.

**The coordinate story is simpler than feared.** Across all 338 pages of the
pstricks fixture — its one `/Rotate 90` page included — and the inherited-box
A4 fixture, the stext page box equals `geometry()`'s rendered box and equals
the aspect `mutool draw` rasterises. A rect becomes image pixels by one scale
factor. There is no CropBox origin to add and no rotation to undo, which
removes the risk this plan listed under "overlay alignment is unproven".

**The two-stage design does not work as written.** It took hit counts from
the cheap JSON index and rectangles from the XML, assuming both enumerate the
same lines. They do not:

- JSON splits at every font change, so `X1` arrives as `X` and `1`.
- XML splits a row across a wide gap, keeping a caption apart from the page
  number on the same baseline.
- JSON drops the space at a span boundary that XML keeps, so `3) is a point`
  rejoins as `3)is a point`.

Reconstructing XML's line rule from JSON reached 52 of 56 fixture pages and
went no further. So the index no longer claims to be exact: it is a filter
that may over-propose and must never miss, and XML is the sole authority for
hits and rectangles on pages actually drawn.

**Consequence for the UI: there is no global "match 3 of 47".** Producing one
means fetching XML for every candidate page, and for a query like "e" that is
the whole document — 68 MB and six seconds, against 6.7 MB and two for the
JSON index. Search is therefore find-next/find-previous from the current
page, which is what most readers do anyway.

**The filter is three tiers**, all whitespace-insensitive: merged rows per
block, the block's text in reading order, and the page's. Measured at 3
misses in 89,125 probes over 365 pages. Those three are two pages whose
headings are set along a curve, where no reading order reproduces mutool's
line; they are named in the tests rather than tolerated as a rate, and a test
fails if they ever start indexing cleanly.

**Poppler cannot do this.** `Backend.stext()` returns None there, so a
Poppler user reads pages normally and simply has no highlighting. That is a
feature degrading, not a failure, and the UI has to say so rather than
appearing to find nothing.

## Appendix: constraints on the search wiring

A design for the M3 wiring was reviewed adversarially through three lenses
(correctness against the code, threading, degradation). All three returned
*needs-revision*: 7 blockers and 16 major findings, several found
independently by more than one reviewer. The design is not recorded here —
these constraints are, because any design has to satisfy them.

**Measure first.** Every overlay proven in this repo is full-width, starting
at x=0. A highlight around one word and a centred narrow page both need a
horizontal offset nobody has painted here. Also unmeasured: whether
`<div><img></div>` occupies the same height as the bare `<img>` a page uses
today. If it does not, a page grows the moment it gains its first band and
`layout.py`'s cumulative offsets are wrong for exactly the pages being read.
Both are now section 11 of the self-check.

**Blockers, in the order they will bite:**

1. **There must be a "not known yet" state.** The index is asynchronous and
   takes ~2.8 s for 338 pages. A search issued before it finishes finds no
   candidates and would report *no matches* on a document full of them —
   and nothing re-drives the search when index chunks land, so the wrong
   answer is also final. `advance()` needs a fourth outcome; `none` may only
   be spoken once the index is complete.
2. **`sync_wanted()` runs on the async thread, not the UI thread**
   (`poll()` → `viewer.py:835`). Any search state it reads is therefore
   concurrent with UI-thread mutation, and a dict resized during iteration
   raises inside `poll()`, where the bare `except` swallows it. The async
   side may only read immutable snapshots rebound by the UI thread.
3. **The text path needs its own `failed` set.** An over-inclusive candidate
   whose XML yields zero hits, or a page mutool omits, is otherwise
   re-requested every 120 ms forever — one subprocess each. The raster path
   already learned this at `viewer.py:567-570`.
4. **The text worker must contain its own errors.** `stext()` returns `""`
   rather than raising on timeout or an empty range, and `parse_json("")`
   raises. An unguarded worker dies, and an `is None` liveness check never
   restarts it, so search hangs silently for the life of the tab.
5. **A delivery must carry the query it was fetched for.** `doc_gen` does not
   change when a new search starts, so an in-flight fetch from the previous
   query records its hits into the new session — bands over the wrong words,
   with the new query in the status line.

**Majors worth carrying forward:** the html memo must be popped when the
cursor moves, or the current-hit highlight never moves; `_xml_want` cannot be
a set if requests have priority; a short stext chunk must be rejected, not
absorbed, because `parse_json` carries no page numbers and mutool can abort a
batch mid-way (`renderer.py:805-808` already handles this for rasters); the
walk over false candidates must be batched, since one measured query gave 204
candidate pages of which 183 were false, with a longest false run of 45 — at
0.117 s per fetch that is 5.3 s of silence on one keypress; a failed reload
must not leave the index permanently empty, which would answer *no matches*
for the rest of the session; and **a scanned PDF with no text layer must say
so** rather than reporting no matches for every query a user will ever run.
No fixture has a text-free page, so that path is untested — add one.


## M5 — Tests and release  *(last, deliberately)*

Moved to the end on 2026-08-19: M6 and M7 both change what a reader sees,
and shipping to Package Control and then changing it twice is a worse first
impression than shipping once.

- **Headless tests over `layout.py` and the pure renderer helpers**, with
  fixtures for the cases that silently corrupt: inherited page box, CropBox ≠
  MediaBox, `/Rotate 90`, mixed page sizes, truncated file, encrypted,
  multi-level outline. Assert backend equivalence. *(Built: 113 tests. Extend
  with overlay-geometry cases — page-y to `top:` offset conversion is pure
  arithmetic and belongs in `layout.py`.)*
- **`PdfPane: Self-check`, shipped** — sections 1–10, including the visual
  check and the interactive click probe. Two verdicts need a human
  (`overlay`'s z-order and `click`), and they say so rather than guessing.
- **The self-check is instrumentation, not mitigation.** Seek reports via a
  pre-release tag and an ST forum thread; if a platform fails `data:`, box
  reservation, or overlays, ship with `platforms` restricted to those that
  pass rather than shipping broken. **Every one of the four minihtml
  behaviours the design rests on is measured on Windows/4200 only.**
- **Release entry**: fork `sublimehq/package_control_channel`, insert
  alphabetically, `{"name": "PdfPane", "labels": ["pdf", "viewer", "latex"],
  "releases": [{"sublime_text": ">=4107", "tags": true}]}`. A missing
  `sublime_text` key defaults to `*`, which would load the package into ST3's
  3.3 host where `subprocess.run` does not exist. The `plugin_loaded()`
  version guard is already in place as belt and braces.
