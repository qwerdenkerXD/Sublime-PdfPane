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

### `set_name` clears `file_name()` — measured 2026-08-29, on 4200

On 4213 it keeps it (the dev rig, 2026-10-16). Every naming call is still
followed by a retarget, which is right on both.

    before '...nametest.txt'  ''
    after  None               'zzz'

The same on an ordinary opened file and on a PdfPane tab, so it is what
`set_name` does rather than anything about how our tabs are built. Naming a
tab therefore detaches it from its file, and every caller has to retarget
after if the view has a file to lose.

Swept: `_open_pdf` (new_file, set_name, retarget — already right), the adopt
step in `flush_pending` (fixed), and five naming calls on views that have no
file at all — the find diagnostics, the SyncTeX status, the extracted-text
output and the two self-check views. Nothing else to do.

## The marks' bands follow the paper each page landed on  *(built 2026-11-29, branch `bands`)*

**What this is.** Hue design Q4 / paper tone Q4 ("the marks, keyed by the paper's lightness"), the batch the page
appearance left open. The bands are the translucent washes PdfPane paints on a page: the search hits and the
cursor's hit, Find All's preview, the pending marks (green new, red removing) and the flash. Two palettes:
`LIGHT_PAPER_BANDS`, tuned on white paper, and `DARK_PAPER_BANDS`, lifted and more opaque for a dark one.

**The bug (master 382cdc7, `tools/harness/bands_probe.py`).** `refresh_placeholder` picked ONE palette per tab, by
`appearance != original`. Measured through the real worker and `deliver()`, the paper read from each delivered
raster, every value on Breakers and Mariana, sides.pdf (white, coral, teal; built), slides.pdf and pictures p16:
46 of 80 page cases on 1.23.10 carry the other side's palette, the same 46 on 1.28.5.
- original (and auto on Breakers): light bands everywhere; wrong on the four dark slides (paper 30) and the teal page;
- scheme on Breakers: dark bands on all 8 pages, which all land light (252, a flipped slide 232); on Mariana right;
- readable on Breakers: dark bands; 7 of 8 land light, only slides p1 (kept dark, 75) is right; on Mariana (and auto
  there): dark bands; coral, teal and pictures p16 (kept light, 216-222-233) are wrong, the rest right;
- invert: dark bands; the slides and the teal page invert to light (225, 255-127-127), wrong;
- the placeholder and the failed sheet of a tinted tab on Breakers: dark; a stretched raster took the NEW
  appearance's palette while it still showed the old render.

**The rule.** A page's bands are the palette of the paper its sheet shows, page by page (`Viewer.page_paper`,
`bands_for`):
- a raster or a stretched raster: the paper OF THAT RENDER, read from its pixels on the worker
  (`renderer.png_paper`): the mean of the modal bucket, 16 levels a channel, of a 24 x 32 grid of cell centres. MuPDF
  writes every PNG row unfiltered (measured on 1.23.10 and 1.28.5, plain, `-I` and the tint script alike), so this is a
  zlib stream and a lookup. MuPDF writes the raster as ONE IDAT, fed to zlib 64 KB at a time with its rows taken out
  256 KB at a time and stopping after the last sampled row (the review's F2: fed whole, every piece copied the rest).
  Measured (`runs/cost-after.txt`, best of 3, peak by tracemalloc, the PNG not counted): a text page 0.8-1.4 ms at
  600 px and 4.6-6.6 ms at 2400 px, peak under 1 MB; the review's dense photo page 19 / 69 / 81 ms at 1200 / 2400 /
  4000 px (7-10 % of its render, which the review timed at 261 / 822 / 891 ms), peak 0.4-0.75 MB; a synthetic 45.6 MB
  one-IDAT PNG 185 ms, peak 0.35 MB. Fed whole (b202a73, `runs/cost-before.txt`) the photo page peaked at 9-37 MB and
  the synthetic one took 488 ms at 92 MB; the cost on a dense page is the inflate itself. A PNG it cannot read that way (Poppler's filtered rows, another colour type,
  a damaged one) gives None, and the render's assumed paper stands (`assumed_paper`): the scheme's paper for a tinted
  render, black for invert, `PAPER` for the original -- what the placeholder shows, which now uses it too;
- recorded per page in `deliver()` with the raster (`Viewer.papers`), so it always describes the raster `cache` or
  `stale` holds: `deliver` is the only writer of `cache` and drops `stale` for the page it fills, and `invalidate`
  moves rasters into `stale` without touching it. `papers` joins test_wiring's sheet pin (every writer drops the memo);
- the failed sheet: its own colour (`_failed_paper` of the tab's paper); the placeholder: the tab's palette,
  `self.bands` (`bands_on` of the tab's paper);
- light is `paper_is_light`, mean >= 128, the one predicate `_page_edge` and `_failed_paper` already used (paper
  tone C1), now shared by all three.

Why the pixels rather than the tint script's verdict: the verdict exists only for scheme and readable, while the
plain renders' paper was as much a guess; one reader covers every value and reports what was drawn.

**Contrast** (bands-2). Each band's CIEDE2000 against the page's landed paper, as a share of its palette's promise:
the weakest that palette gives today, on master, on a grey paper of its own side where master's pick already matched
(light: white 21.4 / 26.1 / 21.2 / 17.1 / 16.2 for all / current / pending / removing / flash; dark: 33.0 / 37.0 /
35.8 / 22.1 / 27.5, from black, Mariana's papers and slides p1 kept dark on Breakers). Asserted on near-grey papers
(channel spread <= 40): every band at 90 % or more, or, where it is under, the palette not picked is further under on
the same paper. On a coloured paper a wash of a near hue is weak whichever palette is picked (red removing on coral,
0.3 for both), so the row there would measure the document, not the choice. After the fix every grey case is at
0.95-1.10 but one: **the flash on Mariana's ink colour** (216-222-233, pictures p16 kept light under readable/auto)
is 0.79 of the light promise, the dark flash 0.73 there: no pick reaches it (a palette per paper would; not this
batch). On master the other side's palette sat at 0.76 (the dark hits on Breakers' paper) and 0.82 (the light
removing band on a dark slide) for its weakest band. Band by band it is a trade on light paper (the review's F5): the
light palette gains on the hits, the current hit and the flash, and loses on pending (-2 %) and removing (-10 %) on
near-white paper, up to -30 % on light coloured papers (removing on teal-tinted 114-216-216); a palette tuning
question for a later batch.

**Calls made on his behalf** (overrule any): B1 the original and invert follow the rule too: their paper is read
like a tinted one's, so a dark slide in the original gets the dark bands (the brief named every value; the
placeholder and the failed sheet still assume `PAPER` / black, F3's territory); B2 the paper is the raster's modal
colour on a 24 x 32 grid (on a page with no dominant tone, a photograph, it is the commonest one; on a smooth
gradient every bucket ties and the first, the top's, wins, so the palette can flip with the zoom as the sampled rows
move -- declared below); B3 the predicate is
the existing mean >= 128, not luma; B4 the promise is CIEDE2000 measured where master already matched, 90 %, with the
"no pick does better" escape; B5 Poppler keeps the assumed paper (a full unfilter in Python costs seconds a page).

**Declared** (his severity rule, one line each): on Poppler a dark-paper PDF keeps the light bands, as on master; on
Mariana's ink colour the flash band is 0.79 of its promise with either palette; a page whose paper is near mean 128
can take either palette as its render moves by a level; a smooth-gradient page (or one split half and half) takes
its top colour's palette, which can flip with the zoom (the review's F4: black to white read 218 at 200 px and 88 at
1203 px).

**Rows.** `tools/harness/bands_probe.py` (bands-0 the instrument: readable lands pages on both sides on each scheme;
bands-1 each page's bands are its landed paper's; bands-2 every kind painted and the contrast above; bands-3 the
placeholder and the failed sheet on Breakers, Mariana and a mid grey (`#8c8c8c`, whose failed sheet is dark); bands-4
a stretched raster keeps its render's palette), every page case on 1.23.10 and on 1.28.5 (`PDFPANE_MUTOOL_WIN`; NOT
RUN said when unset), 474 checks; `tests/test_renderer.py` `TestPngPaper` (6: the modal bucket not the first row, its
mean, RGBA, None for a filtered row / interlaced / grey / cut / junk PNG, a 7-byte piece reads the same, MuPDF's three
routes); test_wiring's sheet pin covers `papers`. Red on 382cdc7's code (`runs/red-on-base.txt` in
`~/.claude-scratch/pdfpane/bands/`): bands-1 46 + 46, bands-2 33 + 33, bands-3 6, bands-4 2; TestPngPaper errors
(no `png_paper`).

**Reverts** (each alone on 9dfdf05, a fresh copy, pycache purged, `PYTHONDONTWRITEBYTECODE=1`, the probe on both
mutools; `work/plants.py`, `runs/plants/`): P1 page_bands takes the tab's palette: bands-1 32 + 32, bands-2 23 + 23,
bands-3 2, bands-4 2; P2 png_paper reads nothing: bands-1 32 + 32, bands-2 23 + 23 and 5 TestPngPaper rows; P3
deliver records no paper: bands-1 32 + 32, bands-2 23 + 23, bands-4 2; P4 the tab's palette by the appearance
(master's line): bands-3 4; P5 a stretched raster takes the tab's paper: bands-4 2; P6 the failed sheet takes the
placeholder's paper: bands-3 2 (the mid grey); P8 the first sample, not the modal bucket: 3 TestPngPaper rows; P9
filtered rows read as pixels: TestPngPaper's None row; P11 a writer of `papers` with no memo drop: the sheet pin.
P10 (the stream's last piece not flushed) turns nothing red and has no row: zlib keeps the stream's checksum unread
while output is pending, so the condition is a belt.

**The first gate** (on 68c4b89) found two harness defects, fixed in 3bac1f2: two `assert`s in bands_probe
(test_wiring's `TestGatesRaiseByHand`), and trusted_probe ap12 differing at "appearance invert" and the three steps
after it. ap12's master arm is 43c4175's `refresh_placeholder` over the build's `page_bands`, which now reads
`Viewer.paper` for a raster with no paper of its own (the fixture's, put in `cache` by hand; every delivered raster
has one): the arm never set it, so its stretched pages under invert kept light washes 43c4175 never painted. A
wrapper sets it after the verbatim source.

**The review** (`~/.claude-scratch/pdfpane/bands/review.md`, fix first; fixed in b666ab4): F1
`@needs_mupdf` had been left on `build_png` instead of `TestOneVerdictAtEveryWidth` (under `PDFPANE_TEST_BACKENDS=poppler`
3 errors and every TestPngPaper row skipped; now OK, 4 skipped); F2 the feed above, and TestPngPaper's memory row (a
6.6 MB one-IDAT PNG read under 2 MB at its peak); F3 bands-5, pages landed again after an appearance change (stretched
and dropped), a zoom and a reload of the file with its pages in reverse, on Breakers and Mariana; F4 and F5 declared
and noted above; F6 bands-6, a filtered PNG after a dark one records its render's assumed `PAPER`. Reverts, each alone
(`work/plants2.py`, `runs/plants2/`): M2 a re-delivery keeps the first paper: bands-5 16 (of 26) and bands-6 1; M8 an unread render
records no assumed paper: bands-6 1; the IDAT fed whole: the memory row (peak 13.5 MB); the decorator back on `build_png`: the
Poppler-only run `FAILED (errors=3, skipped=6)`.

**Gate** on 50599c4, after the review (`~/.claude-scratch/pdfpane/fwd-clamp/bin/runall.sh`, MemoryMax=2000M,
`PDFPANE_MUTOOL_WIN` set; logs `~/.claude-scratch/pdfpane/fwd-clamp/blogs/bands/`): suite exit 0, 2033 OK; probes 60,
failing 0; savenet PASS, 0 NOT RUN in any log; pycache left 0. (Before it, on a376500: 2032 OK, 60 probes, 0 failing.)

**Green twice:** the probe on 9dfdf05 (`runs/green-1.txt`) and on the docs commit (`runs/green-2.txt`): 474 checks
PASS, exit 0, 160 page cases with 0 on the other side's palette; TestPngPaper 6 OK; the sheet pin OK; and again on
3bac1f2 (`runs/green-3.txt`), trusted_probe 73 PASS. After the review: the probe 501 checks PASS on b666ab4
(`runs/green-4.txt`) and on its docs commit (`runs/green-5.txt`); TestPngPaper 7 OK both times, and OK (4 skipped)
under `PDFPANE_TEST_BACKENDS=poppler`.

## Focus keeps the selection: a hidden tab brought forward joins his side-by-side sheets; a source takes the .tex's place beside the PDF  *(built 2026-11-29, branch `focus-sel`, triage item 084)*

**What.** `window.focus_view` on a sheet that is not selected collapses its group's multi-selection to that sheet;
on a selected one it keeps it (rig UI-F, 4215, 2026-11-15). The results tabs already followed the rule
(`select_sheets` with every group's selection, then `focus_view`, v3.12). Every other `focus_view` /
`set_view_index` in core/ was audited (`~/.claude-scratch/pdfpane/focus-sel/audit.md`): 16 sites, 7 can reach a
hidden target while its group shows two or more selected sheets, all on rare routes. **The review
(`~/.claude-scratch/pdfpane/focus-sel/review.md`) found the common one the audit's grep left out: `open_file`.**
Measured on the dev rig (`rig-L1-L4.md`, 4215 + 4213, master and build, and with PdfPane not linked): inverse
search and Find All's source link open the source with `open_file(path:line:col, ENCODED_POSITION)`; on the .tex
selected beside the PDF the pair is kept, but on an `\input` chapter open behind the pair, or not open, Sublime
collapses the group to the chapter alone and the PDF leaves the screen. Class 2: any multi-file document. With
ADD_TO_SELECTION the chapter joins as a third pane, but on a file already selected it makes a second view of it.

**His decision (2026-11-29): the chapter REPLACES the .tex** in the pair -- chapter | PDF, two panes, the PDF where
it was, the .tex a tab behind them.

**The fix, two helpers in viewer.py.**

- `open_source(window, path, line, column, pdf_buffer)`, for `_inverse_done` and `List.open_source`. **His decision
  (2026-11-29): a jump to the source never lets the PDF leave the screen.** One rule, wherever the active group's
  selection holds a view of the PDF:
  - views of the PDF (a Split View clone too) and Find All's results tabs are never replaced and stay selected (the
    results tabs: the coordinator's call after round 3's R1 -- PdfPane builds .tex | PDF | results itself, with
    `find_all_results: "tab"` or `keep in a tab`);
  - with exactly ONE other selected sheet (the .tex), the source takes its place: source | PDF, the replaced file a
    tab behind them;
  - with none or two or more, the source joins as one more pane just left of the PDF (its leftmost view). Four or
    more panes are allowed. **The PDF alone in its group joins too, source | PDF -- his decision (2026-11-29), also
    in a two-group layout where the source is not open yet: "the opening beside is consistent and helpful".**

  **Which group** (review P1, the coordinator's call 2026-11-29; `_pdf_group`): the active group when its selection
  holds a view of the PDF; else the group of the source's own hidden tab when that group's selection holds one (a
  results tab or the panel in another group than the PDF, the chapter hidden behind the PDF there -- before, the
  plain open_file collapsed that group and the PDF left the screen); else, for a source not open, the first group
  whose selection holds a view of the PDF, and the source opens THERE (`open_file`'s group argument), beside the
  PDF, not in the active group. My choice of "the first group" for a new source: the one rule needs a group showing
  the PDF, and a window shows the same PDF selected in two groups only by his own Split View move; group order is
  the one tie-break that needs no state. **What "never" means, exactly:** where a view of the PDF is selected in
  the window, one stays selected after the jump (a source open in a group with a second view of the PDF, while the
  active group shows one too, still collapses that second group, as before: the active group's view stays).

  A source open but hidden is selected first, so `open_file` lands on a selected sheet (kept, the caret moved); a
  source not open is opened (Sublime's collapse) and then selected; a replacing source is first moved to the
  replaced file's side of the PDF when it lies on the other one (`_take_side`), a joining one to just left of the
  PDF (`_left_of`), one `set_view_index` each; then `focus_view` on the source. ENCODED_POSITION in every route.
  **Today's `open_file`, unchanged:** the source selected already; the source open in another group than the one
  chosen (Sublime focuses it where it is); no view of the PDF selected in any group concerned. The round-3 rule's other branches (two or more other sheets
  and the PDF alone collapsed to the source; review D1) are gone, and with them the PDF beside its own clone (N1),
  which now joins like any other arrangement.
- **His call to confirm:** the replacing source's tab is moved in the tab strip (`_take_side`), so the panes keep
  the PDF on its side -- his tab order changes (chapter.tex, main.tex, main.pdf in the rig). Without the move the PDF
  would jump sides whenever the chapter's tab lies beyond it.
- `focus_keeping_selection(window, view, join_one=False)`: where `view` is hidden behind two or more selected sheets
  of its group it joins them (`select_in_group`, which `_place` shares), then `focus_view`; selected, or behind one
  sheet, it is `focus_view` alone. A view never joins beside another view of its own buffer: it takes that one's
  place, so a hidden tab beside its own Split View clone shows the PDF once (review F4). `join_one`: open_at's
  `add_to_selection` reaches `_open_pdf`'s hand-off, so a frozen row's reopen joins the one results tab he pressed
  in, as a fresh reopen does (F5). One line each at `List.follow`, `matches.handoff`, `_new_tab`, `_open_pdf`'s
  hand-off and `_open_named`'s proceed.

**Also from the review.** `to_sublime` restores a group's selection whenever it held two sheets or more, the view
among them or not: a failed load's give-back keeps the pair and its reopened view hidden; Open as Text joins it,
the keyboard in it (F2); a given-back view that had the keyboard keeps it too (round 3's R3: where select_sheets
leaves the keyboard varies). A press only on_navigate saw (an image sheet focused beside the PDF, fs-links) focuses the
one clone in sight when the tab is hidden -- a hidden tab holds no press -- else the tab, as before (F3). The
panel's `live_viewer` looks for a view of the buffer in sight, so Enter on a hidden tab beside its clone follows in
the clone and nothing joins (F4) -- in the panel's own window only; a results tab still looks in every window, as
before (round 3's R4: the panel had followed into another window's clone).

**Measured on the build (rig round 2, dcef19b, `~/.claude-scratch/pdfpane/focus-sel/rig2/`, recorded):** the
inverse-search press by the right-click menu row and Find All's link double-clicked, main.tex | main.pdf selected
with chapter.tex behind them after the PDF, the same on 4215 and 4213: L2 (a hidden chapter), L3 (not open) and
L4b (the link) end as chapter.tex | main.pdf, the keyboard in the chapter at "Line 4, Column 1", main.tex a tab behind
(the chapter tab moved to its side); L1 and L4a (main.tex selected) keep the pair with no select_sheets. **Measured
there too: `set_view_index` on a hidden tab collapses the group's selection to it**, so between the move and
select_sheets the selection is the chapter alone for 1-9 ms (L3: open_file's own collapse first). The recording
of the PDF pane shows no such frame -- only the one shift of its tint as the focus leaves it -- while the same clips
show the C2 control's collapse and a 39 ms (4215) / 129 ms (4213) collapse the probe's own arrange made: a
transient that short may or may not show at ~17 ms per picture (rig: no threshold). `rig2/README.txt`.

**Rows** (`tools/harness/focus_sel_probe.py`, on tab_probe's fakes; `OpenWindow`'s `open_file` follows rig-L1-L4.md's
table and its `set_view_index` round 2's collapse; FS6 fakes plain_view, unlock and adopt_loaded; OF3 sets the
row's source, OF1/2/4/5 hand the hit to `_inverse_done`):
- FS1-FS6 (the five focus_view sites) and FS8 (the helper's own focus_view, the PDF after the pair in tab order):
  red on 382cdc7, green here;
- OF1 inverse search into a hidden chapter, OF2 into a chapter not open (its tab after the PDF, after the first
  tab, and with select_sheets landing on the last sheet, rig UI-E), OF3 Find All's link: chapter | PDF, the PDF
  where it was, the caret on the line -- red on 382cdc7 and 78976de;
- TS1 / TS2 to_sublime given back / asked, NV1 the on_navigate press, CL1 / CL2 a clone in sight (panel Enter,
  forward search's hand-off), RJ1 the reopen's join: red on 382cdc7 and 78976de;
- round 3: R1a .tex | PDF | results tab and inverse search into a hidden chapter (chapter | PDF | results), R1b the
  same built by Find All's tab form with the link double-clicked in that tab, R1c PDF | results and a chapter not
  open (it joins just left of the PDF), R3 a given-back active PDF keeps the keyboard, R4 panel Enter stays in its
  window (the reviewer's rows R1, R3, R4 ported): red on 382cdc7 and on ac3d7f6;
- the one rule: J1 .tex | bib | PDF and a jump into a hidden chapter (the reviewer's R5: it joins, four panes), J2
  four selected (.tex | bib | PDF | results) and a chapter not open (five panes), J3 the PDF alone (chapter | PDF,
  hidden and not open), J4 PDF | its clone and a hidden .tex (.tex | PDF | clone): red on a3b814c;
- the PDF's group (review of focus-one): P1 a results tab active in group 0, the PDF in group 1 with the chapter
  hidden behind it, a source link (the reviewer's row: chapter | PDF in group 1), P1b the same with the chapter not
  open (it opens in group 1 beside the PDF): red on 2a1ea03; P3 image | PDF, the lone view-less sheet replaced (the
  reviewer's row, pinning `_tab_index`'s `get_sheet_index` branch);
- what does not change: FS7 (the .tex | PDF pair through open_at and the refocus; behind ONE tab, shown alone;
  Enter with the PDF in sight), OF4 (the hit in the selected .tex: kept, no select_sheets, no move), OF5 (two
  selected without the PDF, the chapter in another group: today's open_file; its old arm "three selected -> the
  chapter alone" is J1 now). Every round-1 to round-3 row still passes.
- The fake's `set_view_index` collapses on a selected sheet too (the memory's fact, review round 3): nothing went
  red.

**Reverts** (each red, `~/.claude-scratch/pdfpane/focus-sel/evidence/reverts.log`, `reverts2.log`): each focus_view
site back to its plain call (follow: FS1 FS2; handoff: FS3; `_new_tab`: FS4; `_open_pdf`: FS5; `_open_named`: FS6);
the helper's join removed (FS1-FS6), joining behind ONE sheet (FS7b), joining a selected target (FS7a/b), its own
focus_view dropped (FS8); `_inverse_done`'s plain open_file (OF1, OF2), the link's (OF3), `_take_side` dropped (OF1,
OF3 and the after-the-PDF arms of OF2), the hidden route's pre-select dropped (OF1, OF3), open_source's focus_view
dropped (OF2's UI-E arm); to_sublime's old gate (TS1, TS2) and a reopened view always joining (TS1);
`_pressed_place` answering the tab (NV1); the panel's live_viewer asking `pdf_view()` only (CL1); the same-buffer
rule dropped (CL2); `join_one` dropped (RJ1). Round 3 (`reverts3.log`): results tabs counted as other sheets (R1a-c),
results tabs not kept selected (R1a-c), no join beside PDF | results (R1c), `_left_of` a no-op (R1c), to_sublime's
focus only when asked (R3), the panel looking in every window (R4). The one rule
(`~/.claude-scratch/pdfpane/focus-one/evidence/reverts4.log`): two or more others back to today's open_file (J1,
J2), the PDF alone back to it (J3), the PDF's other views counted as other sheets (J4), results tabs counted as
others or not kept selected (R1a-c), `_left_of` a no-op (R1c, J1-J3; J4's .tex is already left of the PDF). Rounds
1-3's reverts re-run on the one rule: each still red. The PDF's group (`reverts5.log`): the active group only (P1,
P1b), no first group showing the PDF (P1b), a new source opened in the active group (P1b), `_tab_index` reading an
image's view (P3); every earlier revert re-run and red.

**Declared** (class 3, his severity rule): with the source open in ANOTHER group than the pair, `open_file`
focuses it there as before; a forward search's hand-off still lands in the tab, never a clone (X-CLONE-FWD), so with
the tab hidden beside its clone the tab takes the clone's place. A target in another group than the selection: the
fix acts in the target's group only (whether focus_view there touches another group's selection is unmeasured).

**Alongside:** the clone inventory classes the helpers' reads; three probe fakes that reach `_open_pdf`'s hand-off
answer one sheet selected per group, the one in front (disk_probe Y9, savenet_probe, twin_probe); the fakes that
reach `open_source` answer what it reads (click_probe's and synctex_probe's view a buffer id and their window a
group -- one sheet or none selected, so today's open_file; matches_probe's window `find_open_file`): the gate on
657afde failed exactly there (`AttributeError`, five probes) and nowhere else; the settings' and
README's inverse-search text names the right-click menu row by its caption, "Open the source of this line" (it said
"click a line of the page"; the README had a "PdfPane: " prefix the menu row does not carry).

**Not run live:** round 3's arrangements (.tex | PDF | results tab with a link or an inverse search into a hidden
chapter; panel Enter with a clone in another window) are headless only.

**Gate:** the PDF's group: the probe green twice (35 checks); the first full gate on ea8e743 failed only synctex_probe (and route_default_probe, which runs it): its window
answered no `find_open_file`, which open_source now asks before anything else; the fake lists no views and now says
no file is open; then GATE5_PLACEHOLDER. The one rule: the probe green twice (32 checks); the first full gate on a84b89b failed only click_probe
(its window answered no `find_open_file`: with the PDF alone selected the source now joins, so open_source asks;
the fake lists no views and now says no file is open), then the full gate on 0f34b45 (mutool 1.23.10 native, 1.28.5 Windows): suite 2033 tests OK, probes 61, failing 0, no NOT RUN, tmp left 17 (earlier gates 15-16), pycache left 0. Round 3: the probe green twice (28 checks); the full gate on f95b08d, rebased onto master 376c518 (mutool 1.23.10 native, 1.28.5 Windows): suite 2033 tests OK, probes 61, failing 0, no NOT RUN, tmp left 15, pycache left 0. Round 2: the probe's rows green twice on 657afde's code (23 checks); the full gate on 5ede11c (mutool 1.23.10
native, 1.28.5 Windows): suite 2026 tests OK, probes 60, failing 0, no NOT RUN, tmp left 15, pycache left 0. (Round
1's gate on d767043 was the same.)

## The page appearance: five values, scheme and readable, the selector, a key command with no memory  *(built 2026-11-29, branch `appearance`)*

**What this is.** W4 and what grew from it: the hue design `~/.claude-scratch/pdfpane/hue/design.md` rev5.1 (five
revisions on 2026-11-28, each attacked; the attacks are `hue/atk-rule.md`, `atk3-rule.md`, `atk3-ui.md`, `atk5.md`),
built from its prototype (branch `hue-proto` dc6089e in `~/.claude-scratch/pdfpane/hue/clone`). The design is the spec;
where this branch differs from the prototype it says so below.

**The bug it started from (class 1 for figures: a lying page).** On master, `invert` on with `invert_style: "scheme"`
on a LIGHT scheme ran the tint downhill after a luminance flip, so every hue came out complemented: verify.pdf p16's
yellow highlight (255,229,0) as (179,201,253) on Breakers (155-170 degrees), links olive, photographs negative
(polarity -1.000), on 1.23.10 and 1.28.5 alike (design rev1 section 1).

**His decisions** (all 2026-11-28, from the design's revision notes):
- a dark slide on a light scheme is lightened onto the paper (rev2, 1);
- ONE setting for "the appearance of the page", `page_appearance`; `invert` and `invert_style` go, with no
  migration (rev2, 2); a choice applies to every PDF tab, as Preferences' `color_scheme` does to every view;
- the palette's toggle becomes a selector like *UI: Select Color Scheme* (rev2, 3); a key-binding command stays,
  with no palette row (rev2, 3b);
- the marks' bands on a tinted light page are their own batch (rev2, 4; still open, design Q4);
- five values: original / scheme (strict) / readable (his name) / invert / auto, auto being readable on a dark scheme
  and original on a light one (rev4);
- the key-binding command has no memory: a value, a cycle, or with no argument original <-> scheme (rev4);
- the side is read on a fixed 400 px raster (rev4; the grid jitter added to it was the coordinator's call);
- "readable" judges the contrast only where the page's text is, with no white-paper exemption (rev5, his Q1);
- and his standing rule: no timers (the preview has none; test_wiring's TestNoNewTimers).

**The rule** (design section 2; `renderer._TINT_JS`, `renderer.resolve_appearance`):
- the tint runs uphill, from the darker of ink and paper to the lighter (`light_paper`: luma(paper) > luma(ink),
  Rec. 709, a tie is dark), decided in Python;
- the side is read on a second render at a fixed 400 px under the same pixel bound (the same pixmap when the page
  is drawn at 400), on a 24 x 32 grid of the page jittered by a fixed R2 sequence, in 16 bands of luma; only a
  landslide (the modal band holds 55 % of the grid) is flipped, with `invertLuminance`;
- **scheme**: a landslide whose tone is off the paper's side is flipped, so the dominant tone lands on the paper;
- **readable** starts from scheme's side and takes the other only when the page's text reads below 4.5:1 there and
  at least 1.2 times better on the other side. The text is `toStructuredText().walk()` of the page's display list,
  inside the render: a run is one line's characters of one colour; its paper is the mode of five points in each
  sampled character's quad on the verdict raster; a run counts when a pixel there moved a quarter of the way to its
  ink (the five points, then the quad's box); the walk stops at 1500 characters and samples at most 200 by one
  stride; a page needs 20 characters that show, or it keeps scheme's side; each side is the median over runs
  weighted by characters; a throw while reading the text keeps scheme's side;
- the page is interpreted once, into a display list that the picture, the verdict raster and the text all read;
- invert is `mutool draw -I`; original is the plain render; on Poppler every value draws the original and the tab's
  line says why ("scheme colours need MuPDF", "inverting needs MuPDF");
- the tint tuple carries `"readable"` for readable, so it is part of a raster's identity.

**The UI** (design sections 3-6): *PdfPane: Select Page Appearance* (`pdf_pane_select_appearance`): five rows with
details, the current one marked; a preview at the highlight, a module variable (never the setting), drawn on the tabs
in sight only with their pages kept up until the new look lands (`invalidate(stretch=True)`); Escape restores, in
sight only, and writes nothing; Enter saves (`save_settings_safely`) and redraws the tabs in sight; every other tab
takes the choice at its activation. A preview also ends at a hand edit that moves the setting and when a view that is
not a widget takes the focus (`focus_left_the_list`, the first call of `on_activated`), but not between Enter's
`confirm()` and its `run()` (live L10). `pdf_pane_page_appearance`: `{"appearance": v}`, `{"cycle": [...]}` (the value
after the setting, or the list's first), no argument original <-> scheme (any other value -> original); a bad
argument changes nothing and says why. Nothing is saved over a User file that does not parse or is not UTF-8 (read
as utf-8-sig); the save's outcome is the LAST part of the bar's one line, the auto-open offer's too. The synctex
answer is dropped only when `synctex` or `synctex_path` moves (every appearance write runs the settings callback).
`Example.sublime-keymap` has `i`, `shift+i` (readable) and `alt+i` (a cycle), commented out.

**Calls made on his behalf** (design section 9; overrule any): C21 the 1.2 margin; C22 the text read inside the
render, not from the search index (which has no colour, and would flip a page late); C23 a run, its paper, the
median weighted by characters; C28 "shows" at a quarter of the way; C29 the walk's 1500 and the sample's 200; C30
the 20 characters; C31 the display list, for scheme too (scheme's bytes change on 8 of 1674 corpus renders, by 1
level on 16 samples); C32 the memory row's 48 MB; C24 the flip modelled in arithmetic; C25 no preview end between
confirm and run; C26 Escape and a choice redraw only the tabs in sight; C27 no argument: any value but original goes
to original. From rev3: the setting global, the preview not a setting, no preview timer, stretch for an appearance
change, the safe save for the auto-open offer too. **This branch's own** (the build's, listed for him):
- the settings callback (`_settings_changed`) restyles the tabs in sight only. The prototype kept `restyle_all()`
  there, so a choice -- whose `set()` runs that callback inside it in Sublime (measured for Preferences' and a tab's
  own callbacks; for PdfPane's own settings object inferred, the same API) -- still redrew every PDF tab, against
  the design's "the other tabs re-resolve at their activation" (UI A6). The fake's `add_on_change` is a no-op, which
  is why the prototype's rows could not see it; appearance_probe's new P arm runs the callback inside the set;
- the old keys' console line names all five values (the prototype's left out "readable");
- the cost said truly: the settings and README said "20-50 % more render time" for scheme; measured
  (`hue/runs3/cost51.txt`) it is +15 % to +112 % over a plain render, the most at small widths, so they say
  "15-110 % longer ..., the most at small widths"; the `_TINT_JS` header gains the cost paragraph section 7 asks for;
- the clone inventory's six rows of the removed `_initial_invert`, `_refresh_auto_invert` and `set_invert` are gone;
- the key-binding command's docstring no longer says "PENDING his yes": the rev4 revision note records his decision
  of its shape (no memory). The design's section 5 heading and Q2 still say pending; **his to confirm**.

**Declared** (design section 2.6, his severity rule; one line each): the build review's F3 (`~/.claude-scratch/pdfpane/appearance/review.md`) -- under readable a page kept light on a dark scheme first shows the scheme's dark placeholder, then lands white (master's invert + scheme flashed the same way; a placeholder per page from the side it last landed on would cure it); F4 widened (scheme places a mid-tone or
saturated page by its background alone; readable keeps it on the side that reads); text that is not text (outlines,
words inside an image) and a page whose real text is under 20 characters follow scheme; MuPDF's reported colour is
not always the drawn one (Type3 glyphs that paint their own colour, pattern or shading fills, opacity 0.35): such
text is judged in the reported colour; CMYK documents land differently on the two mutools in 19 of 120 readable cells
(RGB pages agree on 1080 of 1080); the reader's own highlights can move a page (they become a run's paper); on a
scheme whose ink is brighter than its paper in one channel that channel cannot keep its colours; on a strongly
coloured paper (Solarized Dark) dark figure colours are pulled toward it (T1); a mostly-dark photograph is a
landslide and is flipped like a dark slide. From the UI: two selectors open in two windows, the last highlight wins
(rev3 F6); a click on the side bar, ctrl+` and ctrl+f leave a preview in force until the next activation or Escape
(L9, D1); with a broken User file "holds until Sublime restarts" also ends when he fixes and saves it (D3, [I]);
holding the key writes the User file once per repeat (D4; L11: 200 writes, the file right).

**Cost and memory** (design section 2.4, measured): readable adds 10-20 ms a page on text on both mutools; on a page
of a million characters its extra is MuPDF's own stext (104 against 32 MB on 1.23.10, +0.15 s; +3.2 s on 1.28.5,
where scheme itself takes 16 s); the 3 M-character page draws in neither appearance on 1.28.5 (both time out). A JS
device that stops mid-page would bound the stext too; 1.23.10's `mutool run` has no `Device` constructor.

**Rows** (red on b8e570f: every new row of test_renderer's five classes, test_tint_polarity's light class, the
appearance probe and the probes changed to set an appearance through the setting, on the rows commit 1b98942:
1.23.10 26 of 50 red, 1.28.5 25 of 48; test_wiring 3; all ten changed probes exit 1. Green on b8e570f's code, and
kept as guards: the two landing rows of `TestRenderTintedLight`, the near-threshold photograph and the ruled page of
`TestOneVerdictAtEveryWidth` (the old rule happened to read them alike; their plants are R2 and R3 below), the two
side rows of `TestPhotographicPolarityLight`, and test_imports):
- tests/test_renderer.py: `TestRenderTintedLight` (5), `TestAppearanceValues` (9), `TestSchemeAndReadable` (2),
  `TestReadableLeavesTextPagesAlone` (8, each "keeps scheme's bytes" row with a twin that must switch),
  `TestOneVerdictAtEveryWidth` (3); tests/test_tint_polarity.py's `predicted_flip` models the jittered grid, and
  `TestPhotographicPolarityLight` runs the photographs on Breakers; tests/test_imports.py imports every core module
  under the fake Sublime (a `V.AUTO` once failed only in the editor);
- `tools/harness/appearance_probe.py`: arms V, S, K, B, P, F, O, A (105 checks; the prototype's 101, plus the five values named and the in-set row's three); `appearance_fixture.py` and
  `scheme_fixture.appear` set an appearance through the setting for export, render_fail, scheme, scheme_follow,
  sheet, status, trusted and ui probes; `invert_auto_probe.py` is retired, its rows in arm A;
- test_wiring: the new module state (`_previewed`, `_confirmed`, `_seen_choice`, `_said_appearance`,
  `_said_old_keys`, `APPEARANCE_ROWS`, `_synctex_seen`), the two appearance routes, the synctex sentences.

**Reverts** (each alone on a3d0e21, every file fresh per plant, pycache purged, `PYTHONDONTWRITEBYTECODE=1`; the
tool and its output are `~/.claude-scratch/pdfpane/appearance/tools/plants.py` and `runs/plants/`). The rule's,
on the render rows, the same rows red on 1.23.10 and 1.28.5 except that the memory row runs on 1.23.10 only:
- R1 the band on the green channel: scheme on the paper's side; R2 the verdict on the reading raster: the
  near-threshold photograph; R3 no jitter: the ruled page; R4 a downhill tint: 13 (every hue row, light polarity,
  both side rows); R5 the old flip: 10; R6 never flip on light paper: 5; R7 `light_paper` always true: 11; R8 auto by
  mean < 110: the constructed schemes; R9 readable never switches: 4 (readable's side, and the twins of the
  invisible, page-number and bold rows); R10 no 1.2 margin: a small gain; R11a weights by glyph area: a small gain;
  R11b invisible text judged: text that does not show, and the memory row (2 on 1.23.10, 1 on 1.28.5); R11c a
  no-text page judged by its grid: a page with no text; R14 no 20-character minimum: a page number alone; R15 the
  five points only: bold display text; R16 no walk bound: the walk is bounded, and the memory row (2 / 1); R17 each
  run's first character always picked: the walk is bounded; R12 the bar at 3.0: readable's side; R13 auto = scheme:
  2 (the values, the constructed schemes).
- The UI's, on appearance_probe and test_imports (each turns only its own rows red): A1 a preview through the
  setting (6), A3 Escape restores nothing (4), A4 auto always readable (11), A7 a choice writes nothing (5), A8 the
  backend ignored (6), A9 the old keys read (1), A10 restyle ignores the appearance (7), B1 a preview redraws every
  tab (3, the new in-set row among them), B2 no stretch (5), B3 the focus loss ignored (1), B4 a hand edit keeps the
  preview (1), B6 a bad argument silent (1), B7 no retired gate (2), B8 a save without the parse check (4), B9 the
  old keys silent (2), C1 a choice redraws every tab (2), C2 unsaved not on the bar (2), C3 auto judged on nothing
  (3), C4 confirm ignored (1), C5 the focus end not first in `on_activated` (1), C6 no argument toggles invert (1),
  C7 a cycle off by one (1), C8 a non-UTF-8 file raises (1); this branch's own: C9 the settings callback restyles
  every tab (1: the in-set row), C10 the old keys' line without "readable" (1); `V.AUTO` in pdfpane (rev2's bug):
  test_imports, and appearance_probe cannot import.
- Reading the text from the page instead of the list has no row: it changes only time (design section 2.4).

**Green twice:** the rows on a3d0e21 (`runs/green-1/`) and on the docs commit (`runs/green-2/`): 1.23.10 50 OK,
1.28.5 48 run, 47 OK and the memory row skipped, test_wiring OK, every changed probe exit 0, appearance_probe 105
checks PASS.

**Gate** on 7fe3fb0 (`~/.claude-scratch/pdfpane/fwd-clamp/bin/runall.sh`, MemoryMax=2000M, `PDFPANE_MUTOOL_WIN` set; logs
`~/.claude-scratch/pdfpane/fwd-clamp/blogs/appearance/`): suite exit 0, 2026 OK; probes 59, failing 0; savenet PASS,
0 NOT RUN; pycache left 0.

**What his eye still answers** (VERIFY section 21): the swap with no blink, the bar over a broken User file (L12),
and the five looks with readable's picks, with his Q5 (pictures p16 stays white on a dark scheme under readable).
**Q3 is moot:** he has no PdfPane key bindings of his own, so nothing of his named `pdf_pane_toggle_invert`.

**The review (2026-11-29, `~/.claude-scratch/pdfpane/appearance/review.md`): fix first, then fixed in the landing
docs commit.** Rows on both mutools, 16 plants of its own (rule a-i, UI U-a to U-g) each red on exactly its rows, hostile
cases (two windows, a clone, tabs opened mid-preview or after a choice, Poppler, renders/Find All/save/plugin reload
mid-preview, Copy ▸ Image/print/export in the page's own colours, the bands no worse than master) all hold; the
settings callback's in-sight premise checked. Its two blockers were false texts: the settings' 'a teal slide stays
dark-ish on a light scheme' (both teal slides lighten on Breakers, as the repo's own row pins) -> 'a dark slide whose
text reads better dark stays dark'; and '15-110 % longer' (+165 % at 300 px on 1.23.10) -> '15-170 %' in the settings,
README and the `_TINT_JS` header. Its F3 is declared above. Open for the dev rig: re-run L11 on this code (a peak of 1
mutool expected, against 3 on the prototype); VERIFY §21 for his eye.

## Declared 2026-11-27 (triage)  *(docs and comments only, branch `declare`)*

**What this is.** The class-3 findings of the 2026-11-27 triage of the deferred items
(`~/.claude-scratch/pdfpane/triage-1127/newest.md` and `older.md`, written against 9bb4f30), declared in one line
each as the severity rule says: a rare UX-only coincidence gets one line and no design round. Each was re-read on
96d4f2e before it went in. The lines whose subject has a section went there:
- *R2-1, a save that runs out of time* (in *Where 2026-09-23 left it*): X-W1-TIMEOUT (002 S1), X-EDIT-GROWTH (005),
  X-R21-KILLABLE (093).
- *Tool paths: a path inside WSL on Windows*: X-TP-NOWSL, X-TP-SD1, X-TP-REPORT2, X-TP-EXECVPE, X-TP-SPACE (055).
- *Print: the pages, the way Sublime prints*: X-PRINT-FRONT (D8).
- *Every view a full view (C6b)*: X-PROMPT-MODE (096), X-CLONE-FAR-INDEX, X-CLONE-THIRD, X-CLONE-NOANCHOR (097).
- *Stage 1b, batch 1*: X-REPLACE-INPUTS (D10), with the VERIFY box it takes out and the alt+f3 box it narrows.

**Every other line of the triage's list, and where it went** (the review of this branch, 2026-11-28,
`~/.claude-scratch/pdfpane/declare/review.md`, took four out of the declarations):
- **Fixed (branch `w1-tmpfull`, 2026-11-28):** X-W1-TMPFULL, both halves (002 S3: class 1 by the letter -- the first
  a false "found it unwritable" where savenet has a true "noroom" line, the second a cut report line read as another
  program's write; see R2-1, *X-W1-TMPFULL ... FIXED*).
- **Not declared -- its own item:** X-BAR-SYNTAX (031: class 2 by commonness, the syntax-layer lever unmeasured) and
  X-FINDALL-NOTARGET (073: a code question), each below.
- **095, Copy ▸ Image's S1-S4 leftovers** (`~/.claude-scratch/pdfpane/copy-image/review/s1-s4.md`): F6 is fixed
  (d589e00: `pictures.ScanQueue.release`, "a job of an earlier doc_gen releases nothing of this one's"). F5 (a cancelled
  solo job back in the batch pool, moot under C38), the first-open race (one wasted scan start) and rows 4.9's and
  4.13's two guards each green alone: **not declared: unverified** on 96d4f2e, where the scan is d589e00's rewrite.
- **096's other two:** the mode's ~25 ms status line -- **not declared: unverified** (no source found for the
  number); the keyboard leaving the prompt for the clone 4.3 s after alt+r, 1 of 13 runs, not known to be PdfPane's
  (`native-open/rig/README.txt`, "OBSERVATION, not repeated") -- **not declared: unverified**.
- **097's first two:** the "stayed inside the selection" flash before a first search's landing and the find line
  shown twice -- very likely closed by code (the typed-landing fix 9edd943; the one-owner rule 9665ba4), the rig
  check never run: **not declared: unverified**, the rig check owed.

**Declared (class 3, one line each).**
- **X-RELABEL-HOLD** (037): with a Find All results tab of ~10 k rows open (here "e" over 336 pages), a rebuild's
  reload holds the UI once at its landing, 577-614 ms: the tab's freeze 520-548 ms on 4215 (560 on 4213),
  `TabList._relabel` 292-304 ms of it; the page-label underline's `_labels_from_text` (64-66 ms) and
  `_erase_labels` (30-34 ms), new since 0413c6b, are most of its growth from ~0.4 s. Measured on 903d550 with a
  per-call wrap on every matches and viewer function, so the absolute ms run somewhat high; `_relabel` and the
  freeze's call of it are unchanged since (`~/.claude-scratch/pdfpane/f6/README.txt`, side finding S1). A profile of
  `_relabel` may make it cheap; not done.
- **X-CLOSED-LOAD** (071): closing a tab while its PDF loads hands the load to its clone, if there is one, and the
  load runs on to `_loaded` about 15 s after both views are gone: wasted work, nothing shown (the rig on 0278fbb,
  3 of 3 runs that closed so, `~/.claude-scratch/pdfpane/find-all/rig/README.txt` "Batch 1 build2b (0278fbb)";
  not re-checked on master).
- **X-LINK-DOUBLE** (083): a double-click on a phantom `<a>` fires `on_navigate` twice (the Find All rig's UI
  questions, 2026-11-15, 4215: `~/.claude-scratch/pdfpane/find-all/rig/README.txt` "The UI attack's rig
  questions"), and PdfPane has no double-click handling, so a double-click on a page link would follow it twice;
  inferred, never reproduced on a page link, whose href is `subl:pdf_pane_page_click`. The second press is
  Sublime's dispatch of his second click: no guard.
- **X-HEIR-RENAME** (085): a rename that lands on disk before a Split View heir's geometry read, before PdfPane
  hears of it, makes the heir's open fail with "could not open <old name>" (reproduced on 96d4f2e, 2 of 2:
  `~/.claude-scratch/pdfpane/declare/probe/r7_08b.py`, review 7's r7_08 with the rename moved ahead of
  `follow_rename`; log `r7_08b.out`). A narrow window: a rename during a hand-over's load. The tab and its marks
  are kept (`_kept`); Reload opens it under the new name after a Sublime rename, or says it is not there after an
  outside one, as any tab does (the review's `~/.claude-scratch/pdfpane/declare/rv-probe/arm.out`).
- **X-RCLICK-RECOMPILE** (090): a right click within ~150 ms of a recompile's paint resolved on another page on the
  rig (copy-image-2 at a417901, J8: 2 of 10 on 4215, 5 of 10 on 4213; `~/.claude-scratch/pdfpane/copy-image/rig/README.txt`
  "Copy Image jobs on a417901"). The cause, the reload rewriting the buffer, is the measurer's inference; `_reloaded`
  rewrites it only when the page count changes or the buffer is not PdfPane's (as at a417901). Never reproduced on
  master.
- **X-REVERT-LOADING** (101), **dormant since F1:** whether `view.is_loading()` reads True during Sublime's Revert is
  unmeasured; `read_landed` gates on it, so if it does not, a mark made in that gap could land on a tab reading
  clean. On 96d4f2e it is not reached: `read_landed` runs only while `_reading` holds a read-back, and `read_back`
  starts none while the buffer's `reload_file_on_change` is False, which `y_everywhere` sets on every PdfPane
  buffer. Kept, not dropped, because `read_back` reads the buffer's actual value: a buffer someone set back to
  true gets the read-back, and the question, again. One rig question then.

**Not declared -- its own item.**
- **X-BAR-SYNTAX** (031; class 2 by commonness, the triage's own rating): Sublime's bar keeps the syntax ("PdfPane
  Pages") and "Tab Size: 4" on every PDF tab: PdfPane's per-view `show_syntax: False` and `show_indentation: False`
  read back False and hide nothing (4215 and 4213); only the global keys hide them, and those are his
  (`~/.claude-scratch/pdfpane/counter/README.txt`, SIDE FINDING; VIEW_SETTINGS' comment corrected). Open: the same
  two keys in PdfPane's own syntax layer, `PdfPane Pages.sublime-settings` -- a Sublime lever, not a guard,
  unmeasured (one rig job). If that layer works it is a one-file fix; if not, it is class 2, Sublime's own.
- **X-FINDALL-NOTARGET** (073): Find All on a loaded tab whose window has no find target (`findui.target_of` None:
  the tab activated before its Viewer existed) lists nothing, and the bar shows the tab's page line (`_find_all`'s
  `say_not_ready`). A code question, not a declaration: Find, Find Next and `_find_first` call
  `findui.note_active(view)` first and `_find_all` does not, so that one line would close the state on every route,
  palette included. Whether a real route reaches it is unmeasured (the batch 1 review).

## A kept tab says no "ctrl+s"; a retired generation writes no sync line  *(built 2026-11-27, branch `kept-line`)*

**The findings (the plugin-reload review, `~/.claude-scratch/pdfpane/f5-reload/review.md`, F3 and F1; master too).**
- **F3, class 1 short-lived (a lying line), no reload needed.** ctrl+w (or a close with no hook), the clone inherits
  Remove's "ctrl+s to do it" or the highlight's "ctrl+s to keep it" (`take_sync_lines`), and its load fails: `_kept`
  keeps it with no Viewer. The kept line says "is not open in this tab -- your 1 mark is kept in it", ctrl+s writes
  nothing, and the sync line stood beside it until the old expiry (the review's 9958, 9959). **Another kept route,
  class 1 permanent:** the PDF gone at the close, the heir gets no Viewer at all (attach's missing branch: no `_kept`,
  no `_sync_heir`, its place taken from the old Viewer), and the line stood for good beside "is not there right now".
- **F1, class 3.** A plugin reload nested inside "Open this link?", answered Cancel: the old Viewer said "link not
  opened" after shutdown's erase, and its expiry, a retired timer, never ran (9956).

**The fix.**
- `kept_lines_gone(view, closed)`, at `_kept` and at attach's missing branch: with no Viewer behind the tab no
  "ctrl+s" line on its buffer is true, so the sync line goes from every view of the buffer, the kept line stays.
  The erase is `sync_erase_all`'s, factored out as `_erase_sync_lines`: Copy ▸ Image's held line stays, its job's
  late call takes it down. `closed`, the heir's Viewer the keep closed, steps its `sync_status_gen`, so a clear the old
  Viewer passes on through it (its expiry, a held read's dropped answer) never matches again. That is the
  generation gate: a newer line -- the next Viewer's, after a Reload on the kept tab -- stays. This also closes the
  f1-handover review's declared F2 (its row 9807, both arms red on 88554a9, green here). Its declared F1 (9802, the
  second clone's newer line, through the old Viewer's own orphan clear) and F3 (9808) are unchanged.
- `_set_sync_status` writes nothing while `sublime.retired` (`host.retired`, set by `shutdown`): the old generation's
  code after a modal with a reload nested in it says no sync line, as its timers, deliveries and panel answers
  already say none (host.py).
- Nothing else changes. F2 (Discard's box after a nested reload) is its own item.

**Rows** (`savenet_probe.py`; all 16 arms red on 88554a9):
- 1594, routes ctrl+w and "hookless" (the heir adopted at its activation) x six cases, 12 arms:
  - "remove", "highlight": the line is gone at the keep and past the old expiry; the kept line stays; ctrl+s writes
    nothing and says no "ctrl+s".
  - "a second clone": the other clone's line goes too.
  - "the file gone": the same with the PDF deleted before the close (red on 88554a9 past the expiry: for good).
  - "a newer line": after the keep, Reload opens the tab again and its Viewer says a line before the old expiry. It
    stays past the old expiry and goes at its own.
  - "a held read, a newer line": the same with Copy ▸ Page's held "reading page 1..." and its read held across the
    keep. The held line goes at the keep, and the dropped answer leaves the newer line.
- 1595, the four reload routes (vouched and off/on, "314" and "33"): the link box answered Cancel with a plugin
  reload inside it. The key is empty right after and past the expiry.
- 1593's "a kept heir" (4 arms) now expects the line said before the close, gone at the keep, and gone across the
  reload. So it no longer tells shutdown's erase: with that erase off, 1593 is 52 red, not 56.
- **The review's fix round** (2026-11-27, `~/.claude-scratch/pdfpane/kept-line/review.md`: land, three class-3
  findings, fixed forward). F1: `sync_erase_all`'s docstring named a kept heir's line as its no-Viewer case; it now
  names a closed Viewer's late line. F2 and F3, coverage:
  - 1596 (the review's 9976; the four reload routes): with 1593's arm changed, no row told the erase's breadth. 4213's
    ctrl+w (the closed view still valid), the heir's load fails, and a second, unkeyed clone is still a place of the
    closed old Viewer, which writes a line late (planted, the f1-handover review's F3 shape). The clone, with no
    Viewer and no keys, shows it; the reload takes it down. Green on 88554a9.
  - copy_image_probe 10.12: Copy ▸ Image's write held past its check, ctrl+w, the heir's load fails. The keep leaves
    the held line on the heir, and the job's late call takes it down after the write. Green on 88554a9.

**Reverts** (each alone on 3ef431a, rows 1594 and 1595, pycache purged, `PYTHONDONTWRITEBYTECODE=1`):
- the `sublime.retired` guard off: 1595's 4 red, nothing else;
- no `kept_lines_gone` at `_kept`: 1594's 10 arms but "the file gone" red;
- none at attach's missing branch: "the file gone" red (2);
- no generation step: the two "a newer line" cases red (4);
- the erase on the kept view only, not its buffer's: "a second clone" red (2);
- the fix round's (on ab93eea plus its rows; savenet 1593-1596 and the whole copy_image_probe): shutdown's erase on
  the live Viewers' places only, before they close: 1596 red (4), and copy_image 10.11 (that mutation erases the
  copy's held line too); the keep erases Copy ▸ Image's held line too (shutdown unchanged): 10.12 alone red.

## A sync line goes with the generation that said it: the plugin reload  *(built 2026-11-27, branch `f5-reload`)*

**The finding (the hand-over review's F5, `~/.claude-scratch/pdfpane/f1-handover/review.md`, its rows 9804 and 9809 in
`rv/hostile-rows.patch`; master 21093ab the same). Class 1, permanent.** A plugin reload by a real route (Sublime's
reload of an unchanged boot.py, or PdfPane off and on) retires the generation (`host.retired`): no expiry, read
answer or save-line take-down of it runs again, and the next generation's Viewers start at generation 0 with none of
its stamps. So a sync line standing at the reload stood for good: Remove's "ctrl+s to do it" past its expiry and past
the ctrl+s that wrote its op, the highlight's "ctrl+s to keep it", "reloading", the held "reading..." lines, with or
without a hand-over before. The bar-line review's plugin-reload sequences used the manual `plugin_reloaded` helper,
which closes the Viewer but retires nothing, so the old timers still ran there.

**The fix: a stopping generation takes its sync lines down.** `shutdown`, after the Viewers close, calls
`sync_erase_all`: `pdfpane_sync` is erased on every view of every window, whichever Viewer said it, or none (a kept
heir's, whose Viewer `_kept` closed). This is what `forward_erase_all` already does for the forward lines on the .tex,
for the same reason. One line is left: Copy ▸ Image's held "copying the image...", whose job runs on past the reload
and whose late call takes it down (`_copy_ui`, review 10's F5; copy_image_probe 10.11 holds it up across the reload).
No generation gate is needed. Shutdown runs before the next generation loads (boot.py's
`plugin_unloaded`, then the new `plugin_loaded`, in both unload orders), or at a start that raised, on that start's
own lines. Timers, worker deliveries and async work of the stopped generation write nothing after it, so every line
it erases is its own, and a newer line is the next generation's, written later -- with one exception the review found:
code that goes on after one of our modals returns, when a plugin reload was nested inside that modal (V9-4), still
runs in the old generation (below, F1 and F2). It writes no sync line since `_set_sync_status`'s retired guard (F1,
"A kept tab says no "ctrl+s"", above). Nothing else changes.

**Erase, not carry (my call, 2026-11-27).** The erase also takes down a line that is still true: "ctrl+s to do it" or
"ctrl+s to keep it" for an op that crosses the reload in the pending mirror, up to 6 s before its expiry. The new
Viewer does not say it again. Carrying it was weighed and not built:
- A carry needs a new carry field (a `HANDOFF_FORMAT` bump), the line's remaining time on a clock the timers share, and
  a re-say on the views it stood on once `_load_pending` names its op (as `take_sync_lines` does at a hand-over).
  Leaving the line on the view for the new Viewer to adopt instead is worse: it stands for good whenever no Viewer
  adopts it (a kept tab, a start that raised, PdfPane left off).
- What erasing costs: a transient line at most 6 s old, only when a plugin reload lands within 6 s of a Remove or a
  highlight. Nothing false is said: the op is still pending, the tab still dirty, and ctrl+s still writes it.
- **Declared (class 3, the severity rule: a rare UX-only coincidence):** after a plugin reload, a still-true "ctrl+s to
  do it" / "ctrl+s to keep it" goes at the reload instead of at its expiry.

**Rows** (`savenet_probe.py` 1593, through `reloads.py`'s routes: vouched and off/on, each in the "314" and "33" unload
orders, x 15 cases, 60 arms):
- Red on master (56 arms):
  - Remove's line with the expiry, ctrl+s, ctrl+z and Discard after the reload; the highlight's with ctrl+s;
  - "a clone": the line on the tab and its clone;
  - "after a hand-over": ctrl+w, the clone inherits, then the reload, with the expiry and with ctrl+s;
  - "a kept heir": ctrl+w, the clone's load fails (`_kept`, no Viewer holds it), then the reload;
  - "reloading": its read held across the reload;
  - the four held lines (Highlight, Copy ▸ Word, Copy ▸ Page, inverse search), each read held across the reload.
  In each, the key is empty right after the reload and stays empty past the expiry or the answer. The op is pending on
  the new Viewer and the tab dirty, ctrl+s writes it, and ctrl+z and Discard take it off.
- Green on master (4 arms): "a newer line", the new Viewer's own line written 1 s after the reload, stays past the old
  line's expiry and goes at its own.
- The review's 9804 (x2) is green on the build. 9809's real route reads '' right after the reload, as its manual helper
  does.

**Reverts** (each alone, pycache purged, `PYTHONDONTWRITEBYTECODE=1`):
- shutdown's erase off: row 1593's 56 red (on c933ab5);
- the erase on the Viewers' live places only (before they close): "a kept heir" red (4; on c933ab5). Since the
  keep takes the kept heir's line down ("A kept tab says no "ctrl+s"", above), row 1596 tells it (4 red);
- Copy ▸ Image's held line erased too: copy_image_probe's 10.11 plant red (the first gate run of c27158b found it; the
  exemption came after).

**The review (2026-11-27, `~/.claude-scratch/pdfpane/f5-reload/review.md`, hostile rows 9951-9959): land.** Rows
1588-1593 626 PASS; its rows 9951 (two windows), 9953 (a forward line), 9954 (a search in flight), 9955 (the old
generation's late timers) green on the build, red on master; every savenet row that reloads (24) and the forward_line,
boot, exit, copy_image, tab, reopen and listing probes give the same verdicts on build and master. Calls (a)-(c)
agreed. Three findings, all on master too, none from this branch:
- **F1 (class 3):** a reload nested in the 'Open this link?' box, answered Cancel, lets the old Viewer write
  'link not opened' after the erase, and it never goes (9956). The claim above is narrowed. Fixed since:
  `_set_sync_status` writes nothing while `sublime.retired` (row 1595; "A kept tab says no "ctrl+s"", above).
- **F2 (class 1 by the rule, its own item):** a reload nested in Discard's box, answered Discard (9957): the old
  generation says 'discarded 1 unsaved mark -- ctrl+z puts it back' and sets the tab scratch while the new Viewer still
  holds the op. To be reproduced in a live Sublime first (can a plugin reload run inside our modal there?).
- **F3 (class 1 short-lived):** after ctrl+w, a clone whose load fails keeps the mark ('is not open in this tab --
  your 1 mark is kept in it') while the old 'ctrl+s to do it' stands beside it until the old expiry, though ctrl+s
  there writes nothing (9958, 9959; no reload needed). Fixed since, with the heir whose file is gone (for good there):
  `kept_lines_gone` (row 1594; "A kept tab says no "ctrl+s"", above).

## A held line goes when its dropped answer would have ended it: the hand-over's "reading..." lines  *(built 2026-11-27, branch `f1-handover`)*

**The finding (the coordinator, 2026-11-27: F1's criterion 1 covers them). Class 1, permanent.** A held sync line --
"looking for the word..." (Highlight), "reading the text..." (Copy ▸ Word), "reading page N..." (Copy ▸ Page),
"looking up the source..." (inverse search) -- has no expiry. Only its read's answer ends it, by the line that
answer says. If the tab closes while the read runs and its clone inherits, the answer comes to the Viewer that let
go. That Viewer's `_post` drops it: its `doc_gen` moved at `close` (4213's ctrl+w, whose closed view still answers
is_valid()), or its view is gone (a hookless close; the model's ctrl+w). The line then stood on the heir for good.
Row 1592 reproduces all four on every route and records that the answer was posted and never ran. The copy's held
line has its own take-down (U2) and is not one of these.

**A second hole in the previous section, found by the same rows.** An orphan (a tab closed without a hook, its view
gone, its Viewer still open until the heir is adopted) cleared nothing: `clear_sync_status` asked its own view's
is_valid(). So an expiry or a dropped answer that reached the orphan before the adoption was lost, and the heir took
the line on for good. That is Remove's "ctrl+s to do it" too, if the poll or activation adopts after the 6 s.

**The fix.**
- `_post(..., dropped=None)`: when it drops an answer (the view gone, or the document moved on with no `on_stale`),
  it calls `dropped`.
- The four writers pass `_held_line_dropped()`: a clear gated by the held line's own generation. That clear goes on to
  the heir through the hand-over's pass-on (`clear_sync_status`), and a newer line stays. `_run_inverse` takes it as an
  argument for its four posts.
- `clear_sync_status` erases on the Viewer's live clone places even when its own view is invalid, and on the tab's
  place only while that view is valid.
- Nothing else changes. An answer that is not dropped is handled as before. A held line on a tab with no hand-over is
  emptied by `_drop_text` at a reload first, so its dropped clear no longer matches and does nothing.

**Rows** (`savenet_probe.py` 1592; the held read is held at the backend's `stext`/`text`, inverse search with SyncTeX
taken as usable and its tool's run held). 24 arms:
- each held line x the three hand-over routes (ctrl+w, hookless, a save's pre);
- each held line with the answer coming to the orphan before the adoption;
- each held line with ctrl+w's closed view still valid, as 4213's is (the `doc_gen` gate);
- in all of these the line stands while the read runs and goes at the dropped answer: 20 arms, red on master;
- "hookless, adopted after the expiry": Remove's line on the clone is gone when the clone is adopted after
  `SYNC_STATUS_MS`. Red on master and on 40da998;
- "a newer line" (the heir's line written after the hand-over) stays at the dropped answer: 3 arms, green on master.

**Reverts** (each alone on 6fdbe1a, rows 1591 and 1592, pycache purged, `PYTHONDONTWRITEBYTECODE=1`; 1591 green in
all):
- the dropped clear does nothing: the 20 held arms red;
- it clears whatever line is current instead of the held line's generation: "a newer line" red (3);
- no drop at the view's gate: 16 red (all but "its view still valid");
- no drop at the `doc_gen` gate: "its view still valid" red (4);
- the orphan's clear gated on its own view again: "answered before the adoption" (4) and "adopted after the
  expiry" red;
- each writer's own drop off (Highlight, Copy ▸ Word, Copy ▸ Page, inverse search): that line's 5 arms red.

## A sync line goes on with the view that inherits it: the hand-over's "ctrl+s to do it", its expiry, "reloading"  *(built 2026-11-27, branch `f1-handover`)*

**The finding (the bar-line review's F1, `~/.claude-scratch/pdfpane/b1-lines/review.md`, row 9007; master e27422c and
9bb4f30 the same). Class 1, permanent.** A tab with a Split View clone closes and the clone inherits (ctrl+w's
hand-over, or an adoption after a close with no hook). The clone's sync line from before the close -- Remove's "ctrl+s
to do it", the highlight's "ctrl+s to keep it", "reloading", any act's line -- never went: not at its 6 s expiry, not
at the save that wrote its op (still there at +7 s), not at ctrl+z or Discard, not at the reload's answer. The expiry
timer and the stamps (`mark_line_gen`, `save_line_gen`/`save_line_mark`, `reload_line_gen`) belong to the Viewer that
let go. Its clears reach only its own places, and the heir's place was taken out of it (`taken_place`). The heir's new
Viewer starts at generation 0 and holds no stamp.

**The rule: the heir's Viewer carries the line on. It is not erased** (criterion 2). A line that is still true at the
hand-over stays true after it: "ctrl+s to do it" for an op still pending is the case that matters, and erasing it would
take it down early. So the hand-over carries the old Viewer's line state over, and the line ends as it would have on a
tab with no hand-over:
- `finish_hand_over` is the one junction of every route by which a clone inherits: the close's `on_pre_close`
  (ctrl+w), `adopt` at an event (`adopt_survivor`: on_activated, a first text command), at the orphan's poll
  (`_hand_on`), and at a save's pre (`attach_now=False`, attached at the post by `_attach_adopted`). There, after
  `tab_place.take(place)`, `take_sync_lines(place.viewer)`: `place` is the heir's own place in the Viewer that let go.
  Without one, that Viewer never wrote a line on the heir, so there is nothing to carry.
- `take_sync_lines(old)`: the heir's Viewer continues `old`'s `sync_status_gen` and takes `save_line_gen`. Every
  stamp then compares across the hand-over, so a newer line is never cleared. `old._sync_heir` is set to the new
  Viewer. `save_line_mark` is found by identity in `old.pending`. Its index in the mirror the heir
  was handed (`_give_keys`: `old`'s list, in order) waits in `_save_line_at` until `_load_pending` restores that item
  and names the restored mark. `drop_false_save_line` then works unchanged: a save, ctrl+z or Discard that takes the
  op off the heir's list takes the line down. Remove's undo stamp `mark_line_gen` is not taken. The heir has no undo
  history from `old` (the mirror carries only the pending list), and undo's clear by that stamp takes a still-true
  line down (the review's F3). This happens only while the heir's Viewer
  has written no sync line of its own (generation 0): one it wrote is already on the heir in its own numbering, and
  continuing `old`'s generation would mix the two. No route writes one before the take today, and the row plants one.
- `clear_sync_status(gen)` of a Viewer with a `_sync_heir` passes the same gated clear on to it. That covers the old
  Viewer's 6 s expiry and its Reload's answer: the read runs on after the close, `_reloaded` is posted unguarded, and
  its clear of `reload_line_gen` is the answer that takes "reloading" down. The old Viewer's own clear of its own
  places then runs as before. `reload_line_gen` itself is not carried: only the old Viewer's answer clears it.
- Nothing else changes. The heir's Viewer writes its own lines as before. Held lines are the next section's.

**Rows** (`savenet_probe.py`). 1591, three routes ("ctrl+w", "hookless" adopted at its activation, "a save's pre") x
eleven cases, 33 arms:
- Remove's and the highlight's line with ctrl+s (the file written), ctrl+z and Discard: gone at once.
- "reloading" pressed in the clone, its read held across the hand-over: there while it reads, gone at the answer.
- "the expiry": there after the hand-over and the heir's load, gone past `SYNC_STATUS_MS` from its write.

These 24 arms are red on master. The other nine are green on master:
- "still true": Remove's line after the heir's load and a refused (read-only) ctrl+s, the removal still pending.
- "a newer line": the heir's line written 2 s later stays through a save of Remove's op and past the old line's
  expiry, and goes at its own.
- "the heir's own line": its Viewer says a line at its start (planted) 2 s after Remove's. It stays past Remove's
  expiry and goes at its own.

**Reverts** (each alone on 40da998, pycache purged, `PYTHONDONTWRITEBYTECODE=1`, row 1591; master e27422c with the
row: the 24 red, the 9 green):
- no `take_sync_lines` at `finish_hand_over`: the 24 red;
- the clear not passed on to the heir: "the expiry" and "reloading" red (6);
- passed on without the generation: "a newer line" red (3);
- the generation not continued: the 24 and "a newer line" red (27; the heir's numbering collides with the old
  stamps);
- the save line's stamp not taken, or its op not found in `_load_pending`: the 18 ctrl+s, ctrl+z and Discard arms
  red;
- taken over a line of the heir's own (no generation-0 test): "the heir's own line" red (3).

**A second clone beside the heir** is cleared by the old Viewer's own clears, which run after the pass-on -- since
65bbe85's orphan clear (erasing on the live clone places). Before it (40da998, and master e27422c) that was false for
ctrl+w: the review's row 9801 is red on master on all 7 arms, green on the build.

**The review (2026-11-27, `~/.claude-scratch/pdfpane/f1-handover/review.md`, hostile rows 9801-9809 in
`rv/hostile-rows.patch`): land.** Rows 1588-1592 325 PASS; 9 reverts red as named; two clones with the heir closing
too, a Reload on the heir with the old Reload's answer in flight, Copy on the heir right after the take, all true.
Declared (class 3, a TRUE line taken down early, nothing false said):
- **F1:** with two clones, after ctrl+w the old Viewer's expiry takes the heir's newer line off the second clone ~2 s
  early (9802; allowed by the orphan clear).
- **F2:** the heir's load fails (`_kept`), a Reload makes a new Viewer, and the old expiry or the old held read's
  dropped answer, passed on through the closed heir, erases the new Viewer's own line -- with a held read, until that
  read answers (9807). Fixed since: the keep steps the closed heir's generation (`kept_lines_gone`, row 1594's "a
  newer line" cases; "A kept tab says no "ctrl+s"", above).
- **F3:** `_set_sync_status` checks `view.is_valid()`, not `_closed`: on 4213 a line the closed old Viewer writes after
  the hand-over takes the heir's next generation and its passed-on expiry takes the heir's line early (9808 planted; a
  forward search's `on_stale` retry is a possible trigger, read only).
- **F5 was its own item (class 1, master too), built since:** after a plugin reload by the REAL route, a sync line
  never went -- Remove's 'ctrl+s to do it' stayed even after the ctrl+s that wrote its op (9804, 9809). The bar-line
  review's plugin-reload case below used the manual `plugin_reloaded` helper, which retires no generation. The fix is
  "A sync line goes with the generation that said it", above.

## Row 1527's flake: PdfPane's own /M dates tie under a clock step  *(built 2026-11-27, branch `t1527`)*

**The cause (class 3, test-only; diagnosis `~/.claude-scratch/pdfpane/flake-1527/README.txt`).** savenet row 1527's
arm "default, then an edit read back" failed in about 5% of runs. The VM's wall clock steps back ~1.2 s every ~32 s,
and /M has one-second steps. A step inside the add->t2 window put the U1-2 edit's /M (writeNote's `pdfDate(new
Date())`) in the add's second (`setModificationDate(new Date())`), across the row's `time.sleep(1.2)`, which is
monotonic. On that tie the held record IS the later edit's base: `_rebase_held` confirms it, ctrl+z queues the
removal, and the save removes PdfPane's own note. That is true and loses nothing (the "keep" arm's state). The arm's
expectation was false on a tie, and so was the undo-edit section's "under the default and claim ... stays refused for
the session" (now corrected there and in its Declared list).

**The fix (harness only).** `stamped_at` (savenet_probe.py, beside `made_with_text`) sets every date the flush script
stamps inside its block (the add's and writeNote's) to a fixed date, 2001-01-01 by default, as row 1541's fix did
(dbab278). The arm's add runs inside it, and the arm now checks that the dates differ. The new arm "in the add's
second, then an edit read back" stamps t2 with the add's own date and expects what the tie gives: the dates equal, t3
in the file, "will be removed", the removal alone queued, the note removed, no orphan. The row prints both dates.

**The sweep** (`~/.claude-scratch/pdfpane/t1527/sweep.md`, one line per site): the 39 `time.sleep(1.2)` sites
(`sleep(1.1` none, all in savenet_probe.py). For each: does its check need two PdfPane-script dates to differ? One does
(1527, pinned). For the other 38, the verdict rests on an author, a text, a flag, a lock or a fixture date, never on
the date moving. An instrument confirmed it: in a scratch copy, both of the flush script's stamps were frozen at one
date, so every pair of PdfPane-script dates ties. Under it, the 1.23.10 arms of every row with a site or a helper
that holds one (1521-1535, 1540-1546, 1550-1553, 1556, 1562, 1581-1588, 9203-9205, 9208-9210, 9302-9304; 9206 and
9207 hold none) gave 784 PASS and 1 FAIL, exactly 1527's arm. Its 28 1.28.5 arms (1562, 9203, 9204, 9208) were NOT
RUN there (no PDFPANE_MUTOOL_WIN); the review reran them frozen: 0 FAIL. mupdf stamps no /M of its own on these
paths (createAnnotation, the setters, update(): measured by the review, 1.23.10 and 1.28.5), so the instrument
covers every date that can tie.

**The review's fix round** (2026-11-27, `~/.claude-scratch/pdfpane/t1527/review.md`). F2: row 1540's "date" arms
needed their foreign /M off the add's; on a tie they tested no date move, and the identity revert (the panel's
`same_record` back) went falsely green on two of them. Both add paths now run in `stamped_at()`, and the arm checks
that the date moved. Under a frozen clock (every argument-less `new Date()` in the flush script at one date, scratch
only), the row is green and the revert is red on all three date arms. F5: 1527's "an equal twin" saves its two adds
in `stamped_at()`, since its `equal` needs one second for both. F6: print_probe's T19 and W-7 upper bounds use
`time.monotonic()`; a backward step could only make them pass falsely. F3: 1521's R2 turns 8 arms red, with and
without a tie (the review's measure; the docstring and the undo-edit reverts said six). No product comparison orders
/M or mtimes on these paths. Off them, synctex's `staleness` has 2.0 s of slack, more than the ~1.5 s steps
(declared, class 3).

**Rows** 1527 x40 beside a clock logger (`flake-1527/bin/clocklog.py`): 40 PASS. The logger saw 47 steps of about -1.4 s;
8 runs had one inside the old arm's add->t2 window. Reverts: the add pin off -> the tie arm still passes; the old arm
with t2 stamped in the add's second -> FAIL as diagnosed ("will be removed", ('remove', 81), the note gone).

## A bar line goes with what it says: "ctrl+s to do it" after its op is gone, Reload's "reloading"  *(built 2026-11-27, branch `b1-lines`)*

**The findings (triage 1127, `~/.claude-scratch/pdfpane/triage-1127/newest.md`, items 017 and 023; master 9bb4f30).**
- **017, class 1 short-lived (a lying line).** Remove of a saved mark says "<kind> will be removed -- ctrl+s to do it,
  ctrl+z to keep it", a highlight "highlighted <word> -- ctrl+s to keep it, or "Discard unsaved marks"", each on the
  sync key for `SYNC_STATUS_MS` (6000 ms). After the save that wrote the op, the line stood beside "wrote N
  annotation(s)" and told him to press ctrl+s for what he had just saved (Save As too). Nothing cleared it on success;
  only ctrl+z and ctrl+y took Remove's down (24fc1fa, "undo's line"). The other "ctrl+s" lines are not keyed: the
  note's "note added / note written -- ctrl+s to keep it" and undo's lines are status messages, which the save's own
  "wrote ..." replaces; the hover's "not saved yet" is rebuilt by the flush's `apply_phantoms`.
- **017's neighbours, class 1 short-lived (the coordinator added them to the batch).** The same lines outlived the
  other acts that take their op off the pending list: the highlight's "ctrl+s to keep it" after the ctrl+z that took
  the highlight back, and both lines after Discard unsaved marks, which leaves nothing for ctrl+s to do.
- **023, class 3.** PdfPane: Reload said "PdfPane: reloading" as a status message. Sublime keeps one 4-5 s whatever
  the reload does, so after a fast reload -- the common one, below `REBUILD_LINE_S` it shows no loading line -- the bar
  said "reloading" seconds after the landing. A status message cannot be taken down without wiping every other one
  (`status_message("")`), so the line had to move to a key.

**The fix (only these two lines).**
- 017 and its neighbours: the two lines record their generation and the op they name (`_names_save`:
  `save_line_gen`, `save_line_mark`; Remove's queued branch also keeps `mark_line_gen` for undo, as before; "took the
  <kind> back -- it was never saved" is not a save's line, stays true after one, and is left out).
  `drop_false_save_line` takes the line down with the generation-gated clear once that op is no longer pending; while
  it is pending the line is true and stays (a ctrl+z of a later act keeps the highlight's line; Remove's line, also in
  `mark_line_gen`, is taken down by undo's older clear -- the review's F3, below). One rule, three callers:
  `flush_pending` past its bookkeeping (the op went with the flush; a newer line stays -- the orphan's, W1's in-place
  line, any written during the run), `undo_mark` after it pops an op, `drop_pending`. A save that never reaches the
  bookkeeping (refused at the press, failed, cannot tell) keeps the line, which is still true. A redo never takes an
  op off the pending list and calls nothing. A print writes through `write_pending`, not `flush_pending`, and clears
  nothing.
- 023: the press writes "PdfPane: reloading" on the sync key of the view he pressed in (`Place._set_sync_status`,
  after `reload()`, whose `_drop_text` empties the key) and its generation into `reload_line_gen`. `_reloaded`, first
  thing, for every answer -- a landing, a failure, a dropped one -- calls `clear_sync_status(reload_line_gen)`. A read
  past `SYNC_STATUS_MS` loses it as any act's line (the status message went at 4-5 s); `REBUILD_LINE_S`'s loading line
  on the page key is unchanged (X-RB-TWOLINES: both lines, both true, while both stand). The clone inventory names the
  new place read (class P).

**Rows** (`savenet_probe.py`). 1588 (017): "remove", "highlight", "Save As" -- the line gone right after the save,
the file written (red on master 9bb4f30); "note (a pin)" -- the note's line is a status message the save's replaces,
no sync line (green on master); "refused" (read-only), "failed" (the flush raises), "cannot tell" (the in-place save
times out, its append undone) -- Remove's line stays, each with its own save line; "orphaned" (another program edited
the note, the removal no longer fits) -- the orphan's line stays; "a newer line during the save" -- a sync line
written in the flush's run stays (all five green on master). 1589 (023): "a fast reload", "from a clone", "a failed
reload", "a newer line during the reload", "a slow reload" (`REBUILD_LINE_S` 1.0 in memory) -- "reloading" on the
pressed view's key and never a status message (red on master in every arm); gone at the landing or the failure, a newer
line kept, the loading line at the threshold beside it, gone past `SYNC_STATUS_MS`, the page line at the landing.
1590 (the neighbours): "ctrl+z of the highlight", "Discard after the highlight", "Discard after Remove" -- the line
gone (red on master); "ctrl+z of a later act" -- the highlight still pending, its line stays; "ctrl+z, a newer line",
"Discard, a newer line" -- the newer line stays; "took back, then Discard" -- "took the highlight back -- it was never
saved" stays (all four green on master).

**Reverts** (each alone on 1f6fda8, pycache purged, `PYTHONDONTWRITEBYTECODE=1`; rows 1588, 1589, 1590, 1511, 1518
each time; 1511 and 1518 green in all): no drop after the flush -> 1588 remove, highlight, Save As red; undo's drop off
-> 1590 ctrl+z of the highlight red; Discard's off -> 1590 Discard after the highlight, after Remove red; the drop
without the op test -> 1590 ctrl+z of a later act red; without the generation -> 1588 orphaned, a newer line during
the save, 1590 both newer-line arms and took back, then Discard red; the highlight's op not recorded -> 1588 highlight,
1590 ctrl+z of the highlight, Discard after the highlight red; Remove's not recorded -> 1588 remove, Save As, 1590
Discard after Remove red; the clear on every save before its write -> 1588 failed, cannot tell red; at the ctrl+s press
before its checks -> refused, failed, cannot tell red. The status message back -> every 1589 arm red; no clear at the
answer -> fast, clone, failed red; the answer's clear without the generation -> a newer line red; the clear only at a
landing that read -> failed red.

**The review (2026-11-27, `~/.claude-scratch/pdfpane/b1-lines/review.md`): land.** Rows 1588-1590, 1511, 1518 109 PASS;
all 13 reverts red as named; hostile sequences (highlight + Remove + ctrl+z + ctrl+s, ctrl+z/ctrl+y, two views, a note
edit with a Remove, a plugin reload with a line up or during a Reload (through the manual `plugin_reloaded` helper only;
by the real route the line stood for good until the F5 fix, and now goes at the reload: "A sync line goes with the
generation that said it", above), Reload of a clone then the tab, a save during a
reload, Discard or ctrl+z inside the save's run) true on the build. Three findings, all the same on master:
- **F1 (class 1, its own item):** after a tab with a clone closes (hookless or ctrl+w), the clone's 'ctrl+s to do it' /
  'ctrl+s to keep it' never goes, not even after a save that wrote its op: the expiry belongs to the old Viewer, whose
  closed view clears nothing, and the heir's Viewer holds no stamp. Every sync line after a hand-over is affected.
- **F2 (class 3, declared):** the generation is the Viewer's, a line can be one view's; a clone-only newer line keeps
  the tab's false line up to its 6 s expiry. No real route found.
- **F3 (class 3, declared):** Remove, a later act, ctrl+z takes Remove's still-pending (true) line down, through the
  undo command's older `mark_line_gen` clear; nothing false is said.

## Which annotations are marks, and the locks the file sets  *(built 2026-11-27, branch `hidden-marks`)*

**The finding (triage 1126 item 1; design `~/.claude-scratch/pdfpane/hidden-marks/design.md`, rev 3c with his
amendments of 2026-11-27 from the delta check `hidden-marks/deltacheck.md`; the attack `hidden-marks/attack.md`; the
ISO text in `hidden-marks/spec-quotes.md`).** Master read every entry of a page's `getAnnotations()` as a mark:
- **Class 1-2.** Acrobat's review state on Alice's note -- a Text with /State, /F 30 (Hidden|NoView|NoZoom|NoRotate),
  on her /Rect, never drawn -- took her hover, press and menu; his edit landed in Bob's state record (row 9201). Every
  annotation the page does not draw (Hidden, NoView, Invisible, a layer that is off) had a hit area where the page
  shows nothing, and a save wrote into it (9203, 9204).
- **Class 2.** The file's locks were ignored: a ReadOnly, Locked or LockedContents note was edited and removed like
  any other (9207, 9208).
- **Class 1 (attack F2).** The note panel's Enter said *that note is gone* for a note another program hid, which is
  still in the file.

**The rules.**
1. **A mark is an entry of a page's `getAnnotations()` that the screen draws** (`isMark(a, layers)` in
   `_READ_MARK_JS`): none of Invisible (1), Hidden (2), NoView (32) is set, on every type; and when the catalog has
   /OCProperties (the document has layers), the mark's own `run()` makes a paint call. Without /OCProperties nothing
   is run: no optional content hides anything there (MEASURED, both tools). Every other flag leaves a mark a mark:
   Print, NoZoom, NoRotate, ReadOnly, Locked, LockedContents, ToggleNoView alone. The rule is mupdf's screen, where it
   differs from the spec: mupdf hides Invisible on a known type too, ignores ToggleNoView and /VE, and hides a
   /ViewState OFF layer that poppler draws (no guard against mutool's behaviour). One predicate, three callers: the
   tab's read (`_ANNOTS_JS`), the flush's walk (`_WALK_JS`), and `found()`. Every consumer of the read (hit areas,
   tooltips, `annot_at`, `covers`, `_validate_marks`, the panel's `resolve`, `_book`, the print's flush into its copy)
   gets the rule from it unchanged.
2. **`found()` orphans an op whose mark is no longer one**, in this order: *gone*, *hidden* (its flags hide it --
   another program's, PdfPane never writes /F), *locked* (rule 3), *another* (another record under its number),
   *edited* (its text is not the op's base), then *undrawn* (its flags are clear, but in a layered document it paints
   nothing). **`undrawn` comes after the record and the text, and it is not in `OWN_WRITE_LEAVES`** (his amendment,
   the delta check's finding 1). An op is queued only for a text other than its base, so an own write that left a mark
   painting nothing (a FreeText whose look is its text, emptied: row 9302) changed its text or record and orphans
   first as *edited* or *another*, which still hedge for an unsure op ("PdfPane's own earlier save may have changed
   it"). A mark whose text is still the base and paints nothing was not changed by PdfPane: an unsure op on it says
   "changed by another program" (9204's layer-off arms). Rev 3c tested *undrawn* first and hedged there, against a
   mark that was never PdfPane's and whose save visibly did not land.
3. **The locks** (ISO 32000-1 Table 165; his decisions 2026-11-26):

   | flags | Edit (text) | Remove | Reading: hover, press, Copy ▸ Note |
   |---|---|---|---|
   | ReadOnly (64) | refused | refused | like any note (his decision, against the spec's "should not respond to mouse clicks") |
   | Locked (128) | allowed; under `claim` /T stays, the text and /M are written | refused | like any note |
   | LockedContents (512) | refused | allowed | like any note |
   | any two or all three | the union | the union | like any note |

   - `readMark` prints `locks` (`getFlags() & 704`, a mask: 1.28.5 ORs NoZoom|NoRotate into every Text's flags);
     `PageAnnotation.locks` holds it, outside `record`, so a lock never makes a record "another".
   - **One gate, `Viewer.refusal(annot, op)`**, on the locks of the mark's current record: `note_annotation` (an edit
     or an amend; going back to the base is allowed and always wins), `remove_annotation`, `undo_mark`, `redo_mark`,
     the panel's Enter, and the menu's note row, remove row and the highlight row's *Remove this highlight*.
   - **The menu: greyed, with the reason** (his decision): the rows stay, disabled, their caption ending in "-- its
     text is locked", "-- it is locked" or "-- it is read-only". A sanctioned exception to the context-menu rule,
     restated in `PdfPane Context.sublime-menu`'s header.
   - **The lines** name the file, never a person: *that note's text is locked in the file -- it cannot be edited*;
     *that <kind> is locked in the file -- it cannot be removed*; *that <kind> is read-only in the file -- it cannot
     be changed* -- "note" for a Text. ctrl+z and ctrl+y end theirs in "-- not taken back" / "-- not put back"; the
     panel's Enter in "-- your text is in the console".
   - **The save script's net** for a lock set after the read: `found()`'s *locked*, kept as it is by `orphan_causes`
     (`ORPHAN_CAUSES["locked"]` "it is locked in the file"); the tab's line *N of your change(s) touch marks locked in
     X -- they were not written; the console lists them* when every op has it. `writeNote` checks Locked itself
     before it puts /T.
4. **The panel's line for a note it cannot resolve**: *PdfPane: that note was removed or hidden -- your text is in
   the console*. `resolve` cannot tell a removal (by anyone) from a hide, so the line names both.

**Measured (2026-11-26, both tools; `hidden-marks/probe/flags.pdf`, 32 cells).** `run()` paints nothing exactly where
`mutool draw` paints nothing. Popups are never listed by `getAnnotations()`; an unknown type is listed but reads no
rect, so neither is a mark, as on master. Optional content inside an appearance (`/OC /L BDC … EMC`, /L off) is drawn
by neither tool, and is hidden by the catalog gate (attack F3). PdfPane's own marks (Text, Highlight) are never
flag-hidden: `writeNote` puts /T, /M, /Contents and deletes /RC, never /F or /OC. The print's Hidden bake runs on the
print job's own copy, which nothing reads back into a tab. **The cost** (`annotations()`, 20,000 Highlights, best of
3, 1.23.10): no /OCProperties +6 to +9 %; every mark on an ON layer +53 to +59 % (run() for every mark of a layered
document).

**Declared (class 3, one line each).**
- mupdf hides Invisible on a known type, where Acrobat and poppler draw it; it ignores ToggleNoView and /VE. PdfPane
  follows mupdf's screen.
- A print-only mark (NoView + Print) can be neither edited nor removed. It still prints.
- In a layered document a mark whose appearance paints nothing is not a mark: a cleared FreeText leaves the read
  after its save (row 9302). In an unlayered one it stays.
- A layered document pays run() for every mark (+53 to +59 % on 20,000 layered marks).
- His own made mark, locked since and on top of `made`: every later ctrl+z repeats "-- not taken back", as STALE
  does.
- The print's console header says "they no longer fit X" for an op a lock refused; the per-op line under it gives the
  true cause.
- A pending op on a mark a later read shows locked stays shown until the save, which orphans it with the lock's line.
- The R-B race: a mark hidden between a cut flush and its re-read is not booked; its edit stays unconfirmed until the
  next read.
- Optional content is the default (/D) state. PdfPane has no layer switch.

**Open: the reply feature** (his word 2026-11-26: "things related to replies should be part of the reply feature
work"). Replies read, shown and added -- every reply and thread rule is his decision for that feature. Until then a
reply, a group member or a review state that the screen DRAWS is a mark, as on master (rows 9201, 9203); Acrobat's own
states are hidden (/F 30), so they are not marks now.
- **Known class 2 until then (attack F1):** a reply drawn on its parent's /Rect takes the parent's press, hover and
  menu, and his edit lands in the reply's record (MEASURED on master and on rev 1, with and without the reply's own
  /AP).
- **His answers so far (2026-11-26):** replies "not shown individually" (hover, press and the menu reach the thread's
  root); "Keep the replies"; review states "Not now"; threaded display later. Still his: whether a reply's own icon,
  drawn away from its root, opens the root; the threaded display; adding replies.
- **The neighbour:** PdfPane's removal of a parent takes only the mark and its own popup; its reply and state keep an
  /IRT to an object no longer in /Annots (MEASURED, 1.23.10; kept by his "Keep the replies").
- **Starting material:** rev 3's thread rules, `hidden-marks/design.rev3.md` sections 1.1-1.2 and
  `hidden-marks/probe/prototype-rev3-full.diff` -- a root is an entry whose /IRT names no other entry of its page; rows
  9301 (the stacked reply) and 9305 (chain, group, dangling, cycle, a root's removal keeping its replies) with reverts
  R5 (state skip), R6 (the /IRT test) and R6b (the page test), all green on rev 3 and each revert red. The spec's
  Table 170 (RT /R: "shall not display replies to an annotation individually"; /Group; IRT "on the same page") and
  12.5.6.3 are in `spec-quotes.md`; the attack's hand-built thread is `hidden-marks/atk/mkthread.py`. Unmeasured:
  where Acrobat puts a reply's /Rect.

**Rows** (`savenet_probe.py` 9201, 9203-9210, 9302-9304, 9306; generated fixtures; mutool 1.23.10 through the tab,
mutool.exe 1.28.5 through `PDFPANE_MUTOOL_WIN`), and the existing rows' move from "that note is gone" to "that note
was removed or hidden" (170, 180, 197, 200, 208, 1541, 1542, 1545, 1553, 1580, 1581; the docstrings of 1540, 1541,
1542, 1545, 1556 and the 1580/1581 control's comment). Red on a5545cf with the rows (566fc4f): the 13 rows 299 PASS,
112 FAIL, every row red but 9304's unread arms (they pin master's on-disk guard) and 9302's unlayered control; 9206
by an AttributeError (master's PageAnnotation has no `locks`); the moved rows 152 PASS, 5 FAIL (180, 200, 1541, 1553,
1581: the rows that assert the line).

**Reverts** (each alone on the built code, its rows on both tools, bytecode purged, `PYTHONDONTWRITEBYTECODE=1`;
FAIL counted without the RESULT line; logs `~/.claude-scratch/pdfpane/hidden-marks/build-work/logs/`):

| revert | FAIL | red (rows: arms) |
|---|---|---|
| R1 the read's isMark call | 27 | 9201 every arm; 9203 every arm; 9204 the 12 1.23.10 arms ("do not fit"); 9205 both |
| R2 Invisible out of NOT_SHOWN | 13 | 9203 the unlayered arms; 9204 the Invisible arms |
| R3 NoView out of NOT_SHOWN | 14 | 9203 the unlayered arms; 9204 the NoView arms; 9205 NoView |
| R4 no run() | 16 | 9203 the layered arms; 9204 the layer-off arms; 9302 layered; 9306 both |
| R4b run() only for a mark naming /OC (rev 1) | 4 | 9306 both |
| R7 found()'s two not-a-mark tests off | 24 | 9204 every arm |
| R8 found() says "another" for hidden and undrawn | 8 | 9204 the 8 unsure arms (the layer-off ones included) |
| R9 the walk's isMark call | 4 | 9203 the walk check, every arm |
| R1R7 R1 and R7 together | 2 | 9304 the read arms |
| UB the undrawn test back in front of the record and base tests | 1 | 9302 the layered arm's unsure retry ("changed by another program") |
| UL "undrawn" back in OWN_WRITE_LEAVES | 2 | 9204 the two layer-off unsure arms (the hedge) |
| U3c both, rev 3c's code | 2 | 9204 the two layer-off unsure arms |
| L0 the locks field read as 0 | 22 | 9206 both; 9207 every locked cell |
| L1 refusal always None | 23 | 9207 every locked cell; 9210 both; 9303 LockedContents |
| L1b ReadOnly out of the gate | 9 | 9207 ro64, ro-locked192, all704, hl-ro68 |
| L1c Locked and LockedContents swapped | 10 | 9207 locked128, lc512, hl-locked128, hl-lc516 (run on all 13 rows, the review: 16 -- also 9209 ×3, 9210 ×2, 9303's LockedContents arm) |
| L7 the highlight row ungated | 2 | 9207 hl-locked128, hl-ro68 |
| L8 the noun back to the kind ("that text") | 6 | 9207 the five Text cells refusing a removal; 9210 undo |
| L2 found()'s lock check off | 12 | 9208 every refusing arm |
| L3 "locked" mapped like any other reason | 12 | 9208 every refusing arm |
| L5 the tab's "locked" line off | 6 | 9208 the 1.23.10 refusing arms (the tab's line) |
| L4 writeNote's keepAuthor off | 2 | 9209 both claim arms |
| L6 the lock checked before going back to the base | 1 | 9303 LockedContents, back to the base |
| P1 the panel's old "gone" line | 8 | 180, 200, 1541 delete, 1553, 1581's control; 9303 Hidden, Invisible, layer off |

Against rev 3c's table: R8 now reddens the two layer-off unsure arms too (8, was 6), because 9204 expects "another
program" there. Rev 3c's U1 and U2 are gone with the hedge they pinned. His amendment asked for one revert that moves
the undrawn test back in front of the base test and turns 9204's layer-off arms red; measured, that move alone (UB)
turns 9302's retry red and leaves 9204 green, because "undrawn" is no longer an own reason wherever it is tested. The
9204 arms are pinned by UL (the leaves), so both halves of the fix have their revert, and U3c (rev 3c's code whole)
is measured beside them.

**Green twice on the built commit** (5eb7022): the 13 rows, both tools, 411 PASS 0 FAIL 0 NOT RUN each run (412 in 5eb7022's message counted the RESULT line); the moved
rows and their neighbours (170, 180, 197, 200, 208, 1540-1542, 1545, 1553, 1556, 1580, 1581) 158 PASS 0 FAIL;
test_wiring, test_renderer and test_savenet 799 tests OK (recounted at landing with `python3 -m unittest test_wiring test_renderer test_savenet`: 799; the review's 800 came from its own invocation).

**The print probes (the coordinator's call, 2026-11-27: the probe premise follows section 5's declared line).** The
first gate (195e62f) had two red probes: print_probe T7b/T7c and write_probe's "Print's half of the save" edited
the blue square of `print/annot-flags.pdf`, NoView|Print -- printed but hidden on screen, so no longer a mark -- and
crashed unpacking the read (both green on a5545cf). They chose blue only because it prints. A mark both drawn and
printed is needed, and in that fixture it is only red (the Print flag); the fixture and the core are unchanged
(f51aadc):
- write_probe edits red (`squares[0]`); every check as it was;
- print_probe T7b keeps the highlight's addition and red's removal with their checks; a new arm T7b2, on a fresh
  copy, edits red's note with the same highlight: the job done, the edit in the printed copy, the tab's file
  untouched, the pending list unchanged and red's text not the edit;
- T7c's stale edit targets red, the same line asserted.

Reverts, each alone (print_probe + write_probe): the print's write skipping note edits -> T7b2 "the copy has the
edited note" and T7c; write_pending dropping note edits -> T7b2, T7c, and write_probe's "the copy really has the
edit" with six more note checks; the print ignoring its flush's orphans (T7c's named revert) -> T7c only. Green
twice: print_probe 225 PASS, write_probe 150 PASS, 0 FAIL, 0 NOT RUN (both run with `PDFPANE_MUTOOL_WIN` set; neither
has a mutool.exe arm).

**The full gate on f51aadc (2026-11-27):** suite exit 0, 1991 tests OK; probes 59, failing 0; 0 NOT RUN;
savenet_probe 4054 PASS 0 FAIL.

## The note panel's Enter: what counts as the same note, and who changed it  *(built 2026-11-26, branch `note-panel`)*

**The finding (design `~/.claude-scratch/pdfpane/note-panel/design.md`, rev 3d; prototype `proto-r3d`, never lands;
the orphan-unsure review's item (6) and its row 7711).** Master's Enter in a note panel judged the note by M3's whole
record (`same_record`) and then its text, and was wrong in four ways (rows red on d1546a2):
- **A (class 1-2).** Another program that edits a note's text and moves its /M (mupdf's own edit does), or only its
  author or date, or moves or recolours it: Enter said *that note is gone*, though it is there (1540, 1541).
- **B (class 2).** After PdfPane's own unconfirmed save ("cannot tell", "may be damaged", or a save whose read-back
  missed the mark, R-B) -- also on foreign marks and on /UserUnit pages -- Enter said *gone*, or *changed by another
  program* with his own text shown as theirs (1542, 1545, 1550, 1580).
- **C (class 1).** Another program's write in the gap between SAVED and the re-read (U1-1), on an edit or an
  addition: the panel was rebased on THEIR record and Enter wrote his text over theirs with no line (1544, 1555); on
  an addition, ctrl+z then queued the removal and the save removed THEIR note (1557).
- **D (class 1-2).** A same-look mark under his number: *gone*, or *changed by another program* and a second Enter
  wrote over theirs (1556, 1581, 1583).

**The rule.**
1. **The same note** is the mark the panel's key resolves to now -- a pending addition by its serial, else the
   record under (page, obj), through `booked` for a written addition, with no `unfit` filter -- whose kind, read
   rects (as many, each within NEAR_PT) and colour (as many components, each within `NEAR_COLOUR = 1e-4`; readMark's
   printed form against a sent mark's tuple) match the base (`same_mark`). The base is `panel.record`; for a serial
   key the `booked` record; for a panel re-keyed after R-B the addition as PdfPane sent it, compared by its rect's
   centre for a Text, since mupdf sizes the icon by /UserUnit. Author and date are not identity. This rests on the
   raw edit: PdfPane's own edit never changes kind, colour or read rects.
2. **Unchanged** (`unchanged`): its text is the panel's, and for a read base the author and date are as read.
3. **Own** (`NotePanel.own_unconfirmed`, tested with `is None`: the read number of PdfPane's own write of the mark not
   read back yet). Read numbers come from one module-wide counter, `_ANNOTS_READS`, so a stamp compares in an heir's.
   Set by `_unconfirm` for `note` ops, by an R-B flush (an edit, or an addition re-keyed to its number with its sent
   base), and at the panel's open from `Viewer.written_unread` ({identity: (read number, sent text)}); the panel keeps
   the text that write sent (`own_sent`): `sent_note_text(text, author, edit_mode)` in `_unconfirm` --
   write_pending's own rule, factored out and used by it ("keep" with an author adds the "Edited by" line) -- and
   for R-B the edit's written text or the addition's sent contents. Cleared by a confirmed rebase, by the own reopen, and
   by a delivered read numbered after the stamp that finds the note `unchanged`; that read also purges the older
   `written_unread` entries (`deliver` passes the read's number; None means "begun now").
4. **Enter**, after the refusals it had (held, not laid out):
   - nothing under the key: *PdfPane: that note is gone -- your text is in the console* (unchanged; since
     2026-11-27 *that note was removed or hidden*, "Which annotations are marks" rule 4);
   - not the same note: *PdfPane: that note was moved, recoloured or replaced by another program -- your text is in
     the console*, nothing written;
   - the same, not unchanged, and not own -- or own, but a change PdfPane's write could not make
     (`own_write_could_explain`: the text, only to the text that write sent -- rev 3d; /M under the default and claim;
     /T only under claim with an author, to that author) -- *PdfPane: that note was changed or replaced by another program -- your text is in the console*; the
     console says what it reads now (and its author, when it has one) and his text. **Nothing is written** (his
     decision 2026-11-26, "never offer to overwrite"), and no panel comes back;
   - the same, not unchanged, own and explainable: *PdfPane: that note was changed or replaced, maybe by PdfPane's own
     earlier save -- enter writes your text over it, esc keeps it*; the console names the cause and what it reads now;
     the panel is rebased, its flag cleared, and reopened with his text (his "keep asking").
   "Changed or replaced" always: PdfPane cannot tell an edit of the note from another note under its number. Every
   bar line is at most 133 characters (F15).
5. **The flush and ctrl+z.** `_rebase_panels` rebases an edit's panel only on PdfPane's own text (`_rebase_held`'s
   test). An addition whose read-back text is not PdfPane's is booked in `made` and `booked` as PdfPane wrote it.
   `unfit` also holds a `made` or `booked` record whose text in the file is not its text, so ctrl+z of such a mark is
   refused at once: *your last saved mark no longer fits X (it was changed by another program) -- not taken back*
   (after the existing `unconfirmed` test, which keeps its "never confirmed" line).

**Its review (2026-11-26, `~/.claude-scratch/pdfpane/note-panel/review.md`), F1 (class 1), fixed by rev 3d.** After
PdfPane's own unconfirmed save the own offer took ANY text change as possibly PdfPane's: another program that set
the note to "theirs" before a read got *maybe by PdfPane's own earlier save*, and a second Enter queued his text
over theirs (row 1587, red on d1546a2 and on 8202fd0, both arms: unlanded, landed). PdfPane knows what it sent, so
the own offer now covers a text change only when `note_text(now.contents) == note_text(sent)`; any other text is
another program's: the no-offer line, nothing written.

**His decisions (2026-11-26).** No Option S: the own variant keeps asking. A renumbered note with nothing under its
number: "gone". A different mark under the same number: "moved, recoloured or replaced". Never offer to overwrite
another program's change (text, author or date): the no-offer line, his text in the console, nothing written. ctrl+z
after another program wrote into his new note: refused (the existing true line).

**Declared (class 3, one line each).**
- A page another program reordered: "gone", though the note is in the file (row 1553).
- The same colour in another colour space reads "recoloured" -- true: the numbers changed.
- Another program that edits a foreign-/AP Text through mupdf's update() moves its rect 20 -> 18 pt: "moved,
  recoloured or replaced" (true; nothing written; row 1550's gap arm).
- **The rebase's line.** A U1-1 gap write (inside PdfPane's own mutool run) that keeps PdfPane's text and moves only
  its author, date, colour or place: the flush's rebase takes its record with no line. The rebase test is the text;
  his text lands on the same object, and no data is harmed.
- A twin holding exactly PdfPane's sent text, with the author and date its own write would leave (the same author;
  under the default, any date), handed his number between an unconfirmed save and Enter, gets the own offer: a
  knowing offer over a note that reads as his.
- A midnight between an unconfirmed "keep" save and its stamp (the "Edited by ... On" line's date): his own write
  reads as another program's -- the safe direction: nothing written, his text in the console.
- annotation_edit or annotation_author changed between an unconfirmed save and Enter: his own write's change can read
  as another program's -- the no-offer line, nothing written, his text in the console.
- A serial-keyed panel across its tab's close: "gone" (K8, pre-existing).
- A rebuild that re-dates an unchanged note (a LaTeX-made comment) under an open panel refuses once: "changed or
  replaced by another program", nothing written; he opens the note again (the coordinator's G1, his to overrule).

**Rows** (`savenet_probe.py`; real mutool 1.23.10, mutool.exe 1.28.5 for 1560-1562): 1540-1546, 1550-1557,
1580-1587, and the changed asserts of 180 (a changed base: said, nothing written), 198 (another mark under a booked
entry's number: the moved line) and 203 (a)-(d) (another mark under his number: the moved line). Red on d1546a2
(rows commit ccc8fed) everywhere but the controls: 180's and 198's other arms, 1541 delete, 1543 unchanged, 1546
confirmed, 1550 confirmed (Text, Square), 1553 (the declare row) and 1581's control arm; 1542's keep arms are red
through their line check only, 1552 by its signature check. The first gate run saw 1541's "date" arm write his
text once (the note was found unchanged at Enter). Its cause is NOT FOUND: the touch comes at least about 2.7 s
after PdfPane's own save stamped /M (one-second steps), so the two dates cannot share a second unless the clock
stepped back; a read landing out of order is not ruled out, and a fixed date would not prevent that. Not
reproduced in 8 lone runs of the row (3 under CPU load) nor in 4 runs of the row set and the whole probe. The act
now re-dates to 2001-01-01, and the row prints the records it judged (base, after the touch, at Enter), which is
the instrument for next time.

**Reverts** (one per rule, on the built code, each a temporary text edit measured red through its rows, then put
back; bytecode purged, `PYTHONDONTWRITEBYTECODE=1`):
- the identity is `same_mark` (back to `same_record`) -> 1540 date x3, 1541 author, date, move, recolour;
- no `unfit` filter in `resolve` -> 198 booked, 1540 a new note;
- `_unconfirm` flags and stamps -> 1542 every arm (12 checks), 1546 unsure, 1550 cannot tell x2, 1552 x2;
- an R-B write flags, stamps and re-keys -> 1545 x3, 1550 R-B x2, 1551 x3, 1580 x2;
- the open takes the stamp -> 1542 open after x4 (8 checks);
- a later read clears -> 1543 then another program;
- a later read purges older `written_unread` entries -> 1584;
- a confirmed rebase clears -> 1585;
- the edit's rebase only on PdfPane's text -> 1544;
- the R-B sent base -> 1551 moved, recoloured, 1554;
- the read number's stamp (`gen > stamp`) -> 1552 x2;
- the addition booked as PdfPane wrote it -> 1555, 1557;
- author or date is a change -> 1541 author, date, 1581 x3;
- "changed or replaced" always -> 1540 no move, 1583;
- a sent Text by its centre -> 1580 /UserUnit;
- one counter -> 1582 heir;
- never offer to overwrite -> 180 changed base, 1540 x4, 1556, 1581 x3, 1583;
- ctrl+z's text test -> 1557;
- the own offer only for what an own write could change -> 1586 twin, re-signed;
- the own offer's text test (only the sent text, rev 3d) -> 1587 unlanded, landed.
Measured again after rev 3d (all 20, on 56563d5 with the rows below): with the text test in, another program's own
text ("theirs") no longer reaches the own offer whatever the flag says, so the clear, the purge, the rebase's clear
and the one counter lost their rows; in 1543's "then another program", 1582, 1584 and 1585 the other program now
writes PdfPane's own sent text (t2), re-dated -- the one change the text test cannot tell from PdfPane's write --
and each of those reverts is red there again. The R-B sent base's "their text" arm of 1551 went green under its
revert for the same reason (its moved and recoloured arms and 1554 stay red).

Green twice on the built commit: the rows above and the neighbours 181, 197, 200, 201, 204, 208, 1526-1528, 1532,
1534, 1535, 1560-1562 (1.28.5 through `PDFPANE_MUTOOL_WIN`, 0 NOT RUN).
Logs and the revert edits: `~/.claude-scratch/pdfpane/note-panel/blogs/`, `note-panel/reverts.py`.

**Review (2026-11-26, `~/.claude-scratch/pdfpane/note-panel/review.md`): land after its fix round.** Its own rows
(9101-9107, `note-panel/rv/`, real mutool 1.23.10): a colleague's same-look note under his number after `mutool clean
-gggg` -- the no-offer line, her name in the console, nothing written, her note intact (master: "gone"); PdfPane's own
timed-out save then Enter -- the offer when the note holds the sent text (keep with an author, claim, default), the
second Enter writes only his text, Esc writes nothing; another program re-dating an unchanged note -- refused once, his
text in the console; a Split View clone's panel; a real plugin reload; ctrl+z after another program wrote into his new
note -- refused, their note kept (master queued the removal of THEIR note). Its F1 (the own offer over another
program's text after an unconfirmed save, its RV7 = row 1587) closed by revision 3d; its re-check: the sent text
pinned on the timeout path ("Edited by" included) and for an R-B edit, the four rows the fix round re-pointed still
pin the read clear, the purge and the counter. Its landing run 1991 OK, 59/0, boot 272/272, NOT RUN 0. Declared
(class 3): an R-B addition's sent text has no row of its own (right by construction).

## The note edit: a raw write, and every op matched before the first write  *(built 2026-11-26, branch `raw-edit`)*

**The finding (design `~/.claude-scratch/pdfpane/raw-edit/design.md`, rev 2b; measured on mutool 1.23.10 and on his
winget mutool.exe 1.28.5, generated PDFs only).** Master's edit of a note (`_FLUSH_JS`: `setContents`, `setAuthor` and
`setModificationDate` under claim, then `update()`) was wrong five ways:
- **W1 (class 1 and 2).** An edit of another program's mark with its own /AP (Acrobat, Preview, Okular) replaced the
  producer's /AP with mupdf's, and on 1.23.10 moved its /Rect: a Text 20x20 became 18x18, a Stamp resized, a Square
  or Circle grew 0.5 or 1.5 a side, a Highlight shrank to its quads. 1.28.5 regenerates at the save, update() or
  not. The read-back records moved, so a colleague's look was replaced on every typo fix.
- **W2-W4 (class 1).** On a page of marks without /AP, one save that removed a mark and edited another orphaned the
  edit as "not written (changed by another program)", his text not written; two removals orphaned the second (the
  mark stayed); a removal and several edits orphaned every edit on 1.23.10 (1.28.5 wrote them only because the first
  edit's update() happened to re-synthesize). The cause (no-update M3): a mark without /AP gets an in-memory
  appearance when its page loads, and mupdf reads that synthesized rect -- the tab's record holds it. Any write in
  the run (a setter, a raw put, `deleteAnnotation`) discards those appearances, and a later `found()` on the page
  read the file's raw /Rect, which does not fit the record.
- **W5 (class 2).** A mark whose Popup holds its own copy of /Contents (and /T, /M, /RC) kept the old text in the
  copy, on both tools.

**The rules (his decisions 2026-11-26: "as you recommend" -- the raw write for every kind but FreeText, the matching
fix -- and, for FreeText, "Redraw anyway (today)").**
1. Only edits take the raw write, on every kind `readMark` reads (Text, Highlight, Underline, StrikeOut, Squiggly,
   Square, Circle, Stamp, Caret, FileAttachment, Sound, Redact) except FreeText. Removals and additions are
   unchanged. Line, Ink, Polygon and PolyLine are never read (getRect throws on both tools), so never edited.
2. `writeNote(a, s)` puts /Contents (`doc.newString`: the same bytes `setContents` writes) straight into the
   annotation's dictionary and deletes its /RC; /T (the author) only under claim with an author; /M
   (`"D:" + UTC + "Z"`, `setModificationDate`'s form) under the default and claim, never under "keep" with an author,
   whose "Edited by" line is in the text (composed in Python, unchanged). No setter and no update() on a
   non-FreeText mark: the setter is what marks an annotation dirty, and so regenerated. Nothing else in its
   dictionary changes -- /AP, /Rect, /RD, /QuadPoints, /C, /NM, /CreationDate, /Subj, /IRT, /Popup.
   **FreeText**, whose look mupdf draws from its text, takes /T and /M by the same puts, then `setContents` and
   `update()`: mupdf draws it anew. Its READ rect stays within NEAR_PT on both tools (typewriter, bordered,
   rotated, callout, cloudy), but the file changes: 1.28.5 rewrites /Rect and /RD of a FreeText with /RD and adds
   `/RD [0 0 0 0]` to one without; 1.23.10 keeps them and redraws the look.
3. The mark's own Popup -- a /Popup dictionary whose /Parent is the edited mark itself -- takes each of /Contents,
   /T and /M that it carries, where the mark's moved, and its /RC is deleted on every edit, copy or not. A popup
   without those keys gets nothing; a popup shared with another mark (its /Parent that mark) is never touched by
   this mark's edit.
4. Every removal's and every edit's mark is matched by `found()` (unchanged: the object number on the op's page,
   `fits`, the base) in ONE pass, all removals then all edits, before the script's first write of any kind; then
   the removals delete, the edits write and the additions create, in master's order. An op orphaned in the pass
   writes nothing, as before. What is compared is the reading of a page the run has not written to, which is the
   reading the tab's read made.
5. The walk after the save and the tab's next read give the record PdfPane held, with the new contents (and /T, /M
   as rule 2 says): no Python change in `apply_annotations`, `write_pending`, `flush_marks`, `flush_pending` or
   `_rebase_held`.

**What changes beside it.** `ORPHAN_CAUSES`: unchanged. `OWN_WRITE_LEAVES` keeps `("edited", "another")` for an
edit, its comment rewritten: a resend of PdfPane's own landed edit is orphaned "edited" under "keep" with an author
(every kind, FreeText included; master gave "another" for an own-/AP Text, Square, Circle or Stamp, its rect moved by
update()), and "another" under the default and claim (the date, and the author, moved). Not narrowed by mode: the
op does not record the `annotation_edit` its unsure save sent it under. ctrl+z after a saved edit pops a pending op
or queues the REMOVAL of a mark PdfPane added; no path writes old text back, and **a saved edit of another
program's mark cannot be undone at all** -- so the /RC an edit deletes never comes back by any route (master the
same).

**Declared (class 3, one line each).**
- FreeText's redraw, kept by his decision: the fill is lost and a border added on a plain box, U+2713 draws as a dot
  (both tools); on 1.23.10 a callout loses its leader line and arrow and becomes an opaque box filling its /Rect
  (about 4x the drawn area), a cloudy box loses its cloud and grows 8 pt a side, bordered; on 1.28.5 /Rect and /RD
  are rewritten (the read rect unchanged).
- A non-FreeText whose own /AP draws its text (no producer known to; r1 constructed one) shows the old text after
  the edit.
- 1.28.5 embeds whole fonts on each FreeText edit: about +44 KB a save, about +450 KB with U+2713 or an emoji.
- 1.23.10 writes a NUL in the text as U+FFFD U+FFFD; 1.28.5 writes U+001F as byte 0x1F (mutool's `newString`).
- An edit deletes a rich-text note's /RC (its formatting), and nothing in PdfPane restores it (master the same).
- An unsure "keep" edit that another program then moves, recolours or re-signs is said to be "PdfPane's own
  earlier save may have changed it", though the keep write leaves only "edited": the op does not record its mode.
- Pre-existing: a mark without /AP read by one mutool and saved by another (pending marks restored after a restart
  whose discovery found a different mutool) is orphaned "changed by another program" -- the two tools' drawn rects
  differ by about 1 pt. Master the same.
- Two fitting edits of one object in one flush are unreachable; if they happened, both would be written and the
  later would win.
- Unmeasured: what Acrobat or Preview show of a popup's copy (PDF 32000-1 12.5.6.14 says a popup shows its
  parent's text). His to look at, if he has such a reader: a foreign note with a popup, edited and saved by PdfPane,
  should look unchanged on the page, its popup showing the new text.

**Rows** (`savenet_probe.py`, generated fixtures `foreign_pdf`, `noap_pdf`, `popup_pdf`, a raw dictionary dump
`DUMP_JS`; 1.23.10 through the tab, 1.28.5 through `write_pending` on the mutool.exe `PDFPANE_MUTOOL_WIN` names --
NOT RUN without it, listed beside RESULT, never a PASS; so the gate runs with it exported and requires 0 NOT RUN
lines, and no rig row is needed: the change is `_FLUSH_JS` only, the 1.28.5 arms run the real mutool.exe on it, and
the native path, discovery and wsl code are unchanged; the tab's Python side is the same code for both tools):
- 1560, every readable mark of `foreign_pdf` edited in one save, each its own text, per tool and mode, checked by
  arm (own /AP, no /AP, /Rotate 90, FreeTexts): (a) no orphan, the file's text is what was sent; (b) the mark's
  changed raw keys EQUAL rule 2's set; (c) the read records' rects within NEAR_PT, author and date as the mode
  promises; (d) a FreeText redrawn, its /RC gone, its read rect kept; (e) the op resent orphaned "edited" under keep,
  "another" otherwise.
- 1561, `noap_pdf` page 2: remove+edit, remove+remove, edit+edit, remove+edit+edit in one save -- every removal
  gone, every edit's text written, nothing orphaned.
- 1562, `noap_pdf` page 1 and `popup_pdf` (F1's op before F2's): an own popup's copies, its /RC, the plain popup, the
  exact keys; the popup F2 shares but F1 owns identical in "F2 alone" and carrying F1's text when both are edited.
Red on master de10581 (rows commit 90d2655): 1560 (b) and (c) on own /AP and /Rotate 90, (b) on no /AP too
(update() writes mupdf's /AP into it, and on 1.23.10 a new /Rect), (e) under keep on own /AP and /Rotate 90, both tools; 1561
remove+edit and remove+remove on both tools, remove+edit+edit on 1.23.10; 1562 the copies, the /RC, the exact keys
and the popup F1 owns. Green on master: edit+edit, the FreeTexts arm, the plain popup, "F2 alone".

**Reverts** (on the built code, through these rows, both tools; bytecode purged, `PYTHONDONTWRITEBYTECODE=1`): R1
update() after the raw write -- nothing red (inert, as measured; so "no update()" is not pinned by a row); R2 the
setters back for non-FreeText -- 1560 (b), (c) on own /AP and /Rotate 90, (b) on no /AP, (e) under keep on own /AP
and /Rotate 90; R3 FreeText written raw -- 1560 (d); R4 each op matched just before its write -- 1560 no /AP, every
1561 arm, and 1562's `noap_pdf` on 1.23.10; R5 the popup left out -- 1562 copies, /RC, exact keys and F1's popup;
R7 the /Parent check off -- 1562 "F2 alone", and with every mark F1's popup and its copies; R8 the popup's /RC deleted only with a
/Contents copy -- 1562 /RC (G) and exact keys; R9 the mark's /RC kept -- 1560 (b) on every non-FreeText arm; R10 /M
by the wrong mode -- 1560 (b), (c) everywhere, (e) under the default and keep; R11 /T without claim -- 1560 (b),
(c), (e) under keep; R12 the popup's keys put whether it carries them or not -- 1562 the plain popup and exact keys.
Logs: `~/.claude-scratch/pdfpane/raw-edit/logs/`.

**Review (2026-11-26, `~/.claude-scratch/pdfpane/raw-edit/review.md`): land.** The JS identical to the spec's
prototype line for line; only `_FLUSH_JS` and the `OWN_WRITE_LEAVES` comment changed. Its own rows (9781-9785,
`raw-edit/review-ev/`), on mutool 1.23.10 and mutool.exe 1.28.5: a mixed save on one page (2 removals, 15 edits, 2
additions, own-/AP and no-/AP marks of 12 kinds, every annotation_edit value) orphans nothing, changes exactly rule 2's
keys and leaves untouched marks and popups byte-identical; the same on an AES-256 and an RC4-128 copy, on the W1 route
and in the print's flush (a copy mutool must repair written whole); foreign marks edited and saved twice: nothing
orphaned, and after a "cannot tell" save + Reload every resent op is judged PdfPane's own (no "another program");
`pdfDate` byte-identical to `setModificationDate`. Its gate with the Windows mutool exported: 1991 OK, 59/0, 0 NOT RUN.
Declared (class 3): row 1560's docstring misstates three master/revert cells PLAN states rightly; `writeNote`'s comment
omits the /RC deletion; `MUPDF_FREETEXT` drops /Rect and /RD from check (b) on 1.23.10 too (a rewrite there shows only
through the read-rect checks); master is also red on 1560 (b) no /AP and (e) under keep, both master's real behaviour.

## A Windows mutool.exe's CRLF: every native print failed  *(built 2026-11-25, branch `print-repaired`)*

**The bug (class 2: common UX; on master too; found by C-L8's dev-rig check, `~/.claude-scratch/pdfpane/print-repaired/rig/README.txt` F1).**
His winget mutool.exe 1.28.5 ends every line "\r\n": the print rules' run printed `PRINT 1\r\nFULL\r\nBAKED 6 0\r\n`.
`prepare_print` tested `re.search(r"^PRINT 1$", out, re.M)`, and `$` does not match before the "\r", so in native mode
every print failed with "printing failed -- something went wrong", a clean PDF's too. `^PRINT 0$` (a no-print PDF
would have said "something went wrong") and C-L8's `^FULL$` (a repaired file would have drawn its unbaked copy, and
said nothing) were broken the same way. The marks' write was read right: `_script_lines` strips one "\r" per line.

**The fix (only this).** `_decode`, the one decode every reader of a tool's text goes through (`run()`, the print
runner's `_run_js`, and every direct call), turns "\r\n" into "\n" -- in its UTF-16 branch too. A lone "\r" stays
(no tool ends a line with one, so it is text). `_script_lines` keeps its own one-"\r" strip (M12, tested), now a no-op
on decoded text.

**The sweep** (every reader of mutool's stdout or stderr, `git grep` for `re.M`, `splitlines`, `split("\n")`,
anchored patterns and `_decode`):
- broken by CRLF, fixed by `_decode`: `MuPdfBackend.prepare_print`'s `^PRINT 0$`, `^PRINT 1$` and `^FULL$`;
- safe already (now also given "\n"): everything read through `_script_lines` -- the geometry verdict and the
  outline walk's markers and `REPAIRED`, `_read_outline`, the annotations read (`_parse_marks`), the flush's report
  (`_report_lines`: SAVED, FULL, the op lines), `_records_on`'s WALKED, the picture copy's report; the substring and
  unanchored searches -- `_raise_for_lock`, `_raise_for_stderr`, `_REPAIR_RE`, `_REPAIRED_SAVE_RE`, `_write_error`,
  `timed_out`, `_pages_agree`'s findall, `^BAKED `; the `splitlines()` readers -- `failure_reason`, `run_ending`,
  `_script_errors` (print_chunk's E lines); the version read (`[^\s,]` stops at "\r"); the byte readers that handle
  "\r\n" themselves (`_appending`, the loading count; tested); the stext JSON and XML (whitespace and XML line-end
  rules);
- not stdout, or never CRLF: W1's frame (WSL's mutool, through `sh`), the picture scan's job record (a Buffer saved to
  a file, read with `newline=""`).
The same decode serves the other tools; none of their readers was broken by a CRLF (pdfinfo's `^Encrypted:.*print:no`
and `^Pages:`, synctex's `no_tag` and `error_line`, which strip, wsl.exe's exec and launch lines, which strip).

**Rows.** `TestMutoolWritesCrlf` (test_print_render), on a stand-in mutool that rewrites the real one's stdout and
stderr to CRLF: `_decode` (UTF-8, UTF-16, a lone "\r"), `prepare_print` on a clean copy (baked), a repaired one
(written whole) and a no-print one (None), and guards (the marks' whole write, the geometry, the stand-in's CRLF).
print_probe EOF-P7: a clean and a repaired file print natively through it, their links hidden, the tab's file
byte-identical. Red on master 8351460 (`_decode`, clean, no-print) and on b280ec1 (those, repaired, both EOF-P7 rows);
green here; the revert (`_decode` without the replace) turns the same rows red.
On master the repaired and marks rows also error (the `full` keyword is missing there).

## A repaired file prints, with its marks: the print copy written whole (C-L8)  *(built 2026-11-25, branch `print-repaired`)*

**The bug (class 2; on master too).** mutool refuses every incremental save onto a file it had to repair ("Can't do
incremental writes on a repaired file"), and every pdfunite output is one. The print writes into its throwaway copy
twice -- the unsaved marks, then the print rules' bake (`prepare_print` hides every annotation without the Print
flag) -- both incrementally. hyperref's link annotations carry no /F, so every pdfunite merge of hyperref documents
failed with "PdfPane: printing failed -- something went wrong -- see the console"; and a repaired file with unsaved
marks printed without them (8351460's "your unsaved marks are not in the print" line).

**The fix (his decision 2026-11-25, "ok, then do it"; only this).** Both writes into the copy go through
`saveCopy(full)` (`renderer._SAVE_COPY_JS`): the append first, as before; on exactly that refusal, the whole document
is written to `rewritten.pdf` beside the copy (`R.beside`: beside a ScratchCopy on WSL's side, a ScratchCopy too), and
the chain goes on from it. It reads without a repair, so the bake after the marks appends to it. `apply_annotations`
takes `full=` and reports a whole write as `Flushed.saved_to`; `prepare_print(full=)` returns the prepared copy's path,
None when printing is not allowed (Poppler's returns its `pdf` and writes nothing). Every other file takes the
unchanged path: an append, no `rewritten.pdf`. A save of the reader's file names no `full` and calls
`saveIncremental()` exactly as before; his PDF is never opened for writing. The job unlinks `rewritten.pdf` with
`source.pdf`, and it is one of the sweep's names and of the WSL-side folder's (`printout.REWRITTEN`). `MARKS_REFUSED`
and its branch are gone: nothing reaches it now. Measured on 1.23.10: the refusal is thrown before a byte is written,
and the whole write keeps the document's encryption.

**Rows** (`print_probe`, real mutool through the real job; the copy the pages were drawn from is kept and read; new
captured fixture `tests/fixtures/eof/pdfunite-hyperref+hyperref.pdf`, from `hyperref.tex` beside it): EOF-P3 the merge
prints in place and through a stand-in wsl.exe (the chain on WSL's /tmp), with and without a mark -- the copy drawn
has all 6 links hidden and the mark, the tab's file is byte-identical, no copy is left; EOF-P2 the stale-startxref file
prints WITH its mark, and there is no "not in the print" line; EOF-P6 unrepaired files that need the bake (links.pdf;
annot-flags.pdf with a mark; links.pdf with a mark through wsl.exe): the copy drawn is source.pdf appended to, and no
other PDF is made. 12 rows red on master 8351460 (EOF-P3, EOF-P2), green here. Reverts: the fallback removed, the same
12 red; the fallback always on, EOF-P6's 3 rows and T7b's 3 red. Unit: `TestARepairedCopyIsWrittenWhole` (6),
`TestBeside` (3, the Windows ScratchCopy shape too), the F15 chain names `/tmp/pdfpane-print-1/rewritten.pdf` with no
ask, and the sweep takes the WSL-side folder with it.

**Timing** (the job's two runs, marks and print rules, native mutool 1.23.10, medians): pdfunite-verify+note.pdf
(182 KB, 70 pages, repaired, written whole) 0.012 s without marks and 0.023 s with one, against 0.008 / 0.018 s for
the same document after `mutool clean` (appended); a pdfunite of verify.pdf x10 (1.6 MB, 700 pages) 0.059 / 0.090 s
against 0.029 / 0.058 s.

**Declared (class 3):** on a repaired file, a marks write that fails for any OTHER reason (a disk or tool failure
during the print) still says MARKS_FAILED's "save (ctrl+s) and print again", and that ctrl+s is refused there; rare.
`rewritten.pdf` is not counted in the WSL-side room check (`_scratch`'s `copy_fits` counts the copy once), so a large
repaired file on a nearly full WSL /tmp can run out of room for its whole write; rare, and the line is then the
disk's or master's advice (the review's F1).
**Live** (the dev rig, 2026-11-25, b280ec1 against master 8351460; `~/.claude-scratch/pdfpane/print-repaired/rig/README.txt`):
through wsl.exe on Windows -- a drive-path file, the chain's copy on `\\wsl.localhost` -- the hyperref merge printed,
with one unsaved highlight in the print, on 4215 and 4213 (master failed both); the tab's file was never written and
no copy was left. Natively, with his mutool.exe 1.28.5, every print failed, a clean PDF's too: the CRLF bug (the
section above), fixed since. By hand, 1.28.5 refuses the repaired copy with the same sentence and the print rules
print FULL. Re-run live on the CRLF fix (78868d1; the rig README's 'ROUND 2', 4 runs on 4215): natively the repaired
merge prints (written whole, links hidden, 2.1 s), with one highlight (the mark in the copy), the clean control
prints (appended); the WSL route still prints; master natively fails; the tab's file unchanged, nothing left in the
job folder, %TEMP% or WSL /tmp.

**Review (2026-11-25, `~/.claude-scratch/pdfpane/print-repaired/review.md`): land.** Its own probes
(`print-repaired/review-probes/`): a 3-file hyperref merge prints in place and through wsl.exe with the mark, links
hidden, the copy unrepaired; his file is never opened for writing (every save call grepped: `full` is set only from
printing's job); five endings (done, cancel, a failing chunk, a plugin reload, a crash then the sweep) leave nothing;
AES-256 and RC4 keep their password and permissions, a print-disallowed file still refuses. Its re-check of the CRLF
round: its own sweep of every reader of tool output finds no CRLF breakage left and no reader that relied on a '\r';
its CRLF wrapper breaks only prepare_print's three patterns on b280ec1, none on the fix. Its landing run 1984 OK,
59/0; the CRLF round's suite 1991 OK.

## ctrl+z of a mark PdfPane made and then edited  *(built 2026-11-25, branch `undo-edit`)*

**The bug (undo-line's review F2, RV9957/RV9958; class 1: a lying line on a normal session's path).** A mark made
this session with text (a note, or a highlight with a comment) is saved, its text edited by PdfPane and saved, and
ctrl+z pressed. `made` and `booked` still held the add's record: `flush_pending` booked the edit only into
`annots_by_page`. Under "claim", and under the default (no author: "keep" acts as "claim"), the edit moves the date;
once that read landed, `made` was unfit and ctrl+z said "your last saved mark no longer fits X (it was changed by
another program) -- not taken back". Under "keep" with an author the record does not move (mutool 1.23.10's
`setContents` + `update` leaves /M, measured), and neither does any record whose read has not landed: ctrl+z queued
a removal whose base was the ADD's text, said "will be removed", and the save orphaned it, "1 of your change(s) no
longer fit X (it was changed by another program)". PdfPane made that change. Nothing was lost; both lines lied about
the cause, the first also about what the save would do. And `unfit` is keyed by identity, which `made` and `booked`
share: a stale `booked` value refuses the `made` entry of the same mark, so both must move together.

**The rule** (design `~/.claude-scratch/pdfpane/undo-edit/design.md`, revision 3: attacked (U1), spec-checked).
A held record (`made` entry, `booked` value) stands for "the file's record of (page, obj) as last confirmed". Only
the flush that added the mark, and a flush whose script reports an edit of that OBJECT applied (`index in
done.changed`), move it. The script has just verified, inside the run and under the claim, that the object's record
was the edit's `mark.annot` (kind, colour, author, date, rects within NEAR_PT) with the base text. So every held
record with that object number that is `same_record` to `mark.annot` was the file's record just before PdfPane's
write; it becomes the run's read-back for its own (page, obj), text included -- if that read-back says the text the
script wrote (with the "Edited by" line under "keep"). Otherwise:
- another text in the read-back: another program wrote between our SAVED and the run's re-open (U1-1). Kept; the
  "(it was changed by another program)" refusal is true (1528);
- the object read back, but not on this entry's page: another program moved it. Kept, not `unconfirmed`; the true
  refusal stays (1529);
- nothing of the object read back (the report cut after SAVED and R-B's re-read failed, U1-2): kept, and its
  identity goes into `unconfirmed`. ctrl+z on it says "PdfPane: a save of that mark in X was never confirmed -- not
  taken back" and claims no cause (1527). A later edit of it, read back with its text, clears it where the
  unconfirmed save left the record as it was: always under "keep" with an author (1527 c), and under the default and
  "claim" when that save fell in the held record's own second (/M has one-second steps), which leaves the date as it
  was -- ctrl+z then queues the removal, true, as under "keep" (1527 "in the add's second, then an edit read back").
  Where that save moved the date, the held record is not the later edit's base, and the mark stays refused for the
  session -- the line still true, since PdfPane cannot tell whether that move was its own (1527 "default, then an
  edit read back", the add stamped long ago; declared below);
- a held record not `same_record` to `mark.annot` was not the file's before this write (another program changed or
  renumbered it): left exactly as it is, so the next read keeps it unfit (1525).

A save that cannot tell what it wrote -- "cannot tell" (in place, timed out after its append with SAVED lost,
`after_timeout`) or "may be damaged" (the same, its own append cut: no %%EOF at the end) -- marks every op it sent
`unsure` (a flag on the op, in the pending mirror and the hand-over), and puts every held record of an edited or
removed mark of it (same object, `same_record`) into `unconfirmed`. ctrl+z of such a `made` entry gets the same
"never confirmed" refusal; ctrl+z of an `unsure` op takes it back, as the save line's own remedy (Discard) would,
and says "PdfPane: took back that change -- PdfPane cannot tell whether X already has it" (1530, 1534); ctrl+y of
it, once it no longer fits the file as it reads (a Reload of PdfPane's own write), says "PdfPane: that change no
longer fits X as it reads now (PdfPane cannot tell whether its last save wrote it) -- not put back" (1533, 1534).
The flag is the op's, never the mark's: a later op of the same mark was never sent, and its take-back says "the note
is back to what is saved" (1532). A written removal discards its mark's identity from `unconfirmed` (not pinned by a
row). Nothing else rebases: no read, no queued edit, no failed or refused save, no orphaned edit.

**What ctrl+z does after a saved edit** (his decision): it queues the MARK's removal -- "<kind> will be removed on
the next save -- ctrl+z again to keep it" -- and the second ctrl+z keeps the mark with its edited text. A saved edit
was never a step on `made`; there is no "take back the edit".

**The fix** (fe2f85f; `core/viewer.py`, two ctrl+z lines in `core/pdfpane.py`). `flush_pending`'s edit loop calls
`_rebase_held(mark.annot, records, edits[index][1])` beside `_book` for each applied edit; `_rebase_held` rebases
`self.made` and every `self.booked` value by the gate above. The in-place branch's `R.TimedOut` handler calls
`_unconfirm(marks)` when `after_timeout` says "cannot tell" (or "may be damaged", the fix round).
`Viewer.unconfirmed` (a set, beside `unfit`); `undo_mark` returns STALE for a `made[-1]` in `unfit` or in
`unconfirmed`; the removal loop discards the removed identity. `PdfPaneUndoMarkCommand` says the "never confirmed"
refusal for a STALE `made[-1]` in `unconfirmed` (else undo-line's "(it was changed by another program)"), and "took
back that change -- PdfPane cannot tell ..." for an `unsure` op taken back onto `undone`. `_validate_marks`,
`redo_mark`, `_rebase_panels` and undo-line's other lines are unchanged; the redo command gains one refusal (below).
And `unconfirmed` crosses a plugin reload (5d45899, the coordinator's call after the build found the gap): `_CARRY`
carries it beside `unfit`, `take_carry` takes it back as a set of identities, `HANDOFF_FORMAT` 4 -> 5 with
test_wiring's shape 5 (boot_probe 13b reads the number and needs no edit). Without it the next generation's set was
empty, and the pre-fix lines came back after a plugin reload.

**The review's fix round** (4d63b89; review `~/.claude-scratch/pdfpane/undo-edit/review.md`, findings 1-4, each a
false line on the "cannot tell" path or its sibling "may be damaged", class 1, rare). 1: the take-back line was
keyed by the MARK's identity in `unconfirmed`, so an edit made after the advised Discard, never sent, said "PdfPane
cannot tell whether X already has it" (RV9961, row 1532): now `PendingMark.unsure` (a slot, default False;
`mark_to_item` writes it, `mark_from_item` reads it with .get; test_wiring's shape 5 `mark` list gains it, no
further format bump), set by `_unconfirm` on each op it sent, which adds only the held `made`/`booked` identities to
`unconfirmed` and then saves the mirror; the undo command tests `mark.unsure`. 2: ctrl+y after that take-back,
Reload having made the op stale against PdfPane's own write, said "(it was changed by another program)" (RV9963, row
1533): the redo command, before its STALE line, says "that change no longer fits X as it reads now (PdfPane cannot
tell whether its last save wrote it) -- not put back" when `undone[-1].unsure`. 3: a "may be damaged" save left the
same false lines once a Reload read PdfPane's own cut append (RV9964 "reload, eof", row 1534): `_unconfirm` runs for
it too. 4: "cannot tell what your last save left of that mark" was false after a later save of the mark that was
read back (under the default and "claim"; RV9962): the coordinator's wording, true in every state, "PdfPane: a save
of that mark in X was never confirmed -- not taken back" (1527 "default, then an edit read back").

**Rows.** `savenet_probe.py` 1521-1530 (787eb2e), 1531 (a9af1d9): 1521 {note, highlight} x {default, keep, claim} x
{read landed, not} in place, plus note/default/landed through W1 and through Save As (14 arms): ctrl+z says "will be
removed" and the save removes it, no "another program" anywhere; 1522 A edited twice, B once, then z z z z y; 1523 a
saved edit then Remove (save; z z) and edit + Remove pending (M7); 1524 the edit's save fails (planted
RendererError), one of two edits orphaned; 1525 another program's change after ours (read, not read), a renumbering
before ours, a change before ours; 1526 one object in two pages' /Annots, a note panel on the serial; 1527 the edit
written and its report cut in the walk (`slow_save(walk=4000)`, FLUSH_TIMEOUT 1.5 s) -- "never read back" under
default and keep, "then an edit read back", "an equal twin", "report cut, re-read succeeds"; 1528 another program's
write at `/*SPIN saved*/` (between SAVED and the walk's re-open); 1529 the object moved to page 2 by another
program, edited there; 1530 a "cannot tell" save, Reload, z z; 1531 1527's "never read back" state and 1530's, each
then a plugin reload (the real carry_out through JSON, attach, take_carry): ctrl+z still says "never confirmed" (or
"cannot tell whether X already has it" for the carried `unsure` op); and, from the review (38a315a): 1527 "default,
then an edit read back" (the refusal); 1532 a "cannot tell" save, Reload, Discard, a new edit, z (made and
pre-session notes); 1533 a "cannot tell" save, Reload, z y z (default, keep); 1534 a "may be damaged" save whose cut
append still reads, Reload, z y z. Red on 2f95cfe (before the fix; 787eb2e after the rebase onto 8351460): every
1521 arm, 1522, 1523 "saved edit, Remove, z z", 1524 "one of two edits orphaned", 1525 "theirs after ours, not
read", both 1526 arms, 1527 all but "an equal twin", 1530 -- exactly the R1 set plus 1527's "never read back" and
1530. Green on 0d6526b twice (each run: the 34 arm checks and each row's control-tab check pass, none fails). On the
rebased branch (5d45899) 1521-1531 green twice: the 36 arm checks and each row's control-tab check pass, none fails.
On the fix round (4d63b89) 1521-1534 green twice: 42 arm checks and 14 control-tab checks, none fails.

**Reverts** (each alone, a temporary edit, pycache purged, `PYTHONDONTWRITEBYTECODE=1`, 1500M cap; first on 0d6526b,
before the rebase, for 1521-1530 -- each turned exactly its rows of the design's table red -- and all again on the
fix round, 4d63b89, over 1521-1534). On 4d63b89, each turned red exactly: R1 the rebase off -> every 1521 arm, 1522,
1523 "saved edit, Remove, z z", 1524 "one of two edits orphaned", 1525 "theirs after ours, not read", both 1526
arms, 1527 all but "an equal twin", 1531 "never read back"; R2 `booked` not rebased -> 1521's arms
whose read landed (8 at t1527, the review's measure, with and without a forced date tie: in place, note and highlight
under every mode; W1; Save As), 1522, 1523 "z z", 1524
"orphaned", 1525 "not read", both 1526 arms, 1527 "report cut, re-read succeeds"; R3 the identity-only rebase (no
gate, no text test, no `unconfirmed`) -> 1525 "renumbered before ours" and "theirs before ours", 1527 both "never
read back" and "default, then an edit read back", 1528, 1531 "never read back"; R4 the gate by (page, obj) -> 1526
"one object on two pages"; R5 `made`/`booked` re-taken from every read -> 1524 "orphaned", 1525 "theirs after ours,
read" and both "before ours", 1527 "default, then an edit read back", 1528; R6 the rebase from the pending edit
before the write -> 1524 "the edit's save fails"; R7 no text test -> 1528; R8 no `unconfirmed` -> 1527 both "never
read back" and "default, then an edit read back", 1531 "never read back"; R9 `unconfirmed` when the entry's own
page has no read-back -> 1529; R10 `unconfirmed` not cleared by a confirmed rebase -> 1527 "keep, then an edit read
back"; R11 an unsure save marks nothing -> 1530, 1531 "cannot tell", both 1533 arms, 1534; R12 the rebase also for
edits outside `done.changed` -> 1524 "orphaned"; nosame (the gate without `same_record`) -> both 1525 "before ours",
1527 "default, then an edit read back"; noobj (the gate without the object number) -> 1527 "an equal twin"; nocarry
(the "unconfirmed" `_CARRY` entry dropped) -> both 1531 arms; fix 1 off (the take-back keyed by the mark's identity,
the op's identity in `unconfirmed`) -> both 1532 arms ("cannot tell whether X already has it" for an edit never
sent); fix 2 off (ctrl+y's unsure refusal dropped) -> both 1533 arms, 1534 ("(it was changed by another program)");
fix 3 off ("may be damaged" marks nothing) -> 1534 ("the note is back to what is saved", then "another program").
Logs and the revert edits: `~/.claude-scratch/pdfpane/undo-edit/build/logs/`, `build/revert.py`.

**Declared (class 3, design section 6).** A note panel keyed by (page, obj) is rebased by `_rebase_panels` without
the whole-record gate (pre-existing; its commit asks `same_mark` and `unchanged`, and since the note panel's item the
rebase takes only a read-back holding PdfPane's text). A `made` entry left `unconfirmed` stays refused for
the rest of the session -- under "keep" with an author a later edit of it, read back, clears it; under the default
and "claim" nothing does once its save moved the date (the review's finding 4), and that edit does when the save
fell in the record's own second (1527's tie arm) -- and meanwhile blocks ctrl+z from reaching older marks (Remove
by right-click still works). A Split View clone taking over a closed tab (`hand_over`) gets only the pending mirror
(its ops' `unsure` included), never `made`, `undone` or `unconfirmed`: the old restart-equivalent loss of undo, as
before. Another program's write in the gap between our SAVED and the re-open that
keeps OUR text and changes only author, colour or date is rebased (a gap of microseconds to milliseconds, in place
only). Another program's text-only change before his edit (record unmoved) is forgiven: ctrl+z removes a note that
holds only his text; one that moved the record is refused (1525 d). One object in two pages' /Annots: ctrl+z removes
page 1's entry only (M8). An edit made between a Save As's pre and its post stays pending against the old record. A
stale `booked` value of a removed mark whose number another program later gives to a new PdfPane mark marks that
identity unfit.

**Fixed (2026-11-26, branch `orphan-unsure`; was open: design section 9).** Master's orphan line was false on one
more path: a save that ends "cannot tell" whose append DID land, then Reload, then another save WITHOUT the advised
Discard -- the resent edit was orphaned with "not written (changed by another program)" and the tab said "1 of your
change(s) no longer fit X (it was changed by another program)", though PdfPane's own timed-out save wrote it
(throwaway probe 1596; a "may be damaged" save reaches it too, review RV9964 "reload, eof"). Nothing was lost: the
file holds the text, the console printed it. The fix (only the lines; what is written and orphaned is unchanged):
`orphan_causes` gives each orphaned op its cause -- "its page is gone" (an addition's page), else "PdfPane's own
earlier save may have changed it" for an op whose `unsure` is set AND whose flush-script reason PdfPane's own landed
write leaves (`OWN_WRITE_LEAVES`: an edit's "edited" -- "keep" with an author moves only the text -- or "another" --
the default and "claim" move the date and author; a removal's "gone"), else "changed by another program" -- and
`orphan_lines` says it on each console line (the tab's flush and a print's flush into its copy). An edited note
that is gone, or a removed note that changed, PdfPane's own write cannot explain: "another program", unsure or not.
The tab's line names a cause only when every op has it: all `unsure`, "N of your change(s) no longer fit X
(PdfPane's own earlier save may have changed it) -- they were not written; the console lists them"; none, master's
"(it was changed by another program)" line (a gone page included, as before); a mix, "N of your change(s) no longer
fit X -- they were not written; the console lists them and why". The print's header said "N of your unsaved
change(s) are not in the print": false for an unsure op whose earlier write landed (the copy holds it); now "...
were not added to the print -- they no longer fit X:". The read's hiding line names no cause and stays; ctrl+z's and
ctrl+y's refusals are not orphan lines (their `unsure` cases were fixed above). README's "a save before that writes
them a second time" (the "cannot tell" paragraph) said so of every op; measured by the review (its 7703), only an
addition is written twice, an edit or a removal is orphaned: README now says that.

Its review (2026-11-26, `~/.claude-scratch/pdfpane/orphan-unsure/review.md`, throwaway rows 7701-7713 in
`orphan-unsure/rv/`) found the first wording false on a reachable path (F1, class 1): `note_annotation` amends an
unsure op in place and the flag stays, so after "cannot tell", an edit of the same note to "t3", Reload and a save,
the console said "PdfPane cannot tell whether an earlier save already wrote it -- your text: "t3"" though no save
sent "t3"; the cause above is its wording, true for an amended op. F2: `unsure` overrode a reason PdfPane's write
cannot give (an unsure edit of a note another program's file no longer has said "cannot tell"); the
`OWN_WRITE_LEAVES` test. F3: the print's header. Checked against `_FLUSH_JS`'s `found()`: its reasons are "gone" (no
object, its page out of range, or no entry of the number on the page), "another" (kind, colour, author, date or
rects differ), "edited" (the text differs from the base), and "page" for an addition only; an addition is never
orphaned by its own earlier write (it is written again), so it has no entry. Declared, not here: the note panel's
"changed by another program while you typed" and "that note is gone" after a landed "cannot tell" save (the review's
(6)), and the broader pre-existing case where another program's edit moves /M and the panel says "that note is gone"
(the review's row 7711) -- filed together as their own item, built 2026-11-26 ("The note panel's Enter"). Its re-check on a4f6c50: land -- F1-F3
and the README closed on its own rows (7702, 7703, 7705, 7707, 7713); behaviour identical to master; `OWN_WRITE_LEAVES`
checked against `found()` again; two reverts red on exactly their arms. Declared (class 3): "gone" for an unsure removal
also covers one whose page another program deleted; the line says only "may have", so it stays true.

Rows: `savenet_probe.py` 1535 -- "cannot tell" (1596's setup), "cannot tell, keep" ("keep" with an author: the
script's "edited"), "may be damaged" (RV9964's "reload, eof": the append cut before its final %%EOF, mutool still
reads "t2"), "mixed" (a highlight's edit a "cannot tell" save sent, a note's edit another program overwrote: each
console line its own cause, the tab's line the mix's), "amended" (F1, RV 7707) and "unsure, then gone" (F2, RV 7702:
another program's file without the note; "another program" on both lines); each checks the op was `unsure` before
the save and the file held "t2" before and after it. Red on master f2354f8: "cannot tell", "may be damaged",
"mixed"; red on ea31296 (the first wording): all five arms then present ("cannot tell, keep" came with the fix
commit). Reverts on the fix (bytecode purged, `PYTHONDONTWRITEBYTECODE=1`), each red on exactly these arms: the
`unsure` test off -> every arm but "unsure, then gone"; the mix said as all unsure (`elif unsure:`) -> "mixed"; the
first wording ("cannot tell whether an earlier save already wrote it") -> every arm but "unsure, then gone"; the
`OWN_WRITE_LEAVES` test off -> "unsure, then gone"; "edited" dropped from its "note" entry -> "cannot tell, keep".
`print_probe.py` T7c, the marks arms and EOF-P2 test the new header. Logs:
`~/.claude-scratch/pdfpane/orphan-unsure/logs/` (`r2-*`).

**Review (2026-11-25/26, `~/.claude-scratch/pdfpane/undo-edit/review.md`): land after its fix round.** Its first round
found four false lines on the "cannot tell" path and its sibling "may be damaged" (RV9961-RV9964,
`undo-edit/rv/rv-rows.py`); the fix round closed them (the per-op `unsure` flag, ctrl+y's refusal, "may be damaged"
unconfirming too, the never-confirmed refusal). Its re-check on the branch rebased onto 5fbc92c: RV9957/RV9958 (the bug)
and RV9961-RV9966 true; seven new checks true -- an amended pending edit after a "cannot tell" save (RV9967), a Split
View clone taking over in 1530's state with the flag carried by the pending mirror (RV9968), a plugin reload in 1534's
state (RV9969), a "cannot tell" save whose append did not stay, then a read-back clearing `unconfirmed` (RV9970); rows
1521-1534 twice; three reverts each red on exactly its rows; its landing run 1991 OK, 59/0. Declared (class 3,
pre-existing, master's): a clone heir's ctrl+z after the pending ops says "nothing left to undo -- marks made before this
session are part of the document" though the note was made this session -- undo is not handed over to a clone heir.

## undo's line: ctrl+z and ctrl+y say what the next save does  *(built 2026-11-25, branch `undo-line`)*

**The bug (RV9905, seen by class1-ab's review on master 6e62f07; class 1: a lying line on a common action).**
ctrl+z right after Remove on a saved note said "PdfPane: text will be removed on the next save -- ctrl+z again to
keep it"; the removal had been taken back, and the next save kept the note (the file after it held
['alpha2', 'beta']). `PdfPaneUndoMarkCommand` gave the "remove" wording -- written for a SAVED mark whose removal
undo has just queued -- to every "remove" op, also one undo took off the pending list.

**Every line undo and redo say, on master, against what the next save writes** (rows below; each saves with one
more mark elsewhere, so the save truly writes):

| Case | What it does to `pending` | Line on master | True? |
|---|---|---|---|
| ctrl+z of a pending addition | pops it (to `undone`) | took back one highlight -- ctrl+y to put it back | TRUE: not written |
| ctrl+z of a pending edit | pops it | took back one text (one highlight) -- ctrl+y to put it back | FALSE: the mark stays, only the edit goes |
| ctrl+z of a pending removal | pops it | text will be removed on the next save -- ctrl+z again to keep it | FALSE: the save keeps it (RV9905) |
| ctrl+z of a mark saved this session (`made`) | queues its removal | highlight will be removed on the next save -- ctrl+z again to keep it | TRUE: removed, also a mark whose text PdfPane edited and saved since (F2, fixed: "ctrl+z of a mark PdfPane made and then edited") |
| ctrl+z twice on it | the second pops that removal | highlight will be removed on the next save -- ... | FALSE: the save keeps it |
| ctrl+y of an addition | puts it back | put back one highlight | TRUE: written |
| ctrl+y of an edit | puts it back | put back one text | FALSE: the mark never left, the edit comes back |
| ctrl+y of a taken-back removal (also after ctrl+z twice) | queues it again | removing one text | TRUE: removed |
| ctrl+y with nothing undone (also after any save: `flush_pending` empties `undone`) | nothing | nothing to redo | TRUE |
| ctrl+z with no marks at all | nothing | nothing to undo | TRUE |
| ctrl+z with marks in the file, nothing pending and no addition saved this session (a saved edit or removal is not in `made`) | nothing | nothing left to undo -- marks made before this session are part of the document; right-click one to remove it | TRUE |
| ctrl+z after a save that wrote an addition | queues the last written addition's removal | the "will be removed" line | TRUE (the `made` row above) |
| ctrl+z refused: the saved mark's number names another mark (M3, K6) | nothing | the read's hiding line: "1 of your change(s) do not fit X as it reads now -- hidden; a save tries them against the file and lists any that no longer fit" | FALSE: nothing was queued; the save tries and lists nothing |
| ctrl+y refused: the undone entry does not fit (M3, K6) | nothing | the same hiding line | FALSE: the same |
| either key while the tab is saved or read back | nothing | "X is being saved / read back -- mark again in a moment" | TRUE (row 149) |
| ctrl+z refused: a save of that mark was never confirmed (never read back, "cannot tell" or "may be damaged"; undo-edit) | nothing | a save of that mark in X was never confirmed -- not taken back | TRUE (1527, 1530, 1534) |
| ctrl+z of an op sent by a save that cannot tell ("cannot tell", "may be damaged"; undo-edit) | pops it | took back that change -- PdfPane cannot tell whether X already has it | TRUE (1530, 1534); a later op of the mark, never sent, says its own line (1532) |
| ctrl+y of that op once it no longer fits (undo-edit) | nothing | that change no longer fits X as it reads now (PdfPane cannot tell whether its last save wrote it) -- not put back | TRUE (1533, 1534) |
| ctrl+z after Remove; ctrl+y after Remove of a pending mark | (as above) | Remove's own sync line ("text will be removed -- ctrl+s to do it, ctrl+z to keep it"; "took the highlight back -- it was never saved") stays up SYNC_STATUS_MS, 6000 ms, beside the true line and past it (a status message lasts 4-5 s) | FALSE (the review's F1) |

**The fix** (d500932; only the lines -- what undo and redo do is unchanged). A removal taken back says
"PdfPane: <kind> kept -- ctrl+y to remove it": the command tells it from a queued one by whether the returned mark
is on the pending list. An edit taken back says "PdfPane: the note is back to what is saved -- ctrl+y to put the edit
back", its redo "PdfPane: put back the note's edit". The refusals say "PdfPane: your last saved mark no longer fits X
(it was changed by another program) -- not taken back" and "PdfPane: that change no longer fits X (...) -- not put
back" ("that change": an undone entry can come from Discard or a Remove of a pending mark, not only ctrl+z). The
read's hiding line stays where it is true, at a read.

And Remove's own line goes with the act it announced (24fc1fa, the review's F1): `remove_annotation` records its
line's generation (`mark_line_gen`, -1 until Remove says one) after each of its two `_set_sync_status` calls, and both
commands, after an undo or redo that ran (neither None nor STALE), call `clear_sync_status(mark_line_gen)`. That is
the generation-gated clear the expiry timer already uses ("take the message down, unless a newer one has replaced
it"), so it takes down only Remove's line, and only while it is the current one.

**F2, the edited mark: fixed** (the review's; its own design, `~/.claude-scratch/pdfpane/undo-edit/design.md`,
and section "ctrl+z of a mark PdfPane made and then edited"). A mark made this session, saved, then its text edited
and saved: `made` and `booked` kept the add's record. The edit moves the record's date under "claim", and under the
default (no author, so "keep" acts as "claim"); under "keep" with an author it moves only the text, author and date
untouched (mutool 1.23.10's `setContents` + `update`, measured 2026-11-25), so "every edit moves the record's date",
said here before, was false. ctrl+z then either queued a removal against the add's text that the save refused as "no
longer fit (it was changed by another program)" -- every "keep" arm, and the flush's re-read not landed yet -- or,
once a moved record was read, was refused with "your last saved mark no longer fits X (it was changed by another
program)". PdfPane changed it; nothing was lost. The review's prototype: `~/.claude-scratch/pdfpane/undo-line/rv/`
`proto-made-rebase.diff`.

**Rows.** `savenet_probe.py` 1511-1518 (4ad287b, 068e263, 2c75e0c): the real commands, then a save, and the file
after it. 1511 RV9905 (Remove, ctrl+z: "text kept", Remove's line gone; the file keeps 'beta'); 1512 ctrl+z twice on a saved highlight ("will be
removed", then "highlight kept"; the save keeps it); 1513 ctrl+z of an edit (the saved text kept); 1514 its ctrl+y
(the edit written); 1515 and 1516 the refused ctrl+z and ctrl+y (row 198's stale `made` and `undone` entries: the
mark that took the number kept, no "no longer fit" line from the save); 1517 the lines that were true, each against
the save; 1518 Remove of a pending highlight then ctrl+y ("put back", Remove's line gone, the save writes it) and its
arm "a newer line stays" (a sync line set after Remove's is left up). Red on master: 1511-1516; 1517 green. 1511 and
1518's first arm were red again on 0ef9968 (Remove's line still up); its second arm green.

**Reverts** (each alone, pycache purged, `PYTHONDONTWRITEBYTECODE=1`). On d500932 (the line fix before the rebase
onto 6fc8bcf; 0ef9968 after it): the pending check off -> 1511 and 1512 red; the edit's ctrl+z line off -> 1513 red;
its ctrl+y line off -> 1514 red; either refusal back to the hiding line -> 1515, 1516 red; 1517 green in all five. On
24fc1fa: ctrl+z's clear off -> 1511 red; ctrl+y's clear off -> 1518's first arm red; ctrl+y's clear without the
generation -> 1518's "a newer line stays" red. Each red on its own rows only.

**Review (2026-11-25, `~/.claude-scratch/pdfpane/undo-line/review.md`): land after its fix round.** Its own case table
and rows (RV9951-RV9959, `undo-line/rv/`): every new line true against the file after the next save; the pending,
undone and made states after every step and the files after every save identical on master and the fix; the rebase
onto 6fc8bcf keeps rows 1506-1507 and 1511-1518; its F1 (Remove's line standing 6000 ms beside the undo's) closed by
the generation-gated clear (RV9955 reads '' at 0 ms; a newer line stays, RV9959); its landing run 1959 OK, 59/0, boot
272/272. Its F2 (a mark made this session, saved, its text edited and saved, then ctrl+z) is its own fix, designed
separately (`~/.claude-scratch/pdfpane/undo-edit/`). Declared (class 3): ctrl+z of a pending removal that another
program's change made stale says "<kind> kept", and the ctrl+y it offers is then refused; a sticky note is "text" in
"text kept" (every mark line's `kind.lower()`) but "the note" in "the note is back to what is saved"; a ctrl+z that
undoes a LATER act still takes Remove's line down while that line is true (Remove beta, add a mark, ctrl+z: the add
goes and "text will be removed -- ctrl+s to do it, ctrl+z to keep it" is cleared though beta's removal is queued;
nothing false is shown, the strike-through and hover still say it).

## EOF: one rule for "a complete PDF on disk", and lines that say only what PdfPane observed  *(built 2026-11-25, branch `eof-core`)*

**The defect (spec `~/.claude-scratch/pdfpane/eof/design.md`, revision 4 + 4b; master 6e62f07; classes 1 and 2).**
`complete_on_disk` and `renderer._ends_with_eof` asked whether `%%EOF` appears anywhere in the file's last 2 KB. An
incremental append cut short leaves the previous revision's marker inside that window, and a PdfPane mark is 0.9-1.8
KB, so every cut point of one mark's append passed (44 of 44). (a) The poll reloaded a cut file by itself, with no
line; (b) the geometry verdict called it healthy; (c) every save onto a file mutool had to repair failed with mutool's
refusal, shown as "unwritable ... save again" (false, and futile); (d) a larger cut entered WRITING, whose line "a
build may still be writing it -- once it is done, PdfPane: Reload reads it" is false when nothing writes; (e) a file
mutool repairs at open but which ends with `%%EOF` loaded as healthy with no word. His decision of 2026-11-25: "Ship
the core, drop both" -- no loss test (no object scan, no "cannot tell" load line) and no full-copy Save As.

**The rule** (C1, C3). A file on disk is a complete PDF when its bytes END with `%%EOF`, followed only by PDF
whitespace (ISO 32000-1 7.2.2: NUL, HT, LF, FF, CR, SP). `renderer.ends_with_eof(path)` reads the last 4 KiB; when
that is all whitespace, the rest of the last 1 MiB in one read (4 KiB steps over drvfs took 146-159 ms against about 6
ms); then the 5 bytes before the first non-whitespace byte, so a marker split across the block's edge is found -- at
most 3 reads. True, False, or None when the file cannot be read now (no verdict, falsy). Anything else after the
marker is False (`%EOF`, `%%eof`, ^Z, a comment, junk); more than 1 MiB of whitespace is False (C-L2).
`viewer.complete_on_disk` returns it (tri-state, the seam rows raise through); `viewer.ends_with_eof` is gone, and
`renderer._ends_with_eof` with it. Every reader asks it: the poll's tick (None: no decide, nothing cached, the next
tick reads again), `Viewer.decide` (None returns at once), `ask_reload_after_save` (None drops the ask, C-L11),
`_answered` (below), Q-ACT's `retry_wanted`, `his_reload_landed` and `overwritten_gone` (None is not complete),
`after_timeout` (None is "cannot tell", as shipped), the geometry verdict, the no-`%%EOF` warning's clear, and
`_failed_cause`.

**The verdict and the load lines** (`_geometry_verdict`; C7, C27). A reading mutool had to repair is never healthy --
the stale-`startxref` repair is not "over nothing": mutool then refuses every incremental save onto the file. It
raises a DamagedDocument with `repaired`, recoverable when the page tree agrees with itself (otherwise the open fails,
and its line ends "-- the pages mutool found do not match its page count"). Not repaired but `ends_with_eof` False: a
recoverable DamagedDocument with `no_eof`. The lines, held on the page line for the tab's life (his H1), say only what
was observed:

- `thesis.pdf: mutool had to repair it to read it` (46 characters; every pdfunite output, C-L21);
- `thesis.pdf does not end with %%EOF, and mutool had to repair it to read it` (74; master said "is damaged (mutool
  had to repair its xref); page count and layout may be wrong" -- C27, the coordinator's call, listed for him);
- `thesis.pdf does not end with %%EOF: it may be cut short or have bytes after its end` (83: mutool reads such a file
  unrepaired through a `startxref` in its last 1 KB; the two causes cannot be told apart).

A repair made only by the outline walk (REPAIRED 0) is no evidence (C-L15). The walk's outline travels on the damaged
verdict (`e.outline`, C-L23); `no_eof` and the outline reach `_loaded` / `_reloaded`; a save (in place or Save As)
that leaves `%%EOF` at the file's end clears the no-`%%EOF` line (C-L12). `_resume_short`'s `opens()` and
`pdfpane._verdict` take a recoverable DamagedDocument as "opens".

**The save side** (C21, C25, C26). mutool refuses an incremental save of a file it had to repair ("Can't do
incremental writes on a repaired file"); `_REPAIRED_SAVE_RE` reads the run's raw stderr and stdout (never the cut
error text), in place and on W1's `W1_NOT_SAVED`, and raises `RepairedFile` (a Said, `save_cause` "repaired"): the
console line `mutool refused to add to thesis.pdf: "Can't do incremental writes on a repaired file" -- nothing was
written`. The refusal comes only when mutool refused: a lazily repaired file whose save works just saves. On a Save
As, `write_copy` names it by the tab's file ("a copy of thesis.pdf"), never PdfPane's temp copy. `_failed_cause` gives
"no eof" for a changed file that does not end with `%%EOF` and "unread" for one that cannot be read, then the error's
`save_cause`; a Save As refused for "repaired", "no eof" or "unread" is refused at the PDF (no `named`). The save
lines, none with a remedy (his F15 "shorter line": the bar names the file, the console keeps mutool's sentence):

- `PdfPane: your 1 mark is not in thesis.pdf yet -- mutool refused to write it (see the console)` (93; 2 marks 97);
- `PdfPane: your 1 mark is not in thesis.pdf yet -- at the last save attempt thesis.pdf did not end with %%EOF`
  (107/109);
- `PdfPane: your 1 mark is not in thesis.pdf yet -- at the last save attempt thesis.pdf could not be read` (102/104).

The last two name what the save attempt found, as the other held reasons do: the line is held until the marks are
written, and a build that finishes meanwhile leaves a file that does end with `%%EOF` (the review's F2; the spec's
"changed on disk and does not end with %%EOF" was then false).

**Printing** (the review's F1 and F4; C-L8 fixed since). `printing._run` reads the geometry verdict too: a
recoverable DamagedDocument prints on its boxes, as the tab opened on them (the build first failed every repaired or
no-`%%EOF` PDF there -- an unrequested change, fixed). A repaired file's print copy, which mutool will not add to, is
written whole instead, so its unsaved marks and its print rules are in the print ("A repaired file prints, with its
marks", above); the marks stay pending. Every other marks failure keeps master's "save (ctrl+s) and print again".

**WRITING's tiers** (C4, C6, C11, C24). Nothing on disk tells "still being written" from "cut and finished", so each
line names its evidence: the poll's own observation (`_observed`, `_seen_at`, set only in `_tick_disk` at a new
`(mtime_ns, size)`; not carried, C-L18) and PdfPane's own stopped save (`_stopped_at`, set at "may be damaged",
cleared by `_loaded` and by `_reloaded` at a landing, never at a dropped answer). First match wins:

- `unread` -- the tick last saw the file change and could not read it: `PdfPane: thesis.pdf changed on disk and could
  not be read just now` (66), not held;
- `stopped` -- the file as PdfPane's stopped save left it: `PdfPane: thesis.pdf on disk does not end with %%EOF ever
  since PdfPane stopped its save -- it may be damaged` (108), held once the save line no longer says "may be damaged"
  (`set_save_status` / `clear_save_status` end with `_resay_writing`, by `viewer_of`; H3, the coordinator's call);
- `quiet` -- no change seen for `WRITING_QUIET_S` (30 s, his): `PdfPane: thesis.pdf on disk does not end with %%EOF
  and has not changed for 30 s -- it may be cut short or have bytes after its end` (131), held (his), posted once by
  the tick's quiet edge and taken away when the file changes (E5 F4);
- `writing` -- otherwise: `PdfPane: thesis.pdf on disk does not end with %%EOF` (51), not held.

No tier line names Reload. Under the write-nothing warning every WRITING reply is the warning's own line, and no
tier line is held. A file without `%%EOF` is never reloaded by itself; the renderer arm re-reads its own claimed
bytes once, with no tail read. Forward search is as shipped: a press is kept silently in every WRITING tier, the
latest replacing. Find All's waiting line renders `%%EOF` (master's literal gave "%EOF"), and in the `unread` tier
says "changed on disk and could not be read just now". The ask's Reload answered: None gives `PdfPane: thesis.pdf
could not be read just now -- it was not reloaded` (no decide); False runs `decide(now, False)` -- CHANGED becomes
WRITING and that state's reply is said, unless the file is exactly the claim again (the put-back: CLAIMED, no line);
no reload either way.

**The carry.** `_CARRY` gains `warning` and `no_eof`, so the load line crosses a plugin reload; `HANDOFF_FORMAT` 3 ->
4 (test_wiring `SHAPES[4]`). **To tell him:** the bump drops one hand-over at his update -- the password is asked
again and undo is lost (no users before 1.0). boot_probe's 13b plants the tree's number plus one, read from viewer.py.

**Commits** (on 6fc8bcf): fixtures e6cb92e; rows, red first, 8a09f31; the rule, its readers and the verdict's load
lines 0ebb8b8 (the plan's steps 1 and 2 in one commit: the verdict reads the rule, and the old test is not kept beside
it); the save side fbdf694; the carry 3214428; the tiers 6628350; docs 1ee9e7b; the review's fix round: rows f431538,
the code 371489b.

**Rows.** Unit: test_renderer U1 (True, False, None), U1b (at most 3 reads), U2 (repaired, cut + repaired, no
`%%EOF`), U2b (pages disagree), U3 (the 44 cut points of the 3-note append: 3 complete, none healthy), U5 (the refusal
in place and through W1 on the stale, NUL, cut and pdfunite fixtures), U6 (`_resume_short`); U7 in test_declined (the
four tier lines, "45 s" from the constant, `unreadable_line`), test_savenet (the three save lines for 1 and 2 marks,
tab and clone, with and without a Viewer, and their lengths) and test_listing (the waiting lines); the updated pins
(test_renderer's broken-xref, truncated, p4 and ot1 rows; test_declined's writing line; test_savenet's table;
test_timed_save t11; test_wiring `SHAPES[4]`). `disk_probe.py` EOF-TEXTS, EOF-T1, EOF-T1S, EOF-T3, EOF-T3B, EOF-T4,
EOF-T5, EOF-N1, EOF-N3, EOF-N4, EOF-F4, EOF-DECIDE-NONE, EOF-CARRY, EOF-2, EOF-4, EOF-9, EOF-11 and
EOF-STOPPED-DROPPED; `savenet_probe.py` 8804 (the held "no eof" line once the build ends), 9901-9903 (9901/9902's Save
As read on both streams: no traceback names the temp copy), 9906-9912, 9990, 9991 (9909 (C) is EOF-8b, 9911 EOF-7
Q-ACT, 9912 EOF-10 `his_reload_landed`), rows 265 t11 and 324 (D24) on the new lines; `print_probe.py` EOF-P1 (a
pdfunite output and the 30 % cut print, no marks) and EOF-P2 (a repaired file with a mark); boot_probe 13b. Fixtures:
`tests/fixtures/eof/` -- derived by `tests/fixtures/build-eof-fixtures.py` (mutool only, fixed dates; a rerun is
byte-identical but for the second /ID mutool writes into outline+mark.pdf's append and its 90 % cut) and captured
bytes (two pdfunite outputs, a LuaTeX mid-build file, a LuaLaTeX fatal leftover, two lazily repaired files); no row
needs pdfunite, TeX or gs, and the mutool rows skip loudly without it.

**Reverts** (each applied alone to the build's tree, its rows run, the file restored; pycache purged,
`PYTHONDONTWRITEBYTECODE=1`, under a 1500M cap; `~/.claude-scratch/pdfpane/eof/build/reverts.py`, log
`reverts-final.log`): 49 of 49 red. Unit: U1 a 1,024-byte window, the 2 KB "in" test, no 1 MiB bound, no split read;
U1b a 4 KiB loop; U2 rev 1's "agree and %%EOF -> healthy", a clause appended to the repaired line, "%%EOF" in the
%-formatted literal, branch 2 dropped; U2b the suffix dropped; U3 the 2 KB rule, "repaired + agree -> healthy"; U5 no
regex, the regex on the error's text (W1); U6 opens() unwrapped; U7 a literal "30 s", "%%EOF" in declined's literal,
master's listing literal, the rev3 bar text; t11 a plain RendererError. The carry: the `_CARRY` entries (EOF-CARRY and
test_wiring's shape row); 13b the fixed 3 -> 4 plant. disk_probe: `_resay_writing` a no-op (EOF-T3, EOF-T3B, and
savenet 9906); the F4 re-say, the unread tier and Find All's unread reads (EOF-F4); `complete is None` dropped from
decide's guard (EOF-DECIDE-NONE); None cached at the tick (EOF-N1); the quiet edge (EOF-T1); a press dropped in the
stopped tier (EOF-T1S); `_seen_at` stamped in `_enter` (EOF-T4); master's stale-branch tail read (EOF-T5); the clear
removed (EOF-N3, EOF-2); tier replies under OVERWRITTEN (EOF-N4); branch 2 dropped (EOF-2); `_seen_at` not restamped
at a change (EOF-4); the 2 KB rule (EOF-9); the rule without its whitespace (EOF-11); the `_stopped_at` clear above
the dropped-answer return (EOF-STOPPED-DROPPED). savenet_probe: `_answered` master's branch (9909 A, B); None answered
as False (9909 C); an up-front refusal on a repaired load (9910); the refusal named by the temp copy (9901); the 2 KB
rule (9903, 9911, 9912); Save As mapping "no eof" / "repaired" to "changed" / "copy failed" (9901, 9991);
`_failed_cause` without "no eof" (9990); None as "changed" (9908); the rev3 bar text (9901); `_verdict` without the
recoverable check (9907). Red on 6fc8bcf before the code: every new unit row; every disk row but EOF-11 (a control);
every save row but 9907 (master calls both files healthy); 13b passes there (relative). The review's fix round
(f431538 rows, red on 1ee9e7b; 371489b the code; `reverts_fix.py`, `reverts-fix.log`): 5 of 5 red --
printing without its DamagedDocument handler (EOF-P1, both files); the "repaired" branch removed (EOF-P2: master's
"save (ctrl+s) and print again", nothing printed); the present-tense "no eof" line (8804, 9990, 9991, U7); the
"just now" unread line (9908, U7); `write_copy` without `from None` (9901, 9902: "During handling ...
pdfpane-saveas-").

**Class 3, declared** (spec section 7): C-L1 (an internal `%%EOF` at a writer's end for a moment), C-L2, C-L3 (junk
or ^Z after `%%EOF`, or not a PDF, reads "cut short or have bytes after its end"), C-L4 (a build paused over 30 s
holds QUIET), C-L7, C-L9, C-L10,
C-L11, C-L12, C-L13 (a Save As copy of a no-`%%EOF` or repaired file is a byte copy; the load line still names the old
file), C-L14, C-L15, C-L16, C-L17, C-L18, C-L20, C-L21, C-L23, C-L24.

**Open for him:** H3 (STOPPED held after a Discard, a ctrl+z or a second ctrl+s); C27 (cut + repaired keeps only the
facts); R1's answers (VERIFY §20); the "no eof" / "unread" wording as the attempt's finding (the coordinator's call);
C-L8 (class 2, not class 3 -- the review's re-check: every pdfunite merge of hyperref documents failed to print, and
a repaired file with marks printed without them) is FIXED by his decision: the print copy is written whole on mutool's
refusal ("A repaired file prints, with its marks", above). Live checks: VERIFY §20, R1 and R2 ([dev rig]).

**Review (2026-11-25, `~/.claude-scratch/pdfpane/eof/review.md`): land after the fix round.** Its own probes (real
mutool, pdfunite and pdflatex; `eof/review-probes/`): a real pdflatex build with a 36 s pause holds QUIET at 28.9 s and
reloads at the end with no line; cut appends at 15/50/97 % stay WRITING with no Reload, then the full file reloads
(master reloads each cut); an unreadable file at the ticks gives the `unread` reply, then reloads when readable (master
never reloads); a plugin reload on a cut tab keeps the warning and WRITING (master loses the warning); a pdfunite output
with a mark: ctrl+s and Save As give the 93-char line, no target, the source untouched. Its findings F1 (printing broke
on every repaired / no-%%EOF file), F2 (the held 'no eof' line went false once the build completed), F3 (VERIFY R1's
recipe), F4 (printing a repaired file with marks advised ctrl+s) and the rig's temp name in the traceback: closed by the
fix round (re-checked on its own probes; two reverts red). The fix round's print without the marks, and its "not in
the print" notice, are gone since: C-L8's fix writes them into the copy ("A repaired file prints, with its marks",
above).

## The post-save walk holds its page: no SIGSEGV on a page of commented marks (class-1 (A))  *(built 2026-11-25, branch `class1-ab`)*

**The bug (the class-1 triage, `~/.claude-scratch/pdfpane/class1-triage/README.txt` (A); master 6e62f07, real mutool
1.23.10; class 1 on W1, a false line and a save that never succeeds).** A save that adds or edits a mark on a page that
already holds dozens of commented annotations made mutool die of SIGSEGV after SAVED, in the walk that reads the
records back. Through W1 (his default: a drive-letter PDF in wsl mode) `|| frame 73` read the crash as "not saved":
the mark stayed pending, the file untouched, the line "your 1 mark is not in x.pdf yet -- the last save attempt found
it unwritable (see the console); save again when it can be written", and every save again failed the same way. In
place R-B already kept the file right (written once, out of `pending`), but the mark was not booked into `made`
("could not be read back"), so ctrl+z could not take it back that session. No mark was lost. Triage frequencies (W1,
one note added): commented highlights at 60/100/200 a page 9 of 9 crashed; random notes of 20-400 characters 0/18 at
<= 20, 1/6 at 30, 4/6 at 50.

**The root cause: the walk did not hold the Page.** `_WALK_JS` read `d.loadPage(p).getAnnotations()`; an annotation
does not keep its page alive in MuJS, so a GC cycle in the record loop freed the Page, and `getRect` /
`getQuadPoints` on its annotations read freed memory. Whether it crashed depended on whether a cycle landed in the loop
and what reused the block -- the allocation volume, which the note count and length and the script's path and size
set, which is why the 2026-11-19 measurement (R2-1, below) read it as a matter of path length. The triage's 10-line
pure-mutool reproduction (`class1-triage/probes/minimal/`): unheld + `gc()` rc 139 3 of 3, held rc 0 3 of 3. The tab's
own read (`_ANNOTS_JS`, `var page = doc.loadPage(i)`) never crashed (42/42).

**The fix** (40c3bbc). The walk holds the page in `pg` for the loop: `var pg = null; try { pg = d.loadPage(p); an =
pg.getAnnotations(); } catch (e) { an = []; }` -- `loadPage` stays inside the try, as before. `_FLUSH_JS` and R-B's
`_RECORDS_JS` both take the walk. **The sweep** (every mutool JS string in the repo, `git grep loadPage` and the
page-child calls: a `loadPage(...)` result used unheld while its children are used), each now holding its page:
`tests/test_renderer.py`'s two signed-note scripts (`doc.loadPage(0).createAnnotation('Text')`),
`tools/harness/savenet_probe.py`'s `OTHER_APPEND_JS` (`createAnnotation("Square")`), and `tests/test_picture_scan.py`'s
beginTile pin (`doc.loadPage(N).toDisplayList(false).run(...)`: a display list does not borrow its page, so this one
was not the bug's shape; held so the pin's crash can only be beginTile's -- it still crashes). Every other site
already held its page (`_GEOMETRY_JS`, `_ANNOTS_JS`, `_FLUSH_JS`'s `found` and additions, `_LINKS_JS`, `_TINT_JS`,
`_PICTURES_JS`, `_COPY_JS`; the fixture builders and `scan-build-5bea892.js`, test_pictures, test_picture_scan's other
scripts, annot_probe, listing_probe). test_renderer's p15 pins `_WALK_JS`'s new
hash; the comments in `_cut_short`, test_timed_save and savenet_probe 265 that called the crash a matter of path
length say it was the unheld page. W1's `|| frame 73` still reads any crash after SAVED as "not saved". **Declared (class 3, my call, 2026-11-26):** W1
reads a mutool exit != 0 after SAVED as 'not saved' (frame 73): the mark stays pending, x.pdf untouched, and the
bar's 'found it unwritable' is false. No reachable trigger since 40c3bbc (the w1-crash triage 2026-11-26,
`~/.claude-scratch/pdfpane/w1-crash/README.txt`: 76 real W1 flushes on 19 fixtures, GC-forced included, rc 0;
nothing after SAVED can throw that did not already succeed before it; stdout ENOSPC exits 0; a timeout or kill
gives no frame). It is reopened by a console line 'did not save the annotations on the working copy ...' that
carries a crash or a JS Error.

**Rows.** `savenet_probe.py` 1506 (0c45347), six runs: one highlight saved on a page of commented highlights
(`commented_highlights`: a mutool script that holds its page, comments of 20-400 characters, seeded), in place and
through W1 (`REAL.w1_applies` forced: on Linux the real `_W1_SH` runs through sh natively). "reviewed": 200 comments,
as the harness runs it; "GC planted": 60 comments with a collection forced at the walk's first record of each page and
the freed memory reused (`gc_in_walk`, in `_FLUSH_JS` and `_RECORDS_JS` only); control: 5 comments. Each: the mark
written once and booked (`made` 1), nothing pending, no save line, no "could not be read back", no "Segmentation".
Red on master on all four non-control runs (W1: file 200 -> 200, pending 1, "unwritable"; in place: 200 -> 201, made
0, "could not be read back"); the controls green.

**Reverts** (the walk's unheld call back, alone, on 9c19ffe; pycache purged, `PYTHONDONTWRITEBYTECODE=1`, the gate's
TMPDIR path length; output in `~/.claude-scratch/pdfpane/class1-ab/work/revA-*.log`): 1506 red on exactly the four
non-control runs, 3 of 3 (4 "Segmentation fault" lines a run); the controls green. Green on the fix.

**No live check.** The script runs unchanged through wsl.exe on the same mutool 1.23.10; the rows run it natively,
both routes, on real mutool.

**Review (2026-11-25, `~/.claude-scratch/pdfpane/class1-ab/review.md`): land.** Its own sweep (loadPage, findPage,
the page-child calls, every script with openDocument or scriptArgs) found no unheld page left; a pure walk with a forced
`gc()` on 120 long notes: the old line SIGSEGV 3 of 3, the fix rc 0 3 of 3; its edit row (one note's text on a page of
sticky notes, 120 and 150 notes): master 'could not be read back' in place and on W1 'found it unwritable' with a
"Segmentation fault", the fix 6 of 6; a page that throws inside the walk: master and the fix alike (written once, no
crash). Its landing run: 1959 OK, 59/0, boot 272/272. Declared (class 3): a page that throws in the walk leaves the
written mark out of `made`, as on master.

## The tab's annotations read raises on a timeout or a non-zero exit (class-1 (B))  *(built 2026-11-25, branch `class1-ab`)*

**The bug (the class-1 triage (B); master 6e62f07; class 1, a lying message, rare trigger).** `annotations()` ran
`_ANNOTS_JS` and looked only for a password line and the lock line, never at rc or a timeout. A run cut by its 120 s
timeout (stdout in whole 4,096-byte blocks only: often nothing) or ended by a throw or a crash (the pages before it)
was parsed as the file's whole answer. `_deliver_annots` installed it and `_validate_marks` hid every pending edit or
removal whose mark the cut lost, said "PdfPane: N of your change(s) do not fit x.pdf as it reads now -- hidden; a save
tries them against the file and lists any that no longer fit" over a file that still had them all, and ctrl+z on a
`made` mark answered STALE; the tab's existing marks lost their hit areas. The ops were hidden, not dropped: the next
save validated them in the script against the real file. Triage row 7901: a planted timeout, tab 0 marks against the
file's 4, `annots_state` "ready". Rare: natively the read of the 20,000-page file took 0.6 s; over 9p it is unmeasured.

**The fix** (9c19ffe). After the password and lock checks, a run that timed out or exited non-zero raises
`RendererError("x.pdf: <failure_reason>")` -- "timed out after 120s", "exited with status 1", "killed by signal 11",
or the tool's own line -- as the geometry read fails on a run it cannot believe. `_deliver_annots`'s existing error
branch, unchanged, takes it: `annots_state` "failed", the read the tab had kept, nothing validated or hidden, and on
the console "PdfPane: could not read annotations: x.pdf: timed out after 120s". **What it says:** that console line
only -- true; nothing on the bar (the error branch never wrote one, and no new wording was added: silence is not
false). The sync line already up stays (row 1507: "text will be removed -- ctrl+s to do it, ctrl+z to keep it", still
true, the op still pending). What follows, as for any failed read before: the tab's read stays the one before (a mark
the save just wrote has no hit area until the next read), and nothing reads again until the next reload or save sets
the state "absent". The links read (`_LINKS_JS`) has the same no-rc shape; losing links is class 3 and not this item.

**Rows.** `savenet_probe.py` 1507 (0c45347), three runs on outline.pdf: gamma on page 1, alpha and beta on page 2, one
mark saved this session (`made`), then an edit of alpha, a removal of beta and a pending highlight; the tab's read
again on the real text worker. "timed out": a 3 s spin at `_ANNOTS_JS`'s start and that one run given 1 s; "exit": a
throw before page 2, so mutool exits 1 after page 1's marks (a partial list); control: as shipped. The planted runs:
the tab holds the file's 4, nothing stale, the sync line unchanged and no "do not fit", ctrl+z not STALE, state
"failed", and the console names the file and why ("timed out after 1s"; "Error: planted"). Red on master on both
planted runs (timed out: tab 4 -> 0, edit and removal stale, "2 of your change(s) do not fit", ctrl+z STALE; exit: 4
-> 2, the same line); the control green.

**Reverts** (annotations() without its check, alone, on 9c19ffe; pycache purged, `PYTHONDONTWRITEBYTECODE=1`; output
in `~/.claude-scratch/pdfpane/class1-ab/work/revB-*.log`): 1507 red on exactly the two planted runs, 3 of 3; the
control green. Green on the fix.

**Changed knowingly:** savenet_probe 253 (f) compared the Save As target's annotations after the save with the copy's
own 0; the target then holds what Sublime's write left there, not a PDF, and that 0 was annotations() reading mutool's
failure as "no annotations" -- (B)'s shape in the harness's own helper. The first gate run on the fix (5fffe70) failed
on it alone (the helper's -1); the check now asks that the target cannot be read as a PDF (-1, the copy's own count 0
before). Red on (B)'s revert too, as it should be.

**No live check.** The error branch and its console line are shipped and unchanged; a real 120 s timeout of the read
cannot be brought about on purpose in his setup.

**Review (2026-11-25, `~/.claude-scratch/pdfpane/class1-ab/review.md`): land.** The one product caller (the text
worker) takes the existing error branch; every fixture reads the same count on master and the fix. Its row after a
failed read: the real ctrl+z and ctrl+y, then a second save (the failure gone; still failing): nothing hidden, the second
save writes the edit and the removal; master refuses ctrl+y with a false '1 of your change(s) do not fit' and keeps the
removed mark in the file. Declared (class 3): after a failed read the bar says nothing and existing marks have no hit
area until the next reload or save; a COMPLETE output with rc != 0 now loses a valid read (an end marker in
`_ANNOTS_JS` would keep it); the console reason carries mutool's JS stack frame with the deleted script's path.

## invert "auto" + "simple" redraws the pages when the scheme flips  *(built 2026-11-25, branch `invert-auto`)*

**The bug (reproduced headless on master d5309ae, `~/.claude-scratch/pdfpane/invert-auto/README.txt`; class 2).**
With `invert: "auto"` and `invert_style: "simple"` (both documented, neither the default), on a mupdf tab whose
`pdf_pane_invert` is unset, a light <-> dark scheme switch left every cached page in the OLD polarity, while pages
not yet drawn came in the new one: a scroll showed both. `Viewer.restyle` -> `_refresh_auto_invert` did flip
`self.invert`, but restyle invalidated only when the tint moved, and under "simple" the tint is None on both sides;
the placeholder moved, so only `apply_phantoms()` ran, re-pushing the old rasters. The inversion is baked into the
PNG (`mutool draw -I`), so a kept raster is the wrong picture, and `_next_batch` renders only pages missing from the
cache: they stayed until an eviction, zoom, resize, reload or a toggle by hand. Not Sublime's: the fake answered the
new scheme and `invert` flipped; the guard was PdfPane's own.

**The trigger.** Any route to restyle with a scheme of the other side: Preferences' `color_scheme` set
(`preferences_changed` -> `restyle_all`, enough alone), or an OS switch under `color_scheme: "auto"` or a project
change (`on_activated_async` -> restyle).

**The fix** (686c660). restyle takes `self.invert` before `_refresh_auto_invert` and invalidates when the tint OR
the invert moved; nothing else changed. No stretch, as the tint path and `set_invert`: the old pixels are the wrong
pixels, not the wrong size (`invalidate`'s docstring). When nothing reads (0.4) invalidate still keeps every drawn
page until the reads open, as for a tint (R6).

**Rows.** `tools/harness/invert_auto_probe.py` (ab8381d): every page drawn through the real `deliver()`, stamped with
its polarity; under "simple" dark->light and light->dark, each by the Preferences route alone and with the tab's
activation after it: the invert followed, one `invalidate()`, no page in the old polarity, all four pages to render
again. Controls: "scheme" both ways (the tint moves), the reader's `set_invert`, an activation with nothing moved
(False, no push, the cache kept). `tools/harness/status_probe.py`'s "and follows the scheme when it changes" stubbed
invalidate to a no-op and asserted only `invert`, which is why it passed on master; now under "simple", with a page
drawn, "and drops the rasters drawn in the old polarity" asserts the real invalidate ran and the cache is empty.

**Reverts** (restyle as on d5309ae, alone, on 686c660; pycache purged, `PYTHONDONTWRITEBYTECODE=1`; output in
`~/.claude-scratch/pdfpane/invert-auto/runs/`): invert_auto_probe 12 rows red, exactly the four simple arms' old
polarity, redraw and invalidate rows (cache still INVERTED / PLAIN, pushed only `phantoms`), every control green;
status_probe red on the new row alone (invalidate [], cache [0]). Green on the fix.

**No live check.** What the headless rows do not run is shipped and unchanged: the Preferences and activation
routes into restyle (the "scheme" style takes them at every switch) and invalidate's re-render, the toggle's.

**Review (2026-11-25, `~/.claude-scratch/pdfpane/invert-auto/review.md`): land.** Scope: `Viewer.restyle` only, the two
probes, PLAN, the harness README. Its own probe (`invert-auto/review-probes/rev_invert_probe.py`, the real Viewer,
invalidate and apply_phantoms): nothing readable (0.4) -- master keeps 4 old-polarity rasters, the fix empties the cache
and keeps the pages as `stale` until reads reopen; a batch in flight at the flip -- master keeps cached pages 0 and 1
old, the fix asks every page again; Find All hits and the flash during the flip -- master rebuilds page 1 with the old
raster under the new band colours, the fix does one invalidate and one push, the flash in the new colours; an OS
switch reaching only `on_activated_async` -- red on master, one invalidate on the fix; and as master, 0 redraws (1 for
on + scheme, the tint) for invert on/off x simple/scheme, a backend that cannot invert, a hand-toggled tab, a switch
between two dark or two light schemes. Plain invalidate (no stretch) judged right: a stretch would keep the wrong
picture. No live check judged sound; only the eye can confirm the one render of the new placeholder colour before the
new raster, as at a toggle. Its note 1 fixed here: `restyle_all`'s docstring names the auto invert. Note 2 (no shipped
row for the activation-only route; the review's arm 8 covers it) left open in the threads. Its landing run: 1959 OK,
59/0, boot 272/272, tmp left 16.

## The budget holds the prefetch (S1)  *(built 2026-11-25, branch `budget`)*

**The defect (S1 on the dev rig, `~/.claude-scratch/pdfpane/budget/README.txt`; master 12aef6d, 16 live runs on 4215
and 4213; class 2).** `sync_wanted` asks for the window -- the pages on screen in any view and `prefetch_pages` on
each side -- `deliver` caches what came back, `evict` drops resident pages farthest first until the charge fits
`cache_budget_mb` (never a page on screen), and `_next_batch` asks for every window page not cached. So a window page
the budget could not hold was rendered, dropped in the same delivery and asked again, for as long as the tab was open.
pgfmanual at budget 0: ~0.8 core of mutool, the same 2 pages 43 times a minute; at 1 MB the same, number for number;
verify.pdf at 0: 185 a minute; slides at 0: 164 in 42 s while a page was off screen, none once all four were on it;
and at the then-shipped 64 MB, scan500 in a Split View clone at zoom 2.0: 6 pages 18 times a minute, the UI held 41-82 ms a
delivery. Invisible while idle (no pixel changed in 16 clips); at budget 0 every page turn showed the placeholder
0.34-1.5 s, partly behind the loop's own batch in flight. That budget 0 re-rendered the prefetch pages at every
delivery was first seen in the native-opening C6 review and reproduced 2026-11-07. Two smaller defects fed it: a
freshly delivered page was charged half (evict ran before the push, so its html was not built: pgfmanual's page 1
696,166 then 1,392,619 bytes; in the clone page 200 alternated kept and dropped), and the charge counted characters,
not bytes.

**The rule** (spec `~/.claude-scratch/pdfpane/budget/design.md`, revision 3, attacked twice).
* **K1 -- keep.** A page on screen is always kept, whatever the budget. At each delivery the other resident pages
  are dropped farthest first until the total charge fits; what fits stays. A page's **charge** (`Viewer._charge`) is
  the bytes it retains, `sys.getsizeof(url) + sys.getsizeof(html)` with its memo html; without a memo, what it cost
  at the last evict that saw it, never less than `2 * getsizeof(url)` (the html quotes the URL: a lower bound).
  evict decides in two passes: the lower bound drops what surely goes (K1 is monotonic), the memo of every other
  resident page is built (memoised: the push right after reuses it), and the second pass decides on exact charges.
* **K2 -- ask.** A page of the window is rendered only if K1 would keep it were it rendered now: in `_next_batch`, at
  every wake, `dropped_for_budget` over the resident charges, each missing or in-flight page charged its `charged`
  entry or **1 byte** if it has none. What is asked is exactly what will be kept.
* **K3 -- forget.** `charged` (page -> bytes at the last evict, the dropped pages' too) loses a page's entry when its
  raster can differ: its delivery, every raster drop (`_drop_rasters`: zoom, refit, resize, invert, tint, reload), a
  save's drop (`_drop_saved_rasters`).

What follows: no event list (a scroll, a jump, a closed clone, a raised budget take effect at the next poll); under a
fixed state each window page is rendered at most once while its charge is unknown, and once more only beside a page in
flight; the budget holds at each delivery, in bytes; **budget 0 keeps only what is on screen and renders nothing
ahead** (documented for the first time); a budget that holds the window changes nothing against master. Threads: every
writer of `self.cache` holds `self.cond` (the save's pops moved under it, into `_drop_saved_rasters`); no settings read
happens under the cond -- `budget_bytes()`, the one reader of the setting, is read in `sync_wanted` beside
`batch_cap()` and published as `self.budget` (None until then: K2 skipped). C6: `charged` is no sheet input; a page K2
withholds is a placeholder with its bands held, as an evicted page always was.

**The default is 128 MB** (his decision, 2026-11-24): `DEFAULT_CACHE_BUDGET_MB`, pinned to the shipped setting and the
README (W-g). At 128 a page turn waits for a render only for pages over 64 MiB in one view (~32 MiB with both views
of a clone).

**The build.** `core/layout.py`: `Layout.evict` became the module function `dropped_for_budget`, verbatim (nothing
else called it). `core/viewer.py`: `DEFAULT_CACHE_BUDGET_MB`, `budget_bytes()`, `self.budget` and `self.charged`,
K2 in `_next_batch`, `deliver` forgets the delivered pages' charges, `_charge`, evict's two passes, `_drop_rasters`
clears `charged`, `_drop_saved_rasters` (flush_pending calls it). The settings comment and README say what the budget
means, 0 included; `prefetch_pages` gives way to it.

**Calls (mine, for him to overrule; the spec's section 9).** One rule re-tested at every wake (K2 = K1 itself), not an
event list: A4's list lost on renders (a flipping range 600 renders in 150 polls against 5; the B8 walk 4 a page
against 2). The charge exact at each delivery, in bytes, so at a tight budget fewer pages are kept than master held
(the clone at 64 keeps [0, 199]). A never-drawn page charged 1 byte, not an estimate: an estimate withholds pages that
fit (B19 under R10a/R10b). Budget 0 legal, no minimum. `charged` remembers every page's last charge, so a resident
page whose memo the activation dropped is charged that, not the lower bound (B15). evict's order (distance first)
kept, and K2 uses it. The lower bound stays `2 * getsizeof(url)`, not widened from the title memo (a stale wide title
would overcharge and withhold a page that fits). The outline/title/tooltip growth declared (L3), not cured by an
evict after the outline's push (a design change).

**Declared (class 3, no design round).**
* L1 Wherever the whole window exceeds the budget, a page the budget cannot hold is rendered again each time it
  comes back on screen, and at a place never drawn the window pages that do not fit are rendered once and dropped:
  off screen at most once a page a raster generation, plus one beside a page in flight (B8: <= 2 a page; scrolling
  pgfmanual at 1 MB 1.74 renders a page against master's 16.4). At 128: one view above ~25.6 MiB a page, a two-view
  clone above ~12.8 MiB (the scan clone at zoom 2). CPU only, bounded by the reader's moves.
* L2 A remembered charge larger than the page's next one (bands that shrank; a header back from two bytes a
  character to one, only through `page_title_size`) can withhold an off-screen page that would now fit, until its
  next raster drop; on screen it is asked.
* L3 Anything that grows a kept page's html after its delivery (a Find All's bands, the outline's title with a
  character above U+00FF or a cut "…", an annotation's tooltip) lifts the kept set over the budget until the next
  delivery (measured 2 MiB -> 2.51 MiB; 112 -> 168 MiB at 128 with the scan clone). Memory only; master the same,
  worse. A lowered budget, or a closed clone's pages when nothing is asked after it, waits the same way (the review:
  budget 0, a clone at p.101 closed -- page 100 resident for 150 polls, gone at the next page turn).
* L4 After a zoom at budget 0, the page just scrolled off keeps its stretched raster, off budget, until scrolled onto
  or away.
* L5 A range that changes while nothing moves re-asks one page per change (no idle source of such a flip exists).
* L6 A page enters the screen blank for about one render where the budget holds nothing ahead: at 0 and 1 MB on
  every scroll step, and at 128 at a page turn for pages over 64 MiB (~32 MiB in a clone), as on master.
* L7 Perf only: evict builds a memo the push then rebuilds when a pad or header input moved since the last push, and
  under a two-byte header the lower bound understates, so one memo a delivery is built for a page pass 2 drops.

**Rows** (`tools/harness/budget_probe.py`, B1-B19 of the spec's section 6; the real Viewer, worker, delivery, evict,
push, restyle and zoom, a backend faking PNGs of S1's measured sizes; 3 runs on 173e6d4, pycache purged,
`PYTHONDONTWRITEBYTECODE=1`, under MemoryMax=2000M, all 19 rows green each time). B1 budget 0 on pgfmanual's p.1: 0
renders in 150 polls, only p.1 ever rendered (master: 300, 230 a page); B13 0 `apply_phantoms` in that window (master
150); B2 then p.7: renders {0: 1, 6: 1}; B3 1 MB: no page twice; B8 a walk p.2-p.7 at 1 MB: at most 2 renders a page
({0: 1, 1: 2, 2: 2, 3: 2, 4: 2, 5: 1, 6: 2, 7: 1}), 0 after; B4 the scan clone at 64: cache [0, 199], 0 after; B4c the
same at 128: [0, 1, 198, 199, 200] at 22.39 MiB each, within 128; B5/B6 controls as master; B7 0 then the default: the
window within 5 polls; B9 3 MB, a jump to p.501 and back: [9, 10, 11, 12] both times; B10 a raster drop forgets the
charges; B11 a zoom after a scroll at 0: the page just left stays stretched and is never asked; B14 15 s of a save's
drop against K2 at a 1 us switch interval (310-318 k drops): the worker alive, p.51 drawn; B15 4 activations with
capped hits: 0 renders; B16 a delivery whose whole batch K1 drops: evict 0.02-0.07 ms (report: the scan clone's first
evict 45.5-53.0 ms with its push 0.3 ms; pgfmanual evict 0.13-0.22 + push 0.40-0.53 ms); B17 500 bands a page: fits
after the push; B18 an en dash in every header: fits in bytes; B19 A1's sweep reduced (240 configurations, 130 s): no
loop, no starvation, nothing over the budget. `test_layout`: TestEvict on `dropped_for_budget` (L-a), TestBudgetFit
L-b to L-d; `test_wiring`'s TestTheBudgetHoldsThePrefetch: W-a to W-h, the W-f and W-h controls in the test.

**Reverts** (one edit each, alone, on 173e6d4; scripts and output in `~/.claude-scratch/pdfpane/budget/build/`:
`revert_apply.py`, `reverts.sh`, `runs/series.out`, `runs/unitreverts.out`), red on exactly the spec's rows: R1 (K2
removed) 11 rows -- B1, B13, B2, B3, B8, B4, B4c, B11, B15, B16, B19 (240 of 240 configurations looping); R2 (evict
writes no charge) B8, B4, B4c, B15, B16, B19; R3 (no memo built) B17, B19 (S3b, 86 over); R3b (`len`) B18, B19 (S3b);
R3c (a page without memo charged its URL once) B8, B15, B16; R4 (a remembered page never asked again) B8, B9; R5
(`_drop_rasters` keeps the charges) B10; R6 (the budget read once at init) B7; R7 (in-flight pages left out) B8; R8 (a
resident page without memo charged `2 * url` only) B15, B16; R9 (the save's drop without the cond) B14 in 3 of 3 (the
worker dead after 11,277 / 5,225 / 1,128 drops, "dictionary changed size during iteration") and W-f; R10a (a
never-drawn page charged the largest resident charge) B19 in 3 of 3 (9 / 8 / 8 starved); R10b (twice that) B19 in 3
of 3 (27 / 23 / 29 starved); R11 (every memo built, no lower-bound pass) B16 (96.2 ms). L-c's revert (the 1-byte
candidates dropped first) and L-d's (rank by charge) are red on their rows.

**Review (2026-11-25, `~/.claude-scratch/pdfpane/budget/review.md`): land, after one doc line.** No class 1 or 2; the
code as section 5 says, nothing outside it. Its own probes (`budget/reviewprobes/`): a fuzz (random page sizes, one or
two views, prefetch 1-4, budgets 0-128, five random events a case; each step: no render once settled, no page that fits
withheld, the cache within the budget in bytes) green, red on master 34 of 40, R1 33/40, R4 22/40; zoom out, a stretched
zoom and a reload to a shorter document each landing with a batch in flight, at 0/1/128 and the scan clone, 16/16
green (master 12 failures, loops of 7-13 renders); its landing run 1959 OK, 58/0, boot 272/272. The doc line is L3's
last sentence (C3-1). Nits fixed: `budget_bytes`'s comment now says what 0 means in full; the clones record below no
longer names `Layout.evict`.

**Rig (2026-11-25, `~/.claude-scratch/pdfpane/budget/rig2/README.txt`, 23 runs, 4215 every arm, pgf-0/pgf-d also
4213, master 12aef6d beside; every run done on the first try).** RG-1: every idle window of every build arm 0 RENDER,
0 DELIVER, 0 mutool render processes, the plugin host's CPU as the default control's. RG-2: the clone at 64, zoom 2.0:
0 holds >= 40 ms (master 14), cache [0, 199]. RG-3: the clone at 128: 0 renders idle, cache [0, 1, 198, 199, 200], a
pgdn in either view lands on a drawn page in one change (master: the placeholder 391 ms and 2579 ms); a pgup back to
page 0 shows the placeholder 0.92 s (master 1.48 s; L1: the forward turn's distance-1 page was kept, page 0 dropped).
RG-4: no batch in flight at any key (0 of 18; master 18 of 18); each turn waits exactly one render of the page on
screen (0.87-1.09 s), master's loop sometimes having the page in flight already. By the letter the row fails BOTH
its bars on that luck: the mean (1025 ms against master's 1005 ms, +20 ms; 1008 with S1's run) and the per-step
'master's + one poll (150 ms)' (over at steps 1 and 4; at steps 1 and 6 with S1's run in master's mean; pairwise 6
of 18 steps over); L6 declares the wait, and the bars were the spec's error, not the build's. RG-5: pages 2-3 asked 15 ms after the raise, delivered at +1102 ms, then 0
renders for 48.8 s. RG-6: 1 MB walk, at most 2 renders a page (1.75 a page), idle 0 (master 6-8 a turn, 50 in the
idle minute).

## A reload to a shorter PDF says nothing about the pages it lost  *(built 2026-11-24, branch `shrink-render`)*

**The bug (the D1b rig, `~/.claude-scratch/pdfpane/d1b/rig/README.txt`, 'Seen beside the boxes'; master 84a73af, 8 of
8; class 1, a lying message).** The 63-page short.pdf copied over by short5.pdf (5 pages), the reader on page 8: after the reload the bar said
"PdfPane: could not render page 8", then "could not render pages 6, 7, 9, 10" (~0.27 s; the console keeps both), and
showed "Page 8 / 5" for ~14 ms. Through the read the poll keeps writing `wanted` from the old layout; `_reloaded` opens
the reads (`_claim`, whose edge into `claimed` wakes the render worker) before its own `sync_wanted`, and in the editor
every API call in between lets the worker run: it took the old pages, asked mutool for them with the new page count,
and each came back missing -- said as a failure of the document. `_reloaded`'s `update_status` (and the poll's, on the
async thread) ran before `read_visible` re-read the view, so the bar named the old topmost page over the new count, and
`remember_place` kept it. Reproduced headless on a743db1 (`shrink_probe.py`): exactly "could not render page 8", then
"pages 6, 7", calls `([8], 5)`, `([6, 7], 5)`, and "Page 8 / 5".

**The rule: only a page the document has can fail.** A render result or failure for a page past the end is dropped
silently -- never cached, never in `failed`, never said -- and the worker never asks for one; a result of an older
generation was already dropped (stale: `reload()` bumps `generation`, and the version check catches a batch read across
the copy-over). A real failure of a page that exists is said as before. Three parts: `_next_batch` takes no page `>=
n_pages()`; `deliver` drops such pages from a batch, and a batch of only such pages is silent, as a stale one (the belt:
no real path reaches it once `_next_batch` filters); `Place.current_page` clamps to the last page, where the reload's
anchor lands then (`position_from_anchor` clamps the same way). The order in `_reloaded` is unchanged.

**Rows** (`shrink_probe.py`, 48 checks; fixtures made with `mutool merge` from verify.pdf: pages 1-8, 1-5, 65-69; the
read held until the poll has run during it; the editor's order forced -- the worker takes its batch at the reads edge
-- 3 runs, the natural order 2): no line on the bar or the console, no render asked past the end, nothing past the end
failed, the bar never past the count and ending "Page 5 / 5", the new pages drawn; a batch of page 8 held in mutool
across the reload lands silent (green on master too: the generation); the control, 65-69 whose page 5 mutool refuses:
"could not render page 5" on the bar and "...: too many separations" on the console, and only that, `failed` = {4}.
Reverts in `~/.claude-scratch/pdfpane/shrink/reverts.md` (pycache purged, `PYTHONDONTWRITEBYTECODE=1`): all three red
(19 rows), (a) alone red only on "asked past the end" (the lines stay silent: (b) ran), (b) alone green, (c) alone red
on the bar (5 rows).

**Review (2026-11-24, `~/.claude-scratch/pdfpane/shrink/review.md`): land.** Its own probe (real mutool, the real poll,
reload and render worker): growing reloads drop nothing, 8 -> 5 -> 8 draws page 8 again, a clone ends 'Page 5 / 5', a
search cursor past the end answers with nothing past it (with D1b's `old_match`), a real failure on a growing reload is
still said; the fix does not depend on thread order (the layout swap precedes `_claim`, `reload()` bumps the
generation). Declared (class 3): three diagnostic readers use `visible` directly and bypass the clamp (the find
diagnostics, `_report_targets`, the self-check), all transient. Part (b) is a backstop no tested path reaches once (a)
is in.

## A page's bands come with its picture (C6)  *(built 2026-11-24, branch `c6`)*

**His decisions.** "6. ok" to *draw link boxes and search highlights only on pages whose image has arrived*; and "yes to
both" (2026-11-24): Q1, a page whose render FAILED keeps its bands, links and notes; Q2, pending (unsaved) marks are
shown on a page still loading. Spec `~/.claude-scratch/pdfpane/c6/design.md` (round 2 + 2b; spec check
`c6/speccheck.md` READY with edits; attacks `c6/attack-{placeholder,readers,exemptions}.md`).

**The rule.** A page's phantom shows one of four sheets: a raster, a stretched raster (a zoom's old picture at the new
size), the failed sheet, or the placeholder (a page on its way). **The placeholder carries only the flash, the click
test's bands and the pending marks. Every other band and anchor -- the search hits, Find All's preview band, the
annotations' and the links' anchors -- comes with the page's sheet: a raster, a stretched raster or the failed sheet.**
One reader, `Viewer.sheet(i)` -> `(src, kind)` (`SHEET_RASTER`, `SHEET_STRETCHED`, `SHEET_FAILED`, `SHEET_PLACEHOLDER`),
for `html` and `page_bands`; one predicate, `bands_held(page)`, for `page_bands` and the self-check's line. No new
trigger: every writer of `cache`, `stale` and `failed` already drops that page's memo (deliver, its `lost` loop, evict,
`_drop_rasters`, `flush_pending`; invalidate's `self.stale = kept` right after `_drop_rasters()`), so a page's bands
arrive in the raster's own push and go with it. Pinned by test_wiring `TestTheSheetIsAMemoInput`.

**Why (rig prototype B3C5C6, 4215, pgfmanual):** the links delivery 8-9 ms (master 330-511 ms, it rebuilt 1,212 link
pages almost none of them drawn), the zoom push 64-121 ms (502-529), the UI hold after a recompile under 40 ms
(1.3-1.4 s), after a zoom 0.45-0.48 s (1.5-1.7 s), 'end' 0.05 s (0.2 s). big20k (no links) unchanged.

**What else changed.**
- **The cap note** on the find line is derived from the hits (`text_rects`), no longer from `_hits_capped` (which only a
  build of a page carrying its bands writes), and worded as the cap: *"(at most 500 of them marked)"*, on every sheet --
  true on a page still loading, while the reads gate is closed and on a failed page. Raster pages say the new words too
  (master: "(500 of them marked)"). `_hits_capped` is now read only by `refresh_placeholder`'s carve-out.
- **The self-check's page line** (*PdfPane: SyncTeX status*) reads `Viewer.sheet_note(page)`: nothing on a raster or a
  stretched raster (master said "no raster yet" on a stretched page), "(failed)" on the failed sheet, "(no raster yet --
  links and notes come with it)" on a placeholder with links or a note, "(no raster yet)" otherwise.
- **`click_test` repaints the page it leaves** as `flash_at` does: on master a second click test left the first page's
  probe bands in its memo, and a press on one answered with the NEW probe's label (a lying diagnostic line).
- README: the link paragraph ("once the page is drawn"), one sentence in *The find panel*, Find All's key table row
  ("marked once the page is drawn").

**Declared (class 3, one line each).**
1. While the reads gate is closed -- the LaTeX build's `writing` (seconds, at every build), `reloading`, a declined
   reload's `changed` and `gone`, paused -- a page with no raster (never drawn, evicted before the gate closed, or a
   failed page after a zoom, refit or colour change made in that state) shows a bare placeholder: no hit bands, no
   link or note anchors, until reads reopen and it renders. A find step or a list row landing there shows blank paper;
   in `writing`, `reloading` and paused no line says why. The find line still names the match and the cap note stays
   true; pending marks, the flash and the click test's bands still show. Master drew every band on the blank sheet.
2. At an invert toggle, a tint change, a reload and a save of marks the saved or in-view pages go to the placeholder
   until re-rendered, as on master; their bands now go with them for that moment (one render, ~0.2-0.5 s with MuPDF on
   the rig) and come back with the raster.
3. A press over a link or a note on a page whose raster has not arrived does nothing: no anchor, no hand. Master
   followed the link blind and focused the tab.
4. A stale `_hits_capped` entry (a capped page since evicted) makes an activation rebuild that page's bare html: no
   draw (equal), ~0.02 ms.
5. A page slow to render, or queued behind a slow batch (a heavy TikZ page; a batch of up to 8 behind one, up to the
   render's 120 s timeout; Poppler ~5.4x MuPDF, from the code, not measured), shows its hit bands, list band, links and
   note hovers only when drawn. The find line and Find All's list name the match meanwhile; a web link's address can be
   copied from the context menu at once, an internal link can be neither read nor followed until the raster lands.
6. The click test run on a page whose raster has not landed shows its bands at once, but the page's own links and notes
   join only with the raster: presses made before it test the page without the document's links.

**Calls (to overrule).** The coordinator's: the click test's bands exempt, the page not built whole, and `click_test`
repainting the page it leaves; the cap note worded as the cap. The designer's: annotation anchors and Find All's preview
band ride with the raster as links and hits do; the stretched raster counts as a sheet (also the reads-closed
`_all_rasters` case); one reader and one predicate; `repaint_pages` unchanged (it still pops placeholder pages' memos);
the rows in a new `sheet_probe.py`; "(failed)" in the self-check; `_report_targets` (dead code) left alone. The
implementer's: the self-check suffix is `Viewer.sheet_note`, called by the command, and "links or notes" means a link
or an annotation whose text (`text_of`, a pending note edit counted) is not blank; trusted_probe's page fixture moved to
`tools/harness/pages_fixture.py`, shared with sheet_probe; ap11 runs `set_invert` after the band writers too (it drops
every raster, as evict and `_drop_rasters` do); the README's failed-sheet clause reads "shows them on its blank sheet
all the same".

**Rows** (reverts in `~/.claude-scratch/pdfpane/c6/impl-reverts.md`, `__pycache__` purged,
`PYTHONDONTWRITEBYTECODE=1`, each red and green): `tools/harness/sheet_probe.py` c6-1 (the four sheets by every band
kind), c6-2 (bands in the raster's own trusted push), c6-3 (gone with an eviction, raster and stretched), c6-4 (a zoom
keeps them on the stretched pages; the gate closed through `_enter(WRITING)` and `_pause()`, `_next_batch()` == []),
c6-5 (the memo audit after every sheet writer), c6-6 (the links push redraws 10 resident pages of 1,212), c6-7 (the cap
note through `_deliver_hits`, gate open, writing, paused, reopened), c6-9 (the self-check through the command's own
`_collect`), c6-10 (the click test on a placeholder; the old page rebuilt); test_wiring c6-8 (html and page_bands go
through `sheet()`; every writer pinned both ways, with its own control). Changed knowingly: trusted_probe ap11 (the
sheet writers last, plus "a band writer on a placeholder page draws nothing"), savenet_probe row 186 (waits for page
1's raster before reading the note titles), hits_probe's cap assert (the full new words). Found on the way: ap11's
named revert "apply_width's clear" stays green on master a743db1 as on the build -- `apply_phantoms` drops every memo
when the paper width moves (the title inputs), so that revert cannot show.

**The full run** (bc47363 + these docs, MemoryMax=2000M): tests/run.py 1927 OK, 55 probes 0 failing, boot 272/272; every named revert red and green again except ap11's apply_width (above).

**Review and rig (2026-11-24).** Review (`~/.claude-scratch/pdfpane/c6/review.md`): land after the rig, no class 1/2;
its own probe through the real deliveries and the gate closed through the product in every state: a page is either the
bare placeholder or the raster with all its bands and anchors, never one without the other; its AST memo audit over
core/*.py and boot.py clean. Declared (class 3): apply_width's `_html.clear()` is pinned by no row (redundant by
construction: apply_phantoms drops every memo when the paper width moves; master too); test_c6_8b checks whole functions
(sheet_probe c6-5 pins the `lost` loop's pop). Rig (`c6/rig/README.txt`, 38 runs, 4215 + 4213, master a743db1
alternating, a loaded machine): R-C6-1..5 pass -- pgfmanual's links push 13-21 ms (master 409-643), the hold after a
reload 0-49 ms (1.8-2.1 s); a far jump shows blank paper, then text, bands and links in one push (master: bands on blank
paper ~1.8 s first); real link presses follow in a tab and a Split View clone.

## F3 after a reload goes on from the old match (D1b)  *(built 2026-11-24, branch `d1b`)*

**His decision (D1b = (b), 2026-11-22, "ok, b").** After PdfPane: Reload, and a rebuild by copy-over (the auto reload),
F3 goes on from the OLD MATCH'S PAGE, found again -- not from the search's start page, which every caller of
`reload()` reset it to before (rig-m *sfm-park*: a forward step parked on p.9 across a reload landed on p.1). With it
his A2 answer (2026-11-24, "8. b"): Q1 (b) stands after a reload too -- no wait for the index. Design
`~/.claude-scratch/pdfpane/d1b/design.md` (round 2, attacked twice: `atk-rule/attack-rule.md`, `attack-state.md`), its
spec check `speccheck-r2.md` (READY with edits, all applied: the design's text carries them).

**What changed: all of it in `pdftext.SearchSession`; the Viewer's code is unchanged.**
- `forget()` (the reload's `_drop_text`) keeps the old match's PLACE (`old_match`) when a cursor names a match: its
  page P, ordinal I and a copy of P's hits as read (None if P was never read). With no cursor (no landing since an
  earlier reload) the place held stays. It lives in the session: Escape, a new query, a toggle, Find All Under, a re-run and the heir drop it with
  the session; a landing, a preview or a follow set the cursor and leave it, so Escape's put-back of no match returns
  F3 to it.
- `advance()` with no cursor walks from the place (`_walk_from_old_match`): P past the new end -> from the first page
  (shift+F3: the last; `_first_page_past_the_end`, which `first_unread` uses too); P no candidate now, failed or not indexed -> P as a start page (a failed P is never asked
  for); P a candidate -> its hits read first, then SAME (the lists equal -- `Hit` equality on line and span -- and I
  inside them) is the cursor's own walk from (P, I), and CHANGED walks P as an ordinary page first: forward its first
  match, backward its last (A1, C1b: nothing on P is passed; matches seen may show again).
- `first_unread()` starts from the place too (R4): a step that waits reads P's chunk first.
- Prose made false, fixed: `forget`/`advance`/`first_unread` docstrings, `_drop_text`'s comment, Find All Under's
  comment in pdfpane.py, the README's find-panel sentence.

**Declared (class 3 unless marked; every line stays true).**
- **X-D1B-WRAP (his (b), 2026-11-24, not the class rule; atk-state rated it class 2):** on a document over 64 pages
  the index is read again after every reload; until it reaches the next match in the press's direction, F3 (or a step
  parked across the reload) answers from a chunk already read -- a match BEHIND the old one (shift+F3: ahead), or,
  with no step waiting (the screen's chunk or a list's frontier read first), one past P with P's remaining matches
  skipped once -- with "(skipped N pages that were not indexed yet)", N exactly the pages passed unread; the next
  presses come back over P. Pinned by F-wrap (200 pages: "page 70, ... (skipped 136 pages ...)", then p.100 1/2, 2/2,
  p.170; the backward mirror).
- **X-D1B-SHIFT:** the page is found by its number. A rebuild that removes whole pages before P can pass, once, the
  matches between the old match and the text now on P; one that adds pages shows a few again. A reflow by lines passes
  nothing unless it carries the old match itself across P's top (shift+F3: its bottom): then the matches that moved
  with it are passed once.
- **X-D1B-REPEAT:** a CHANGED page is walked from its first match (backward its last): up to I matches seen before the
  reload show again; the commonest, the fix-and-rebuild loop where the page kept its old match, one extra press.
- **X-D1B-PREVIEW:** a reload while a live Find All row is previewed makes that row the place (the cursor is the
  row's); Escape after the reload puts nothing back (the anchor's doc_gen moved).
- **X-A5 (before D1b, not changed here, C12):** F3 from a cursor on a page the session has not read (a live list's
  row previewed after a same-file reload, before that page's screen read lands) passes that page's later matches;
  one render plus one XML read wide. Q4 offers him a one-branch fix.

**The calls (for him to overrule).** The main thread's: A1 (a CHANGED page from its first match), C1b (the backward
mirror: from its last; the alternative "last ordinal < I" passes a match written above the old one), C12 (A5 not fixed
inside D1b), C13 (the declared lines' classes). The designer's C1-C11 (design section 6): SAME/CHANGED by the page's
hit list; the page by number; no direction remembered; no line between the reload and the landing; a page past the
end is "after the last page"; the place replaced only by a reload with a cursor; the index policy unchanged except a
waiting step's chunk order; unknown old hits count CHANGED; no place carried by the heir or a re-run; everything in
SearchSession; the rig's fixtures by mutool merges. The implementer's: SAME also requires I inside the old list
(spec check 9, the prototype's clause); the rows' fixtures and start pages (below). Open questions for him: Q1 (show
the old match again by itself), Q2 (track the match by its text), Q3 (the heir and a re-run keep the match) -- the
main thread's default "no" each, told him; Q4 (X-A5's fix as its own item) still open.

**Rows** (each red on at least one revert, `~/.claude-scratch/pdfpane/d1b/impl-reverts.md`; `__pycache__` purged,
`PYTHONDONTWRITEBYTECODE=1`, a copy of the tree per revert):
- test_pdftext `TestTheWalkAfterAReload`, U1-U15 (with the spec check's U3d, U4b, U15), the session's rules; every
  row's start page put where master's walk answers elsewhere; U7 and U13 guards of what stays.
- `reload_find_probe.py` (new; real viewer.py/findui.py on find_line_probe's reload scene, F3 through findui,
  line_is_true after every step, RUNS 3): F-same, F-fixed, F-fixed2, F-added, F-fewer, F-none-here, F-gone (needles on
  the new p.1 and p.5), F-nomatch (the place kept: the matches back -> from it), F-park-same / F-park-changed,
  F-twice, F-failed-good, F-list-putback, F-clone (revealed in the clone), F-index-first (200 pages: the first chunk
  after the reload is P's), F-wrap (above); the review's rows (finding 1, folded in): X-span (a backend whose page
  TEXT is set per version: a span moved with the count kept), X-only (the only match on P), X-unknown (old hits never
  read), X-ordinal (an ordinal past the old list), X-failed (P's XML fails after the reload), X-ahead (the note true
  on X-D1B-WRAP's AHEAD branch, P not indexed at the press); guards F-escape-before, F-escape-after (Escape and Find
  All Under after the reload), F-new-query, F-no-cursor.
- Reverts (14, each one change to `core/pdftext.py`): RV-a no place (master) turns every U row but U3c, U12, U13 and
  every F behaviour row red; RV-b SAME never; RV-c SAME always; RV-d past the end from the last page (U6, F-gone); RV-e
  first_unread from start_page (U11, F-index-first, F-wrap); RV-f a second forget clears the place (U8, F-twice,
  F-nomatch, F-failed-good); RV-g round 1's CHANGED (U3, U3b, U3c, U4, U4b, U14, F-fixed2, F-fewer, F-park-changed);
  RV-h no last visit of P (U12); RV-i unknown counted SAME (U14); RV-j SAME by count (U3d); RV-k a failed P asked
  again (U15); RV-l no ordinal clause (U4b); RV-m the place outside the session (F-escape-after, U13); RV-w a wait
  instead of his (b) (F-wrap, U10). Each revert also turns a Viewer-level row red: RV-j X-span (only RV-j needed a
  different fake -- the needle-count backend's hits are equal exactly when their counts are), RV-h X-only (it says
  "no match for 'needle'" with a match on P), RV-i X-unknown, RV-k X-failed (F3 parked forever under "searching page
  8..."), RV-l X-ordinal; the first series had no row of that shape for these five (review finding 1).

**Runs.** On 68f069c (with the first docs commit's README and VERIFY text) the full run (`runall.sh`,
MemoryMax=2000M): 1942 tests OK (master 84a73af: 1923, +19 U rows), 55 probes 0 failing (+ reload_find_probe, 342
checks at RUNS 3), boot 272/272. No existing test changed. The one behaviour difference in an old row, as the design
predicted: find_line_probe H-reload's parked arm (asserts any current-match line) now lands "page 9, match 1 of 1" --
where the parked step was going -- instead of master's "page 1".

**Review (2026-11-24, `~/.claude-scratch/pdfpane/d1b/review.md`): land after the rig, once finding 1 is in.** No
class-1 or class-2 behaviour defect; R1-R5 as written, every line after a reload true (a 200 000-session property fuzz
of the design's equivalences, 0 mismatches), the place scoped to its session; the numbers above reproduced. Fix round 1
(9a8de4d, 159f9cc): finding 1 -- the review's Viewer rows folded into reload_find_probe (above), so RV-h, RV-i, RV-j,
RV-k and RV-l each turn a Viewer row red; finding 2 -- `SearchSession.place` renamed `old_match` ("place" is a view's
Place everywhere around it); finding 3 -- `_first_page_past_the_end`, the past-the-end rule held once. The unit series
gave the same red sets; the probe series per revert is in `impl-reverts.md`. On 159f9cc the full run: 1942 tests OK,
55 probes 0 failing (reload_find_probe 456 checks at RUNS 3), boot 272/272.

**Not done: the rig** (VERIFY 18, six [dev rig] boxes: D1B-pal, -copy, -fix, -short, -park, -long).

**Rig (2026-11-24, `~/.claude-scratch/pdfpane/d1b/rig/README.txt`, 27 runs, a mutool oracle per page first):** all six
D1B boxes pass on 6c5b24b and every master control gives the predicted master line (D1B-pal on 4215 and 4213);
D1B-long's line "page 71, match 1 of 1 on that page  (skipped 125 pages that were not indexed yet)" is the oracle's, the
window to chunk 2 measured 5.06-5.30 s (its window-closed branch not reached). Seen beside it on master too, its own
item: a reload to FEWER pages briefly says "could not render page 8" for pages that no longer exist.

## F15's refusals on the bar: a short line, the whole sentence on the console  *(built 2026-11-24, branch `wording`)*

**The finding (f15 rig F6, VERIFY §16's eye box).** S1 did not fit the status bar at 1920 px: the open's line was cut
after "(a \\wsl.localhost\NoSuchDistro\...", the synctex S1 at "from a mount of U" (`f15/rig/shots/r3-bars.png`).
**His decision (2026-11-24): "3. shorter line".**

**The rule.** The bar shows a short true line naming the file and both distributions; the console keeps the whole
sentence with every way out, as before, in the same event. Each refusal carries its bar form as `brief`
(`renderer.Said.brief`, set by `OtherDistro`), written by the same function as its sentence (`_refused` calls the
writer twice, `brief=True` the second time; M16 pins one writer per sentence, bar forms included):

| sentence | bar form |
|---|---|
| S1 (mutool; Poppler names pdftoppm) | *a.pdf is inside WSL's Debian, PdfPane runs mutool in Ubuntu-24.04 -- see the console* |
| S1, synctex | *a.tex is inside WSL's Debian, PdfPane runs synctex in Ubuntu-24.04 -- see the console* |
| S1m | *a.pdf is opened through WSL's Debian, PdfPane runs mutool in Ubuntu-24.04: open it as C:\work\a.pdf* (its one way out) |
| S2 | *a.pdf is inside WSL's Debian, and WSL could not be asked for its default distribution -- see the console* |

`declined.said_text` keeps the brief on the `SaidText`; `declined.reason` and `viewer.own_line` show it
(`declined.bar_said`); every other text is as before. Surfaces (bar → console):

| surface | bar, now | console (unchanged) |
|---|---|---|
| open, a new tab | "PdfPane: could not open a.pdf -- \<brief\>" | `_loaded`'s and `_open_failed`'s lines with the whole sentence |
| open, a kept tab (`pdfpane_err`) | the same | the same |
| reload, file unchanged (`pdfpane_err`) | "PdfPane: could not read a.pdf again (\<brief\>)" | "PdfPane: reload of \<path\> failed: \<S\>" |
| reload, file changed (the declined line) | "PdfPane: a.pdf changed on disk and could not be read (\<brief\>) -- PdfPane: Reload tries again" | the same reload line |
| forward / inverse search | "PdfPane: SyncTeX failed (\<brief\>)" | `_console_detail`'s "SyncTeX failed -- \<S\>" |
| Find All's source-links line (header and foot) | "source links: \<brief\> -- ..." | "SyncTeX lookup failed -- \<S\>" and "Find All's source links paused -- \<S\>" (`_pause_for`'s `whole`) |
| save (the save net) | unchanged: its FOUND line was short already ("... (see the console)") | "could not write the annotations into a.pdf (\<S\>)" |
| render, Save As, Copy, print, text | unchanged: a plain-string error was "-- see the console" already; one through `reason` gets the brief | the whole text, as before |
| SyncTeX status's report | unchanged: a report tab, not a bar ("the query itself failed: OtherDistro: \<S\>") | -- |

The Find All line counts as a bar: one status line in the panel's header phantom and the tab's header. Its answer
carries the brief as a fifth field (`("failed", S, "", "distro", brief)`); the row's stored reason stays the whole
sentence. README and the settings comment never quoted the bar sentence (M18's sentence is unchanged).

**Rows** (reverts in `~/.claude-scratch/pdfpane/wording/reverts.md`, `__pycache__` purged, `PYTHONDONTWRITEBYTECODE=1`):
test_renderer `TestOtherDistro` M1/M3/M7 pin every brief; test_declined the brief through `reason`, `said_text` and
`failed_line`; savenet_probe 1504 (an S2 arm added), 1505 (reload lines, the console whole) and 1502 (the kept tab's
own line); matches_probe M9, M10 and the new M10s (forward and inverse search); test_wiring M16 (the bar forms'
writers). Red on master 372b606 and on each revert: `reason` without the brief, `own_line` without it, `said_text`
dropping it, `_lookup_answer` without it, no brief written. Changed knowingly: savenet_probe 1502/1504/1505 and
matches_probe M9/M10 pinned the bar with the whole sentence.

## A clone whose load fails freezes Find All's lists with the true cause (E10K)  *(built 2026-11-24, branch `wording`)*

**The finding (E10 review item 4, `~/.claude-scratch/pdfpane/e10/review.md` §4, its row E10K).** When the Split View
clone a list was parked for (E10) fails its load -- `_kept`: a load error or a locked file -- or attach finds its file
missing (`say_missing`), the results tab froze "frozen: as read before c.pdf was closed … open it and Find All again"
while the clone's tab was still open, saying "could not open …" / "needs a password" / "is not there right now".
"Closed" is false there. **His decision (2026-11-24): "2. fix it".**

**The rule.** `listing.gone_status` takes two more causes: `UNOPENED` (the clone's load failed) and `MISSING` (its file
is not there); `CLOSED` stays for a real close. `_kept` closes the Viewer with `UNOPENED` (`Viewer.close(gone=...)` →
`_lists_closing(gone)`), attach's missing branch tells the parked lists `MISSING` (`_lists_parked_gone(key, cause)`,
the one teller of parked lists, CLOSED for E10/E10-CS). A results tab freezes:
- *frozen: as read before c.pdf could not be opened (…) -- … -- its tab says why; once it opens, Find All again*
- *frozen: as read before c.pdf went missing (…) -- … -- once it is back, Reload its tab and Find All again*

Otherwise both behave as a close's freeze (`_HELD_FREEZES`): the rows kept, a follow goes through `open_at`, which
brings the clone's tab with its own line (master did the same under "closed"); after a restart the refusal names the
cause ("c.pdf could not be opened, and its matches were not kept across the restart"). A panel goes, as before.

**Rows** (tab_probe `E10K`; reverts in `~/.claude-scratch/pdfpane/wording/reverts.md`): a load error, a locked file,
missing (each: the clone tab open with its line; frozen with the true cause and its way on; nothing parked; the header
too), and the ctrl+w control ("was closed"). Red on master 372b606 (the three failing arms), on R1 (`_kept` with no
cause) and R2 (the missing branch telling CLOSED); the control, E10 and E10CS green throughout. listing_probe r45
(the heir's load fails through the real hand-over) and r4-heir (its file gone) pinned "told closed": they pin
`UNOPENED` and `MISSING` now, red on R1 and R2 respectively. Changed knowingly too: test_wiring's parked-lists pins and
its state inventory (`_FROZE_BY`), boot_probe row 77's stub of `Viewer.close` (it takes `gone`).

**Review and rig (2026-11-24).** Review (`~/.claude-scratch/pdfpane/wording/review.md`): rig next, no class 1/2; every
surface's bar line short and true with the whole sentence on the console in the same event; M16 holds; E10K's every
failed-load path gets the true cause, stuck / no-renderer heirs stay parked (never 'closed'); its rows RV-unopened (the
restart refusal of an UNOPENED/MISSING frozen tab), RV-locked, RV-distro taken in. Rig (`wording/rig/README.txt`, 20
runs): every short line whole at 1920 px (x 644-1446), master's cut; E10K's four failed loads freeze truly, ctrl+w
still 'was closed'. **Declared (class 3):** the freeze is final -- once the failed clone tab is closed the header still
says "its tab says why" (a follow reopens the PDF fresh); `SEE_CONSOLE` is defined in two modules (renderer imports no
plugin module); a Reload of a loaded tab whose file is unchanged shows its read line for 25-68 ms before the draw line
"could not draw page(s) …" replaces it on the same key (as on master; the console has the reason); a results tab in a
half-width pane shows its header past the pane edge until scrolled.

**Also declared by him (2026-11-24):** Sublime's find counter ("26 matches" = the decoys: 4 variants x 2 copies x 3 sets
+ the sentinel's 2; case or whole word on: 14) -- "if there is really no way to avoid that line, then it's Sublime
behavior" (the counter rig found none, `~/.claude-scratch/pdfpane/counter/README.txt`); PdfPane's own total count is a
deferred item of his. The Save As at start (class 3): "declare it".

## The renderer arm reloads once, not at every tick (M-10)  *(built 2026-11-24, branch `reload-loop`)*

**The bug (attack M-10, `~/.claude-scratch/pdfpane/f15/attack-min-messages.md`; his "5. ok" 2026-11-24).** A tab
carried across a generation hand-over whose renderer.py changed (a landing in the live repo, a Package Control update)
gets `_renderer_stale` (`_start_carried`), and poll's disk tick reloads it at the next complete tick. A success clears
the flag; a FAILED reload of the unchanged file kept it (the same-file branch of `_reloaded` keeps CLAIMED), so every
tick (0.7 s) reloaded again, forever: a tool run each time, blank pages, "reload of ... failed" on the console, the
error line flipping -- for any failure that persists in that arm (F15's refusal reaches it on purpose). Reproduced
headless on master b2f92f7: 8 ticks, 8 geometry reads, 8 failed lines; the control (a re-read that succeeds) reads
once and ends the arm.

**The fix, one line: the same-file failure branch clears `_renderer_stale` too.** The read again happens at Reload or a
file change, the rule the changed branch's `failed_at` already holds. The line stays "PdfPane: could not read v.pdf
again (<reason>)" and the claim and CLAIMED stay; a success and the changed branch are untouched. `_renderer_stale` is
set only in `_start_carried` and cleared only in `_reloaded`; a dropped answer (stale `doc_gen`, state WRITING) keeps
it, as before, since nothing was read.

**Rows** (boot_probe `renderer-fails`, both unload orders, the real hand-over with renderer.py edited, the live
generation's geometry read counted and refused; reverts in `~/.claude-scratch/pdfpane/reloadloop/reverts.md`,
`__pycache__` purged, `PYTHONDONTWRITEBYTECODE=1`): the control (1 read, arm ended); the loop (8 ticks, ONE failed
read) and its true line; Reload tries again once and the ticks then leave it; a file change tries again once (CHANGED,
"changed on disk and could not be read ... Reload tries again"); the tool back, Reload reads it and the line goes. The
revert is red in the loop (8, 8) and Reload (9, 8) rows; mutations M-a to M-d show the other rows can go red.

**Review (2026-11-24, `~/.claude-scratch/pdfpane/reloadloop/review.md`): land.** The reproduction is faithful (a real
4213 hand-over; every real failure -- F15's refusal, a damaged PDF, a timeout, a missing tool -- reaches the geometry
read's `except`); the reviewer's own revert red in both unload orders; 1923 OK, 54/0, boot 272/272. Measured beside it
(row rv-pages): a failed geometry read with drawing working redraws the pages with the old boxes and the next drawn batch
erases the read line; with drawing failing too, "could not draw page(s) N (...)" replaces it. **Declared (class 3):**
the read line names no remedy (it lasts until the next drawn batch or the draw line); a TRANSIENT failure now keeps the
older renderer's boxes until Reload or a file change (wrong only if a landing changed what a box means); after a failed
same-file reload and a failed reload of a changed file the bar shows both reasons, the older one in `pdfpane_err`; a
second hand-over before the arm's one re-read lands drops the arm (the carry writes the current RENDERER_STAMP for a
stale tab). Each has a one-line fix noted in the review, left for a later pass.

## Close Selected Tabs runs Find All's close handling (Close Selected S1-S3)  *(built 2026-11-24, branch `close-selected`)*

**The bugs (rig, `~/.claude-scratch/pdfpane/closesel/rig2/README.txt`: each 3/3 on 4215, 1/1 on 4213 at f364f69, every
ctrl+w control good).** Close Selected Tabs fires no `on_pre_close` and no `on_close`, so `matches.view_closed` never ran
for the views it closed. S1: a results tab closed that way kept its list (in `_TABS`, ticking every 120 ms, subscribed),
and Find All of the same query opened nothing and said 'PdfPane: Find All "the" -- the list is in its tab'. S2: the
panel's list kept the closed PDF view as `pdf_view_id`: Enter and Down said 'PdfPane: c.pdf is not ready yet' while its
Split View clone showed the PDF. S3: a results tab's clone whose primary closed that way never got the freeze (no
'(old)', the old header, the old name): the writes went to the closed primary. All three class 1 (a lying line or tab).

**The rule: the views it closed are those its window listed at `on_window_command('close_selected')` that no window
lists at its `on_post_window_command`; each gets on_close's Find All handling there.** Measured at the post-command: the
closed views are out of every `window.views()`, `window()` None, `is_valid()` still True or already False -- so the test
is the listing, never `is_valid()`. The listener keeps the window's views by ids (`_close_selected_seen`) and hands each
one gone to `matches.view_gone(view_id, buffer_id)` (`_close_selected_gone`); on_close's `view_closed(view)` is now that
same call, so ctrl+w and Close Selected run one path, by ids (a closed view can be invalid by the post, its
`buffer_id()` then not its own). The other views of a buffer come from one helper by the windows (`_open_views`, the
listing and `V.CLOSED`): for the PDF's lists as before, and now for a results tab's own views too, not through the
closed primary's `buffer().views()`. Why the post-command and not `on_close_buffer`: S2 and S3 keep a clone, so the
buffer hook never comes. Only Find All's close handling moves; on_close's other steps (findui's per-view state, a carry,
the deactivation FIFO, the read-back) stay class 3 (sweep S4-S8) and are not routed here.

**Rows** (tab_probe `CS1`-`CS3`, each arm by Close Selected and by ctrl+w; test_wiring
`TestCloseSelectedRunsFindAllsClose`; a FakeTab gone invalid now takes no command, as rig2 S3 saw; reverts in
`~/.claude-scratch/pdfpane/closesel/reverts2.md`, `__pycache__` purged, `PYTHONDONTWRITEBYTECODE=1`): CS1 the list ends,
its tick stops, Find All again opens a new live tab (the post first, the buffer hook first); CS2 the list moves to a
same-window clone and Enter reaches the clone's Viewer with no 'not ready', or the panel goes when the clone is in
another window only; CS3 the clone becomes the list's surface: rows read after the close reach it, and the PDF's close
freezes it ('(old)' labels, name, header), finished and mid-read.
Red on master 8851cb7 core (12 checks: every Close Selected arm; every ctrl+w control and E10CS green), on RV2 (the
post-command's call removed) and on RV3 ("closed" tested by `is_valid()`, which the fake, like the rig at the post,
still answers True). A closed results tab can be dead BY the post (the post at 6-30 ms, the first dead sample at 11-37
ms), and a dead view answers `buffer_id()` 0 and an empty `buffer()` (4215 `sublime.py`: `is_valid()` is
`view_buffer_id != 0`, `buffer()` is `Buffer(buffer_id())`); the fake does so since review 2 (R1), and CS1 and CS3 have a
"dead by the post" arm. It pins both: RV4 (the results tab's rest through the primary's `self.views()`, master's) is red
in CS3's dead arm (7 checks: the list ends while the clone shows it, mid-read rows stop), RVb (the buffer id read at the
post, not kept from the pre) in CS1's and CS3's (7: S1 back, the clone stale); `~/.claude-scratch/pdfpane/closesel/reverts3.md`.
RV5 shows the new FakeTab guard is what lets the fake see S3: without it the dead primary's writes reach the
clone's shared text and CS3's label checks go green on master.

Declared, class 3 (review 2, R2): with two or more surviving clones, a results tab's new surface is the first in
`sublime.windows()` order, where master took the first of the closed primary's `buffer().views()` -- Sublime's real order
there unmeasured; it decides only which window Find All again focuses; the one-clone case is identical.

**Review and rig (2026-11-24).** Review (`~/.claude-scratch/pdfpane/closesel/review2.md`): land, no class 1/2; the
snapshot is never stale (a cancelled command, a pre without a post, a view opened between, two windows); the FakeTab
guard is faithful to rig2 S3; ctrl+w unchanged except the declared surface order. Rig (`closesel/rig3/README.txt`, 18
runs): the fix 3/3 on 4215 + 1/1 on 4213 per arm, master 8851cb7 still shows each bug, ctrl+w controls good. Harness
note: CS2's same-window arms print 2 tracebacks (the scene's TabWindow lacks `project_data`; giving it one makes the
fake's attach fail for want of `retarget`) -- noise, the rows pass.

## E10's parked lists freeze on Close Selected Tabs too: `on_close_buffer` (E10-CS)  *(built 2026-11-24, branch `close-buffer`)*

**The bug (rig, `~/.claude-scratch/pdfpane/closesel/README.txt`: 4/4 on 4215, 1/1 on 4213 at f364f69).** E10's freeze
runs at `on_close`, and Close Selected Tabs (`close_selected`) fires NO `on_pre_close` and NO `on_close`: a Viewer-less
heir closed that way left its results tab saying "stopped at page N: the PDF moved to its other view … Find All again
to finish it", `_LIST_HEIRS` still holding the list. Class 1 by the letter (a lying line), very rare.

**The rule: the buffer's last close, at both hooks.** `EventListener.on_close_buffer(buffer)` fires on every route
measured that closes a buffer's last view (ctrl+w, the tab menu's closes, Close Selected Tabs, the API), sync, once per
buffer, `buffer.id()` the parked key. `PdfPaneListener.on_close_buffer` hands it to `V.lists_parked_buffer_closed`, which
tells that buffer's parked lists the PDF closed through the same `gone_status(CLOSED)` (`_lists_parked_told_closed`,
shared with `lists_parked_closed`). No test of open views is needed there: Sublime says none is left. E10's `on_close`
call stays, because a window close is the one route that fires `on_close` where `on_close_buffer` was never measured;
on a route that fires both, `on_close` comes first (measured) and the buffer hook finds nothing parked (a no-op). Once a
rig run shows `on_close_buffer` at a window close, the `on_close` call and `lists_parked_last_close` can go.

**Rows** (tab_probe `E10CS`; `TabWindow.close_selected` models the route as measured: no pre_close/close, the
activations, the views out of every window's listing, the post, `on_close_buffer` after or before it; `close_view` now
fires `on_close_buffer` after the buffer's last `on_close`; test_wiring `TestParkedListsFreezeAtTheBuffersClose`; reverts
in `~/.claude-scratch/pdfpane/closesel/reverts.md`, `__pycache__` purged, `PYTHONDONTWRITEBYTECODE=1`): the post first,
the buffer first, the heir with another tab (two buffers), a second clone left (no buffer close, still parked), the panel
form (the panel goes), a window close (on_close only). Red on master f364f69 and on R1 (the buffer hook's call removed)
and R3 (a wrong key); R2 (the `on_close` call removed) is red in the window-close arm only, and E10's rows stay green
there, since `close_view` fires the buffer hook too. The sweep of other close-hook logic this route skips is
`~/.claude-scratch/pdfpane/closesel/sweep.md` (report only).

**Review (2026-11-24, `~/.claude-scratch/pdfpane/closesel/review.md`): land.** The fake matches the rig where the fix
depends on it (closed views out of every `window.views()` at the post-command, `window()` None, `is_valid()` True — row
Q7 pins 501584d); a list is told CLOSED exactly once in every hook order (ctrl+w, Close Selected both orders, a window
close both orders, heir + second clone); a non-PDF buffer costs 0.46 µs and tells nothing; a raising `id()` is caught;
a retired generation never gets the hook (Sublime's `unload_module` drops the listener); 6 reverts red; 1919 OK, 53/0,
boot 270/270. Its sweep (`closesel/sweep.md`) found three more lines Close Selected Tabs can leave false (S1 a results tab
closed that way: its list never ends and a Find All of the same query says 'the list is in its tab' with no tab; S2 the
panel's asked-from view: Enter says 'not ready yet'; S3 a results tab's clone stops updating) — real by code, each to be
seen on the rig before its own fix. (All three seen on the rig and fixed: *Close Selected Tabs runs Find All's
close handling* above.)

## Find All's list parked for an heir with no Viewer freezes at the last close (E10)  *(built 2026-11-23, branch `e10-parked`)*

**The bug (rig, `~/.claude-scratch/pdfpane/exitclose/rig/README.txt` E10: 3/3 on 4215, 1/1 on 4213, planted 4/4).**
A PDF tab with a Split View clone closes while its Find All list reads. The hand-over parks the list for the clone
(`_LIST_HEIRS`, "the PDF moved to its other view"), but the clone's attach gets no Viewer ("no renderer yet").
Once the clone closes too, no view of the PDF is open, yet the results tab keeps the "moved" line, unfrozen:
nothing adopts the parked list, `matches.view_closed` skips a tab whose `sub` is set, and only a missing file
(`say_missing`) told parked lists before. Class 1 (a lying line), very rare.

**The rule: the buffer's last on_close.** While any view of the buffer is open, a Viewer can still come to it (a
Reload, discovery's `rebuild_views`, the hand-over at its own close to a further clone), and its load adopts the
parked lists. The attach's "no renderer" return is therefore not a true point. Once the buffer's last view closes,
no Viewer of that buffer can come. So `V.lists_parked_last_close`, called from `on_close` before `matches.view_closed`,
hands the parked lists to the existing `lists_parked_closed` when no other open view of the buffer is left
(`live_views`, without `CLOSED`). That is the same `gone_status(CLOSED)` a closing Viewer's `_lists_closing` gives:
a tab freezes "frozen: as read before c.pdf was closed …", a panel is destroyed, nothing stays parked. A list that
finished before the hand-over was parked silently too, and it freezes the same way. No new wording.

**Rows** (tab_probe `E10`, the real on_pre_close / on_close through TabWindow; reverts in
`~/.claude-scratch/pdfpane/e10/reverts.md`, `__pycache__` purged, `PYTHONDONTWRITEBYTECODE=1`): reading, finished,
a Viewer comes to the heir later (adopted, not frozen, Find All finishes it), a second clone left (still parked,
frozen at its close). Red on master (3 checks); red on revert R1 (the call removed), R2 (told at the "no renderer"
return) and R3 (the other-view test dropped).

**Review (2026-11-23, `~/.claude-scratch/pdfpane/e10/review.md`): land.** The rule is right for every close route that
fires `on_close` (ctrl+w, the tab's x, a window close of both views, Close Other Tabs, an exit) and for every Viewer-less
heir (no renderer, stuck, `_drawn_already`, retired); the `CLOSED` exclusion is exercised by the E10 row (the fake keeps
closed views valid); the panel form freezes and leaves nothing parked (master leaked the `_LIST_HEIRS` entry); reverts
red; 1907 OK, 53/0, boot 270/270. Close Selected Tabs, which fires no `on_pre_close`/`on_close`, left a Viewer-less
heir's line "the PDF moved to its other view …" until a restart: built 2026-11-24 as its own item, *E10-CS* above
(the freeze at `on_close_buffer` too). A heir whose load fails (`_kept`, a locked file) or whose file is missing froze
the lists "as read before c.pdf was closed" while the heir tab stayed open: fixed 2026-11-24, *A clone whose load
fails freezes Find All's lists with the true cause (E10K)* above.

## Forward search's answer on the .tex (F15 rig F5)  *(built 2026-11-23, branch `forward-line`)*

**The bug (`~/.claude-scratch/pdfpane/fwdfail/finding.md`; seen live on 4215 and 4213, `fwdfail/rig/README.txt`).**
`PdfPaneForwardSearchCommand.ready()` runs `show()` and then `refocus()` in one UI callback, and the answer comes in a
later one. So every line a forward search wrote -- the page it found, the stale-data caveat, every failure -- went onto
the PDF's views while the focus was already back on the `.tex`, and the bar shows only the focused view's keys. A failed
press looked dead (I1/I2/J left no trace at all, not even on the console, until the console line below), and a jump
lost its "rebuild it" caveat.
Class 2 (B possibly 1).

**His decision (2026-11-23, "ok, b").** A keyed status on the SOURCE view, for every forward-search line, success and
the stale warning included; the PDF's own line stays as it is. The spec is `~/.claude-scratch/pdfpane/fwdfail/spec.md`
(its section 14 settles the spec check, `speccheck.md`, and the re-check's RC1-RC4 are applied).

**The rule.** A line that answers a forward-search press is written where it always was (the PDF's views,
`pdfpane_sync`) and also on the view the press came from, under `pdfpane_forward` (`FORWARD_STATUS_KEY`). It stays
SYNC_STATUS_MS and is then erased, unless a newer line on that view has replaced it; it also goes when the PDF's line
goes at a reload of that PDF. Only the latest press from a view may write there, and a press that passes the command's
own checks (a saved file, a PDF found) takes that view's previous line down. An invalid source gets nothing. When a
generation stops, it erases every line of this key it left standing. No focus test, no window question, no transient:
the bar shows the key whenever that `.tex` is focused, in any window.

**Where.**
- `viewer.forward_press(source)`, minted by the command after its two early returns, makes the press the latest from
  that view in `_FORWARD` (source view id -> view, press token, the standing line's gen, its writer), erases the line an
  earlier press left there, and drops entries of invalid views. It returns the teller `tell_source(text, viewer)`: it
  writes only while its token is still the view's latest and the view is valid, records the writer and arms the 6 s
  clear, `_forward_clear(view_id, gen)` -- a pruned entry, a newer gen or an invalid view: nothing.
- `Viewer._forward_line(text, tell_source)` writes the PDF's line, then the teller's. The teller travels
  `forward_search` -> `_run_forward` -> its posts (no tool, no data, the exception line), `again` (the retry after a
  reload in the run), `_sync_cannot` / `_sync_missing_tool` / `_sync_no_data` (console and modal unchanged) and
  `_forward_done`, which takes it by position, last (matches_probe and disk_probe fake it with `*args`). The success
  line is written inside `landed()`: it comes with the landing or not at all. "SyncTeX is off" goes through it too,
  reachable only by a kept press. Inverse search and Find All pass no teller.
- A kept press (`disk_allows(rerun=show)`: RELOADING, WRITING, the `changed` dialog's Reload) is the `show` closure,
  carrying `show.tell_source`. It answers at the landing like any press. Dropped instead -- the build ended `changed` or
  `gone` (`_enter`) or the reload failed (`_reloaded`) -- it is never run: `_enter` keeps it in a separate list, and
  `_tell_dropped` gives each step's teller the line the PDF now holds (guarded per call, after the kept-step loop).
  `_disk_line()` is `_say_disk`'s line, factored out for it.
- `_drop_text` calls `forward_drop(self)`: the standing lines this Viewer wrote go with the PDF's line (design 3, 2.4:
  they would name a page of the document before it); a pending press keeps its turn.
- `shutdown()` calls `forward_erase_all()` right after `retired = True`, guarded: a retired generation's clears never
  run. A Sublime restart needs nothing (no `set_status` survives one; rck and RT).
- Tests: `tools/harness/forward_line_probe.py` (the spec's rows S1-S4, F1-F10, N1-N5, X, T1-T4, V1, V2, K, K2, L/M, I,
  R; each with its revert, red then green); test_wiring classifies `_FORWARD` / `_forward_gen` as restart and counts
  the clear as the second SYNC_STATUS_MS timer in its timer baseline; the clone inventory classes that timer N;
  disk_probe's fake `.tex` view got `set_status` / `erase_status`, as a real view has (its Y9 runs the real command); tool_trouble_probe's two stand-in Viewers (tt7) took the new signatures, `_forward_line` and `_sync_cannot`'s `tell_source`.

**Declared (class 3, one line each).**
- **D1.** Out-of-order answers: the PDF's own line still shows whichever press answered last, as on master; the `.tex`
  shows only the latest press's answer.
- **D2.** The `.tex`'s line shows only while the `.tex` is focused: an answer that comes after he moved to another view
  is seen only if he returns within 6 s.
- **D4.** At 1920 px every forward line is expected to fit: B about 98 characters, I2 107, E 70, H's S1 258, against
  the roughly 350 the F15 r3 bar showed (F15's cuts were the 370-character open line, and H composed after the save
  line on the PDF's tab). That is inferred, not measured, since the `.tex`'s own keys come first. At narrower windows,
  and with many `.tex` keys, his answer to the F15 rig's F6 (the cut bar line, open with him) decides both bars; if it
  changes the budget, the stale caveat moves to the front (attack A10).
- **D5.** A kept press (pressed while a build writes the PDF or the tab reloads) shows nothing on the `.tex` until the
  reload lands, as on master; then it answers there, or says it was dropped.
- **D6.** Silent drops stay silent on both views: the PDF tab closed during the run; a missing-tool / no-data /
  exception answer dropped by a reload during the run; a second reload during `again`; a parked landing dropped by a
  reload; a kept press from one `.tex` replaced by a kept press from another `.tex` into the same PDF (`_after_reload`
  keeps the latest press per Viewer) -- the first `.tex`'s older line went at its press, and nothing replaces it.
- **D7.** The other window's 18-56 ms flash at a press (rig S4) and `_open_pdf`'s "already open in another window" line
  on that window's bar (S5) belong to `_open_pdf` and are unchanged.
- **D8.** The first press per tab and reason (D1/E1/F1) now says it in four places: the modal, the console, the PDF's
  key and the `.tex`'s key. Noise, not harm.
- **D9.** After a plugin-host crash nothing of PdfPane runs, so no stop sweep either: a line written in the host's last
  6 s stays on the `.tex` until that view closes. The host comes back only with a restart, which clears every status.
- **D10.** `again` drops `loud`, as on master: when the retried run answers missing-tool or no-data, the first-time
  modal comes one press later. The line itself shows on the `.tex`, so nothing is lost.

**The calls (for him to overrule).**
1. The source travels as a teller closure carrying the view and its press token; on a kept step it rides as
   `show.tell_source`. The alternative was a raw view parameter plus a counter.
2. Only the latest press per SOURCE view writes there, not per Viewer: a second `.tex`'s answer into the same PDF
   belongs on its own bar.
3. A press that passes the command's checks erases the line the previous press left on that view, at the press.
4. The key is `pdfpane_forward`, separate from `pdfpane_sync` (STUCK_ERASED, `unsay("pdfpane_sync")` and the sweeps
   keep apart from it).
5. Leftovers are erased at the generation's stop from its own record, not by a load-time sweep of every view.
6. The `.tex` line is the PDF's text, unchanged; D4 says why no rewording now and what his F6 answer would change.
7. The lines a Viewer wrote are erased at that PDF's reload, with the PDF's line.
8. A dropped kept press is told on the `.tex` with the PDF's drop line (`getattr(step, "tell_source")` at the two drop
   sites, `_disk_line()` factored out of `_say_disk`).
9. `again` keeps dropping `loud` (D10): pre-existing and unrequested.
10. "SyncTeX is off", reachable only through a kept press, goes through the helper too.
11. The disk refusals `disk_allows` does not keep (GONE, paused) are not written to the `.tex`: their lines come from
    `disk_allows`, outside the forward chain, and the PDF they leave focused carries them.
12. FS-4 (a press that opens the PDF leaves it hidden) counts as covered once the landing runs; whether a hidden,
    still-unlaid fresh tab lands while hidden is rig row RF7, and a wait found there is reported, not patched here.
13. `_forward_done` takes the teller by position, so the two probes that fake it stay unedited.
14. The timer baseline in test_wiring ("His rule: no timers") gains this clear as its second SYNC_STATUS_MS site: the
    6 s line of his (b) needs one, the twin of the PDF line's own. **His approval, 2026-11-24 ("1. a"):** keep the
    second timer (the alternative, riding on the PDF line's timer, fails for the drop lines and changes a 41-caller
    signature).

**The console line (his decision 2026-11-23, "ok, write the console line").** The three answers that printed nothing
-- "X is not part of Y", "X is not in the SyncTeX data, which is ... older", "SyncTeX has nothing for X:N" -- now print
their bar line once to the console (`_forward_line(..., console=True)` in `_forward_done`'s three branches), as every
other forward-search failure already printed its own (`_sync_cannot`, `_console_detail`). A success prints nothing; a
press prints once, `again` included. Rows F7-F9, S1/S2 and N2 of forward_line_probe.

**Review and rig (2026-11-23/24).** Review (`~/.claude-scratch/pdfpane/fwdfail/review.md`): rig next, no class 1/2;
1907 OK, 54/0; 16 own reverts red. Rig (`fwdfail/rig2/README.txt`): RF1-RF13 pass on 4215, the core rows on 4213;
master never writes the `.tex` line. Sublime draws PdfPane's key BEFORE "Line N, Column N" (W1), so a long line pushes
those to the right; the 102-character stale line takes 459 px at 1920 px. Declared (class 3): the PDF's own line
survives a plugin reload (N1, likely pre-existing); a fresh open's "SyncTeX ready" replaces the PDF's answer (N2,
the `.tex` keeps it); a fresh open shows the blank PDF tab ~0.4 s first (N3, FS-4's own flash). The bar strips stay
for his eye (VERIFY section 17).

## A PDF of another WSL distribution is refused (F15)  *(built 2026-11-23, branch `f15-min`)*

**The bug (by code, `~/.claude-scratch/pdfpane/f15/finding.md`).** On Windows with mutool, Poppler or synctex in WSL,
`win_to_wsl` dropped the distribution of `\\wsl.localhost\X\home\u\a.pdf` and handed `/home/u/a.pdf` to `wsl.exe -e`,
which runs in the DEFAULT distribution D. With no file there the open said mutool's "cannot open", a lie about his
file; with one there, D's document was shown under X's name and ctrl+s wrote his marks into D's file, booked them as
saved and never touched X's. Class 1. A native mutool never had it.

**His decisions (2026-11-23).** B: "A user should be able to make it work by mounting the other distro and open the
file from the mount or by using a Windows mutool" -- refuse with a true sentence naming the ways out. No multi-distro
WSL work before 1.0: "With native mutool.exe it will work, so covering all the wsl edge cases when having a wsl mutool
is not worth it for now. If people ask for it after 1.0, we can still patch it." The tools and their settings stay
as they were (`wsl.exe -e`, the default distribution, a UNC tool path of another distribution refused with its old
sentence, no `-d`). The spec is `~/.claude-scratch/pdfpane/f15/design-min.md` (round 3; its settled-findings table
is the record of the attacks and the spec check).

**The rule.** With a WSL tool, a `\\wsl.localhost\X\R` / `\\wsl$\X\R` document (either slash, behind `\\?\UNC\`, any
case) is handed to the tool only when X is WSL's default distribution (casefold), as `/R` -- the bytes it had before.
Otherwise `OtherDistro` (a `Said`) is raised before any run names it. Every other path is unchanged. D is one cache
in renderer (`_default`, `default_distro`): a pass trusts it; a refusal asks again first, so it never rests on a stale
D; the in-place save asks afresh (`Backend.check_document`, in `flush_pending` right after `_check_claim`). A failed
ask is never kept. No lock, no ask at discovery, none for a drive path or a native tool.

**Where.** `wsl_doc_path` is the one checked translator: `Backend.path` in WSL mode (every document run of both
backends: open, reload, the password probe, render, text, search, outline, links, Copy, print), and `viewer.to_tool`
for a WSL synctex (the PDF and the `.tex`). `win_to_wsl` stays pure (tool paths, `sibling_paths`, `w1_trigger`).
Print's own copy in WSL is not a document: `print_copy` returns it as a `ScratchCopy` carrying its tool path, which
`Backend.path` hands the tool as it is -- no check, no ask, no refusal, master's bytes (rig F1: the spec had it "pass on
the cache", and with an empty cache a drive-path print asked once, 164-222 ms on print's thread, and a failing ask
would have refused it with S2 naming `source.pdf`; master asks nothing). The job folder's copy is a drive path.
`from_tool` maps synctex's output with the same cache, asked only for a path that needs a distribution; synctex's own
distribution ask and its two globals (`_synctex_distro`, `_synctex_distro_ok`) are gone. `wsl_distro` now takes only
one line with no whitespace or control character as an answer; any other non-answer that is not WSL's own UTF-16
diagnostic reads "WSL did not name its default distribution" (also in the tool path's refusal, which read "WSL
reported an error"), and its timeout carries its 20 s.

**The sentences** (renderer, one writer each; test_wiring M16). S1, MuPDF: *a.pdf is inside WSL's Debian, and PdfPane
runs mutool in your default WSL distribution, Ubuntu-24.04: set mutool_path to a Windows mutool (or put one on PATH
and restart Sublime), then close every tab of a.pdf and open it again; or open it from a mount of Debian inside
Ubuntu-24.04 (a \\wsl.localhost\Ubuntu-24.04\... path)* -- the Windows clause stays only if rig row RW passes
(VERIFY §16), else it goes and the sentence goes back to him. S1, Poppler: the mount only. S1, synctex: *a.tex is
inside WSL's Debian, ...: open the PDF and its .tex files from a mount of Debian inside Ubuntu-24.04 (...)*. S1m, a
rest under `/mnt/<letter>` of another distribution (whose `/mnt` need not be the default's): *a.pdf is opened through
WSL's Debian, and PdfPane runs mutool in your default WSL distribution, Ubuntu-24.04: open it as C:\work\a.pdf*. S2,
the ask failed: *a.pdf is inside WSL's Debian, and WSL could not be asked for its default distribution, where PdfPane
runs mutool (<why>); PdfPane asks again next time*. They show through the existing plumbing: the open's bar and
console, a loaded tab's Reload lines, forward and inverse search, SyncTeX status's query, Find All (which pauses at
once on S1, `PAUSED["distro"]`, no retry), and the save net: two causes, `FOUND["distro"]` (*... found it in a WSL
distribution other than your default (see the console); Save As writes them to a copy on a Windows drive*, without a
Viewer *they stay in this tab*) and `FOUND["distro unasked"]` (*... save again*, without a Viewer *PdfPane: Reload,
then save again*). README and the tool paths' settings comment say it in one sentence (M18). Since 2026-11-24 the bar shows each
sentence's short bar form and the console the whole: *F15's refusals on the bar* above.

**Declared (the severity rule; one line each).**
- **The save's race -- his decision (Q3, 2026-11-23: "a", declare it).** A `wsl --set-default` landing in the
  milliseconds between the in-place save's fresh ask and its `wsl.exe -e mutool run` spawn makes that run write the
  marks into the new default's file at that path. Not closed in the save's own run (no `$WSL_DISTRO_NAME` check).
- **A kept tab holding marks whose open is refused -- his decision (Q4, 2026-11-23: "as you recommend", declare it).**
  No proven route writes its marks: they stay in the tab (Sublime's own box guards its close); S1's ways out reopen
  the file without them. Rare: it needs marks restored from a session in which the file loaded, and a default switch
  or a failed ask since.
- After `wsl --set-default` while Sublime runs, a pass rests on the cached D until a refusal or a save of a UNC tab
  asks again -- with a native mutool and a WSL synctex nothing else asks, so possibly for the session: page images,
  text and jumps from the new default's same-path files, and an inverse search may open its same-path `.tex`. Never a
  write by PdfPane.
- A cold WSL slower than 20 s at an ask gives a true S2 where the run had 120 s; it is asked again.
- A loaded tab's render says "could not draw page(s) N -- see the console" (the render keeps `str(e)`); the console
  carries S1.
- The mount way out is his words and WSL 2's (`/mnt/wsl` is shared between WSL 2 distributions); README names it
  without a command.
- The review's three (class 3, `~/.claude-scratch/pdfpane/f15/review/review.md`), one line each:
  - With one mark, the "distro" line reads "your 1 mark is not in a.pdf yet -- ...; Save As writes them to a copy on a
    Windows drive" (without a Viewer "they stay in this tab"): "them" for one mark, as the "gone" line already says.
  - A failed ask's own bytes (an exit with no WSL diagnostic, or an answer that is not one name) are kept as the
    reason's `detail` but reach no console line: the document refusal prints S2 with "WSL did not name its default
    distribution" only.
  - On an unkeyed clone of a kept tab whose open was refused with marks, the "distro" no-Viewer form says "they stay in
    this tab" where other causes say "its other tab"; closing the keyed tab hands the marks to the clone, so not false
    in effect (rare: the declared kept-tab case plus a clone).
- Out of scope, listed: a drive letter mapped to `\\wsl.localhost\X` (coverage F9), and the renderer arm's endless
  reload (messages M-10: fixed 2026-11-24, branch `reload-loop`).

**Rows** (each red on its revert, green restored; `__pycache__` purged and `PYTHONDONTWRITEBYTECODE=1` for every run;
the table is `~/.claude-scratch/pdfpane/f15/impl/reverts.md`). Headless rows fake `sys.platform = "win32"` and the
default distribution at `run_raw` with printenv's argv, names no machine has. test_renderer `TestOtherDistro`: M1 (every
document call of both backends refused with S1, no run; and in every spelling), M2 (the default's document in every
spelling: master's argv byte for byte, one ask), M3 (S1m), M4 (other paths and a native backend ask nothing), M5 (the
cache's three rules), M7 (eight failed asks, each S2 with its why, never kept), M7b (the tool path's ask validates),
M8 and F1 (print's chain on its scratch copy asks nothing, the cache filled, stale or empty, and never says S2 with a
failing ask; reverts: the copy a plain host path, a fresh ask inside `apply_annotations`), M15 (discovery asks
nothing). matches_probe M9 (synctex on the shared cache) and M10
(Find All pauses at once). savenet_probe 1501-1505 = M6, M13, M14, M11, M12: a WSL-mode MuPDF through a stand-in
`wsl.exe` that runs this machine's mutool, paths under the row's share read as another distribution's, and
`renderer.wsl_distro` faked (`sys.platform` cannot be faked while real tools spawn). test_wiring `TestOtherDistro`
M16-M18. Changed knowingly: test_savenet's table (two causes, `OURS_ONLY`, `NO_VIEWER`), test_wiring's state
inventory (`_default` in, synctex's two globals out), and the harness seams that faked `V.wsl_distro` or
`V._synctex_distro` (matches Y15 and R11-F5, synctex_probe, windows_probe, toolpath_probe, tool_trouble_probe), now
`R.wsl_distro` with `R.forget_default()`. M2's second revert as the spec words it (matching the path unstripped) stays
green: an unstripped `\\?\UNC\` path falls through to `win_to_wsl`, which strips it itself and runs it -- the
bypass that opens for ANOTHER distribution's long spelling is caught by M1 over every spelling, which goes red on it.

**The rig** (VERIFY §16, his default distribution only): R0 the ask's cost, R1 a drive path, R2 the default's share
in every spelling (fixture in his default distribution's /tmp, made and removed by the job: his answer to Q1, "OK"),
R2s synctex through the share, RW a Windows mutool on the share (his winget mutool: his answer to Q2), R3 the
refusals on real surfaces, R4 the failed ask with WSL's real bytes, R5 print.

**Review and rig (2026-11-23).** Review LAND (`~/.claude-scratch/pdfpane/f15/review/review.md`): its own probe
reproduced the finding on master (D's file written) and nothing written on the build, across a default switch and a
plugin reload, with a positive control; the default's document in 13 spellings x 19 calls = 247 cases, argv equal to
master's; 8 reverts red. Rebased onto 8a3fb5a (range-diff: code commits identical). Rig (`f15/rig/README.txt`, 22
runs, 4215, R1/R2/R2s/R3 also 4213, his default Ubuntu-24.04, WSL mutool 1.23.10, WSL synctex 1.5): R0 the ask
176-206 ms warm (an open's 188-242 ms on a worker, a save's 166-225 ms on the UI thread); R2 four spellings open and a
mark saves in place (bytes checked inside WSL); R2s forward and inverse search through the share; **RW his winget
mutool 1.28.5 opens, renders and saves a mark in place on a `\\wsl.localhost` PDF -- the Windows clause of S1 stays**;
R3 S1's text whole in the status and the console (on screen cut at 1920 px -- his eye, VERIFY §16; his answer
2026-11-24, "shorter line": *F15's refusals on the bar* above) with no run naming the document, S3 with Sublime's box, the mark pending, Save As writes the
copy (master under the same fake writes the mark); R4 S2 in WSL's own words, asked again; R5 print adds no ask. The rig
found F1 (a drive-path print asked once, and a failing ask would have said a false S2 naming source.pdf) -> fixed
(print's own copy is not a document, above), rerun 4/4: 0 asks. Not reachable live: S1m (Windows itself denies
`\\wsl.localhost\<D>\mnt\c\...` with error 13 and PdfPane says 'no such file' -- pre-existing, left as is by his
decision 2026-11-23: "we would fix it just to say something similar") and Find All's paused line (the text read is
refused first; M10 headless). Declared (class 3): a `wsl --set-default` between print's scratch echo and its chain
fails that print with mutool's 'cannot open' (no file of his written); after a refusal, find says "no match ... (page
N's text could not be read)" while the word is on screen and S1 is printed nowhere (a new surface). Seen live too: the
declared stale pass (an open tab's reads on a stale cache after a default switch). Pre-existing, its own item: a
failed forward search's line is set on the PDF's views while focus returns to the .tex, unseen (class 2).

## apply_phantoms' CPU: the trusted path, the bulk, close by the key, the kept memo  *(built 2026-11-23, branch `trusted-phantoms`)*

The design, its rows and the rig's measurements: `~/.claude-scratch/pdfpane/phantoms/design.md` (Round 2, B-0..B-9
with S1-S13); the rules the code leans on (I1, I2) are the comment at `Viewer._pushed`.

**Declared (class 3, the severity rule; no known trigger for any):**
- An `add_phantom` raising inside a bulk (every page changed: the key is erased, then every page added) leaves the
  document blank until the next push; master's PhantomSet adds first, so it kept the old pages up. Both show every
  page once after the next push.
- A raise inside `erase_phantom_by_id` on the per-page path leaves that page's old phantom up beside the new one:
  n + 1 until the next bulk or close (master leaked 2 there).
- A drop of some of the key's phantoms that spares the last page and changes no text is not seen by the canary
  (`_last_page_holds`): those pages stay blank until a rewrite, a bulk or a close. Every Sublime eraser known also
  replaces the text; another plugin erasing ids of the key "pdfpane" is a key collision.
- The bulk is strict (every page changed): a push that changes all but a few pages at a big page count pays an erase
  by id per page (~1.9 s at 20,000, as the rig's B1 zoom).

**Seen, not a defect.** A pending mark restored at load (a restart, a hand-over) now shows its band right after the load,
also on a page whose raster has not arrived; master showed it with that page's raster or after the first tab switch
(`_load_pending` repaints like every other writer of `pending`).

**Review and rig (2026-11-23).** Review (`phantoms/review/review.md`): no class 1 or 2; its own 16 reverts red; F1 (a
stale memo on restored-mark pages once C5 removed activation's net) fixed by the repaint above, re-check LAND; two test
gaps declared (the `before` half of `_load_pending` and repaint-vs-drop are not pinned). Rig (`phantoms/rig2/README.txt`,
57 runs, master and build alternating, 4215 and 4213): big20k deliveries 12-24 ms (master 292-439), close's pages
24-29 ms (869-1,210), the pgdn gauge hold 66-94 ms (336-399), the zoom push 0.71-0.75 s quiet (2.6-3.8 s; the 0.8 s bar
holds only on a quiet machine, under load ~3x faster than master); pgfmanual's Find All delivery 5-16 ms (264-391); five
activations keep the memo (master drops 1,321); CHECK and extents equal to master's at every step; P3 and S9 hold;
**R-ATK1 passed** -- with a positive control that sees the jump every run, the bulk's erase-then-add matched master to
the pixel in both views at every read, so the two-key order is not needed. The canary costs ~0.2 ms at 20,000 pages.
A closed view whose buffer lives on in a clone answers `query_phantoms` with `[]` at once (the canary reads False, the
full path runs). Declared (class 3): 1,321 adds cost either ~50-80 ms or ~175-300 ms from run to run, on both pins,
unexplained; an edge-only scheme change shows the page edge only with the next delivery, as on master.

## The scratch folder's owner never takes its own lock again  *(built 2026-11-23, branch `own-lock`)*

**The cause (measured, `~/.claude-scratch/pdfpane/daemon-flake/finding.md`).** On POSIX a fork copies every open file
into the child, where the copy stays until the child execs. A `flock` belongs to the open file description the copies
share, so for that window `owner.lock` stays locked. `_drop_scratch` (atexit, and through `release_scratch` at an
unload or in `on_exit`) closed its lock, and then `_sweep_one` took it again and `remove_dead_lock` took it once more.
If any thread was starting a process at that moment, its pre-exec child held the process's own fd (fd 3) or the
sweep's fd (fd 7), and the retake was refused. The folder then kept `owner.lock`, plus the script in flight when the
first take failed. That is `test_a_daemon_worker_in_mutool_at_exit_leaves_nothing`'s flake: 5/100 at idle and 32/100
under a 12-core CPU burner (the finding). The holder was caught in /proc: a child that was still python, with
owner.lock open as fd 3 or 7. For users this is class 3: a 0-byte lock (± a script) that the next start's sweep
removes. It needs Linux or macOS and a spawn beginning within about 1 ms of the drop. On Windows the mechanism does
not exist: there is no fork, and handles are not inherited. That part is reasoned, not measured.

**The fix.** `_drop_scratch` passes its HELD lock into `_sweep_one` as the sweep's take. The owner never lets go and
then takes its own lock again. On POSIX every sweep (the owner's, or a sweep of a dead folder) empties the folder,
unlinks `owner.lock` while still holding it, closes it, and only then removes the folder. Nothing takes a second
`flock`, so a child's copy has nothing to refuse. This is printout's own unlink-while-held, as `remove_dead_lock`
does it, minus the release and retake. Windows keeps today's order: let go first, then `remove_dead_lock`, because an
open file cannot be unlinked there. If the lock passed in is no longer the file at the lock's path (`_holds` is
False), it is closed and the sweep runs as an ordinary one. `_sweep_one` takes `nt`, the way printout's functions
do, so the tests can fake the platform. Nothing else in printout's lock protocol changed.

**Declared, not guarded (class 3, the severity rule).** A sweep's FIRST take can still meet a copy of the lock that
some fork made earlier. Two cases: a copy of another live process's own take of a dead folder, in which case that
sweep finishes the folder, or a copy of this process's earlier take of a folder that sweep then could not remove.
Either way the folder is dead and the next sweep takes it, unless it is kept for what it holds (a stranger in it: kept by every sweep, by design, as before). A fork inside a dead folder's take refuses nothing any
more (row 3). The finding counted that case as part of the residual, but the same change fixes it.

**Rows** (test_renderer `TestNothingOutlivesTheProcess`; each red on its revert, `__pycache__` purged,
`PYTHONDONTWRITEBYTECODE=1`, `~/.claude-scratch/pdfpane/daemon-flake/impl/reverts.py` and `evidence/reverts.out`).
A forked sleeper that never execs stands in for the spawn's child.
- (1) A sleeper forked before `_drop_scratch` leaves nothing. Red on revert A (close first, then sweep) and on
  master, where it leaves the folder.
- (2) A sleeper forked as the owner's sweep reads its first entry leaves nothing.
- (3) The same inside a sweep of a dead folder leaves nothing. Rows 2 and 3 go red on revert B (on POSIX too, let
  go and then `remove_dead_lock`) and on master. Revert B also fails row 1, because the child holds the own fd at
  the retake.
- (4) A lock passed in that is not the file at the path is closed, and a file someone else holds there keeps the
  folder. Red on revert C (no `_holds` check), which unlinks the holder's file.
- (5) POSIX: unlinked while held, and `remove_dead_lock` never runs. Windows, faked with `nt`: the lock is closed
  first, then `remove_dead_lock` runs with the file still in place. Red on revert D (Windows unlinks while holding
  too) and on revert B.

The rest of the class is green. Under a 12-core CPU burner capped at 64M, the daemon-worker test ×100:
- HEAD: 0/100, twice.
- master's renderer.py, interleaved with those runs: 45/100, then 48/100. Of the 48, 46 left the lock and the
  script, and 2 left the lock alone.


**Review and rig (2026-11-23).** Review GOOD: forks before the drop, inside the own sweep and inside a dead folder's sweep leave nothing on the branch (master leaves owner.lock); a multi-process probe (up to 12 live workers sharing one temp, random delays, crashes, spawns) saw 0 live folders swept on branch and master, while a deliberately broken copy was caught 333/333; the flaky test under load 0/50 twice vs master 17/50; 7 reverts red. Rig (*Own lock on Windows (1822282)*, 4215 and 4213): 6 normal exits, 2 of them with a job in flight, leave nothing; a forced kill's folder is swept by the next start's first scratch job -- the Windows path did not regress.
## Counted time in every script: the outline walk under J10  *(built 2026-11-23, branch `forward-time`)*

**The cause (measured, `~/.claude-scratch/pdfpane/p6/finding.md`).** J10: the WSL VM's realtime clock is stepped BACK
by 2-3 s about every 31.5 s (journal 2026-11-22/23: 1,223 steps in 10.4 h, all backward), and mujs's `Date.now()`
reads that clock (gettimeofday). The outline walk set `deadline = Date.now() + budget`, so a step inside it held a big
outline's open or reload landing for the budget plus the step: 7.5 s against the 5 s X-SD-WALK promises, reproduced
3/3 with an LD_PRELOAD step of 2.5 s (p6's flake, ~1 run in 6 while the VM steps). The skip check
(`Date.now() - geometryBegan`) read a slow read short by the step, so it walked where it should skip. The picture
scan already counted only Date.now's forward steps (design v4.1 10.12); Part 1's walk and skip missed that fact --
a sweep-the-call-sites miss.

**The fix.** ONE fragment, `_FORWARD_TIME_JS` (`now()` with the tests' `CLOCK`, and `stopwatch()`: the forward steps
between its readings, a backward step counting 0), spliced once into each script that measures time:
`_PICTURES_JS` (its slice, as before), `_OUTLINE_JS` and `_GEOMETRY_JS`. The walk reads a stopwatch per item; the
geometry run's skip reads one started before its open, now once per page too, since a stopwatch read only twice
cannot tell a step from a fast read. A step now costs at most the one interval it falls in (the smaller of that interval and the step) (an item, a page; the open or a
`loadOutline()` still hides up to its own length). Budgets and their values unchanged. The tests' spins (p6's
25 ms entry, `_BUSY_JS`, test_timed_save's `spin` and pad timing, savenet_probe's `_spin`) count the same way, so a
step no longer stretches a planted spin either. `tools/print/print.mjs` keeps `Date.now()`: Node, not mutool, and only
a log line.

**Rows** (test_renderer `TestGeometryOutline`; each red on its revert, `__pycache__` purged,
`PYTHONDONTWRITEBYTECODE=1`): a scripted clock stepping back 2.5 s at the walk's 20th entry -- cut after 51 entries
(revert, the deadline: 75); a read 4 s long by counted time whose clock says 1.5 s at the check -- OUTLINE-SKIPPED
(revert, the difference: it walks); no script of renderer.py reads `Date.now` outside the fragment, which the three
scripts splice once each (revert: any). test_picture_jobs row 3.29b (the slice under a step) green through the
fragment (revert: the stopwatch's forward-only test -- it and the walk and skip rows red); p6's real-time row green. Under
the finding's LD_PRELOAD clock (mutool's gettimeofday stepped back 2.5 s at 2.0 s): p6 3/3 at 5.06 s (revert, the
walk's deadline: 3/3 at 7.51-7.53 s; the 25 ms entry's Date.now spin: 2 of 3 at 7.53-7.54 s), and test_timed_save
t15 -- one of the suite's known flakes -- 2/2 at 3.7-3.8 s against 5.58 s with its spin read from Date.now (2/2),
so a J10 step inside a planted spin fails t15 (whether its observed flakes were that is not shown).


**Review (2026-11-23): PASS.** Under the shim (a 2.5 s backward step) the walk ends at the budget wherever the step
lands except inside one long uninterrupted stretch (a 0.7 s loadOutline: 5.7 s; master 7.53 s) -- the declared limit;
the skip check skips a spread slow read master wrongly walks; 276 of 276 geometry/outline outputs and the picture jobs
byte-identical to master on a quiet clock; the per-page read about 1 us a page (big20k 0.413 vs 0.390 s); 7 reverts red.
## An input panel in find's place collapses the park  *(built 2026-11-22, branch `park-collapse`)*

**The rule it keeps.** PLAN item 1, *Decided while planning, 2026-09-12* (his, each agreed one at a time): "The panel
closing collapses the selection." With the find panel up, `_rest` parks the selection reversed over the decoys' current
set; down, a caret at the set's end.

**The bug (master 1bec0ea, measured).** Rig README *Decoy counts and selection (1bec0ea)*, 4215 and 4213: Go to page
over an open find panel left the park standing -- Sublime's own "150 characters selected" from the input panel's
activation until the next ctrl+f (~9 s and ~7 s there: no time limit), after Enter (B1) and after Escape (B2). The
console (B7) and Escape in the find panel (B8) collapsed; the goto overlay, Goto Anything and the command palette over
the field (B3-B5) keep find up, and the park with it, as the rule says. The cause: `command_passing` collapses only on
a `show_panel` while find is up (`_panel_replaced`) or a `hide_panel` while find is up (`_panel_closing`), and
`sublime.show_input_panel` runs no `show_panel`; its Escape is `hide_panel {"cancel": true}` with the active panel
`input`, where `_panel_closing` returns at once. The same path by code: the password prompts, the print range, PDF path,
and any other package's input panel.

**The fix.** One place, the input field's activation (`findui.note_active`, the widget branch, which every input
panel's field reaches): `_input_panel_over_find` -- an `input:input` field activated while find's session is
`hooked` and the target's selection IS the park -- runs `_panel_replaced`, exactly as the console does. One panel
slot: an input panel up means find's is down, so `active_panel()` is not asked. Measured since (rig README *Park
collapse fix (829ed59)*, 4215 twice and 4213, all six input activations): **the input field activates INSIDE the
`show_input_panel` call** (stack: `show_input_panel` <- `host.show_input_panel` <- `PdfPaneGotoPageCommand.run`,
re-entrant dispatch), **and `window.active_panel()` reads `'input'` by then**. Not PdfPane's own prompt, which is find
itself (the fallback's): it is owned once shown, and `Prompt.opening` covers its field activating inside that call, as
measured. Overlays' fields are not `input:input`, so B3-B5 stay as they are. **The park guard** (the review's N1):
`hooked` can outlive find on a route no hook sees (an unhooked close; on the harness, alt+Enter Find All's
`close_panel`), and then the target's selection is the reader's own; the collapse runs only while that selection is
exactly the park `_rest` put up (`_park`, `_parked`), so an input panel never moves a selection of his. The search, its highlights and the decoys stay (as under the console); F3 re-finds. Nothing else changed:
the park while the panel is up, Enter/F3, the prompt, Find All, the decoy layout.

**Rows** (findui_probe; each red on its revert, `__pycache__` purged, `PYTHONDONTWRITEBYTECODE=1`), both activation
models (inside the call, after it): Go to page over the find panel, Enter and Escape -- the park collapses to the set's
end and the search and decoys stay; the password prompt and the print range prompt -- the same (revert: the whole hook,
all eight red); the Vintage route's prompt over the find panel -- not taken for a panel in find's place, `hooked` kept
(revert: `opening`, the inside arm red; revert: the owner check, the after arm red); the goto overlay and the command
palette over the field -- find up, the park kept (revert: the element check, both red); Go to page with find closed --
the reader's caret left alone (held by both guards now); find closed by a route no hook sees, the reader's own
selection, Go to page -- left alone (revert: the park guard, both arms red, the selection moved to the set's end); find
closed by Escape, a selection of the reader's on the park's very span, Go to page -- left alone (revert: the `hooked`
check, red). Rig (*Park collapse fix (829ed59)*, before the park guard): B1 and B2 collapse at the input field's
activation, no "characters selected" on the bar; B3-B9 as on master. The rows keep both activation models though the
inside one is the measured one. `printing.py` reads `findui.INPUT_PANEL` instead of its own copy. Rig with the guard
(*Park collapse guard (12c6c45)*, 4215 twice, 4213 once): at the Go to page command the live selection equals
`_park(viewer)` exactly (reversed, not normalised) in all six openings, so the guard lets the collapse through; B1 and B2
collapse, B3 and B8 as before, no "characters selected" at any read.

## The scrollbar slack dropped: fit width without the 2 em + 1  *(built 2026-11-22, branch `padding`)*

**His decision** (2026-11-22, his words): "The two-sided padding for avoidong the scroll bar to appear on search can be
dropped." Confirmed: "yes, both sides".

**What it was.** Since inline pages (7ce192e; the record *Inline pages: one inline phantom per page*, 'x: one
`paper_left()`') `fit_box` gave the host line's reserve as `ceil(3.75 em)` plus a slack of `ceil(2 em + 1)`, on both
sides (his "centred", `HOST_RESERVE_BOTH_SIDES`). The slack had one job: with a query's host line laid, Sublime draws a
horizontal scrollbar once the layout passes about `vw - (2 em + 0.5)` (rig *Inline fixes (fadfd89)*, a two-point fit,
4213 and 4215), and the slack kept the layout under that, so a search brought no bar.

**What changed.** `fit_box`'s host reserve is `ceil(3.75 em)` alone; the slack line is gone. Nothing else in the code:
fit width (`fit_room` -> `target_width`), fit page and fit height (their zoom is relative to `fit_room`, their centring is
`centre_pad` -> `fit_box`), a clone's width fit (`fit_room(clone) / fit_room(tab)`) and `centre_pad` all read
`fit_box`, so all lost it at once. The fit page is `vw - 2 ceil(3.75 em) - 2 side`: **808 at a 900 px view and em 8.25
(was 772: 36 px wider, 18 a side)**; 776 at em 11.55 (a User shield of 16; was 726). Still ~64 px narrower than the
fold's `vw - 28` (872) at 11: what remains is the host reserve, 31 px a side.

**What stays, and why.** The host reserve `ceil(3.75 em)` a side (his "30px narrower pages are fine"): the room of the
host line (one space and the fold marker, measured 30-31 px at 11, RI-6), so the mark the find panel selects stays
inside the viewport -- with the host laid the layout ends at `vw - ceil(3.75 em) - side + em + 5 + 3.64 em` < `vw` at
every em by this arithmetic (897.25 in 900 at em 8.25). Measured on the rig (*Padding (2aaf990)*, 4215): at font 9
(em 6.60) the laid host was 28.6 px (~4.34 em, not 3.64) and the layout 1.2 px past the 1751 px viewport, so about
1 px of sideways travel exists there; no sideways scroll happened and the mark's selection stayed inside (class 3,
declared). `HOST_RESERVE_BOTH_SIDES` True: the page centred in the full viewport. `side`
(`max(margin / 2, ceil(em + 5) + 1)`): the layout without a query ends at `vw - ceil(3.75 em) - side + em + 5`, under
the bar's threshold at every em, so reading at fit brings no bar. `paper_left()`, `SIDE_SLACK` (Sublime's 17 px of x
travel, a different thing despite the name) and the title detector are untouched.

**What may now appear, accepted by him.** With a query's host line laid at fit, the layout passes `vw - (2 em + 0.5)`
(897.25 > 883.5 at em 8.25; by the arithmetic whenever `side < 6.64 em + 5.5 - ceil(3.75 em)`, about `2.89 em + 5.5`,
i.e. at every em with the default margin), so **Sublime may draw a horizontal scrollbar during a search**; it then takes 15 px of the viewport's height
(measured). The bar stays while the query is in the find panel, also after Escape, and goes when the query is cleared
(rig: the host line stays laid while a query is in the panel). The viewport's width does not change with it, so
poll()'s width refit does not fire. His decision accepts the bar. Declared (class 3): a Split View clone shares the
tab's pad, so a clone more than ~31.5 px narrower than its tab (em 8.25) now shows a bar without a query (before: from
67.5 px) -- the look only, the X-INLINE-CLONE-CENTRE class. Rig: VERIFY's RB-I5, re-stated.

**X-INLINE-CLONE-CENTRE moves back.** The inline record's offsets "with the final slack" were the slack's (it "doubled
the clone's offset under 'centred'"). Re-measured by the same method (native_probe's row-92 shape: an 845 px tab
fitted, its clone narrowed, Fit Width in the clone; the page's offset right of the view's centre, + right, - left; the
method re-gave the old figures exactly on master 5547ca3 first): **centred** (the switch True) -- the tab 0; clones 830
+7, 815 +15, 800 +15.75, 700 +15.75, 600 +16.25, 463 +15.75. **The other placement** (False) -- the tab -15.5; clones
830 -8.5, 815 -0.5, 800 / 700 / 600 / 463 +0.25. His call after his trial stays open.

**Rows** (each revert red; runs with `__pycache__` purged and `PYTHONDONTWRITEBYTECODE=1`): inline_probe's ib7 now
holds, at em 6.05 / 8.25 / 9.0 / 11.55 / 21, the layout without a host under the bar's threshold, the layout with the
host (its measured 3.64 em) inside the viewport, the paper centred -- its old clause "with the host under the bar's
threshold" was the slack's own pin and is gone (revert: no host reserve, red); **ib7's width row**, new: `fit_room` ==
`vw - 2 ceil(3.75 em) - 2 side` at every em and 808 at 900 px / em 8.25, the expectation spelled out, not read from
`fit_box` (revert: the slack back, red: 772). nav_probe's tab-x pins re-pinned by hand at 808: zoom in 1 / out 2 36.5
-> 59, zoom in 2 / out 1 157 -> 185, zoom in 3 307.5 -> 343, `centre_pages` off zoomed in from his x 100 236.3 ->
236.5 (revert: the slack back, red). landing_probe, ui_probe and native_probe read `fit_box` / `fit_room` and stayed
green unchanged.

## Reload bands: an index chunk that proposes a page on screen asks for its band  *(built 2026-11-22, branch `reload-bands`)*

**The problem (master bf59828, measured).** After PdfPane: Reload or a rebuild by copy-over (the LaTeX loop) with a
search up, the match bands on the page on screen did not come back by themselves -- 30 s and more, until a scroll that
rendered a new page or F3. Rig README *Reload bands (bf59828)*, 4215: 7/32 palette reloads and 2/16 copy-overs missed;
a miss never recovered by itself (bands [] at +1..+30 s in 9/9). Not a lie (the find key is erased by the reload, the
bar names no match): class 2, common UX. Headless on big20k (20,000 pages, query "Hello", a reload; one run) master
missed too: the full index read, no XML read at all.

**The cause.** Bands are asked for only by `sync_text` (on-screen pages that are candidates and not resolved), and its
only caller was `deliver()` after a render batch. The reload's `_drop_text` forgets the candidates
(`SearchSession.forget`) and the band data; the index chunk that makes the page a candidate again
(`_deliver_index` -> `search.absorb`) called only `_resume_step`, which re-drives a parked step or a list. When the
re-render's last batch (the prefetch) landed before that chunk -- the two land within 0-14 ms of each other in 28/39
sampled cycles, and all 9 misses were that order -- nothing asked. By code a search typed while the index builds had the
same gap for any on-screen candidate the walk does not read.

**What changed.**
- `SearchSession.absorb` returns the pages it newly made candidates (behaviour otherwise unchanged).
- `_deliver_index` calls `sync_text` after `_resume_step` when one of those pages is on screen -- the render path's own
  call, no second band-request path. A chunk that proposes nothing on screen asks nothing: no `sync_text`, no wake, no
  repaint.
- `sync_text` no longer queues a page the walk has queued as urgent: in the same delivery the walk and the band ask for
  the start page, and it was read twice (measured in I21 before the change; true of the render path too).

**The cost (big20k, 313 chunks, headless, master vs fix, one run each).** sync_text calls per index: from renders equal on
master and fix (2 with the view on p. 1; 3 with it on p. 10001 at the open, the review's run); from the index 0 (master) and 1 (fix, the screen's chunk) with "Hello" (every page a candidate),
0 and 0 with a query that matches nothing. XML reads: at the open, 1 (the walk's 8 pages) on both; after a reload,
master 0 (the bug), fix 1 (p. 1, its band). UI thread: the added `sync_text` 0.009-0.010 ms once per index; the gate
0.43 us per chunk (64 new candidates, off screen); `absorb` median 0.052 vs 0.049 ms per chunk (the new-candidate
set); `_deliver_index` totals within run noise (Hello at the open 138 vs 131 ms over 313 chunks). Probe:
`~/.claude-scratch/pdfpane/reload-bands/impl/cost/`.

**Review and rig.** The review (2026-11-22) accepted it: fixed in both orders and for a search typed while the index
builds (real mutool); on big20k at most one added sync_text per index; the urgent-skip never drops a needed read (a
failed urgent read is retried page by page; the one changed outcome is master's accidental re-read, which had
contradicted its own "could not be read" line). Declared (class 3): the opposite order still reads a page twice (a page
in the want queue then queued urgent by a step), pre-existing; a fully skipped sync_text still wakes the worker once
per index. The rig (README *Reload bands fix (7a6352d)*, 4215 and 4213): bands back without a key in 37/38 palette
Reloads and 19/19 copy-overs (master's earlier session: 25/32 and 14/16); a sync_text trace saw the index chunk ask in
47/47 cycles, three of them in master's losing order (render first) -- all hits. The one palette exception was a load
stall (30 s at 'loading v.pdf...', the fix's code not reached), the separate 'loading stall' thread.

**Rows** (index_order_probe; each red on its revert with a FAIL line, pycache purged, PYTHONDONTWRITEBYTECODE=1, each
revert run twice):
- I19 real: a reload of the same bytes, the index's first chunk held until the re-render is idle with every page it
  wants; then the chunk: p. 1's band asked and delivered with no render after it. Revert (no call in _deliver_index):
  rects [].
- I20 real: a find typed while the first chunk is held (parked), the walk from p. 11, the view on p. 1; then the chunk:
  p. 1 and p. 11 both have bands, no render after. Revert: p. 1 missing.
- I21 fake, 1,300 pages, screen p. 900, needles 5/900/1200, the find typed before the index: 21 chunks, ONE sync_text
  (the screen chunk's); p. 900 read once. Reverts: no call (0 calls), the call ungated (21), no urgent check in
  sync_text (p. 900 read twice).
- test_pdftext: absorb returns only the pages it newly proposes, plain and regex (revert: absorb returns None).

**Runs.** On eb83ac0 the suite (1881 tests OK) and all 52 probes green (`rbands-impl`).

**Not done.** The rig (4215/4213) re-run of the reload cycles on the fix; the order of the two near-simultaneous UI
callbacks (the GIL suspicion) is still unmeasured and no longer decides anything.

## The stale find line: one owner for the find key  *(built 2026-11-22, branch `find-line`)*

**The problem (master 95c58db).** The walk's line `'q' -- page N, match i of n on this page` names the search's
current match (`session.cursor`), and nothing that moves the view touches it -- rightly, since the cursor does not move
either, and F3 goes on from it (his decision, 2026-10-10). But "on this page" was printed beside the bar's own
"Page M / T": false after every move (rig *Stale find line (95c58db)*: link, outline, Go to page, PageDown, wheel,
Back, a forward search, Find All's follows), and false at the hit itself whenever chrome + the match's y is less than a
third of the viewport (seen at 80 %, and in Split View at 100 %: "Page 10 / 70" beside "page 11 ... on this page").
Listing every writer and eraser found more: a Find All preview and Escape's put-back moved the cursor and wrote no line
(attack F2), Find All on a new query left "searching page N..." standing with nothing pending (F1), ctrl+h's timer
took a later walk line down (route 8, seen at ctrl+h + 6.006 s), a reload, the heir and a plugin re-run kept the old
line with no search (seen), a non-live row's follow line was held with Escape dead for it (seen), and every walk line
was posted a second time as a transient that outlived Escape and could contradict the key ("searching page 15..."
beside the hit). The spec is `~/.claude-scratch/pdfpane/stale-find/design.md`, 'Round 2 -- build spec' with the spec
check's amendments S1-S15; Round 1, attack.md and speccheck.md are its record; the rig's measurements are the README
sections *Stale find line*, *Find line inferences* and *RM-away* (all 95c58db).

**The rule, as built.** The key is written only by `_set_search_status` (the search's line) and `set_find_status` (an
event line), erased only in those two, in `clear_find_status`, at a Viewer's birth and through `STUCK_ERASED`; the
newest write wins, and every write bumps `find_status_gen`.
- The search's line is the current match, derived from `session.cursor` by `_set_cursor` and only there; a progress
  line, which stands only while `_pending_step` is set; an answer ("no match", "no text layer", a bad pattern); or one
  of the index's own failure lines, true with or without a search.
- An event line (ctrl+h, Find All's refusals, a non-live follow, start_search's "nothing loaded" / "cannot locate
  text") is erased after FIND_STATUS_MS unless something was written since and only while the Viewer is `_live()`;
  then no find line until the next write (no restore, the coordinator's decision on F6).
- No line says "this page" or "here": `'q' -- page N, match i of n on that page` (unread page: `match k on that
  page`), true on every view of the buffer whatever page each shows.

**What changed (core/viewer.py unless named):**
- `_set_cursor(cursor, unread_passed=0)` is the Viewer's one assigner of the cursor and says `_cursor_line()` in the
  same call; `_cursor_line` (a pure derive) replaces `_describe_hit`. The walk's HIT, a live follow (read and unread
  page: the unread branch writes once, through `preview_hit`), `preview_hit`, `preview_put_back` and `_drop_text` go
  through it. pdftext's model still assigns its own cursor in `advance` and `forget`; the Viewer passes each through
  `_set_cursor` at once (call 1, confirmed by the coordinator). **F3 is unchanged on every route**: each rerouted
  assignment writes the value it wrote before, at the same moment.
- `list_open` re-derives the line when it drops a parked step (`_set_cursor(search.cursor)`): none for a new session,
  the cursor's own line for a step parked on the live search. (Since `refind-step`, below, `list_rebind` too, through
  the one helper `_list_takes_search`.)
- `_set_search_status` uses `FIND_STATUS_KEY` and bumps the gen; `clear_find_status` asks `_live()` and erases.
- A non-live row's follow line is an event line (`set_find_status`), like matches.py's frozen-tab landing.
- start_search's two early answers go through `set_find_status`; `_search_unavailable()` is the one source of those two
  lines for start_search and `list_refusal`.
- The birth erase: in `start()`'s birth block, before `_start_carried`, the key goes from every view of the buffer (the
  heir, a re-run); not in `_end_old_lines`, which the carried start returns before. `clone_inventory.txt` has its row.
- `status_sink` (set by nothing, its find bar rejected long ago) removed.
- core/findui.py: `_perform` posts no copy of the search's line (the landing's note still posts). The fallback
  prompt's nine sites call `_post_if_key_unseen(window, viewer, message)`: the copy is posted only when the window's
  active view is not one of the Viewer's live places -- RM-away measured that the PDF's key is then not on the bar (the
  prompt open, another view clicked to the front, one group or two; a click back into the field leaves that view
  active; a second window cannot produce the case).
- Comments made false fixed: the key's comment (its two writers, the newest write wins, the 6 s), the index lines'
  label, the rerouted docstrings, `list_open`'s I18 comment, the cap's comment (`_cursor_line`), and pdfpane.py's Find
  All Under comment, which now states every F3 origin (this file's *Stage 1b, batch 1* asked for it).

**Routes (design §1.4 with R2.3's deltas).** True on every row now: the hit (1), the top-third hit (1b), a live follow
(2, 2b), every move (3, 4: the line unchanged and true), F3 after a move (5, unchanged), Escape in the panel or the tab
(6: erased, nothing lingers), Find All's list closed (7: stays, true), ctrl+h before a walk line (8: the walk line
stands), an event line over the search's line (9: erased after 6 s, then nothing), a reload (10: erased; 10b a parked
step re-says "searching, 0/N pages indexed", then the walk answers; 10c a failed reload erases at the drop), clones and
a second window (11, 12), another PDF tab (13), the heir (14) and a re-run (15) (erased at the new Viewer's birth), a
non-live follow (16: gone after 6 s), a stuck tab (17), the answers (18: erased at a reload), Find All on a new query
(19: no find line once the list opens), the list's caret (20: the line follows it), Escape's put-back (21: the restored
match's line, or none), a step pending then Find All on the same query (22: the cursor's line), a find with the PDF in
front (23: the key once), the prompt with another view in front (23b: the copy), Find All on Poppler (24, declared).

**The visible changes (R2.5, for him):**
1. "on this page" becomes "on that page".
2. The find line shows once, with no transient tail; after Escape nothing lingers.
3. The line goes at a reload or rebuild, when the tab closes onto its clone, and at a PdfPane re-run.
4. A Find All on a new query no longer leaves "searching ..." standing.
5. Moving the caret in Find All's list updates the bar's match line.
6. A non-live row's follow line goes after 6 s.
7. ctrl+h no longer takes a later walk line down.
8. The prompt toggle's mode line ("case sensitivity ON") stays its 4-5 s; the re-search's copy overwrote it at once.
9. start_search's "nothing loaded" and "cannot locate text" are on the tab's key for 6 s, not a 4-5 s transient. In
   Find All the latter shows twice (route 24, declared).
10. Escape in Find All's list after previews rewrites the line to the put-back match, or erases it.
11. With a step pending, Find All on the same query replaces "searching ..." with the cursor's line.
12. A follow no longer carries the last walk's "(skipped N pages that were not indexed yet)": only the walk's HIT
    passes `unread_passed`.

**Declared (class 3):**
- **X-FIND-TWICE (F7, route 24):** Find All still shows some lines twice: on a backend without stext the "cannot locate
  text" line on the key and as Find All's transient (`_said_find_all` must post, or Sublime's "Found N matches",
  counting the decoys, stays); the bad-regex and no-match Find All routes already did.
- **X-FIND-UNSEEN (call 6):** in the prompt's posting case (another view in front) the copy is the step's line at the
  press, so a later answer is not posted: after F3's "searching ...", and also on typing (RM-away: find as you type
  posted "searching page 11..." and not its answer, so the bar said "searching" until Enter).

**Noted (review RV-5):** Escape in the tab does nothing to a non-live follow's line: its binding needs a live
search (`pdfpane_searching`, and `PdfPaneFindClearCommand.is_enabled`). The line goes after 6 s (route 16's fix).

**Separate, not this work:** O4, Sublime's "26 matches" while the find panel is open (it counts PdfPane's decoys), and
O5, Go to page over an open find panel leaving "150 characters selected" (the park left up?). Each is a thread of its
own.

**His answers (2026-11-22; were his open questions):**
- **D1, F3 after a move.** Today F3 goes on from the current match wherever the reader has moved (from p.50 after a
  forward search it went to p.3). His 2026-10-10 words: *"it should behave the same as in usual text files, so it
  continues from the current match"*, answered for one measured case. The rig has since measured Sublime 4215's own
  F3 in a text buffer (rig README *RM-away*, side question sfa-f3, PdfPane off): it starts from the caret/selection --
  Go to line and a click re-base it, a scroll alone does not (F3 jumps back). Options: (a) always from the current match
  (today); (b) jumps (Go to page, a link, the outline, a forward search, Back/Forward, perhaps PageDown) move the
  origin, scrolls keep it; (c) always from the page shown. **His answer: "3 - a" -- (a), F3 from the current match
  after a move, as today.**
- **D1b, F3 after a reload.** Today F3 walks from the page the search started on (`session.start_page`), also a step
  parked across the reload (seen: rig-m *sfm-park*, a forward step from p.8 landed on p.1; headless H-reload the same).
  Options: (i) the start page (today); (ii) the old match's page (the analogy of Sublime keeping the selection across a
  reload, the attack's lead); (iii) the reader's page. **His answer: "ok, b" -- (ii), the old match's page found
  again; built 2026-11-24 (branch `d1b`): *F3 after a reload goes on from the old match (D1b)*, its declared lines
  X-D1B-* there.**
The line is true under every option (derived from the cursor; a reload erases it). Only the README sentence would grow
if he picks (b), (c), (ii) or (iii).

**The calls (for him to overrule).** The designer's, Round 1: rule B (reword, keep the lifetime) over hiding the line
off the match's page or a timer; a non-live follow timed; the transient copy deleted where the key carries the line;
start_search's early lines on the key; a reload erases; the birth erase (built once the rig saw the heir and the re-run
keep the line); Sublime's own texts not in this fix. Round 2: the owner's boundary (pdftext keeps its own walk's
assignments; confirmed by the coordinator); `list_open` re-derives rather than a bare erase; the skipped-pages note
only on a walk's HIT; `_cursor_page` left at its sites (repaint bookkeeping); the birth erase before `_start_carried`
over every buffer view, with no twin filter (`attach` refuses a second Viewer); the helper keyed to the Viewer's live
places (S13); the README's reload clause; the follow's unread branch returns a derive (one write); pdfpane.py's
Find All Under comment and the README sentence state today's behaviour (the README's qualified "while the find field
holds that search", F5); the rig rows (sf-fa's follow puts the list's caret on the row first; two new jobs,
sfm-listnew and sfm-preview; RM-away measured first). The lead's: the
wording "page N, match i of n on that page" (F3: "i of n" read as a document count); an expired event line erases, no
restore, with `_live()` (F6); `status_sink` removed; the helper kept for exactly the unseen case (RM-away's verdict).
The implementer's: H-subplus models a re-run whose carry has no boxes by a new Viewer's real `start()` on the same view
after the old one's close (H-carried takes the carried route); the follow's read-page branch says the line before
`reveal_hit`, as the walk's HIT does; `_cursor_line` takes the unread form also for a read page whose ordinal is out
of range (follow_hit's own condition); W-owner's literal check covers boot.py too, and every listed owner is pinned
both ways; listing_probe R1's premise `answer` (the F1 lie: the list's start_search's "searching" line) dropped;
findui_probe's note check asks that the note was not posted and the key holds the step's line.

**Rows.** Headless: `tools/harness/find_line_probe.py` (H-word ... H-subplus, each three times, `line_is_true` after
every step on every live place; the review added H-index-reload, a failed index's line gone at a good reload with no
search, and H-follow-note, no skipped-pages note on a follow); W-owner in `tests/test_wiring.py` (TestTheFindLineHasOneOwner, comments and
docstrings stripped by ast, with its copy finder's own control); the pins adapted (findui_probe's stubs write the key
and its checks read it, hits_probe:224, index_order_probe I7, listing_probe L12 with `_set_cursor` as its witness and
R1, matches_probe R3-2b); `clone_inventory.txt`'s rows. Every row red on its named revert, then green
(`~/.claude-scratch/pdfpane/stale-find/impl/reverts.py`). H-stuck is savenet_probe's STUCK_ERASED rows, unchanged.
Rig, after this build (spec R2.4): sf-nat, sf-fa (the caret on the row before Enter), sf-fwd, sf-cond, sf-more,
sfm-top/top2, sfm-timer, sfm-reload, sfm-park, sfm-heir, sfm-subplus, sfm-nonlive2, sfm-prompt, and the new sfm-listnew
and sfm-preview (both also on master: their master red is atk_probe3/4 headless); sf-nat, sfm-top2 and sfm-preview
also on 4213. The verdict (rig-m/tools/findverdict.py, used by sfsum.py and sfmsum.py; sf_probe.py records `pending`)
reads the 16 kept master runs FALSE or COPY on every red row.

**The rig, answered** (rig README *Find line fix (32655da)*, 2026-11-22, 4215 and, for sf-nat, sfm-top2 and sfm-preview,
4213; recorded, bar crops looked at): all 19 runs at the fix read TRUE on every read with no copy; F3 lands as on master
on every row that presses it; master is red on every row, sfm-listnew ("searching page 11..." standing with nothing
pending) and sfm-preview (the bar naming p.2 while the cursor is on p.8, then p.9) included. Not measured on the rig:
the prompt's kept copy with another tab in front (sfa-tab stopped 3/3 at the guard: a foreign window under the click
point) -- it stands on the headless rows. Seen beside it, pre-existing (master too): after a palette Reload the bands
come back by +6 s only in some runs; a separate thread.

**The second Find All's parked step** *(built 2026-11-22, branch `refind-step`)*. Measured (rig README *Second Find All
parked step (9665ba4)*, 25 runs on 4215): after Escape cleared the search, Find All on the same query whose list was
already held and finished jumped the PDF to the first match from the search's start (p.40 -> p.15, the current-match
colour, the find line) 0.21-0.32 s after the key; the first Find All in the same place left it still. Class 2. Cause:
the Find All starts a new session, and start_search ends in `step_search(1)`, which parks; `matches.open` finds the
same list, `List.again` takes `list_rebind` (finished, not live) -- in the panel and in the results tab (`_open_tab`)
alike -- and only `list_open` dropped the parked step (I18), so the next delivery landed it. The fix: I18 on every path
a list takes the search. `Viewer._list_takes_search` drops the parked step and re-derives the line through
`_set_cursor(search.cursor)` exactly as list_open did; list_open and list_rebind (when it rebinds) both call it. Same
condition as before (any parked step), so a reader's own F3 step parked on the live search, then Find All on a held
finished list after Escape, now goes as route 22 has it on list_open (no landing, the cursor's line); on 9665ba4 that
step stayed parked and landed. A list stopped while reading still resumes through list_open, unchanged. Rows, each red
on its revert (no call in list_rebind; no call in list_open) and green at the fix: index_order_probe I18's arms
*again* (a held finished list, cleared, start_search, list_rebind: no step, no cursor, no find line; the deliveries
move nothing) and *resumed* (list_open with `resume`); matches_probe RF1-RF3 and tab_probe RF1t-RF3t through `F.act`
(RF1 the measured bug via again()/list_rebind; RF2 a stopped list resumed; RF3 the reader's F3 step then Find All, on
a new list -- as on 9665ba4 -- and on a held list -- the change above).
The change drops any parked step of the live session there, Enter's own first step from start_search included (row
R3-2), not only a reader's F3 -- the same rule list_open already applied; the line stays true (the cursor's own line).
**Declared (class 3):** a list carried over a plugin reload and not yet adopted (the next matches tick, <=120 ms after
the new Viewer loads): `list_rebind` returns False and the step lands, as on 9665ba4 (review, reproduced). **Rig**
(README *Second Find All parked step fix (d09c94f)*, 4215, recorded): the second Find All left the PDF still in 20 of
20 runs (rs-away, rs-stay, rs-shown, rs-noenter); master as positive control moved in each; rs-big unchanged. Not run:
4213 and the results-tab form on the rig (the tab rows cover it headless).

## Sublime's exit: what PdfPane does at it  *(built 2026-11-22, branch `exit-cleanup`)*

**The problem (master).** At a normal Sublime exit no atexit, no module-level `on_exit()` and no `plugin_unloaded`
runs (rig *Scratch at exit (3e4d688)*, 4215, Windows, 3/3 + control). With hot_exit 'always' only the listeners'
`on_exit` runs (set in memory: no on_pre_close or on_close at the exit, relay `relay-f3-hot`, 3/3); with it **false**
every view's `on_pre_close` and `on_close` run first, inside the exit command, and then `on_exit` (the rig's
`lifecycle.txt`, e.g. `relay/runs/20261123-200415-relay-f3-903d550/lifecycle.txt` 20:05:35.965-.984; the hand-over's
frames in the relay's relay.jsonl, 8/8). 'only_on_quit' was never run: no claim about it. `on_exit` runs after the
API is shut down, with stdout and stderr swapped for a StringIO that Sublime writes to a log file only when something
was printed. PdfPane had no `on_exit`, so every normal exit left the run's `pdfpane-mutool-*` folder with its
`owner.lock` (renderer's comment said "a normal exit removes its own"), every exit after a print left
`pdfpane-instance-<id>.lock` (in %TEMP%; on Linux in ~/Downloads), and a print in flight left its page saying
"Preparing page n of N…" until the next start's sweep, its tools running on. The spec is
`~/.claude-scratch/pdfpane/exit-cleanup/design.md`, 'Round 2 -- build spec' with its spec-check amendments (Round 1,
attack-hook.md, attack-verdicts.md and speccheck.md are its record).

**What changed:**
- `PdfPaneListener.on_exit` calls `pdfpane.at_exit`: `printing.at_exit`, then `R.close_start_gate` (the exit-only
  start gate, E1, added 2026-11-23: see *The start gate* below), then `R.release_scratch` (G-5) -- the two unload
  steps in boot's order, the gate between them and at no unload -- each step guarded on its own with
  `except BaseException`. Sublime's own wrapper (`add_profiling`, every blocking
  EventListener callback, `on_exit` included) catches only Exception; a SystemExit (`_scratch_held`'s after the stop)
  would skip every later package's `on_exit` and Sublime's log (attack H1; Round 1's "the loop has no try" was
  wrong). No sublime call; nothing printed on the normal path, so Sublime deletes its log; each step idempotent.
- `printing.at_exit`: a job whose THREAD is still alive is ended by `Job.end_at_exit`, whatever it has claimed (a
  claim the thread has not written is still owed to the page: F1), guarded with `except BaseException` and
  `log_traceback("end_at_exit")`; then `_let_go_of_instance`. The sweep stays the next load's, which takes every
  folder of a dead instance.
- `Job.end_at_exit`, on the UI thread: `cancel()`, `kill_all(0)` on the job's runner (nothing ends its tools with the
  host), and, if the browser has the page, the claimed final state through `_write_final` -- the one write `_stop`
  uses too. `failure_words` carries a failed stop's words, so the exit's rewrite never blanks them.
- `_state` runs whole under a per-job `state_lock` (a leaf: never taken under `runner.lock`, nothing inside takes
  another) and passes `dict(self.failed)`; `_clear` keeps `state.tmp` whenever it keeps `state.js` (F2). `_clear`
  itself is not locked (it reaches `\\wsl.localhost`).
- `opened` is set in `open_it`, on the UI thread, as soon as the browser took the page (SC-6); the job thread sets the
  same flag after its wait, as before.
- `_mark` uses `instance_id(take=False)`: the start's sweep took the lock. A late marker no longer takes a fresh lock
  after the exit's let-go, nor after an unload's (H4/F6, the unload-time twin closed too).
- atexit's `_drop_scratch` stays, for plain Python processes (tests, probes).

At reload and disable nothing changes but H4's `take=False` and F2's serialized writes (invisible in the order they
already ran) and kept `state.tmp` (only while a write is in flight).

**Not at exit, by the step table (design §1):** the detach (B3: the session is written before `on_exit` and the API
is down), the hand-over, `_leave_open_saves` (marks carry the process token), the held `save_on_focus_lost` (the next
load restores it), the viewers' close (phantoms), `save_places` (`_cache_file` calls `sublime.cache_path()`), the
print sweep. That list is `at_exit`'s and holds whole for hot_exit 'always'. At a hot_exit-**false** exit the
hand-over (relay frames, 8/8) and the viewers' close with its `save_places` (a code read: `on_pre_close` →
`Viewer.close()`, its `save_places()` call; not seen in a frame) DO run, inside `on_pre_close`, before `on_exit`.

**Declared (class 3; R2.5):**
- **X-EXIT-SWEEP (R2, F3):** a print folder an exit mid-print leaves can hold up to the document's size (`source.pdf`)
  plus the finished pages and chunk files; on WSL its copy and PNMs stay in /tmp, named by the marker. It stays until
  the next start's sweep (on Linux in ~/Downloads). Whether `_clear` finishes before the host dies is timing,
  unmeasured on Windows; the thread `end_at_exit` wakes may reach `\\wsl.localhost` anyway, on a daemon thread that
  does not block the exit. R2 stays out because the next start takes every folder of a dead instance and the case is
  rare -- not for "no WSL I/O at exit".
- **X-EXIT-HELD (H5):** the browser holding `state.js` at the exit: the write retries ≤ 1 s, up to ≤ ~2 s if the job
  thread is in its own retry under the state lock first; then `log_traceback` prints the PermissionError, so Sublime
  keeps a log file. The page stays "Preparing…" until the next start's sweep, whose poll error then shows the true
  "These pages were cleared".
- **X-EXIT-PLACES (P5d, F5):** with hot_exit 'always' (no view closes at the exit), File ▸ Exit loses the reading
  places since the last PdfPane tab close where Sublime does not restore the tab (with it false each view's close
  saves them: a code read); and, at either value, a restored tab closed unseen (Close All / Close Others, or a
  hot_exit-false exit's closes) before it is laid out writes the older place (`remember_place` runs only when
  `reads()` holds; `close()` only saves). A scroll. The design's add-on (Round 1 call 5: memoize the cache path,
  `save_places` first in at_exit) fixes both.
- **X-EXIT-HOLD (P2):** a view held by a PdfPane modal at the exit keeps `save_on_focus_lost` false only if PdfPane
  is gone at the next start.
- **X-EXIT-RESIDUAL (H3):** (a) a new print started after the old job's final was set: `_job` names the new job while
  the old job's thread may still be in `_stop`; (b) a reload mid-print, then a quit within the old job's `_stop`: the
  new generation cannot reach the old `_job`. Both: a page saying "Preparing…" until the next start, after two user
  actions inside a stop's window.
- **X-EXIT-GEOMETRY (F4):** geometry's mutool (no runner) runs on after the exit to its timeout; no page is open yet.
  On Windows the scratch folder may then be kept, and the next first use sweeps it. Passing the runner to geometry is
  a separate item. Since the start gate (E1, below): a wsl.exe geometry start after the gate is refused (SystemExit,
  nothing made, silent); one in its suspended window is resumed in its job before `on_exit` returns and then runs on
  as before (E1's D3). Print's runner runs never meet the gate (`end_at_exit` cancels the job first); its geometry
  helper (no runner: `Job._call`'s helper thread) may be waited for or refused, its SystemExit kept in the helper's
  box (`except BaseException`), silent. Declared with the gate: E1's D1-D3 and D5-D7.
- **X-EXIT-THREAD (SC-2):** on done or failed, the job thread's own `print(PREPARED …)` and `_post` (`set_timeout`)
  can run after `on_exit` if it lives that long. That predates this work; `set_timeout` after the API shutdown is
  unmeasured. The rows hold job-thread silence only on the cancel path.
- **X-EXIT-MARK (SC-12):** if the start's `instance_id()` failed (said once), `_mark` no longer retries the take, so
  the job's marker names no instance and its finished folder reads as a dead instance's. The job lock still protects
  it while it runs.
- **X-EXIT-STDOUT:** other threads' prints during `on_exit` land in Sublime's exit StringIO (sys.stdout is swapped
  process-wide), e.g. the woken job thread's or the load's sweep thread's, so a log file may be kept. Cosmetic, not
  caused by the hook.
- **X-EXIT-AGAIN:** only if some future build ran `plugin_unloaded` after `on_exit`, its sweep would also take the
  newest finished print folder, which the next start takes anyway. In-flight tools (render, scan, outline) run on to
  their timeout after any host death, by design (no KILL_ON_JOB_CLOSE). The start gate (E1, below) changes only the
  suspended start: none after the exit, and one in its window resumed in its job before `on_exit` returns (C6: not
  killed). A native tool, a wsl.exe start without the job API and every start off Windows still start late at an
  exit and run on (E1's D5). Declared with the gate: E1's D1-D3 and D5-D7.
- **A separate item, not this work: F7.** A dirty PdfPane tab (unsaved marks) restored at a start without PdfPane,
  named at its PDF, can be saved over the PDF (data loss, rare; predates this; on_exit cannot fix it -- the session is
  written before it). Measured on the rig (2026-11-22): with hot_exit 'always' every PdfPane tab is stored as its page
  lines named at its PDF, and at a start without PdfPane (removed or ignored while Sublime was closed, or boot.py failing
  to import) ctrl+s, Save All or a focus-lost save writes them over the PDF, with no 'changed on disk' box; a normal
  start was not seen to (17 runs). **Declared by him as a known edge case, no fix** (2026-11-22: "restored tab
  overwrite as recommended" -- the recommendation was to declare it). Round 1's open question 1 (B3) moved there.

**Told:** no print sweep ever ran at Sublime's close -- `plugin_unloaded` never runs at exit -- so print_probe's P1
comment "(b) Sublime closes" is now "(b) the plugin unloads", as this file's print section already words the rule ("a
new print's start and the plugin unloading").

**The calls (the designer's and the lead's, for him to overrule).** Round 1: (1) the hook on `PdfPaneListener`, the
only EventListener, calling `pdfpane.at_exit`, with `from . import printing`; (2) atexit `_drop_scratch` kept for plain
Python processes; (3) R1 (the "Preparing…" page) class 1, fixed with an exit-only form (`end_at_exit`), not a bare
cancel, which does nothing at exit; (4) the print sweep out of `on_exit`; (5) `save_places` out (class 3; the add-on
offered); (6) the detach impossible in `on_exit`, B3 left open (now F7's); (7) P2 not at exit; (8) nothing printed on
the normal path; (9) printing first, then scratch; (10) no module flag "exited"; (11) a harness probe plus a static
wiring row, not a `tests/` module; (12) the rig row primes the instance lock with `printing.instance_id()`, no real
print. Round 2: (1) `except BaseException` also swallows KeyboardInterrupt and GeneratorExit at exit; (2)+(9) the API
recorder is generic -- every class of the harness `sublime.py` and `print_fixture.py`, the Settings dict protocol
beyond get/set -- not a named list; (3) `failure_words`, so the exit rewrites a claimed "failed" with the thread's
words; (4) print_probe's rows on a cancelled or failed folder's exact contents stay exact (a `state.tmp` exists only
mid-write); X4g alone holds the kept tmp; (5) the tmp keep is tied to keeping `state.js`, the abandon path still
removes everything; (6) X8 reads Sublime's dispatch from `PDFPANE_SUBLIME_PLUGIN` and runs with 4215's and 4213's
files; (7) H5's bound stated as ≤ ~2 s; (8) the recorder calls through on non-main threads, never changing the job
thread's outcome; (10) printing.at_exit logs an escaped BaseException with `log_traceback("end_at_exit")`.
The implementer's calls are listed with the rows below.

**Rows** (each red on its named revert, `~/.claude-scratch/pdfpane/exit-cleanup/impl/reverts.py` and `reverts.out`):
test_wiring `TestTheExitHook` (X1: the hook's shape); `tools/harness/exit_probe.py` X2 (the scratch folder; a late use
makes nothing), X3 (the instance lock), X4a (a real tool killed before `on_exit` returns), X4b (the page says cancelled
while the job is still held), X4c (a job not yet opened gets no state.js), X4d (cancel, then quit), X4e (done claimed,
not written: done), X4f (no running write over the exit's final one), X4g1/X4g2 (state.tmp kept; no
FileNotFoundError under a modelled browser hold), X4h (failed claimed: the thread's words), X4i (the browser has the
page, the job's thread not yet woken: cancelled, through `open_it`'s own `opened`), X5 (no API call on the main thread
in any row, none from the job's threads on the cancel rows, nothing printed; a raising step, RuntimeError and
SystemExit; X5e, a SystemExit inside `end_at_exit`: the tool dead, the instance lock still goes), X6a/X6b (idempotent, both orders), X7 (no relock), X8d0/X8d2 (through Sublime's own `on_exit`,
`add_profiling` and `decorate_handler`: the next package's `on_exit` runs even when a step raises SystemExit). 4213's
`Lib/python314/sublime_plugin.py` is byte for byte 4215's (md5 4df9be1a…), so 4213's py314 host decorates `on_exit` as
4215's does (R2.6's new question), and X8 passes on both files. The implementer's calls: X4a holds the job's thread
at `_halt`, so the plain-cancel revert is red by cause, not by a race; X4g1 reads the folder at `_clear`'s return (the
thread's own write then consumes the tmp) and plants a stray `state.tmp` for the sweep's half; X4g2 also lets the job
thread's `_clear` start only after the exit's first refused replace; X6's live job is held at `_halt`; the recorder
leaves out enum classes and the harness's import hooks; the X5 save_places plant needs places dirtied, which every
row's start does.

**Rig:** RIG-EX1 answered (rig README *Exit cleanup RIG-EX1 (86dc5f4)*, 2026-11-22): 3 of 3 normal exits on 4215 and 1 on
4213 leave neither the scratch folder nor the instance lock; master's control leaves both; PdfPane's on_exit runs first and
prints nothing; atexit still never runs. RIG-EX2 (can File ▸ Exit come while a PdfPane modal is up, and does `on_exit` run then?) is optional.
Measured by RIG-EX1: `on_exit` runs on the plugin host's MainThread, the thread `set_timeout` callbacks run on (4215 and
4213), and 4213 dispatches `on_exit` at a real exit. Sublime's exit log is `Data\Log\plugin_host-3.14-on_exit.log`,
written only if a callback printed. Open: Linux/macOS hosts (both paths kept, idempotent).

### The start gate: no wsl.exe left suspended at the exit (E1)  *(built 2026-11-23, branch `exit-gate`)*

**The bug (master 903d550, relay 2026-11-23, `~/.claude-scratch/pdfpane/relay/README.txt`).** `_Started` starts
wsl.exe with `CREATE_SUSPENDED`, then `_JobApi.adopt` puts it in a fresh Job Object and resumes it (killable,
2026-11-09; no KILL_ON_JOB_CLOSE on purpose). At a hot_exit-false exit a tab with a Split View clone hands over in
`on_pre_close`, the heir's `Viewer.start` starts its geometry read on a daemon worker, and the plugin host died 1-4 ms
after that start began (SPAWN-BEGIN → the probe's EXIT). A host dying between CreateProcess and the resume left the
wsl.exe suspended (one thread, wait reason SUSPENDED, 0 ms cpu), in no job, with no parent, until reboot or a kill:
**3 of 5 exits on 903d550, 3 of 5 on 7b92262**; controls 0/3 with hot_exit 'always' set in memory, 0/3 without the
clone. The whole `__init__` took 13 and 15 ms on each pin (BEGIN → SPAWN, n = 4); the non-leaking hosts lived 9-14 ms
past the probe's EXIT. Class 3 (invisible, no data loss); his decision 2026-11-23: "fix it". The spec is
`~/.claude-scratch/pdfpane/exitclose/gate-design.md` (amended after two attacks; its spec check `gate-speccheck.md`,
READY with edits; the sweep `exitclose/finding.md` E1).

**The rule.** From Sublime's exit on, no wsl.exe is started suspended, and the exit does not return from PdfPane's
`on_exit` while a suspended start is still between its CreateProcess and its resume -- bounded by `START_GATE_WAIT` =
1.0 s (over 60x the measured 13-15 ms).
- `renderer`: a leaf `threading.Condition` `_start_gate` guards `_unresumed` (the suspended starts between their gate
  check and the end of their adopt) and `_gate_closed`. Only `_Started` with `self.jobs` (Windows, argv[0]'s basename
  `wsl.exe`, the job API loaded) is counted: from the gate check, before `CreateJobObjectW`, until `adopt` returned
  or raised or `create()`/Popen raised; the decrement is in a `finally` and `notify_all`s. Nothing else is counted or
  refused: no other start can be left suspended.
- `close_start_gate(wait)` sets `_gate_closed` and `wait_for`s `_unresumed == 0`; True when none was left; never
  raises, prints nothing, idempotent. After it a suspended start raises `SystemExit("PdfPane: the process is
  exiting")` before anything is made -- `_scratch_held`'s text and its silent end (C2: every OSError route of a
  `_Started` caller prints or shows a failure, false at the exit; `threading` ends a thread on SystemExit without a
  word). A waited-for start is resumed in its job (or killed by adopt's own failure path), never left suspended.
- Only `pdfpane.at_exit` closes it, between `printing.at_exit` and `release_scratch` (C1, C4): the leak needs a host
  that dies, and only the exit has one; at an unload the host lives and every adopt ends by itself, and a reload's
  new renderer module starts with its gate open. Print is cancelled first, so its runner runs never meet the gate;
  the sweep comes after, so a waited-for geometry script finds its script gone and fails at once in WSL, as the
  relay's non-leaking runs did. A refused script run's script is unlinked by `_run_js`'s own `finally`; the sweep is
  its backstop.
- No sublime call is made inside the window; the one other call there is `_no_job`'s print (Assign failing, after the
  resume), which during the gate's wait goes to the exit's StringIO (X-EXIT-STDOUT: true text, the log kept).
- `_probe`'s worker ends silently on SystemExit (C10): the one refused start that printed -- a crash-shaped
  traceback into the exit's log, and a `set_timeout` that never runs. It also silences the same traceback from
  `_in_scratch`'s SystemExit after the stop.

**The premise, MEASURED by RJ-F (below):** the host lives while `on_exit` BLOCKS (fsync'd appends made in `on_exit`
land; the relay's non-leaking hosts lived 9-14 ms past EXIT; `printing.at_exit`'s ≤ ~2 s rests on the same premise,
X-EXIT-HELD). If the host were cut off mid-wait, a start in the window is left as before, not worse; the fallback is
then a process created inside its job (PROC_THREAD_ATTRIBUTE_JOB_LIST), not a longer bound. **Rig row RJ-F: PASS (2026-11-23,
`~/.claude-scratch/pdfpane/exitclose/rjf/README.txt`).** `relay-f3` on 4d1cb33 (4215): 5 of 5 runs where the gate
WAITED for a start in its window, 0 leftovers; 4213 once: the start refused on a worker, 0 leftovers; master 903d550
in the same session: 4 of 5 left a suspended wsl.exe. GATE-END in every build run, the host's own EXIT line 6-12 ms
after it; the longest wait 5.99 ms. (The probe's fsync widens the window, so how often the field waits rather than
refuses is not measured; both leave nothing.) Review (`exitclose/review.md`): land, no class 1/2; its own probe of 15
interleavings (parks at create, Popen and resume, two in flight, 60 x 8 racing starts, failed resume/assign/Popen,
the bound) green; 7 reverts red; 1916 OK, 53/0, boot 270/270.

**Declared (class 3):**
- **D1 crash or kill:** no `on_exit` runs, so a start in its ~15 ms window is still left suspended (the robust fix,
  a process created in its job with KILL_ON_JOB_CLOSE until the resume, is not built).
- **D2 a start slower than 1 s** between its gate check and its resume at an exit is left as before (not seen).
- **D3 waited-for runs run on** after the host dies, to their end or failing without their script (X-EXIT-AGAIN,
  X-EXIT-GEOMETRY), as non-leaking runs already did.
- **D5 off Windows and native tools:** late starts at the exit are not refused (nothing to leak).
- **D6 an old generation's late start:** after a plugin reload, an old generation's worker still mid-sequence starts
  through its own module, whose gate nobody closes, and can leave a non-script wsl.exe suspended as before.
- **D7 `on_exit` nested in a PdfPane modal (open RIG-EX2):** a save's later non-script main-thread start would meet
  the SystemExit, which `add_profiling` does not catch (as `_in_scratch`'s already can for scripts); no guard
  (Sublime's dispatch order).
- D4 (`_probe`'s traceback) is fixed, not declared (X9c).

**Rows** (each red on its revert and green restored; `~/.claude-scratch/pdfpane/exitclose/impl-reverts.md`):
test_killable `TestTheStartGate` on the shared Windows fakes (`tests/windows_fakes.py`, also loaded by exit_probe):
G1 (a start parked between its suspended Popen and its resume is resumed before the gate returns), G1b (two in
flight: the gate waits for both), G1k (a resume that fails: killed by adopt before the gate returns), G2 (after the
close nothing is made), G3 (the wait is bounded), G4 (a refusal ends `run_bytes`, `run_raw` and
`KillableRunner.run`'s thread by SystemExit, nothing printed), G5 (no gate where nothing is suspended), G6 (a Popen
that raises leaves no count); test_wiring `TestTheExitHook` W1 (the three-step loop; `at_exit` the only caller, not
boot's or pdfpane's `plugin_unloaded`, `release_scratch` or `_drop_scratch`); exit_probe X9 (through the real
`on_exit`: it returns only after the parked start's resume, silent, the folder gone), X9b (a start after the exit:
SystemExit, nothing made or printed), X9c (`_probe` refused by the gate: no traceback, no `set_timeout`).
`_unresumed` and `_gate_closed` are in test_wiring's STATE as "restart". The implementer's calls: the Windows fakes
moved unchanged out of test_killable into `tests/windows_fakes.py`, which exit_probe loads by path (as buffer_view
loads `find_stand_in.py`), its `job_api` taking the renderer module so a probe's `_JobApi` is its own renderer's;
X9b and X9c each run their own exit without a park; X9c's backend is a stand-in whose `geometry` is a non-script
wsl.exe run (Poppler's pdfinfo shape), so the refusal is the gate's, not `_in_scratch`'s; W1's caller scan covers
boot.py and every core module; the pinned test is renamed `test_printing_then_the_gate_then_g5_each_guarded`, and
exit_probe's X5/X8d2 labels say "step 3" (the folder's step now). One row changed knowingly: savenet_probe row 990
2b (d) planted SystemExit as "the probe raising" and expected `_let_go`; SystemExit is now the stop's silent end, so
it plants a BaseException of its own (still past `except Exception`, as F7's row 235 plants RuntimeError).

**The calls (the designer's, for him to overrule):** C1 the gate closes only at the exit, a new flag, not `_exiting`;
C2 the refusal is SystemExit with `_scratch_held`'s text; C3 only suspended starts are gated (a no-op off Windows);
C4 the step between `printing.at_exit` and `release_scratch`; C5 1.0 s, silent when it runs out; C6 the waited-for
start is resumed, not killed; C7 PLAN's S4 line on "the next tick gives it a Viewer" (15f) left for the thread
list; C8 this commit also fixes the sweep's stale claims E1 does not cause (the hot_exit qualifier above, "Not at exit",
X-EXIT-PLACES' first sentence); C9 D6 declared; C10 `_probe`'s `except SystemExit: return` taken.

## Outlines of damaged PDFs (Part 2)  *(built 2026-11-21, branch `outline-trust`)*

**The problem (master).** `section_at` gives each page the last entry at or before it, over every `O` line that
resolved. Two shapes of damage made it name the WRONG section: a lost object (SD-7, attack-2b M-b/M-e) -- the walk
stops at it, an exact pre-order prefix then ONE marker line (title and uri undefined, page −1) last, and every page
after the last good entry is named after it; and an internal destination that does not resolve (a lost name-tree node
or /Dest; a dangling named destination in a healthy file) -- the item is skipped and its pages named after the one
before. Both class 1, latent. Also master kept GoToR / Launch / URI `#page` items whose page mutool resolved in THIS
document (q11-q14, q21: "§ GoToR raw 0"; q21's p.41 broke the bisect). The spec is
`~/.claude-scratch/pdfpane/outline-trust/design.md`, 'Round 3 -- build spec' (Rounds 1-2, attack.md and attack2.md
are its record).

**The promise, as restated in Round 3:** withhold the § where the walk shows the outline is damaged; show the file's
resolved destinations everywhere else; declare what the walk cannot see. Not "the § exactly where it is known": a
healthy file's own wrong destinations (a pdflatex counter reset, a missing `\phantomsection`) keep master's wrong §,
with no cheap signal that pays on both producers (attack2 G7).

**What changed:**
- **The walk (B-1):** each item's line is `O <depth> <page> <k> <title>`, `k` its kind -- `i` an internal uri (`#…`),
  `x` another, `n` none -- and `t`, or `-` for a title mutool has not, so the marker is `n-` and a real title
  "undefined" is never misread. A throw matching `/cycle/i` prints `OUTLINE-FAILED cycle`. Still the one fragment in
  both scripts; LoadProgress still counts only `P` lines.
- **The reader (B-2), `_read_outline(lines)`, for `geometry_outline` and `outline()` alike** -> `(entries, gaps)` or
  None (`-CUT`, `-SKIPPED`, a plain `-FAILED`), in outline order: (1) a cut -- the last `O` line the marker -- is unknown
  from the last kept entry's page IN OUTLINE ORDER (never the largest page: G6), or page 1; (2) a marker that is not
  last is a title-less item: kept titled `""` with a page, else (4); (3) `x` items are skipped whatever their page; (4)
  a hole -- page −1, kind `i` or `n` -- is unknown over `[min, max)` of its kept outline neighbours' pages (to the end
  with none after); (5) a page-1 hole -- an entry resolved to page 1 after a kept entry on a later page, mutool's
  fallback for a lost or foreign page object -- is KEPT in `entries` (the panel lists it, G2) but out of the index,
  with a hole as in (4); (6) a cycle: `[]`, why "loops". `entries` stay in outline order (G1); `R.OutlineGaps` carries
  `cut_from`, `holes`, `why`, `prefix_items`, `printed` and `index`, a stable page-sorted `(page, position)` over the
  entries minus page-1 holes, built once in the reader.
- **The viewer (B-3):** `_install_outline(entries, gaps)` installs both, its equality comparing both (a plain list from
  a stand-in is read clean, its index built there, once); the title memo is keyed on both objects. `section_at` is
  `R.section_of`: None at or past `cut_from` and inside a hole, else the bisect over the index. "ready" for every
  outcome; no new state.
- **The panel (B-4), every sentence true, from one helper `outline_sentence`** for `run`, `_wait` and `_show`: rows in
  the walk's order (a page-1 hole keeps its "p. 1" row); a cut adds a last row "… nothing more of the outline can be
  shown", annotated "from p. N", whose pick undoes the preview and does nothing else; with no entries: "loops back on
  itself and cannot be shown", "could not be read -- it breaks off at its first entry" (a cut with no `O` line before
  it), "could not be read -- it breaks off before any entry that points to a page" (a cut after only `x` or hole
  items: what follows the break was never read, and may point to pages -- the review's F1, a class 1 the spec's first
  wording had: the coordinator's call, the spec's B-4 changed to match), "none of the outline's entries points to a
  page in this PDF" only for a walk that ENDED cleanly with all holes or `x`, and "this PDF has no outline" only when
  the walk printed no `O` line at all. The wait now says "the outline of x.pdf could not be read" for a
  state that turned "failed" (master said "not ready yet -- try again"); the timeout alone keeps that.

**Measured against the true headings** (Round 3's relabelled table, attack2 G3): dup.pdf (a pdflatex counter reset)
master 8 wrong, this rule 5 wrong + 2 blank; book.pdf (no `\phantomsection`) 5 wrong under both; q05/q18/q19 0 wrong,
2 blank (a sort alone: 2 wrong); L1/M2 1 wrong under both; p1last/p1lastchild (real pdflatex + bookmark) 0 wrong, 5 /
4 blank; rotated-and-large's 338 pages read as the destination-sorted read (Round 1's out-of-order-as-hole rule had
put a wrong § on 240 of them).

**Declared (B-5), each the file's own data or a rare shape with no cheap signal:**
- **X-OT-DUPDEST (class 1 by type, master's own, kept):** duplicate or colliding destinations -- the § follows the
  resolved destination: about 5-8 wrong pages per collision on pdflatex output, as master; the tie-break (the
  outline-later entry on a shared page) is right for dvips + Ghostscript and wrong for pdflatex. **A back-link** is the
  same tie-break in a healthy hand-made outline: r4_contents_back's "Back to contents" (a child of Ch2, to p.2) shares
  page 2 with "Contents", and the bar reads "Back to contents" on pp.2-3 where master's bisect happened to read
  "Contents", which is true -- 2 pages wrong where master was right (the review's F2), the one such page set in its
  scoring of 105 PDFs. So "never names a wrong § where master names a right one" holds everywhere scored except this
  shape; the tie-break stays (right on rotated-and-large; G7 found no signal that pays).
- **X-OT-CUTORDER (widened, G4):** a cut OR a hole next to an out-of-order or colliding entry -- its bounds are not
  its range (c1: pp.10-49 read "§ Ch1"; dup's hole [2, 4) blanks Beta's true pages).
- **X-OT-PAGE1LAST (class 3):** a page-1 bookmark placed after later entries blanks its outline neighbours' range and
  the pages before the first later entry (real pdflatex + bookmark: 5 of 20 and 4 of 21 pages blank, 0 wrong). LaTeX's
  own classes never produce it.
- **X-OT-FOREIGN:** a lost or foreign page object resolved to page 1 in order (L1, M2) -- the file's resolution shown.
- **X-OT-LABEL:** an item without a page destination (a label, a script or form action, Named Next/Prev, an empty or
  numeric /Dest) blanks the range between its neighbours. Zero in every healthy file on hand (OT-0).
- **X-OT-LASTTITLELESS:** a healthy title-less, destination-less LAST item reads as a cut; the row's sentence is true
  for it.
- **X-OT-PANEL-DEPTH:** a hole item has no row, so its children read as the previous row's.
- **X-OT-EMPTYTITLE:** B1's (depth, `""`) re-lookup can match the first empty title at that depth.
- **Later options:** the `outlineIterator` walk (one bad integer destination loses the whole outline today: q07, q24
  read as "failed"). **The mutool floor is 1.23** (identical outputs through 1.26.10 by source; a floor change must
  re-check rule 1: 1.19 ends a cut with no marker).

**Rows** (each revert red): test_renderer `TestOutlineTrust` ot1 (all 83 generated cases, `tests/fixtures/
outline_cases.py`, through both reads, a pinned read per case), ot1r (rotated-and-large: every page's § and the
panel's 150 rows), ot2, ot3, ot4 (q05 and p1last), ot5, ot6; tools/harness/outline_probe.py ot4's panel row, ot7 (each
sentence through run, the wait -- a timeout and a "failed" turn -- and _show; the cut row's pick), ot8, ot10, ot11;
test_wiring `TestOutlineTrust` (one sentence helper). ot9 (LoadProgress) is Part 1's p7, unchanged. A case's spec
class and its read can differ: M5 (no title, no destination, not last) is a hole by rule 2, not a `""` entry. And a
page-1 entry LAST before a break does not pull the cut to p.1: cut_from is the last kept entry's page that is not a
page-1 hole (Ch1 p.2, Ch2 p.9, "Back" p.1, a lost item: from p.9, so pp.2-8 keep a true "Ch1"; read literally, B-2
rule 1 would blank everything -- the review's F4, the better choice).

**The rig** (*Outline trust (9681c35)* in the rig README, 4215 and 4213, recorded; expected values from an independent
mutool walk, not PdfPane's code): OT-1 to OT-4 pass on both builds. B shows no § on pages 1-3 (its last good entry is
on p.1), so a supplement fixture b1 (Ch1 p.1, 1.1 p.3, a lost item) showed the prefix's "Ch1" on pp.1-2 and none from
p.3; the cut row's pick returned the reader to the same page and y with the Back stack unchanged. M3: no § on pp.1-2,
"Item three" on p.3, Item two not in the panel. OT-3: 20 of 20 sampled pages on pgfmanual (1,182 panel rows equal the
walk), verify (39) and rotated-and-large (150 rows in the file's own tree; "Plots", "Line styles", "Fill styles" on
pp.25-33 where master said "Part II"). OT-4: a plugin reload read all three outlines through the worker in 1.10-1.25 s
with the open's gaps and the same §. The positive control on master (c91308f, 4215): 9 of the 12 damaged pages show
a wrong §. Not answered: moving onto the cut row with the arrow keys (filter + Enter only), and the cut row's look
(crops in `~/.claude-scratch/pdfpane/outline-trust/rig/look/`).

## Tool trouble on every surface: F14 and SyncTeX status  *(built 2026-11-21, branch `tool-trouble`)*

**The problem (master).** An explicit tool path that was refused or did not answer printed one true console line and
nothing else: discovery raised the install help alone, and `synctex_probe` answered "absent" for every refused
override. So every visible surface said its "unset" text -- some false ("Searched: PATH ...", "install a renderer and
it will work", "the mupdf backend ... is not installed", "no PDF renderer on this machine", "set synctex_path" while it
was set), the rest pointing at an install. Beside it: a discovery probe that FAILED with nothing set said "install"
(A1), `"backend": "poppler"` with mutool installed said "Install mutool for those" (A2), two publishes had no
generation check (S2, S3), and a timeout read "killed by signal 1". The spec is
`~/.claude-scratch/pdfpane/synctex-status/design.md`, 'Round 3 -- build spec, amended by the spec check' (R3-1 ...
R3-15; Rounds 1-2, attack-{truth,state,tests}.md and speccheck.md are its record).

**What it does:**
- **One carrier** (renderer): a probe's reasons have a kind -- `failed`, `wsl_said` (wsl.exe's own UTF-16 diagnostic)
  or `file` (WSL ran, and the file is not there; no failure) -- and one classifier, `entry_kind`, gives both the probe's
  state and the trouble entry (F6). The entry is a plain `(name, setting, written, line, kind)`: `refused`, `failed`,
  `unstartable` (a native launch error of a set path, and its WSL twin), `wsl_said`, `file`, `unusable` (a mutool
  failing its JavaScript check). `override_line` writes every set path's line; `tool_trouble` the short forms
  (`mutool_path does not work`, `... did not answer`, `... could not be started`, `WSL could not be asked for ...`,
  `... failed its JavaScript check`); a `wsl_said` or `file` search has none (its install help is true).
- **Timeouts** say `PdfPane stopped its probe after <n> s` (`STOPPED_AFTER`), never "killed by signal" or "could not
  be started: timed out"; WSL's diagnostic is said in WSL's words with its `WSL_E_...` code.
- **Q3, confined:** only find_tool's win32 bare-name `wsl.exe -e <name>` candidate reads WSL's stderr: an execvpe line
  is a `file` reason (absent, cached), another WSL ERROR line a failure.
- **Published once, against its own run** (viewer): discovery's entries go out with the backend under the discovery
  lock, with the key the run was given; `_discover` reads no settings (F14 of the spec check); a run whose key is no
  longer the latest is dropped (S3); the synctex probe publishes only into the generation it read `synctex_path` in
  (S2). The carry adds the trouble, the published key and when it looked, and keeps `"key"` as the latest discovery's:
  the re-discovery triggers are unchanged (F15).
- **Every surface** reads it: the bar (`view only (poppler; mutool_path does not work)`), the no-renderer status and
  console, the quick panel, the self-check (`not used ...`, `looked for at HH:MM; ` + LOOK_AGAIN only where a setting
  or a probe a new look can change is named), the announcement, the outline, printing and the "usable here" reason
  (`backend_clause`: the backend found now -- close every tab of the file and open it again -- or why the backend is
  not MuPDF), the SyncTeX status tab (the set path's own line, `SYNCTEX_LOOK_AGAIN` where the path is what to fix),
  forward and inverse search, and Find All (causes `setting`, `setting_probe`, `probe_failed` beside `tool` and
  `probe`; `_pause_absent` chooses at both absent sites).

**Rows** (each red on its revert; `~/.claude-scratch/pdfpane/synctex-status/impl/reverts.py`, R3-12's 27 entries and the
fix round's):
test_renderer `TestToolTrouble` tp16, tp17, tp19, tp21-tp23, q3a-q3e; tools/harness/tool_trouble_probe.py tt1-tt16 and
q3b's probe half; status_probe's bar-note rows; test_wiring `TestToolTrouble` tp20 (each counted phrase has one
writer), tp24, tp25. Edited knowingly (R3-10a): test_renderer tp3, tp11, tp12, test_wiring tp8 (the rename) and the
module-global pin, toolpath_probe tp14/tp15, matches_probe R11-F2 and the find_tool fakes, clone_inventory.txt.

**The review's fix round** (`~/.claude-scratch/pdfpane/synctex-status/review.md`, ACCEPT with fixes; and the rig's
*Tool trouble (b3dea96)*, `find-all/rig/README.txt`):
- F1: a failed synctex probe's `Reason` reached Find All's carried sources, so a plugin reload dropped every list
  ("matches carries a Reason"); `_lookup_answer` answers a plain str (it also closes master's hole for WSL's UTF-16
  diagnostic). Swept: the trouble entries (every field `str()`ed), `looked_at` (a float), the published key (strs), the
  list's sources and pause (strs now) -- nothing else of a probe crosses a reload. Row tt17.
- F2: `wsl_distro` says a launch error of wsl.exe as `wsl.exe could not be started: <OSError>`, never "timed out"
  (still a failure). Row test_renderer f2.
- F3: a search's line reads `no mutool on PATH answered, and ...`, true whether nothing of that name is on PATH or one ran
  and did not answer as the tool. Row f3.
- F4: rows for the rules no row pinned: tt13b (a held FAILED synctex probe publishes nothing into a newer generation),
  `unusable` in tt1 and tt3 (LOOK_AGAIN shows), tt8's native folder (no `(could not be started)` doubling, C23), q3f
  (Q3 reads no stderr when the tool printed on stdout).
- F5: README gives each Find All cause's second text (`synctex_path could not be started -- ...`, `WSL could not be
  asked for synctex_path (…) -- ...`); tp25 pins them.
- F6: printing, when the backend found now can print, says to reopen and not to install
  (`NEEDS_PDFTOCAIRO_REOPEN`). Row tt18.
- F7: each repeated phrase is written once (the pdftocairo sentence's head, `SEE_SYNCTEX_STATUS`, `JS_CHECK`, the
  search line, the requested line, the announcement, the outline sentence and the bar note each built once); tp20's
  table holds them.
- F8: `ENTRY_NAME` ... `ENTRY_KIND` index the entry (a plain tuple: the carry needs plain data); the stale
  `_fresh_counts` comment fixed.
- Rig 9(a), pre-existing, class 1: at a fresh open the load never asked synctex -- a regression of 2026-08-29, when
  `start_index` moved to every document and ran before `prepare_sync`, whose `index_state` gate then declined in
  silence -- yet the index's end said "SyncTeX ready" and the status tab said "usable here True" / "Inverse search is
  ready" under its own refusal line. Now "SyncTeX ready" is said only when the probe found synctex (`_say_sync_ready`,
  by whichever of the index's end and the probe's answer comes last), and the tab's "usable here" follows its own
  probe. **The coordinator's call (Q-B), for him to overrule:** the documented behaviour is restored -- the open of a
  PDF with SyncTeX data asks the probe once when its cache is "unknown" (`prepare_sync(at_load=True)`, on the worker),
  so a machine with synctex gets "SyncTeX ready" and a broken setting is known early; `restyle_all` asks only while the
  index is "absent", as before, so a probe that failed at load is not asked again by it; a tab's reload does not ask,
  and neither does a plugin reload's adopted tab (`carried`: opens only, re-check RC2). Nothing else about when synctex
  is probed changes. **When the load's probe finds synctex absent** (a set path that does not work, or none
  installed), the right-click "Open the source of this line" is hidden -- his menu rule: a menu shows only what applies
  here -- and an inverse-search press (ctrl+shift+click) says the specific text loudly through `_sync_missing_tool`:
  the setting named, or the not-installed text, never "SyncTeX is not available for this document", which is said only
  for a document with no SyncTeX data (re-check RC1). A probe that FAILED is not absent: the entry stays, and a press
  says "SyncTeX failed (<reason>)". Rows tt19 (the real load alone says ready with synctex there; a broken path never
  and the cache holds the refusal; a restyle starts no probe; a failed probe is not asked again), tt19b (an adopted tab
  starts no probe), tt20 (the entry and a press, whole-text, for refused, not installed and failed, and the document's
  line for a PDF without SyncTeX data), tt21 ("ready" said once by a probe that answers after the index ended).
- Rig 9(b): the loud SyncTeX refusal's console line has one "PdfPane:". Row in tt7.

**Declared (class 3, one line each):** a tab's Reload after a save of PdfPane's settings never says "SyncTeX ready"
(the save drops the probe's cache, and a Reload does not ask; re-check RC3), nor does a tab a plugin reload adopts (it
no longer asks, and the new generation's cache is unknown; re-check 2, from RC2); a WSL `pdftoppm_path` whose optional
`pdftocairo` fails beside it stays quiet
(C3-a); a half-native, half-WSL Poppler find is dropped silently (C3-b); a bare-name file WSL cannot run says the
install help after its true line (T9); `pdftoppm_path does not work` when only a sibling failed -- the full line names
it (T10); a held pipe past the timeout still reads "did not answer" in the short forms (C18); a save landing between a
synctex probe's return and a surface's own read of the refusal shows that one message with today's U text.

**The calls, the designer's and the lead's, for him to overrule** (design.md R3-13 and section 8; each one line):
- C1: the short form of a path that is the problem is `X does not work`.
- C2: the bar, the quick panel and the verdict name the setting without its value.
- C3: the timeout whys are in scope (text only).
- C4: a FAILED synctex probe keeps `PdfPane: SyncTeX failed (<reason>)`; the status tab names the setting.
- C5: the trouble crosses a vouched reload as keys of the backend part (`trouble`, `published_key`, `looked_at`; `key`
  unchanged); HANDOFF_FORMAT stays.
- C6: Find All decides its pause text when it pauses.
- C7: the optional `pdftocairo` collects no entry.
- C8: rows 5, 6, 8, 9, 20, 21, 22, 24 classed 1; 2b, 3, 7, 19, 25 classed 2.
- C9: a search's trouble and `"backend": "poppler"` are not on the bar.
- C10: replaced by LOOK_AGAIN and SYNCTEX_LOOK_AGAIN. C11: withdrawn. S5, his answer (2026-11-22, "5 - no"): an
  unchanged save of `mutool_path`/`pdftoppm_path` does not look for the tool again; LOOK_AGAIN's sentence stands.
- C12: the carrier is named `trouble`.
- C13: a `file` search has a line but no short form.
- C14: WSL's code is found by regex; the console uses the uncut first line.
- C15: the short forms are joined by `; `.
- C16: the clause names the backend and the file.
- C17: a `failed` or `wsl_said` line carries no remedy; the surface adds one.
- C18: the held-pipe residue is declared class 3.
- C19: a set path's `wsl_said` short form is `WSL could not be asked for X`.
- C20 (replaced by his Re-check R2 decision): a native launch error keeps the state failed, its kind `unstartable`.
- C21: `_publish` is split out of `_discovered`, so `take_backend` publishes with no stale check.
- C22: `unstartable` is native-only for launch errors; the WSL twin of a folder is `unstartable` too.
- C23: Find All's `setting_probe` for a native `unstartable` drops ` (%s)`.
- C24: `WSL_NOT_ASKED` keeps `WSL could not be asked for X`.
- C25: `STOPPED_AFTER` reads `PdfPane stopped its probe after <n> s`.

## Tool paths: a path inside WSL on Windows  *(built 2026-11-21, branch `toolpath`)*

**The promise and the code.** The settings file said a Windows path "is accepted and translated for WSL, and vice
versa; you may also give a WSL path such as /usr/bin/mutool" (since 348916e). The code never did: `find_tool` probed an
override only as a native command, so on Windows `/usr/bin/mutool` failed ("does not run as mutool") and the backend
fell to Poppler (the rig's SD-8 met it); a WSL `pdftoppm_path` lost its siblings to `os.path.isfile` on the Windows
side; and "vice versa" -- a Windows tool from a Linux Sublime -- would need every PDF path translated the other way, a
mode the backends do not have. The spec is `~/.claude-scratch/pdfpane/toolpath/design.md`, Round 2 binding (the attack
F1-F14 and the rig's *Toolpath F2 (c91308f)* folded in).

**What it does:**
- **On Windows, an override's shape decides where it runs** (R2-2, in order): a WSL UNC path, either slash (`\\wsl$`,
  `\\wsl.localhost`, `//wsl.localhost`; one `_WSL_UNC_RE`, shared with `win_to_wsl`, which now tests it first) --
  only of the default distribution, compared case-insensitively, else refused naming both; a `/...` path ending `.exe`
  is a Windows program -- under `/mnt/<letter>/` refused with its Windows path (run through `wsl.exe` it would get
  `/mnt/...` PDF paths it cannot open), elsewhere native as before; any other `/...` path runs inside WSL as `wsl.exe -e
  <path>`, mode "wsl" -- discovery's own shape, so `_wsl_prefix` and the backends' PDF-path translation work unchanged;
  anything else native. `is_wsl_override(path)` is the one test, spawning nothing and touching no file.
- **Off Windows, a Windows path** (a drive path or a UNC path) is refused before any probe, the line by platform: macOS,
  Linux, or Linux inside WSL (`platform.release()` names "microsoft").
- **Poppler's siblings** come from `sibling_paths(pdftoppm, names)`: for a WSL path derived inside WSL (a UNC
  translated first, `posixpath`) and not looked for -- `_tool_overrides` runs on the UI thread from the settings
  callback, and a 9p `isfile` there is gone; each is probed by `find_tool` there. A native path's siblings are the
  files beside it, as before. A failing sibling is said under the setting the user wrote ("pdfinfo, beside
  pdftoppm_path ('/usr/bin/pdftoppm'), is ..."); the optional `pdftocairo` stays silent (printing says what it lacks).
- **Every line is true** (R2-1, R2-4): `find_tool` keeps its own report for an override probe (F1: `_gather` passes
  none). A WSL override's failure reads WSL's stderr -- only for rc ≠ 0 and nothing on stdout, where the tool never
  ran -- through `wsl_exec_failure`: the `execvpe(...) failed: <strerror>` line the rig captured from Windows ("No such
  file or directory", "Permission denied") is the FILE ("WSL could not run it in your default WSL distribution: ..."); any
  other `<3>WSL ... ERROR:` line, stdout's UTF-16 line, a timeout or a launch error of `wsl.exe` is WSL not started
  ("WSL could not be started: ..."), never a claim about the file; rc 0 without a version "runs in your default WSL
  distribution, but is not mutool". A native path that fails keeps today's line. All go through `override_line`
  (`override_refused` until the tool-trouble work above, which reworded the failures), which writes "Fix or clear that
  setting; PdfPane will not fall back to a different <tool>." once.
- **The distro is asked once** for a `\\wsl.localhost` synctex_path: `find_tool` keeps it on the spec (`distro`), and
  `_probe_synctex` takes it (one cold `wsl.exe` spawn fewer).
- **The settings text** promises what runs: on Windows a path inside WSL, its UNC example written with doubled
  backslashes so it parses as JSON when pasted; on Linux and macOS the tool's path on that system. `synctex_path`:
  "Same rules as the renderer paths above". The rig found no per-platform settings file merged for a package's own
  `load_settings` name (4215 and 4213), so none is mentioned.

**Rows** (each revert red): test_renderer `TestToolPaths` tp1-tp6, tp4b, tp10 (`sys.platform` patched, `run_raw`
answering only the argv the row means, the rig's stderr bytes); tools/harness/toolpath_probe.py tp4 (the viewer's
`_tool_overrides`, no `isfile`) and tp7 (one distro ask); test_wiring `TestToolPaths` tp8 (one test, one regex, one
refusal writer) and tp9 (the settings text).

**The review's fix round** (`~/.claude-scratch/pdfpane/toolpath/review.md`): a spec and the discovery key get the
override's plain text, never the `ToolPath` (F-A: a str subclass in the carried data stopped the backend crossing a
vouched reload whenever a tool path was set); a `\\wsl.localhost` path whose distribution WSL cannot name puts WSL's
reason in the report, so a synctex_path reads "failed" and is asked again, not "absent" (F-B); a launch error of
`wsl.exe` is said once (C3-1); a probe stopped by a kill (rc < 0 natively; 9 or 15 through `wsl.exe`, which is how it
reports SIGKILL and SIGTERM) is said as that, not as "does not run as mutool", and is a failure in the report (C3-3);
`\\?\UNC\wsl.localhost\...` and `\\?\UNC\wsl$\...` are WSL UNC paths (C3-4). Rows: test_renderer tp11-tp13,
toolpath_probe tp14 (`carry_out(vouched=True)` with mutool_path set, native and a WSL path on Windows) and tp15
(through `synctex_probe`).

**Deferred:**
- **F14 (class 2, pre-existing) -- closed 2026-11-21** by *Tool trouble on every surface* above: every surface that
  reports a tool missing names the setting.
- **F15 -- closed 2026-11-23** by *A PDF of another WSL distribution is refused (F15)* above: such a document is
  refused before any run names it, with a sentence naming the ways out.
- **F14's neighbour, SyncTeX status (pre-existing, a false sentence; review C3-7) -- closed 2026-11-21** by *Tool
  trouble on every surface* above: the status tab says the set path's own line, never NOT FOUND or Searched.
- **SD-1's aside -- declared 2026-11-27** as X-TP-SD1 below.

**Declared 2026-11-27 (class 3, one line each; the review's own class-3 list, `~/.claude-scratch/pdfpane/toolpath/review.md`,
and the triage's item 055, `~/.claude-scratch/pdfpane/triage-1127/newest.md`):**
- **X-TP-NOWSL:** a WSL tool path set on a Windows with no wsl.exe is cached as refused (mutool; its kind
  "refused") or absent (synctex's cached state), not "failed", so it is not asked again until a setting changes.
  Its report holds no reason (`_probe_failure` takes the FileNotFoundError as "not there"), but its line is true:
  "... a path inside WSL, but WSL could not be started: FileNotFoundError ...", and synctex's surfaces say that
  refusal line, not "not found" (the review of `declare`, `~/.claude-scratch/pdfpane/declare/rv-probe/nowsl.out`
  and `tp.out`, on 4b82f1e = 96d4f2e's code).
- **X-TP-SD1** (pre-existing, not the section drop's; rig README *Section part 1 (6653b4b)*): in 2 of 4 pgfmanual
  rebuilds per build a second `geometry()` ran on the text worker beside the read: its index chunk read came back
  short as the file was replaced, and `_resume_short` re-ran `geometry()`. An extra read, nothing shown; SD-1
  passed beside it.
- **X-TP-REPORT2** (C3-2): a UTF-16 stdout line goes into the probe's report twice (`_version_of`'s
  `_probe_failure` and `_wsl_failure_why`); only `report[0]` is read, so nothing shows.
- **X-TP-EXECVPE** (C3-5, synthetic, unmeasured): an older WSL's `execvpe /x failed 2` shape misses `_WSL_EXEC_RE`
  (which needs `execvpe(...) failed: `) and reads "WSL could not be started: <that line>": false, but it quotes the
  line.
- **X-TP-SPACE** (C3-6): no rig arm runs a WSL tool path with a space (`/opt/my tools/mutool`) through `wsl.exe -e`.

## The section drop after a rebuild, Part 1  *(built 2026-11-21, branch `section`)*

**The trigger, measured** (rig README *Section drop (6981c91)*, 4215 + 4213, on 6981c91 and a2fa900): after every
recompile of an outlined document the page line's "§ section" was gone for ~9 s on pgfmanual and ~1.2 s on verify.
`reload()` → `_drop_text()` emptied the outline at the read's start, and the worker read it again only after the
landing, behind the links and the annotations; `_deliver_outline` then re-titled every page (a 1.6 s push stall on
pgfmanual), since a new list always missed the title memo. Class 2: absent, not wrong. The spec is
`~/.claude-scratch/pdfpane/section/design.md`, 'Part 1 -- build spec' (Rounds 1-2b and the two attacks are its record).
His answer to the split, 2026-11-21: "do what you think is best here".

**What Part 1 does (rule B, amended):**
- **The outline comes with the geometry, in the same run.** One walk fragment, `_OUTLINE_WALK_JS` with `function
  walkOutline` (not `_WALK_JS` / `function walk`: those are the save scripts' annotation walk, F10), is spliced into
  `_OUTLINE_JS` (the worker's read) and into `_GEOMETRY_JS`, behind `scriptArgs[2] == "1"`, after the last P line. It
  is today's walk in its own `try`, ending `OUTLINE-END`, `OUTLINE-FAILED` on a caught throw, or `OUTLINE-CUT` past
  the budget its caller passes: the geometry run passes `WALK_BUDGET_S` = 5 s, and skips the walk (`OUTLINE-SKIPPED`)
  when it has already run `WALK_SKIP_S` = 3 s (X-SD-WALK below); the worker's `outline()` passes none
  and walks the whole outline, as master's did (the review's F1: budgeted too, it returned the prefix walked so far as
  a "ready" outline -- a lying § past the cut; a pin runs it under a clock past every deadline). Before it the geometry script prints `REPAIRED <0|1>` from `doc.wasRepaired()` (SD-7: the flag
  flips only when something read is broken).
- **`MuPdfBackend.geometry_outline(pdf, password, progress)` → `(boxes, entries | None)`**, on MuPdfBackend only;
  `geometry()` is `geometry_outline(walk=False)[0]`, so the verdict (the count check, `_REPAIR_RE`, `_pages_agree`,
  `_ends_with_eof`, the DamagedDocument shapes) is one function, `_geometry_verdict`. Entries only after
  `OUTLINE-END`; otherwise None and the worker reads the outline as before. The O parser `_outline_entries` is
  today's, shared by both: `outline()` returns exactly what it did on the same stream.
- **The walk never fails or taints the geometry (A2, A3):** rc ≠ 0 or no outline marker at all (a crash in the walk;
  a pipe's block-buffered stdout loses its tail) → `geometry()` alone again, today's verdict; a timeout → no re-run
  (the budget bounds the walk, so the timeout is the geometry's own) and it fails as before; a repair line on stderr
  with `REPAIRED 0` came from the walk and is ignored, with `REPAIRED 1` today's verdict, with no `REPAIRED` line a
  re-run. LoadProgress counts only complete P lines, so the loading line is unchanged.
- **The viewer:** `start()` and `reload()` read through `_read_geometry`, which asks the backend's CLASS for
  `geometry_outline` (A5: a stand-in forwarding by `__getattr__`, disk_probe's `Counting`, keeps its `geometry` gate;
  Poppler and every older stand-in call `geometry()`). `_drop_text` no longer touches the outline: the old outline
  stays through the read, with the old layout it describes (reads are closed, the old pages on screen). One writer,
  `_install_outline` (A8), for `_loaded`, `_reloaded` and `_deliver_outline`: equal entries keep the old list (the
  title memo sees no change, nothing is pushed again), state "ready", a queued `_outline_want` cleared and
  `_outline_gen` bumped so a worker read asked for earlier is dropped at its delivery; `deliver_text`'s stale branch
  resets "absent" only from "reading". The landings install BEFORE the first `apply_phantoms` and `update_status`: the
  § is in the first draw of a fresh open and in the bar's first write after a rebuild. With no entries, `[]`,
  "absent" and `start_outline()` after the landing, as before. A failed reload keeps the outline with the layout it
  keeps. The carried start reads it on the worker (change 6 dropped, A7).
- **The outline panel:** a pick re-finds its entry in the outline the Viewer holds now (B1) -- by index when the
  lengths agree and (depth, title) match, else by (depth, title), else it is a cancel (the reader put back, nothing
  pushed on Back: the review's F4) -- so a panel opened during a read never jumps by the old entries into the new
  layout. Declared, class 3 (the review's F5): when the lengths differ, a (depth, title) that repeats -- "Exercises"
  in every chapter -- re-finds the first of them. `run` and `_wait` test unavailability through one helper,
  `_outline_unavailable` (F9), so Part 2's state cannot reach one and miss the other.

**On the rig (README *Section part 1 (6653b4b)* and *(9a35d75)*, 4215 + 4213):** SD-1 (pgfmanual and verify, 16
rebuilds: the bar's text and its frames never changed, no loading line; the read 1.06-1.50 s and 0.18-0.25 s with
one 1.29 s run on 4213), SD-2 (a renamed section: the old § to the landing, the new from it), SD-3 (a page added:
the § right at the landing), SD-5 (a fresh open of pgfmanual pushes all 1,321 pages once with the § in the titles),
SD-6 (Revert, Reload, a rebuild by copy: both bars keep the §) and SD-8 (a walk killed at its first O line: the open succeeds through the re-run, the
outline from the worker) PASS on 6653b4b. **SD-4b FAILED there:** big20k with a 20,000-item outline through named
destinations, from the Windows drive -- `doc.loadOutline()` took ~7.7 s over 9p before the per-item budget could act,
the landing waited ~8 s more (the bar stuck on "13,241 of 20,000"), OUTLINE-CUT with no entry, and the worker read the
outline again (14-16 s). **The skip (9a35d75)** fixed it: re-checked, the walk was SKIPPED in every run (8.1-10.0 s
geometry), the outline read ONCE by the worker, the landing as master's within the drive's run-to-run noise (4215:
16.64/14.71, 15.15/14.93, 14.26/14.46 s alternating build/master; 4213 0.55 s earlier), and pgfmanual still walks
(OUTLINE-END with 1,182 O lines, its geometry runs 1.20-1.78 s, at least 1.2 s under the threshold). SD-7b
(headless) opens sd7's broken fixture with a clean geometry and today's partial outline -- Part 2's case.

**Measured before building (SD-4, rig README *SD-4 (7ce192e)*):** the walk adds ~0.053 s (+6 %) to pgfmanual's
geometry run against today's separate `outline()` run of 0.79 s, ~0 on files without an outline (against a 0.17 s run);
P counts unchanged. One whole-document mutool run fewer per open and per rebuild.

**Declared, class 3:**
- **X-SD-LINE:** a rebuild whose read crosses `REBUILD_LINE_S` shows the loading line in place of the page line, its §
  with it, as any slow rebuild does. The walk adds 0.053 s on pgfmanual (SD-4).
- **X-SD-DAMAGED:** a recoverable DamagedDocument's reload reads its outline on the worker (the entries are not
  carried on the exception), so the § is absent from the landing to that read.
- **X-SD-WALK:** a big outline delays the landing by its walk. The budget (`WALK_BUDGET_S`) is checked per item, and
  `doc.loadOutline()` before the first item cannot be interrupted: on the rig (*Section part 1 (6653b4b)*, SD-4b) it
  took ~7.7 s over 9p for big20k's 20,000 named-destination items -- the landing waited ~8 s more (the bar stuck on
  "13,241 of 20,000"), OUTLINE-CUT with no entry, then the worker read the whole outline again (14-16 s). Headless on
  ext4 it is 0.63 s for 100k entries, 1.66 s for 300k, 3.47 s for 600k (the review). So the geometry run **skips the
  walk** when it has already run `WALK_SKIP_S` = 3 s (since before its open, on the script's own counted clock, read
  per page: *Counted time in every script*): it prints
  OUTLINE-SKIPPED, the entries are None, and the worker reads the outline once, as master always did. 3 s: pgfmanual's
  read, walk and wsl.exe spawn included, is 1.06-1.55 s (RS-2, SD-1) and must walk, about twice under it; big20k's
  7.3-9.5 s and the locked 10,368-page file's 8.6-11 s from the Windows drive must skip, more than twice over it. The
  residue: a read under 3 s whose outline is slow to load (tens of thousands of entries on a small, quick file over
  9p) still holds the landing for its `loadOutline()`. mutool runs out of memory long before a walk could reach the
  run's timeout, and an out-of-memory kill (rc ≠ 0) takes the re-run.
- **X-SD-SKIP (the skip's own cost):** a read over `WALK_SKIP_S` lands without its outline, so a rebuild of such a file
  drops the § at the landing (the None path) until the worker's read -- big20k on the Windows drive ~14-16 s (SD-4b's
  `outline()` times). Still better than master, which dropped it at the read's start, and than walking, which held the
  landing ~8 s and then read the outline twice. Where the skip's clock starts (`sinceBegan`, before the open) is not
  pinned by a row: the injected-clock row reads it only as "the run's start".

**Part 2: outlines of damaged PDFs -- built 2026-11-21** (branch `outline-trust`; its own section below). Part 1 kept
master's outline semantics, under which `outline()` installed a partial outline as "ready" after a broken item (SD-7:
item 3 lost, the pages after the break named after the last § read -- a lying section); Part 2 closes it.

**Rows** (each revert red, PYTHONDONTWRITEBYTECODE=1, `__pycache__` purged): test_renderer `TestGeometryOutline` p1-p7,
p15 (real mutool 1.23.10; p2-p4 patch `run_bytes`, p5 synthetic streams, p6 a 25 ms-per-entry stub cut at the budget,
the worker's walk unbudgeted under a clock past every deadline, and a run past `WALK_SKIP_S` skipping the walk under
an injected clock);
tools/harness/section_probe.py p8-p13, p16-p18 (the real viewer and MuPDF behind a stand-in WITH `geometry_outline`;
after the review also an emptied outline taking the § off the titles, a no-outline open with no worker read, the gone
pick as a cancel, the same-length index path with a repeated title);
disk_probe P14; test_wiring `TestSectionDrop` (p14's class gate, p17's one helper). The other probes' stand-ins have no
`geometry_outline` and test the fallback path; phantom_probe's direct outline deliveries carry the read generation.

## Re-run survival (SUB+): one entry module, generations swapped whole  *(steps 1–3 built 2026-10-26, branch `subplus`; step 4, the automatic reload, dropped by his decision 2026-10-29)*

The design is `~/.claude-scratch/pdfpane/rerun/subplus.md` (§17 for the per-tab carry and the host module, §18 as
§18.11 and §18.12 amend it); the build brief is `rerun/build-subplus/BRIEF.md`. What the package is now:

- **One plugin module.** `boot.py` is the only top-level `.py`; everything else is `core/`, which Sublime's loader
  never imports or re-runs. boot.py imports `core/` whole, as one GENERATION, and stops and forgets it whole: its
  modules leave `sys.modules` by identity, and a load that would run on the stopped one's `core/host.py` is a
  core that did not import.
- **A stopped generation does nothing.** `core/host.py` is the only `sublime` the core sees: its four entry points
  (the two timers, the two panels) wrap every callback, and once `shutdown()` sets `host.retired` none of them runs
  its code. A panel's late answer says *PdfPane was reloaded meanwhile -- nothing changed; try again*; a note
  panel's prints what was typed, typed after the stop too; a timer says it only where a user's action waits on it.
  The find prompt lets go of the window's one input view first. A start that raises is stopped the same way.
- **Off means detached.** Every unload that is not Sublime's own reload of an unchanged boot.py takes each PdfPane
  buffer off its PDF, captioned *<pdf> (PdfPane is off)* in Plain Text, so a Save All while no guard is registered
  cannot write page lines over a PDF (rig finding G); the next load gives each its name back, before anything can
  return early. A buffer with a save open, or stuck, is not retargeted (its write's destination was fixed at its pre,
  BX-8) and gets no caption (K-CAP): Plain Text only (S-3′).
- **No save in flight crosses a reload** (his decision, §18). A save's views carry a mark in Sublime's own state,
  `[process, generation]`, from its first pre to its last post; at an unload the dying generation adds the RESTING
  NAME from its own ledger (A‴, his decision): a held save's exact name, a diverted save's decoy, else REFUSAL. A
  buffer marked by a dead generation of this process is STUCK: no Viewer, never retargeted but to its resting name,
  its saves refused at REFUSAL and put back at that resting name; S-6's status line says what to do. **K-CAP, his
  rule:** PdfPane sets a caption only on a tab with no file name (`viewer.caption_if_nameless`, a pinned copy in
  boot.py), because on 4213 a `set_name` on a named tab inside a save loses Sublime's file state, and the put-back
  then raises "changed on disk" (sitting 2). So a stuck tab has no caption; its title is its resting place's leaf.
  The one exception is master's two captions at a save's post, `name_tab`'s put-back and the Save As adopt: no file
  state is lost there (V312-2, RN-2, RX-4), and without them the next Save As proposes the original's name.
  An API Save As of a stuck tab renames it with no pre and no post (R-2), so at every unload S-5′ puts each stuck,
  named view with no record that names its PDF or a missing file back at its resting place (a tab named at another
  existing file, his own, is left), and says when it could not. A restart is a new process, so every mark is no mark
  then. The unload never closes a hold (C-32's belt is gone): a
  held stuck PDF stays held until Sublime exits.
- **The carry.** With no save open, each tab's state crosses as plain data, field by field, on the package object:
  path, undo and redo and the saved marks in the mirror's one form (obj, record, serial, base, stale), the stale
  set, the boxes with the stamp of the read that made them and renderer.py's stamp, the search's query and flags,
  the place (on the view). The carried build reads no file; a changed file or renderer.py sets the change mark,
  and poll reads it again. The password, the kept-tab state, the find fallback, the read-backs in flight and the
  renderer found cross only Sublime's reload of an unchanged boot.py (vouched), never an off/on or an upgrade;
  `CLOSED` crosses every unload. `HANDOFF_FORMAT` pins the shape; another number is dropped with a line.
  **Declared (class 3, my call, 2026-11-26; triage-1126 item 2):** after a plugin reload, a declined tab (a change
  on disk it asked about and was not let read) shows blank pages until PdfPane: Reload, as the carried build is
  designed to; the held line is true ('X changed on disk (its date or size) since this tab read it -- PdfPane:
  Reload reads it again') and nothing is lost.

**How it is tested.** `tools/harness/boot_probe.py` runs boot.py and core/ under Sublime 4213's real loader
(`PDFPANE_SUBLIME_PLUGIN`; without it the probe skips), every row on both unload orders, each with the revert that
turns it red (`rerun/build-subplus/reverts.txt`). `tools/harness/reloads.py` gives savenet_probe the same routes
through a model of the loader.

**Residues, declared** (the brief's table; X-PYC, X-L, X-K′ and X-M went with step 4): X-A, X-B, X-C, **X-G** (a
git checkout that changes only `core/` runs the old code until a save of boot.py or a restart), **X-I** (a late user
action of a retired generation is dropped, with the K-8 line where it was a user's; a worker of his action still
running at a reload ends silently, at the released scratch), X-J, **X-OFF** (his accepted cost: while PdfPane is
off, a stuck or gap tab keeps its own caption, so a Save As it opens is prefilled with its PDF's name (RP-1; its
source unmeasured), and a confirmed overwrite
there writes page lines, since no guard runs while off), X-O, X-P, X-Q, X-R′, X-U, X-V′, X-X, and the
stuck tab's: **X-Y** (a save open at a reload leaves its tab stuck until a restart,
its decoy or Save As copy in TEMP, its undo lost), **X-Y2′** (a stuck tab is told by S-6's line; its ctrl+s starts nothing; its other saves
are refused, U only for a held one, which stays at its PDF; a stuck T-child tab rests at REFUSAL, where
File ▸ Save and Save All open Sublime's Save As dialog and a build skips it; a WSL program's write over a held
stuck PDF lands, with Sublime's "changed on disk" box), **X-Y3** (hot_exit off, Don't Save at Exit loses a stuck
tab's marks), **X-Z** (a held stuck PDF stays held until exit), **X-T′** (a Save As whose gap meets a reload: since (C), **X-SA-GAP**, below),
**X-PI** (a password prompt
open at a vouched reload goes inert: pwfocus's X-PF-GEN), **X-WRITER** (15b declined, F1-ii, his decision 2026-10-30: a save while
another program writes the PDF sharing reading only is the T-child -- U, its box naming REFUSAL's path, and with
`save_on_focus_lost` on a close's cascade of Save As dialogs until the writer lets go, as master's "the T-child's
cascade where IX cannot hold"; nothing is lost and the PDF is never named while the writer can let go of it).

**Rig gates before landing:** RX-2 (the three-item mark and the put-back, on a real reload inside a held and a
diverted save), RG-3 (whether a dirty tab's give back raises a "changed on disk" box), and the rest of the brief's
gates table.

## Print: the pages, the way Sublime prints  *(built 2026-10-15)*

**His decision (binding):** print *"the way Sublime does, just with the pages instead of
plain text"*. On 4213 *File ▸ Print* is Default's `html_print`: it writes the buffer as
HTML to a temp file and opens it in the browser (`webbrowser.get(using=
print_using_browser)`), whose dialog does the printer, range, copies and preview. PdfPane
does the same with the PDF's pages, drawn at 300 dpi. ctrl+p is Goto Anything and is
never bound or claimed. The spec this was built from, with its measured facts and its
attacks, is `~/.claude-scratch/pdfpane/print/spec.md` (v5.1); what binds is here.

**How it is reached.** `printing.py` defines its own `html_print` -- only when another
`html_print` is registered when it loads; otherwise none, so File ▸ Print stays Sublime's
and *PdfPane: Print* still works. A later-loading `html_print` replaces Default's on the
menu, palette, key and console API (measured on the dev rig). `run()` decides; anything
it does not claim goes to the `html_print` that would have run without PdfPane: the last
other one registered BEFORE ours, else Default's class by module. Every PdfPane line
before that hand-over is guarded, anything unexpected delegates (DELEGATE is the
fall-through), the delegate's own errors are its own, and the class never defines
`is_enabled`/`is_visible`/`want_event`/`input` -- a raising or disabled `html_print`
prints nothing on any tab, with no fallback (measured).

**What counts as a PDF print** (`decide`): an input panel (`element() == "input:input"`,
any package's) is refused; a PdfPane tab, a Split View clone of one (found through
`buffer().views()`: a clone carries no `pdf_pane_*` setting), or the find family's
field over one (`findui.is_find_family_widget`, the tab behind it by `active_sheet()`)
prints the PDF; a `.pdf` tab that is not a PdfPane view says to print from one instead of
exporting hex; everything else -- the console, a build log, the note panel, an ordinary
tab -- is delegated and prints itself. A tab is `sheet_id() != 0`, never `sheet()`: a
widget's is `TextSheet(0)`, truthy. The palette prints the PDF because it re-activates
the tab first.

**What prints:** the document after saving (unsaved marks written into the print's copy
by `viewer.write_pending`, which `flush_pending` now calls -- the bookkeeping stays in
`flush_pending`, so a print touches no mark), with its print rules (MuPDF: baked into the
copy by `_PRINT_RULES_JS`; Poppler: `pdftocairo -pdf`), its own colours, overprint as on
screen, hairlines solid (`mutool draw -l 1.5`), one sheet per page at its CropBox size, no
margin, no scaling. 300 dpi, capped at 40 Mpx and 65,500 px a side (`print_scale`).

**The job** (`printing.Job`, one at a time): marker first, free space, a cancellable copy
compared before and after, the marks, the print rules and the permission, then
`print.html` and `state.js` (`printout.py`), the browser, the chunks (MuPDF PNM -> JPEG
q95 4:4:4; Poppler PNG, contiguous runs), under a 50 Mpx budget of in-flight largest
pages. Cancel (palette, File ▸ Cancel Printing during a job, `plugin_unloaded`) sets one
flag under one lock; the kills, the waits and the deletes run on the job's own thread (at
Sublime's exit, the UI thread kills the job's runner without a wait and writes the claimed
final state: the job's thread may not live to).
The first final state written to `state.js` wins. **No timer and no age (his decision,
2026-10-16):** a new print's start and the plugin unloading remove every finished job folder
but the most recent DONE one -- by the stamp in its own marker, never a file's mtime -- and
the next plugin load removes all of them; a running job's folder is never touched. **Whose
folder it is, by OS locks** (review round 4, G1: two Sublimes share %TEMP%): each instance
holds the lock on its own `pdfpane-instance-<id>.lock` from its first print to its unload
(a session that never prints makes none; a load's sweep judges others by their own lock
files and owns no folder) and every marker names it; each job holds the lock on its folder's `pdfpane-print.lock` while it runs. A sweep takes
its own instance's finished folders by that rule and every folder of a DEAD instance (its
lock can be taken), never one of a live instance or one whose job lock is held
(`printout.PER_INSTANCE = False` would keep one newest print for all instances together).
`fcntl.flock`, and `msvcrt.locking` on Windows, whose behaviour only the dev rig can show. The sweep
deletes only our names in `pdfpane-print-*` folders holding our marker, never through a
link, the marker last and only when everything else went. Through wsl.exe, MuPDF's PNMs go
to a folder of the job's own under WSL's `/tmp` (the dev rig's J7: a 4-page chunk 11.3-12.5 s
over 9p against 1.29-1.40 s there); the marker names it, and it is removed with the job by
the same rules. On a write failure the status says plain words ("the disk is full" when the
OS said ENOSPC, the tool said so, or the free-space check now shows it full), and the tool's
own text goes to the console only.

**Decided without asking him** (README *Printing* carries the residues): no dpi setting;
the two refusals above; the delegate order; the whole find family counts as the PDF's
field; arguments are forwarded unchanged. **The range thresholds** (his decision
2026-10-16, from the dev rig's J6 on a2e5930): more than 30 pages on MuPDF (0.13 s a page +
1.9 s quiet, about double under load), more than 15 on Poppler (0.16 s + 2.8 s quiet). **The
browser opens right after the copy** (same day): the page's sizes are the copy's, and the
marks, the print rules over the whole document and the permission run behind its progress
line -- on MuPDF the rules alone had kept 338 pages from the browser for 14-28 s. What
refuses from there (no permission, the marks) ends the page failed, said on it and in the
status bar, and cleans like a failed job. The bake stays one pass over the whole copy: a
bake per chunk would be one incremental save per chunk into one file the chunks are
drawing from at once. **Still to be seen** (VERIFY §9): what the browser and the printer
show.

**Declared 2026-11-27 (class 3; the triage's D8, `~/.claude-scratch/pdfpane/triage-1127/older.md`):**
**X-PRINT-FRONT** Print from a find-family field prints the tab `window.active_sheet()` names
(`printing.print_subject`), while find searches its activation-tracked target (`findui.target_of`); after a
missed activation the two could name different PDF tabs. Never observed; the find fix that would reconcile
them (print_subject's docstring) is not built.

## The save net, stage 1  *(built 2026-10-17, branch `save-net-1`; the kept tab 2026-10-18, branch `save-net-371`)*

**What it is for.** A PdfPane tab is file-backed by the PDF (his decision: `${file}`, renames,
adopt-in-place), so Sublime believes the buffer of page lines is the document. Every save that
reaches the tab must miss the PDF, and a close must not take unwritten marks with it. The design,
its attacks and his decisions D1–D8 are in `~/.claude-scratch/pdfpane/save-net/design.md` (v3.4,
amended by its §14, v3.7.1: the kept tab); this is the record of what was built from it. Stage 2
(below) was not built as listed: v3.14 (2026-10-24, branch `save-net-314`, under "Where 2026-09-23 left it")
replaces this section's refusal path, its timer and its Save As handling, and says what a save does now.

**The losses it fixes, each measured live on 4213** (`~/.claude-scratch/pdfpane/save-net/`):

| | trigger | at 4cb097b | what fixes it |
|---|---|---|---|
| T1 | *File: Rename File*, then *File ▸ Save*, or `ctrl+s` with a mark | the renamed PDF becomes 138 bytes | S2 (+ S6 for `ctrl+s`) |
| T2 | the side bar's *Rename…*, then *File ▸ Save* | the same | S2 |
| T3 | *File ▸ Save* over 256 MB | 283 MB → 6 bytes | S1 |
| T4 | *File ▸ Save* after the PDF was deleted | a 138-byte file appears | S1 |
| T6 | a mark; the original closed with *Don't Save*; the clone closed with *Save* | page lines over the PDF, the mark lost | S4 (+ S3 for its race) |
| T7 | an unwritable PDF, a mark, `ctrl+w`, *Save* | PdfPane's modal, then the tab closes, the mark lost | S3 |
| T8 | the same, *Exit* with hot exit off | Sublime exits, the mark lost | S3 |

**The mechanisms.**
- **S1, divert first.** Once `on_pre_save` knows the tab is a PDF's, the save is retargeted to a
  decoy in the temp folder before anything else, for every save; it used to sit behind the size
  test, so a PDF over `RESCUE_LIMIT` or a deleted one took the write. The snapshot (the belt) is
  still taken below the limit; over it, a console line replaces the old "cannot be undone" status
  line. No room for the decoy refuses the save ("noroom"), with or without marks: a write over the
  PDF is never the fallback. In a Save All that stops it at that tab (C8), which is the PDF-safe
  side: today Save All goes on and mutool's own temp script fails in the same folder.
- **S2, follow a rename by identity.** `Viewer.stat()` records `(st_dev, st_ino, st_size,
  st_mtime_ns)` (`savenet.identity`; size and mtime alone where the inode is 0), at `start()`, at
  the load, at poll's reload claim and at the flush's claim. `V.follow_rename(view, new)` follows
  only when the old path is gone and the file at the new name matches; then the save is a plain
  save of the renamed PDF. Anything else takes today's Save As path. The caption is put back with
  `set_name` before the retarget at every put-back.
- **S3, refuse inside a close.** From `on_window_command` for `close`, `close_window` or `exit`
  (`savenet.CLOSE_COMMANDS`; an exit marks every window) until the next command hook in that window
  or the first `on_pre_close` there, a plain save with unwritten marks (the larger of the Viewer's
  pending list and the mirror) is refused when the document is missing, the tab has no Viewer
  ("not open"), it is still loading, or the flush fails (`savenet.why_unwritable`: read-only, held
  for winerror 32/33, denied for 5, else other). Refused means retargeted to
  `pdfpane-not-saved/not-saved` under the package's own path (a zip installed, a folder short two
  levels unpacked: both refuse the write and create nothing, RC-B). Sublime then reports the save
  failed: the buffer stays dirty and the close, window close or exit stays (measured). The name
  goes back in `on_post_save`. Not `on_post_window_command` as the end: a multi-buffer window close
  or exit, and Save All, run every later buffer's save after it (measured). **Outside the scope
  every save behaves as before** (Save All, a build, *File ▸ Save*, focus-lost): divert, try the
  flush, keep the marks on failure — so Save All is never stopped by S3. *(Gone since v3.11's
  refusal on every route, which v3.14 keeps: there is no close scope and no `CLOSE_COMMANDS`; every
  save that cannot write the marks is refused, whatever started it.)*
- **S4, the clone inherits.** `on_pre_close` hands a keyed tab's keys, reading place and marks to
  the first other view of its buffer (`V.hand_over`), and gives it a Viewer through `V.attach`
  (rebuild_views' loop body, factored out) inside that same `on_pre_close` (`V.finish_hand_over`:
  since 15f there is no next tick and no "the original stayed" branch; a close that takes both views
  attaches the heir, whose own `on_pre_close` closes that Viewer again, declared F6). A failed load
  keeps the clone open, keyed and holding its mirror (`V._kept`), where
  `rebuild_views` still uses `_open_failed`. `prepare_view` retargets only a tab that names another
  file, and a tab carrying marks starts modified. Declared by the design and not tested on its
  own: the heir is keyed, so it prints, where a clone used to get `NOT_A_PDFPANE_VIEW`.
- **S5, the cause on the tab.** Every refusal, and every failed flush outside the scope, sets the
  keyed status `pdfpane_save` on every view of the buffer, in place of PdfPane's modal (removed:
  its box was dismissed along with the marks). Only an empty mirror erases it (a successful flush,
  a discard, an undo of the last mark); a "loading" or "not open" line goes when a load succeeds.
  The lines are `savenet.status_line`'s, with the noun and the verb agreeing with the count; since
  the kept tab (below) a cause is said as the last save attempt found it, and no line claims
  anything about the tab's dirtiness.
- **S6, ctrl+s judges first.** `PdfPaneRefuseSaveCommand` follows a rename, then judges the
  current path in S3's order plus `why_unwritable`; any reason gives S5's line and starts no save.
- **S7.** Nothing is ever left named at the refusal path: every refusal is put back in
  `on_post_save`, only a plain save is ever refused, and the leaf is fixed.

**The one timer** is today's 5 s put-back, now armed at the end of `on_pre_save` (after the flush)
and acting only on its own divert's record: a later save's divert is never put back in its gap.
(Gone in v3.14: the put-back runs at the buffer's last `on_post_save`, and no save code arms a timer.)

**The kept tab** *(design v3.7.1, his decisions of 2026-10-17; built 2026-10-18, branch
`save-net-371`).* A tab is **kept** when it is keyed (`pdf_pane_path`), holds no Viewer, and PdfPane
has already tried to attach it (`V._tried`, filled at `attach`'s entry, its early returns included,
and in `_open_pdf`). How a tab gets there, each measured on the rig: T6's heir whose load fails
(Don't Save while pdflatex writes the PDF, RC-K1); a restored tab whose PDF is missing at the start
(E2, RC-K6); a restored tab whose load fails (an encrypted PDF after a restart, RC-K2); a project's
PdfPane tab arriving mid-session (R7's live bug, P13). Before this, the first had no way back, the
third was closed with its marks, and the last showed the PDF's bytes as text.
- **K0, the invariant: a keyed tab holding unwritten marks reads dirty.** A loaded tab keeps it by
  its own repair (`ensure_buffer` after the put-back's re-read); `V.keep_dirty` is the same rule for
  a tab with no loaded Viewer. It sets scratch off and, on a CLEAN buffer only, writes the empty
  line with read-only lifted around the edit (a PdfPane buffer is read-only, rig F-RO), the empty
  text first when the buffer already is that line (an identical replace may not count). It never
  edits a dirty buffer, whose text may be page lines a Viewer is about to take back. Called where
  an event fires on a kept tab: `on_post_save` before the put-back (RC-K7(a): a buffer dirtied there
  is not re-read), a synchronous `on_load`, `_kept` and `rebuild_views` — not `on_reload`,
  `on_revert` or `on_modified`, which never fire on one (RC-K4(2), RC-K7(c)).
- **K1, PdfPane: Reload reopens a kept tab** (his S1): enabled for a Viewer or a keyed tab with
  none; it says "PdfPane: opening thesis.pdf again" and attaches with `_kept`, so a failed Reload
  keeps the tab, marks or not (C11). Print says "not open in this tab -- PdfPane: Reload tries again"
  for a keyed tab with no Viewer once discovery has answered (`reader_state`), not "still loading".
- **K2, PdfPane closes a tab only when it holds no unwritten mark** (`V.may_close`; his S2 = A), and
  a locked tab is asked for its password in place, while it is in front (his S3 = B; pwfocus, below). `_open_failed`
  hands a tab to `_kept` when it may not close or its load was locked; `_kept` records the failure, marks a locked
  view in `V._locked` BEFORE any ask, says why on the tab, refreshes the save line, runs K0 and hands it to
  `prompt_password(window, path, view)` — which does not reopen through `open_at` (C18): the ask
  probes without `looks_encrypted`'s tail gate, so a linearized encrypted PDF is asked too (F5),
  and its answer attaches THAT tab. Cancel never closes the tab (pwfocus C2, his QF1, below).
  `prompt_password(window, path, view)` takes no
  callbacks since pwfocus C3 (it runs `_front`). The dead `unlockable` chain of `open_at`, `open_pdf` and
  `_open_pdf` went with it (E-9). Wiring pin: every `view.close()` stands behind `may_close` or acts
  on a view PdfPane never keyed.
- **Password prompts on tab focus (pwfocus, his decision 2026-10-31; design `pwfocus/design.md` rev. 5).** A locked
  tab is asked only while it is in front and has the focus; at most one prompt per window; no queue. Built commit by
  commit:
  - **C1:** the probe's other-reason console line says what the tab opens with -- "opening without a password" for
    the first probe, "opening with the password given" for his (A3-5); and its answer passes K-8's late line only for
    his typed password and for the probe his PdfPane: Open waits on (`late_line=acted or password is not None`;
    unlock passes `acted=True`): an in-place tab's first probe, which no act of his started, says nothing late (A1-6
    a), while an Open's still does (review F6, boot_probe `host-late-line`). Rows: lock_probe's C1 rows.
  - **C2:** a cancel never closes (his QF1; `kept_cancelled` is gone): the tab stays with the answer's line, "X needs a
    password -- PdfPane: Reload asks for it" -- the linearized case (RF-LIN) too. The locked state is written at its
    evidence (E): `V.say_locked` at `_kept`'s locked load and at every "needs a password" probe answer
    (since C3, the verdict's `_result`), before the prompt; and dropped at its evidence (A1-7): `_kept`'s other failure,
    and `V.say_missing` -- attach's missing-file branch, which the cancel now runs when the PDF is gone (#3: the
    cancel reads the path), so Q-ACT reopens the tab once the file is back. Rows 47, 48 flipped; 231.
  - **C3:** only the tab in front is asked (`_SLOT`: one ask per window; `_CHECKING`: his answer's check). T2 --
    `_kept`'s locked load, through `prompt_password` -- runs `_front(window)`: closed windows' slots dropped; on an
    activation's tick only (rev. 5), an ask whose tab is no longer this window's own `active_sheet()` withdrawn
    (`hide_panel {cancel}` if shown); a join for the same tab; else a new ask for the tab in front (that window's
    `active_sheet()`, `active_window()`) if it is locked (in `_locked`, open, no Viewer, not stuck). The probe runs in
    `V.with_backend` (`_verdict`, shared with the open route). The verdict (`_result`): identity read first -- only
    the slot's or `_CHECKING`'s ask writes (#2); E's guard (open, no Viewer, not stuck); "needs" writes
    `say_locked`, then `_show` if it was the slot's; else `attach(..., on_error=V._kept)`; a `finally` empties what the
    ask holds unless shown (X). `_show` (reached only from `_result`, pinned): the tab in its slot's window, in
    front, locked, and the gate (`active_panel()` None or `output.*`). The cancel (`_cancelled`) is current only for
    the slot's own ask (#11), never closes, and reads the path. Boot rows put e.pdf in front; `retired-cancel` now shows X-PF-GEN (the old generation's
    prompt holds the gate; Reload asks). Rows 232 (a)-(k).
  - **C4 (rev. 5):** the ask follows the focus. **T1:** `on_activated` -> `_activated` after findui's record: a tab's
    activation (a semi-transient side-bar preview included) clears another view's decline; any non-transient
    activation schedules `_front(window, activation=True)`; a transient sheet does nothing (#5). **F:** findui's
    `_FOCUS` holds one more field per window, `("widget", id)`: a widget's activation (`sheet_id() == 0`) sets it, a
    tab's clears it, `note_inactive` (from the new `on_deactivated`) clears it by id across windows, `forget_window`
    (and `forget_closed`) drop it; findui's own answers unchanged (findui_probe, its pins). **T3:** Reload on a locked
    tab (`_explicit`) clears its decline and marks an ask under way explicit, synchronously (#1), then
    `_front(window, explicit=view)`; no "opening X again" (A2-3). **T4:** `hide_panel` and `show_panel` (#8, RF-3b).
    **`_front`:** F's stop (no withdraw, no ask but an explicit one; our own prompt focused is the join: "X's password
    prompt is open below"); the withdraw on an activation's tick only, local to the window; the heal (explicit); the
    join's lines read ("open below", "checking X's password"); `_declined` (QF2) honoured unless explicit; an explicit
    act whose tab is not in front says its own line (L). An explicit ask says "PdfPane: checking X" once its probe has
    started (#4 a), and its refused show "X needs a password -- close the panel, then PdfPane: Reload" (F or the gate,
    read just then). The cancel declines when no panel is up and the tab is in front. Row 233 (each arm of the
    design's C4 list); 231 (a) now honours QF2 (declined: Q-ACT's reopen does not ask; Reload does). The model's
    views say `sheet_id()` and their sheet's transient flags.
  - **C5, the open route:** **R7** -- `open_at` takes `os.path.abspath(path)` and asks `V.find_view` first: a found
    tab answers with no probe and no prompt (RF-G: no needless ask on a loaded tab, no dropped password on a kept
    one); a locked one is his explicit act's (T3, after `open_pdf`'s focus hand-off), so a declined tab is asked
    (A3-1); no tab: `unlock` as before (QF3). **L** -- `V.say_own_line`: a found tab without a loaded Viewer says its
    own line (its `pdfpane_err`, else its `pdfpane` status) at `turn_to` (no more "opened X, but could not turn to
    page N", #9), at `_open_pdf`'s found branch (no "already open in another window" for such a tab, A3-3) and at the
    forward search's `ready` for a tab with no Viewer -- which returns BEFORE it gives the focus back to the .tex
    (pin #7). Row 234 (a)-(e).
  - **L-1, a find key on a tab with no loaded document** (batch1 item 2, 2026-11-17; class 1: "still loading" on a
    locked tab never became true): `V.say_not_ready(view)` -- a load in progress first (the tab's Viewer exists with no
    layout: its "loading x.pdf..."; review F1: after an unlock, a Reload of a kept tab or the missing file back,
    `pdfpane_err` still holds the failure before it, which nothing erases when the new load starts -- erasing it is a
    separate item), else the TAB's own line (`say_own_line(tab_of(view))`), else `reader_state(tab)`'s line from one table, `V.NOT_READY` ("loading": "X is still loading -- try again";
    "missing": say_missing's sentence, which now reads it; "no renderer"; "not open": "X is not open in this tab --
    PdfPane: Reload tries again"). Callers: `PdfPaneBase.loaded()` (F3/shift+F3 and every command that reaches it),
    `_find_all` -- its no-Viewer branch (a clone resolved through `tab_of`: no more "open one first" in a clone), and a
    find target still loading, before `findui.act`, which said only "nothing loaded" there (review round 2) -- and
    `_find_first` (alt+F3) pressed on a PdfPane tab or clone with no loaded document -- no longer silent; from the find
    field with no target it stays silent. Print keeps its own table. **The ctrl+f half** (built 2026-11-17, on RIG-2
    (a)): ctrl+f, ctrl+i and ctrl+shift+i (super+ on macOS) pass `from_key`, as F3's do, and
    `PdfPaneFindCommand.is_enabled(from_key=True)` is True on a PdfPane tab or a clone of one (`tab_of`'s
    `pdf_pane_path`), so `run` -> `loaded()` -> `say_not_ready` says why; with a loaded document nothing changes; the
    palette (no `from_key`) keeps its greying, and an ordinary file's ctrl+f stays Sublime's (the binding's context
    `setting.pdf_pane_view`, and `is_enabled` answers False there even with the key's args). Why: RIG-2 (a), the
    designer's dev-rig run of 2026-11-17, found that on a locked tab PdfPane's binding's context matches, its command is
    disabled, and the key does NOTHING (swallowed) -- not Sublime's find panel, as this design had inferred -- so it
    was built unconditionally. A clone of a tab still loading was disabled the same way (`viewer_of` answers no Viewer
    for a clone before the layout). Rows: matches_probe L7 (b)-(e) ((e): the three loads after a failure line, the real
    `attach`, tab and clone); findui_probe's L-1 rows (the shipped Linux and macOS find keys' bindings and args, tab and
    clone, a locked tab and one loading again; the palette's greying; an ordinary file) and F1 rows; test_wiring's
    `TestTheFindKeyOnATabWithNoDocument` (every OS keymap passes `from_key`; run, is_enabled and is_visible take it).
  - **Batch 1 measured on the dev rig after it landed (2026-11-18; the find-all rig README, *Batch 1 build (7821baf)*,
    *Batch 1 build2b (0278fbb)*, *RIG-5 on master (f953f67)*):** RIG-2 (b) and RIG-5 hold as VERIFY's Answered rows say;
    RIG-4b holds except (b) -- after ctrl+- in a narrower clone a fitting page sits 88 | 17 px, because Sublime lets x go
    only to extent − vw + 17 and the extent is the tab's (fit_x's documented fallback; master 91 | 0); his call. Declared,
    class 3: at the turn from the empty buffer to page lines the empty top's `Page 1 … (laying out …)` can stay up
    22-106 ms until the landing's own line (no bar write falls in that gap; `shown_page()` is already None; page 1 is
    then still the page in view).
  - **2b-1, the password being checked says so** (batch1 design 'item 2b', 2026-11-18; class 1, rare: RIG-2 (b) on
    the 10,368-page AES fixture, 4/4 on 4215 and 4213 -- for 7.4-10.3 s after Enter, at open and after Reload of the
    kept tab, every find press said the stale "needs a password", since no Viewer exists until the check's verdict).
    One writer: `_answered`, where `_CHECKING` takes the ask, calls `V.say_checking(view, path)` -- the tab's
    `pdfpane_err` (say_locked's key, the tab only) becomes "PdfPane: checking the password for x.pdf...", so
    `say_not_ready` (own line) and the bar say it with no change of theirs. One end: `_checked(ask)` wherever the ask
    leaves `_CHECKING` (`_let_go`, and `_result`'s finally for a shown ask), compare-and-erase: only while the line is
    still exactly the checking line (a "needs" verdict's say_locked, `_kept`'s "could not open" or say_missing are
    never touched); a Viewer now -> erased (its "loading x.pdf..." shows), none -> `say_locked` again; a dead tab ->
    nothing. No new state: the line lives as long as `_CHECKING`'s record. The no-tab open route (`unlock`) has no tab
    to press, unchanged. **F1(b)** (a stale `pdfpane_err` beside "loading x.pdf..."): its unlock route -- the in-place
    ask at open and after Reload of a locked kept tab -- is closed by this (Enter replaces "needs a password", a
    password that works erases it as the Viewer is made); its other two routes stay open: a kept tab's Reload after
    "could not open", and a missing file coming back. Rows: savenet_probe 990, 2b (a)-(g) (the check held by
    `held_probes`; the load it starts held at `BACKEND.gate`): (a) the line and every press, tab and clone; (b) opens:
    only "loading"; (c) a wrong password: "needs" and the Wrong password prompt; (d) the probe raising; (e) "other"
    (`_kept`'s line stands) and the file gone at the verdict (say_missing's stands); (f) L5; (g) the tab closed.
  - **The facts it stands on** (measured on master 7533032, `pwfocus/rig/README.txt`, 2026-10-31; 3/3 or 6/6):
    - **P1 (RF-1):** a prompt shown inside `on_activated` loses the focus; one a tick later keeps it. At Escape the
      input widget deactivates, the tab is activated (4-9 ms), then `on_cancel`. **P2 (RF-2):** held ctrl+Tab and
      ctrl+PageDown activate every tab passed, 5-13 ms apart. **P3 (RF-3):** find or the console can be up while a
      click activates the tab; with the palette up a click fires nothing, and its Escape deactivates its widget, then
      activates the tab. **P4 (RF-4):** at a start only the focused window's front tab is activated.
    - **RF-3b:** a panel closed with the focus in the tab is seen only by `hide_panel`'s window-command hooks.
      **RF-4b:** at `_kept`, `active_window()` is the focused window. **RF-4c:** a window switch activates the incoming
      front tab, or the input widget if a prompt is up there. **RF-5:** a click away, or ctrl+PageDown inside the
      prompt: the widget deactivates, the next tab is activated, the panel still up; `hide_panel {cancel}` closes it,
      `on_cancel` 8-9 ms later, no key lost. **RF-EN:** at Enter the widget deactivates, the tab is activated, then
      `on_done`. **RF-HP:** every hide route gives `on_cancel` within 25 ms, `active_panel()` None inside it (an output
      panel shown over the prompt: "output.*"). **RF-OV:** every widget pairs an activation with a deactivation; Goto
      Anything's preview of an OPEN tab fires nothing while `active_view()` and `active_sheet()` follow the row.
      **RF-SH:** a sheet click fires nothing; `active_view()` is None, `active_sheet()` the sheet. **RF-GEN:** a
      retired generation's prompt stays up: Enter says K-8, Escape is silent. **RF-LIN:** `looks_encrypted` misses a
      linearized encrypted PDF, so Open makes a tab and asks in place. **RF-G:** Open on an open document asked
      needlessly on a loaded tab, and dropped the password on a kept locked one (class 2, fixed by R7).
    - **Rev. 4's premises, rev. 5's definition of a tab:** **RF-DS:** inside `destroy_output_panel` the focused widget
      deactivates, then the tab is activated 4-7 ms later: no record goes stale. **RF-PO:** the palette's widget
      deactivates, the tab is activated, Reload's `run` comes, then the activation's tick before the run's; the Main
      menu's "Open PDF…" fires no focus event, with `active_panel() == "input"` in `run`. **RF-TR:** a side-bar single
      click is SEMI-transient (`is_transient()` False) and fires `on_activated`, so it is a tab; Goto Anything's
      preview of an unopened file is transient, gets `on_load` and fires no activation. **RF-FL:** at a switch between
      Sublime windows every widget deactivates, and the same one re-activates at the return. **RF-MO:** `open_file` and
      a side-bar click return the existing view with no `on_load`: an activation if another tab was in front, else
      nothing. Rev. 5 also put the withdraw on an activation's tick only, from tracing RF-FL.
  - **Residues of the design, class 3 (declared):** **X-PF-CYCLE** a flash while cycling, no key lost; **X-PF-SHEET** the
    prompt stays below a sheet until the next tab activation; **X-PF-APP** Alt+Tab to another application is unmeasured
    (a missed pair is cleared by the next tab activation); **X-PF-LAST** the asked tab closed with no other tab to take
    the front; **X-PF-RACE** the withdraw within ~10 ms of a foreign input panel replacing ours; **X-PF-MOVE** a dragged
    tab's prompt stays in the old window; **X-PF-WRONG** "Wrong password." is not repeated after a refused re-ask;
    **X-PF-GEN** an inert old prompt holds the gate until answered; **X-PF-APPEAR** a tab appearing between R7's look
    and `_open_pdf`; **X-PF-DECLINE-HP** a foreign `hide_panel` declines; **X-PF-NATIVE** a native open (File ▸ Open, a
    drop, a side-bar click) of a declined front tab runs no open route, so the decline stays until a switch or Reload;
    **X-PF-TWIN** two tabs of one PDF are separate tabs: declining one and switching to the other asks again;
    **X-PF-OTHER-WINDOW** with a prompt up in window B, an Open or forward search from window A may move B's inner focus
    out of the prompt (unmeasured; one click or Escape to recover, no data at risk);
    **X-PF-PALETTE-OPEN** PdfPane: Open from the palette with our prompt up: the palette's close activates the tab, so
    the focus ends in the tab, not the prompt -- "open below" is true, keys do not reach the prompt, and Escape declines
    (RFA-3, 3/3; a click back into the prompt is unmeasured);
    **X-PF-DISCOVER** `_ask` holds the slot before `V.with_backend`: if `discover_backend`'s thread fails to start, the
    slot stays "probing" (Reload joins it until the next generation).
  - **RF-A on the built tree (`pwfocus/rig/README.txt`, 288f0a2): items 1-9 pass.** Fixed from it: Open on the tab whose
    prompt is up and focused no longer moves the focus out of the prompt (RFA-1, row 237); a locked tab shows only
    PdfPane's own line, the renderer's raw "is encrypted and needs a password" no longer doubling it in the status bar
    (master's write, row 236). **RF-VK:** nothing raises on a live, closing or dead view; a dead one answers
    `sheet_id()` 0, `TextSheet(0)` and `window()` None, reads "widget" and writes no record (row 238). **Re-run on
    3f7339b (3 runs):** the Main menu's Open leaves the focus in the prompt and typed keys land there; on a locked tab
    the two status keys read `pdfpane` '' and `pdfpane_err` the owned line at 20 points per run; item 8 and items 4, 5,
    6, 9 unchanged. New: X-PF-PALETTE-OPEN.
  - **The C1-C3 review's fixes (`pwfocus/review/c1-c3.md`):** **F1** (class 1): `_answered` on a tab no longer locked
    at his Enter lets go of the slot (`_let_go`, X) -- the dead "shown" ask had turned every later `_front` into a
    join, so "PdfPane: Reload asks for it" was false; row 901 (the review's, ported; the first Reload after must ask).
    **F7:** a probe that never delivers (its thread does not start; `_verdict` itself raises) lets go too; row 235
    (a), (b). **F2:** the review's rows 902 (a withdraw's late cancel vs the re-ask, RF-5's order), 903 (E on a stuck
    tab), 907 (the `_CHECKING` join), 909 (A1-6 a on the in-place route) ported, and row 235 (c) shows the prompt over
    a build's output panel; its reverts rv1-rv4 and rv6 are red here. **F3:** row 232 (i) relabelled (two tabs);
    the same-tab case is row 908. **F4:** boot_probe `retired-cancel` witnesses G-7 again (e.pdf gone at the old
    prompt's Escape: a live cancel would write "not there right now"). **F5:** the build's `frozen.sh` exports the
    real 4213 loader, and a SKIPPED probe counts as a failure.
  - **The C4-C5 review's fixes (`pwfocus/review/c4-c5.md`):** F1: its rows 910 (the cancel declines only with no
    panel up), 912 (only a TAB clears a decline), 913 (the heal), 915 (F at the show), 916 (R7's hand-off order)
    ported; its reverts ra, ri, rk, rm, rj are red here. F2: `findui.view_kind` no longer swallows every exception;
    findui_probe's and boot_probe's fake views answer `sheet_id()` (findui_probe counts `view_kind`'s kinds, boot_probe
    row `pwfocus-kinds` checks them through 4213's loader); the savenet model's `focus_view` fires the activation, each
    window has its own input panel, and `hide_panel`'s cancel comes a tick later (RF-5) -- no row turned red but
    233 RF-4c, whose prompt now shows in its own window's panel (where it is checked). Row 901 now reaches
    `_answered`'s early return directly. **Residues, class 3 (declared):** F3 -- the forward search skips its
    `keep_focus` restore for a found tab with no Viewer in ANOTHER window too (whether `focus_view` there moves the
    keyboard is unmeasured); F4 -- `turn_to` on a loading tab says "loading X..." and drops the page (L's wording;
    master dropped it too); F5 -- the find commands' `note_active` clears findui's widget field without an
    activation (harmless: the gate refuses while find is up, and the withdraw runs only on an activation's tick).
- **The survivor waits for a read (2026-11-01, C0a; native opening's design v3.4 §2.10):** a view being read reads loading,
  dirty, read-only, size 0 (rig NO-HEX, 3/3), so `ours_by_content` passed it and an activation in that gap keyed it: a slow
  open with auto-open off, or the front tab at a restart, became a PdfPane tab with a false console line. `adopt_survivor` now
  returns on `is_loading()`, and its line says only "X is open in this tab now". Rig on the built tree: not keyed during the
  read or a reopen, no false line; with auto-open on the byte view closes when the new tab has loaded. An orphan's `_hand_on`
  adopts at its poll mid-read, on purpose: waiting would lose its marks.
- **A cancel while `wsl.exe` makes a print's folder** leaves an empty `pdfpane-print-*` in WSL's `/tmp` until WSL's next reboot: the
  marker never named it, so no sweep finds it. Empty, and at master too (review of C3; class 3).
- **Adopt in place (C1; native opening's design v3.6 §2.1, §2.2, §2.3; a candidate until the after-C1 jobs).** Notes:
  **A carried place, at the base too:** a read landing before a new generation's first good tick loses the carried place,
  since `_rewrite_buffer` takes `last_anchor`, None until then (class 3, the scroll position only; it needs a host stalled for
  about a second).
  **`to_sublime` on a marked, loaded tab** goes to `V._kept`, which closes a working Viewer and says "could not open": a belt, and
  never its road. `_open_failed` asks `may_close` first, and *Open as Text* (C4) has an empty cell there: its `run` refuses by the
  same judgement as its `is_visible`, and says why.
  **Residues, each declared:** **X-NO-FILE-PDF** (a `.pdf` with no file there, `subl new.pdf` or a deleted Open Recent entry, if
  Sublime gives `on_load` there, which the rig reads: adopted read-only, with the true line "X is not there right now"; at the
  base he could type into it). **X-LOCK-RELOAD** (Escape on a locked tab in front, then a plugin reload: asked again, §2.8; the
  decline does not cross a generation). **X-CLONE-WAIT** (a clone made during the wait, then a failed load: the heir takes the
  keys and is kept with its line, and `pdf_pane_declined` lands where nothing reads it; harmless, read and not run).
  **X-TEXT-DIRTY-CLONE** (keyed, dirty with no mark, plus a preview clone: *Open as Text* hands the keys to the clone, as a close
  does, so that preview keeps the pages; nothing is lost; his ask is not met). **X-TEXT-GONE** (a kept tab whose file is gone: *Open as
  Text* gives an empty named view; nothing is lost; read, not run).
  **A scratch view is not adoptable** (X-SCRATCH-TEXT's shape, closed: another plugin's scratch view named `.pdf` never reads dirty,
  whatever it holds; the entry opens a tab beside it).
  **X-SUBLIME-TEXTSAVE** (his decision on Q-E, 2026-11-03: no guard against Sublime's own behaviour. A save of Sublime's text
  view of a PDF rewrites it: with no edit, `verify.pdf` 116061 → 116056 B, all 425 CR bytes gone, mutool repairing it; the rig
  measured it with PdfPane not installed, so it is Sublime's for any binary it decodes as text. *Open as Text*, auto-open off, a
  failed load's view and a declined view are such views; README says not to save one). **X-PLUGIN-OPEN** (an open that has itself moved the keyboard out of a widget counts as on this tab: Sublime moves it to the new
  tab, so F reads no widget by the failure and the give back reopens: a typed key is in the byte view, dirty, the file unchanged,
  and a save of it rewrites the PDF as Sublime saves any binary it shows as text (X-SUBLIME-TEXTSAVE). Not plugin-only: the rig shows the keyboard leaving the panel with `open_file`
  from a plugin, `open_recent_file` and the real File ▸ Open Recent; a drop and `subl` were not driven).
  **X-STUCK-PALETTE** (the palette's *PdfPane: Open PDF* on a stuck tab says nothing; class 3). **X-NO-VIEW-FRONT** (`active_view()` is None with an image or HTML sheet in front, so the
  reopened view takes the keyboard; model). **X-OPEN-EXISTING** (`open_file` returning a view already open moves that tab to the
  failed tab's place, and `pdf_pane_declined` lands where nothing reads it; nothing lost; read, not run). **X-DECLINED-REBUILD** (a
  PDF that failed mid-write and was then rebuilt stays text until he closes it: the rewrite gives `on_reload`, as at the base,
  where the binary tab stayed).
- **An heir's pages are laid once (2026-11-03; rig "Master: orphan phantoms", attack v4 F1; a class 1 at master).** Phantoms
  belong to the buffer, not the view (rig "Phantoms across views", 3/3, PdfPane not installed): every view of a buffer shows every
  phantom added through any of them, `erase_phantoms(key)` is buffer-wide, and a PhantomSet removes only its own. A tab closed with
  no hook (Close Selected Tabs) with a Split View clone open left its Viewer's 140 phantoms in the buffer, its set bound to a view
  the API can no longer find, and the heir's Viewer added 140 more: the layout doubled (81241 → 161221) and a mark landed a page
  away. `Viewer.close()`, which every road to an heir passes first (15g's activation, the orphan's poll, a save's pre, a plugin
  reload's shutdown), now erases its key through a view of the buffer still open when its own view is gone; another Viewer of the
  buffer, if any, draws again. A live view's close is as before. savenet_probe's model holds phantoms per buffer now; rows
  241-246. Every earlier row under it: unchanged (one run showed row 195 red once, green 3/3 alone and at the base).
- **Clones, native (C6, 2026-11-04; native opening's design v4.0 §2.6; a candidate until NO-CLONE2).** A clone (Split View,
  New View into File) is master's unkeyed view of the same buffer and stays so: no Viewer, no phantoms of its own, no key, no
  scratch, no edit. It shows the tab's pages already, phantoms being the buffer's, and at most one live Viewer is attached per
  buffer (`attach` refuses a second). The tab's poll reads each clone's on-screen range (`clone_ranges`, the last read only):
  `wanted`, its priority by the nearest range (a page on screen in either view first, then below a viewport before above it),
  the batch, the budget's eviction and the stale sweep take them; `visible`, and so the status, stay the tab's. The poll also sets the
  clone's `context_menu` to `PdfPane Clone Context.sublime-menu` (highlight, note, remove, Copy, source), read with `get` --
  `has()` reads Preferences -- and written through `set_timeout`, the poll running on the async thread. Those commands, mark
  undo and redo and zoom resolve the tab per command (`_ReadsTheTab`: `run`, `is_visible`, `is_enabled` and `description`),
  never in `PdfPaneBase`, so Discard, Back and Contents do nothing from a clone. **A clone's layout is its own** (NO-CLONE2 (a),
  a class 1 on the first build: on rotated-and-large.pdf the clone's extent is 143 px over the tab's, line 1 the same, and a
  mark from the clone on page 230 landed ten lines low): Split View keeps word_wrap auto, so a page's line can take more rows
  there. So a press in a clone is mapped by the clone's own rows (`Viewer.from_clone`): the page is the clone's line whose row
  top is the last above the press (`text_to_layout`, a binary search), the place in it read from the next line's top, where the
  image ends in both views, put on the tab's `offsets` (the last page against each view's extent); a press on a title line
  taller than the tab's stays off the paper. A clone's range is read the same way (`Viewer.clone_range`). `_undo_instead` answers a clone whose tab is loaded: one history. `_zoom_instead` answers it too: one
  zoom for the buffer, and his text files left alone -- Sublime's own font-size change writes Preferences, every view's.
  *All text on this page* copies the clone's page, and its line shows in the clone too. **A press on a page acts in the view it
  landed in** (NO-CLONE2 on 78b53ff, F1 class 2, F2 class 3): a phantom's `subl:` command runs in the window's front view and the
  press names no view, but its window point lies inside exactly one view's viewport, the clicked one's (rig "Phantom click across
  views", PdfPane off, 6/6). So `pdf_pane_page_click` first asks every view on screen by its own `window_to_layout` (each group's
  selected sheets and its active view, since 2026-11-17: *Links in side by side and Split View*, below); in a
  clone of the tab it focuses the clone (as a click on text would) and reads the press by the clone's own rows, and a link moves
  the clone (`Viewer.clone_goto`, by its rows), the tab's place, back stack and status untouched. The on_navigate minihtml calls
  after the command does not focus again once the command has (it pulled the keyboard back to the tab after a link in a clone:
  NO-CLONE2 on b00ccb3, F5). With no view found, as before. Row 72. **Fixed at master by the way:** a link in a PDF tab with
  another file in front was not followed (the tab took the keyboard, the page stayed); now it is (NO-CLONE2 on b00ccb3, arm 4,
  3/3 each on ac5f190 and b00ccb3). A plain left click on a page's paper focuses no view, the clone included, as at master
  (NO-CLONE2 on b00ccb3, arm 2); the open item "Left-click focuses an unfocused pane" covers it. Split View copies none of PdfPane's view
  settings (measured: no `context_menu`, the scheme Mariana, the gutter on). Rows 61-72 of `native_probe.py`; its side-bar helper
  is `side_bar()` now, which had shadowed the model's `shown()`; its views lay rows by the tab's Layout, a clone's `taller` lines
  lower (row 71). In savenet_probe's model `has()` answers for his Preferences
  too, so row 163 reads the view's own layer; `twin()` (rows 39, 41, 157, 165b) plants its second Viewer past `attach`'s new
  check, its state UNREAL since R28. **Residues:** X-CLONE-WIDTH, -ZOOM, -FIND, -NAV, -STATUS,
  -MENU, -UNDO-LOAD, -WINDOW; -PREVIEW only if NO-CLONE2 (f) shows it. (-LINK is gone: a link moves the view clicked.) **X-CLONE-LOCKED** (a clone of a locked tab shows blank lines and offers nothing, and activating it asks
  for no password: the line is on the tab). **X-HEIR-REDRAW** (on *Nein* or *Ja* with a clone open, the old Viewer's close erases
  its pages from both views, so the clone shows placeholders until the heir's Viewer renders). The menu write replaces any
  other `context_menu` the clone holds, another package's or his own (rare, declared).
- **Every view a full view (C6b, 2026-11-05; design v4.3.1 §2.6a-c; branch `clones2`; NO-CLONE3 passed on f6499ec; fixes on 842b6c1).** His
  decision 2026-11-05: in a clone every PdfPane feature does what it does in the tab, acting on the view he is in; the buffer's
  things stay shared (the marks and their undo, saves, the pages, zoom and colours, the search's hits). **Places:** a `Place`
  per view inside the buffer's one Viewer holds that view's own state -- where it is, its pending restore, its selection park,
  its reflow anchors, its history, its status memo, its find wiring (`suffix_watcher`); the tab's is made at `__init__`, a
  clone's at the poll or a command's first ask, pruned once no window lists it, carried to the heir's Viewer at a hand-over
  (V7) and from the orphan at 15g's adoption (W4). `to_layout`/`from_layout` are the one road between a view's y and the
  Layout (the clone's own rows). A reflow, a reload and a rewrite keep every place's anchor (a zoom in a far clone keeps its
  page). **Call 40, a plain tab too:** Back and Forward hold (page, fraction), so after a zoom Back lands on the same content.
  **His keys, tab and clone:** Home the first page's top, End the last page's top (not the bottom), PgDn the next page's top,
  PgUp from a page's middle that page's top, from its top the page above's (Q-G); no back entry; space and the arrows keep
  their steps. Every binding reads `setting.pdf_pane_view`, written by `y_everywhere` alone (V5) on every view of a keyed
  buffer; `pdf_pane` keeps its meaning. **Commands:** `PdfPaneBase` reads the tab (`V.tab_of`, `V.viewer_of`) and acts on
  `viewer.place(self.view)`; the clone's menu is the tab's whole menu (`PdfPane Clone Context` is gone); Discard is the
  buffer's (call 34); ctrl+s in a clone is the tab's refusal or save, its read-back through the tab (V8); Extract text and
  Export PNG read the clone's page; Fit to width in a clone sets the buffer's zoom to the clone's room over the tab's,
  each its viewport less `horizontal_margin` (**X-CLONE-FIT**, batch1 F-3; was the bare width ratio); diagnostics say "run
  this in the PDF's own tab". **A page that fits a narrower clone is centred in it** (batch1 item 4, 2026-11-17; FINDING 1:
  the centring pad is one value for the buffer's one phantom set and stays the tab's, so NO-CLONE3 (m+) -- clone 463 px,
  tab 845 px, zoom 0.548, page 447 px, pad 199 -- showed the page 114 px into the clone with 348 of its 447 px in view, and
  RIG-4 cut it at 1660). `Place.fit_x(x)`: a page no wider than the view goes to `max(0, min(pad - (vw - width)/2, pad +
  width - vw + SIDE_SLACK))` -- centred, or, when centring needs more than Sublime's +17 of travel, the furthest x, the
  page whole 17 px from the right edge -- from PdfPane's own pad and width (never `layout_extent()`, which can still be
  the old width; 1 px short of the measured extent, so it errs inside); a wider page keeps his point (`h_anchor`). In the
  tab the pad is `int((vw - width)/2)` and it gives 0, as before (nav_probe pins the tab's x to master's numbers). It
  runs where PdfPane writes a view's x without his hand: `restore_anchor`'s sideways branch (every reflow), its owed
  branch (the stored x, so a fit in the wait lands centred), the load's placement of every view (`set_viewport_y` for a
  stored page past 1, and `Place.place_x`, x only and its y untouched, for page 1 or no stored page, which
  `set_viewport_y` never placed: a hot-exit restore of a fitted clone came back at x 0 with about 60 of 401 px in view,
  RIG-4 (3); both park while the view is not laid out -- noted, owed, the view untouched, design 3's rule -- and the
  landing writes them, review4 F-1) and `settle`'s owed landing (a PgDn parked in the wait). Sublime keeps the centred x through his wheel, PgDn, a click, a drag, a typed find, Enter,
  F3 and a Find All landing (RIG-4 (2)). Fit width in a clone then looks like the tab's: the page is the clone's width
  less the tab's margin, 14 px each side (row 78's zoom 0.4828 for 420 / 840). **Fit page in a clone** caps at
  `min(1.0, the clone's width fit)` (F-2): a narrower clone fits, a wider one never zooms past the tab's fit (attack 4-A:
  1.42 cut the tab). Rows: native_probe 92 (a)-(i'') (the design's "85": links-fix numbers 85-91), row 78, landing_probe
  L-F1..L-F4, nav_probe's tab pin. **Declared (class 3):** **X-CLONE-FIND-FLASH** (while a find types or re-searches in
  a fitted clone x 0 flashes for 12-54 ms, then comes back: master's rule 4, findui.py's x-0 park; never at Enter, F3 or
  a Find All landing); **X-CLONE-RESIZE** (a resize of the clone alone does not re-centre it: the poll refits on the
  TAB's width only, so no reflow runs; a per-clone clamp at the poll would close it, not built); **X-CLONE-REFLOW-X**
  (in a fitting clone his sideways wheel is undone at the next reflow, an invert or a tint change included; that travel
  is at most the margin plus 17 px; so is a sideways key of his during the layout wait in a fitting clone, undone at the
  landing by `settle`'s `fit_x`, inferred from the code); **X-CLONE-RESIZE-POINT** (master's arithmetic, seen in the
  model only: at a tab resize `keep_anchor` already reads the pad re-computed for the new width, so a clone whose page
  grows past the clone keeps a point off by about the pad's change -- tab 845 -> 900, a page 1 px wider than the clone,
  shown cut by 29 px; F-1 hides it while the page still fits; what re-pads before the refit is not traced);
  **X-CLONE-NOPLACE** (a clone with no Place yet, before its first poll, gets no
  F-1 at a reflow; its first placement at the load does). **Find per view:** the search and
  its hits are the buffer's; the decoys sit on `_SharedBuffer`, laid for one view (`owns_suffix(view)` at all six gates), the
  step and its reveal are the stepping place's, a repair relays for the view it took the line from, a splice reaches every
  place's wiring (W1) and runs through the owner's view (W3). **Dress and status (F-DRESS, F-STATUS):** `y_everywhere` puts
  VIEW_SETTINGS on every view of the buffer, the scheme goes on every clone; each view's status line names its own page, a
  line about the document (loading, an error, the find's count) goes to every view, a line about an act to its view.
  **pwfocus and Q-ACT:** a clone of a locked tab is locked: in front, it is asked the tab's password in its own window; Reload
  there asks; its activation repairs, restyles and heals a kept tab. **The pin** (`tests/test_clones_pin.py`, its scan
  `tests/clone_scan.py`, `tests/clone_inventory.txt`): every reader of a view's state is inventoried by (file, function, kind,
  what) with its class, and four shapes are forbidden outright (a Viewer reading its view's viewport, selection or status
  itself; a per-view field read on a Viewer but through a place; `for_view` outside the T, B and N rows; the Viewer's view
  aliased). Rows 61-63, 70-84 and 92 of `native_probe.py`, findui_probe's C6b section, nav_probe's call-40 check. **Residues:**
  X-CLONE-WIDTH, X-CLONE-FIT, X-CLONE-FWD (forward search lands in the tab), X-CLONE-FIND-INDEX (the current hit is the buffer's), X-FIND-TWO-WINDOWS;
  X-CLONE-KEYS-WAIT, taken: a kept tab's clone is blank and its keys do nothing, live and restored (NO-CLONE3 (b)); X-CLONE-UNDO-LOAD,
  X-CLONE-LOCKED, X-CLONE-WINDOW, X-HEIR-REDRAW stay. X-CLONE-FONT (a `font_size` he set on the clone alone, the
  titles reading the tab's line height) is retired by the fold (2026-11-20): no title reads the line height, and a
  view's `font_size` is the buffer's (the fold's rig, RF-2). X-CLONE-NAV, -MENU and -STATUS are gone, and X-CLONE-FIND-BUTTONS, which
  NO-CLONE3 (e) did not show: the panel's Find and Find Prev step a far clone. A plain left click on a page's paper still
  focuses no view (his open item, Q-F: later).
  **A far clone's jump at a save (NO-CLONE3, FINDING 2).** ctrl+s in a far clone could put it elsewhere: 9 of 120 saves at
  f6499ec (3 of 60 on 4213, 6 of 60 on 4215), 0 of 210 at 842b6c1 (90 on 4213, 120 on 4215), y 217285 after each and the same
  pixels in all 210 shots. Its road, read on the rig's 5 ms track: with the read-back's bytes in the buffer (5.37-5.40 MB,
  55955-57005 rows, the last page's row at 6066 or 363197, y still 217285) the async thread's poll reads the clone's rows, far
  from the Layout; `last_anchor` takes that page; the buffer goes back to 337 lines; only then the repair moves the clone,
  130-650 ms later, to where the read pointed (363198 lands there, 272562 on 272561; 440731 read past the end, then 363198,
  landed on the exact bottom, 363288, which is the clamp by inference). `Place.rows_laid`, asked after the read, keeps the last good
  reading while the rows are no pages: at 842b6c1 33 such reads still came and moved nothing, `rows_laid` False 260 times over 90
  saves, each with `buffer_is_ours` False, so the size question answered and the half-line question never had to, though it
  holds row 81's other window. Why this loop jumped at 9 of 120 against NO-CLONE3's 1 of 23 is not measured.
  **Input panels (the rig, 4215, 2026-11-06).** A panel opens with its caret at the end and nothing selected: a bare panel,
  Export's path, Print's range, Find's fallback prompt. So a typed character was added to a page number or a query.
  `V.select_panel_text` selects Go to page's number and the prompt's query, at an open and at ctrl+f; a mode key reopens the
  prompt keeping whatever stands there, a selection or a caret (rig on 0648453, 4215 and 4213, 3/3: "the" open, alt+r, x gives
  "x"; a typed "the", alt+r, x gives "thex"). A re-shown panel keeps its old caption, so `[regex]` and `[case]` are not seen. Export's path and Print's range stay as
  they are. A note keeps its caret at the end whatever the panel gives (the report of 2026-08-28).
  **Declared 2026-11-27 (class 3, one line each; the triage's 096 and 097, `~/.claude-scratch/pdfpane/triage-1127/newest.md`):**
  **X-PROMPT-MODE** on Find's fallback prompt (never seen in real use; the rig forced it with `findui.fall_back`) a
  mode key applies its mode, but the re-shown panel keeps its old caption, so the mode is not seen while the prompt
  stays up (the rig on master 0648453, 4215 and 4213, FINDING 1, `~/.claude-scratch/pdfpane/native-open/rig/README.txt`
  "Master 0648453: panels"). **X-CLONE-FAR-INDEX** with a FAILED index (an interop outage: the index goes through the
  mutool relay) the first search in a far clone jumped it to page 1 (NO-CLONE3 on f6499ec, the same README's
  observation (3); outages only, not re-checked since). **X-CLONE-THIRD** with three views, the one that is neither
  the tab nor the heir keeps its page but not its point at a hand-over, and loses its Back entries (the C6b review,
  `~/.claude-scratch/pdfpane/native-open/review/clones-b.md` §5, its row 103; `taken_place` still carries the heir's
  place alone). **X-CLONE-NOANCHOR** `self.last_anchor or anchor` (`Place.reader_anchor`): with no last anchor yet,
  a reading taken while the rows are no pages stands for one tick; it needs a clone made in the tick before a
  read-back (the same review §1, row 102).
- **K3, the save line has no poll writer.** `_save_pending`, the mirror's one writer, ends with
  `refresh_save_status`; so do `_loaded`, `_kept` and `_finish_hand_over` (since 15f `finish_hand_over`, inside
  the original's `on_pre_close`). The count is the keyed
  tab's, shown on every view of the buffer; at 0 the line goes; "noroom" goes at the next save that
  gets its decoy. A line whose status is not shown at `rebuild_views` is the last session's (statuses
  do not survive a restart, RC-K3) and goes; a shown one is this process's and stays (his C13 = B).
- **K4, a save that could not try the marks says so.** Outside a close, `_not_ready`'s reason sets
  the line and the save goes on (his QA), K0 keeping the tab dirty; inside a close it refuses, as
  before. *(Since v3.11 `_not_ready`'s reason refuses the save on every route, with the line.)*
- **The lines** (`savenet.status_line`, design §14.4): a cause is said in the past tense, as the
  last save attempt found it ("your 2 marks are not in thesis.pdf yet -- the last save attempt found
  it read-only; clear that, then save again"), so it stays true after the cause is gone; no line
  claims anything about dirtiness. With no loaded Viewer the remedy goes through Reload and keeps
  the cause's own step (E-8); the kept tab reads "this tab", an unkeyed clone of it "its other tab".
- **K6, rules 2a and 2b at a synchronous `on_load`** (native opening's, shipped here, Q5): a keyed
  view with no Viewer gets K0, and when it is not in `_tried` — a project's tab — an attach with
  `_open_failed` once discovery has answered. **R7 is fixed:** the project's tab shows its pages. A
  kept tab is never retried or closed by an `on_load`.
- **K7, a kept tab retries when he activates it** (his Q-ACT yes): `on_activated_async` asks
  `retry_wanted` — valid, keyed, no Viewer, in `_tried`, not in `_locked`, its file's
  `(mtime_ns, size)` changed since the last failure and complete by the poll's own `%%EOF` test
  (`complete_on_disk`, which `Viewer._complete_on_disk` now calls) — and hands the reopen to the UI
  thread, which asks again. No timer (D5). The file test (E-3) keeps a persistent failure from
  costing a probe per activation; `_locked` keeps Cancel's re-activation from asking again (RC-K9(c)).
- **The timer** compares the tab's name with what Sublime made of the decoy or `REFUSAL`, recorded
  right after the retarget (E-4), so a resolved link no longer leaves it stuck, and a tab moved
  elsewhere before the 5 s is left alone. *(Gone in v3.14 with the timer itself: the put-back runs at the
  buffer's last `on_post_save`, on its own save's record.)*

**Its tests.** `savenet_probe.py` rows 42–84 (44 in `print_probe.py`, 56 in `test_wiring.py`, 57 in
`test_savenet.py`, 77 in `loader_probe.py`; 51, 58, 61–63 and 82 dropped), in the honest model:
read-only is the buffer's and refuses an edit, an identical replace is no change, a restored or
project tab comes back read-only, one input panel per window. "[model]" marks a row whose Sublime
half is modelled — row 59 against RC-K7(c)'s measurement, whose Revert stays dirty. The case sets
of the design's attacks (`kcases`, `xcases`, `lcases`, `scope_cases`, `v36cases`, `a37built`) run
three times identical. Every row was revert-checked against the revert its design row names: 46
reverts, each failing what it guards (`~/.claude-scratch/pdfpane/save-net/build2/`). Three guards
are held twice in the model, and the evidence says so: a heir activated before `_finish_hand_over`
is also held by the UI thread's second `retry_wanted` (the hand-over's tick is queued first; since 15f
there is no tick, the heir attached inside the close); and
`_locked` matters only for a file that changed since the failure, an unchanged one being held by
the file test, so row 80's two `_locked` checks also run with the file rewritten in every round —
where a `_locked` cleared at Cancel fails, and one set after the prompt call still holds (the
panel comes a thread later). Rig checks B1–B5 are in VERIFY §10a.

**Declared, not settled here** (design §14.14): ✕ or a middle click then *Save* closes even a tab
K0 left dirty (RC-K7(b), B16); a renamed kept tab closes with its mark on `ctrl+w` *Save* (B3);
twins, the runs' `A-guard-later-save` and `L1`/`L3` flushing into `REFUSAL` among them (B6);
**Sublime's own "changed on disk" box at a hot-exit restart for every restored dirty PdfPane tab**
(F-BOX: RC-K8 found it Sublime's, at 71f10e4 too; accepted, B20 looks for a native way to spare a
PdfPane tab the question); when two locked tabs are restored, the later panel cancels the earlier,
and a no-mark tab whose panel was the earlier closes unasked; a transient failure on an unchanged
file waits for Reload (E-3's price). RC-K10 (whether a project's workspace keeps
`pdf_pane_pending` after its window was closed with Don't Save, so that rule 2a and
`_load_pending` would bring back marks he declined) is answered: the session and the workspace do
keep the list, written before the box, but the tab comes back clean and `judge_restored` drops
that list at the restart, so no declined mark comes back and none is written twice (the exit-close
rig's E8, 2026-11-23, 4215, 12 of 12 pairs, Don't Save and Save, plain and project;
`~/.claude-scratch/pdfpane/exitclose/rig/README.txt`).

**Tests.** `tools/harness/savenet_probe.py` runs rows 1–37 of the design against the real
`pdfpane.py`/`viewer.py`, real mutool writes and a model of 4213 built only from what was measured
(per-view save hooks, the close, window-close, exit and Save All chains, the retarget's re-read,
Default's two rename commands transcribed). Unmeasured shapes are "UNREAL option" rows (a timer in a
save's gap, a long flush, `on_post_save` withheld, Cancel after `on_pre_close`); once-per-buffer
hooks are shown and not counted, and show that row 30 (a clone's save, T5) rests on the measured
per-view hooks. Every row runs a control tab and the sentinel (row 33). Every row was revert-checked:
its own revert fails it (the build's evidence, `~/.claude-scratch/pdfpane/save-net/build/`). Two
guards are doubled, so no single revert reaches them: "missing" is asked by `ctrl+s` before
`why_unwritable` asks it again (row 27 fails only with both reverted), and a Save As to a new path
is kept from S2 by the old path still existing and by the identity both (row 31 fails only with
every test of `follow_rename` gone).
`tests/test_savenet.py` holds `savenet.py` (rows 34, 38), and `test_wiring.py` pins no modal
reachable from `on_pre_save` or `ctrl+s`, one delayed timer in the save code, and the three close
commands. *(Since v3.14 `test_wiring.py` pins no delayed timer at all, and no close commands, which
went with the close scope; `savenet_probe.py` runs rows 1–210.)*

**Residues of stage 1.** A retarget that raises leaves only the snapshot (never observed); the
put-back re-reads a big PDF (about 25 s at 283 MB); a refused buffer asked first stops a window close
or exit and the other tabs are not asked (nothing lost); outside the scope a failed flush leaves the
tab clean until the put-back's re-read, as before; the tab's ✕ and a middle click dispatch no
command, so T7 by them is today's loss, with S5's line in place of the modal. (In v3.14 their save
fails at the PDF itself, IX, or takes the T-child.)

**Stage 2, not built** (his decisions, with the design's B1–B19): Save As refusals and failures
(B1); `save_on_focus_lost` (B2); renames stage 1 cannot follow — a failed tab, a folder rename
(B3, a renamed kept tab among them); following in `poll()` and the caption before a save (B4);
kept failed loads (B5: a tab with marks is kept now, K2); one keyed
view per buffer (B6, twins); `V.owner` from print (B7); the dead hook refusal `_refuse_save` (B8); D8's
line when a rebuilt PDF keeps pending marks (B9); route suffixes on the line (B10, B11); the
window-close heir order (B12); the last timer (B13); the minors under B1, B2, B4 (B14);
`_close_binary` via the owner (B15); **the close routes with no measured command hook — ✕, middle
click, `close_file`, `close_all`, the tab menu — and the alternative scope** (B16); the clean
interval after an out-of-scope failed flush (B17); a stopped close's scope met by a hookless save
(B18); a load between the buffers of a multi-buffer close ending the scope early (B19); a native way
to spare a restored PdfPane tab Sublime's "changed on disk" box (B20). Stage 1 is equal to today or
better in every one of them.

## Where 2026-09-23 left it — READ THIS FIRST

**2026-11-27: marks are what the screen draws, and the file's locks refuse what they name** (branch
`hidden-marks`): an annotation hidden by its flags (Invisible, Hidden, NoView) or on a layer that paints nothing is
not a mark -- not read, not hoverable, not edited (a hidden review state falls under that rule; a drawn one is
still a mark until the reply feature); a Locked / ReadOnly / LockedContents mark is read
like any other and its refused rows are greyed with the reason. Replies are still read as marks: the **reply feature**
is open (his word 2026-11-26), with its own section. The section: *Which annotations are marks, and the locks the
file sets*.

**2026-11-24: F15's bar lines are short, and a failed clone's lists say why** (branch `wording`): a refusal of
another WSL distribution's PDF shows a short line on the bar (the file and both distributions, "-- see the
console") and its whole sentence on the console; a Find All list parked for a clone whose load fails or whose file is
missing freezes "could not be opened" / "went missing", never "was closed" while that tab is open. The sections:
*F15's refusals on the bar* and *A clone whose load fails freezes Find All's lists with the true cause (E10K)*.

**2026-11-23: a PDF of another WSL distribution is refused** (F15, branch `f15-min`): with a WSL tool, a
`\\wsl.localhost\X\...` document of another distribution than the default is refused before any run names it, with a
true sentence naming the ways out (a mount inside the default, or a Windows mutool, gated by rig row RW); the save
asks afresh, and a save-net line says it. The section: *A PDF of another WSL distribution is refused (F15)*.

**2026-11-21: tool paths keep the settings file's promise where it means something** (branch `toolpath`): on Windows a
`mutool_path` / `pdftoppm_path` / `synctex_path` inside WSL runs there; off Windows a Windows path is refused with a
true line; every refusal says what is true. The section: *Tool paths: a path inside WSL on Windows*.

**2026-11-21: the section drop after a rebuild, Part 1** (branch `section`): the outline is read in the geometry's
own mutool run and installed with the layout at the landing; a rebuild keeps the old outline through its read, so the
bar's § no longer leaves for ~9 s on pgfmanual. The section: *The section drop after a rebuild, Part 1*.

**2026-11-21: outlines of damaged PDFs (the section item's Part 2)** (branch `outline-trust`): the § is withheld where
the walk shows the outline is damaged (a cut, an unresolved internal destination, mutool's page-1 fallback out of
order) and the file's resolved destinations are shown everywhere else, read in page order through a derived index;
the panel's sentences are all true. The section: *Outlines of damaged PDFs (Part 2)*.

**2026-11-21: nav_probe's reopen flake was a product race** (branch `navfix`): a closed Viewer's late render delivery
wrote its page into the place store; `deliver` and `deliver_text` now drop it, and `remember_page`'s inverted front test is fixed
(4/40 -> 0/60 runs failing). The story: *And the probe that checked it made another probe flaky*, its 2026-11-21
paragraph.

**2026-11-17: a save another plugin points back at the PDF is said** (batch1 item 1, branch `batch1-warn`; his
decision: warn only, nothing written, protected or restored). The bar's `pdf_overwritten` line, the console's full
text, gone once the file is a complete PDF again: *The save net, stage 1*, "The write-nothing warning". **Measured on the
dev rig, RIG-1b (2026-11-18, b6a33e5, 4215 + 4213, ≥2 runs per arm; the find-all rig README, *Item 1 (b6a33e5)*):** the
warning sorts first on the bar (8/8); with a 56-character name its remedy ends at x ≈ 1195 of a 1920 px bar (it needs
≈ 1200 px); the console has the full text; a clone made after carries it; the key survives a PdfPane plugin reload and
goes within 3 s of a copy back, with the mtime kept or new (the tab reloads); after the 1-F Save As the bar reads the
warning, the page line, the save line, then C-6's line (past the edge at 1920 px); a mark at +1 s and +10 s after the
overwrite is refused with the new line and no box (master: "being read back -- mark again in a moment"); after the
rebuild Sublime's watcher reloads at +0.64-0.83 s and a mark at +2 s is made (one ~0.7 s after is refused with the
hold's true line when it beats the reload); none of Sublime's own save routes lands on the PDF (Save All, the close
prompt, a build's save_all, focus-lost; text and Hexadecimal tabs; the PDF stays 117,004 B with %%EOF); on
`\\wsl.localhost` the post sees the 69 B and warns; a Save As onto the unreadable `\\wsl.localhost\…\mnt\c` spelling
fails in Sublime ("Unable to save"), so `landed` None stays a belt. Seen, for his eye: the earlier "highlighted …
ctrl+s to keep it" line stays beside the warning ~6 s. Found on master and deferred: after a failed Save As the save
line says the copy was "found deleted or moved" though it never existed; a Hexadecimal tab reads "Western (Windows
1252)" after its save.

**2026-11-14: typing no longer says "In selection"** (branch `insel-fix`). The dev rig
measured on a39b3cb (2026-11-13, job fa-isel, 4213 and 4215, the record is
`~/.claude-scratch/pdfpane/find-all/rig/README.txt`, "In-selection line on a39b3cb"): with
In Selection OFF, a first letter lands in the prev set and any change that leaves two
characters or more lands in the parked current set — typed at any pace, after ctrl+a or
not, or pasted, a first-change paste included — and `decoys.decide` called that an
anomaly, so the bar said *"the search stayed inside the selection; if In selection is
on, that is why"* 2 to 4 times on every query of two letters or more: a lying line,
class 1. Sublime's start for it is a point it moves through our rewrite of the suffix by
diffing the text (step 0 item 19), which nothing models. **The fix models the fact, not
the start:** a typed landing in the current set is find-as-you-type's own, decoded as a
re-search with the options kept, no anomaly, `predicted` None and `typed_park` True
(`decoys._typed_in_park`); `landed()` keeps it out of rule 1 exactly as before. The line
stays for a press's landing there (Find, Find Prev, a toggle, In Selection on), and is
never said for a keystroke, the option on or off: the search a keystroke makes is
PdfPane's coalesced one, which no selection constrains. **Declared (class 3):** a Find or
Find Prev button or a toggle pressed within 0.18 s of a keystroke says nothing either,
since its landing reads as the keystroke's; rare, and nothing false is said. The
harness's FakeFind now types from the park after a typed landing; its old model never
landed in the current set, which kept the lie green. The rig re-ran the arms on the fix
(fa-isel2, 2026-11-14): 0 lines in every typing and paste arm, master 2 to 4; the line's
true case could not be produced live, since with In Selection on Sublime landed nowhere
(*"Unable to find … in selection"*). Open: the rig's box in VERIFY §8c.

**2026-11-12: Copy ▸ Image is built** (branch `copy-image-2`; design
`~/.claude-scratch/pdfpane/copy-image/design-v4.1.md` on `design-v4.md`). Right-click a
picture, *Copy ▸ Image*: the picture as stored, its clip and transparency kept. Windows
writes the clipboard itself, a PNG first and a bitmap on white (his answer to QN); macOS
runs `osascript`, a PNG and a TIFF with the transparency; Linux runs xclip or wl-copy in
a session of its own, never stopped, a PNG only (`image/png`). Not hidden anywhere: macOS and Linux are offered and called untested (his
decision of 2026-11-12). The open items:
- **The scan stops at the edge out of reads-open** (batch1 item 3, S-1; review3's F2, his "yes" 2026-11-17).
  `_enter` (`was_open and not reads_open`: `writing`, `changed`, `gone`, `reloading`) and `_pause` (reads were open)
  call `_reads_closed()`: `with text_cond: _preempt_scan(any_kind=True)`. A running scan job is killed instead of
  reading a file being written, only for `_book_scan` to throw its answer away; its pages go back unscanned (the file
  moved, or a cancel), neither FAILED nor said, and are scanned at the edge back into `claimed`. Only the scan: an
  index chunk and renders in flight run to their end. `claimed -> claimed` (our own save's re-claim) is no edge.
  `text_cond` is an RLock, so `_book_scan`'s own `_pause` (text_cond held, its runner already gone) is a no-op; no
  caller holds `self.cond` (order text_cond -> cond). Rows: picture_scan_probe 4.36 (a)-(h) (4.35 was taken, by
  review 2's scenario G), with review3's `Held`; (h) records every `_reads_closed` and whether `cond` or `text_cond`
  was held. (h) runs quiet (review round 2: under load a render's deliver saw the move first and closed reads before
  the job booked): renders stubbed off for the arm (`_next_batch` -> []), the move only once none is in flight and the
  index is complete; 10 of 10 green under a parallel probe loop, both lock-arm reverts red. F3: disk_probe's
  `Counting` counts `pictures` (in `KINDS`), and row D1s holds the second scan job of
  verify.pdf (70 pages, two chunks) across `replaced` -> `changed`: no scan call after it; red under the gate bypass,
  green under it without the KINDS entry (the plain entry alone was measured blind: the scan had finished before
  D1's change).
- **His ship-time tests, Copy ▸ Image on macOS and Linux:**
  - **M9:** a cloud Mac with Sublime ≥ 4213, one paste test;
  - **M10:** native Linux, X11 and Wayland, one paste test each. With them: does rc 0
    come only after the tool holds the selection; is `plugin_host` a child subreaper;
    does an image copied through XWayland (xclip) paste as `image/png` into a native
    Wayland app (GNOME and Plasma); does wl-copy's popup, where it is used, leave
    PdfPane's on-focus logic alone. Never under WSLg, which hands the clipboard to
    Windows.
  - A tested platform's README word goes from "untested so far" to "tested" when its
    VERIFY box is ticked (test_wiring pins the two together).
- **Pending him:** which tool runs when both `DISPLAY` and `WAYLAND_DISPLAY` are set.
  Built as xclip first (`clipboard.LINUX_ORDER`, one line), the coordinator's
  recommendation: Sublime prefers XWayland, and wl-copy's popup costs focus.
- **The dev rig's jobs, run on a417901 (2026-11-12, builds 4215 and 4213; the record is
  `~/.claude-scratch/pdfpane/copy-image/rig/README.txt`, "Copy Image jobs on a417901"):**
  - J2: PNG, then CF_DIB, then Windows' own CF_BITMAP and CF_DIBV5, no text; the opaque
    picture exact, the SMask one within premultiplied rounding (≤ 4 in colour, alpha 1
    low at the faintest), so design 6.1's "bit-exact" holds for opaque pictures only; the
    data outlives the window and the worker; no hang after a text copy.
  - J4: a ctrl+c on text during a 24 Mpx copy says "the clipboard changed while
    copying" and the text stays, 8 of 8.
  - J5: no window of any program and no flash during a copy, 10 of 10.
  - J6: 1.6 Mpx in 0.8–0.95 s, 24 Mpx in 8.1–9.2 s, +150 MB plug-in host memory at
    24 Mpx, given back; scrolling unaffected; a ~0.5 s typing stall as a 24 Mpx image
    reaches the clipboard, reproduced without PdfPane's code (not ours). On pgfmanual
    (708d22f, rig README "J6 on pgfmanual (708d22f)", verdict A): its own pictures
    (0.13 Mpx; it has none larger) copy in 0.7–0.87 s, plugin host +0.5–2.8 MB; a
    1.6 Mpx picture on a labelled stand-in (pgfmanual + big16's page) in 1.25–1.5 s,
    +10.5–13.9 MB; no typing or scroll stall over ~100 ms on 4215 (4213: time, memory and
    heartbeats only).
  - J7: 24 Mpx through WSL `/tmp` by `\\wsl.localhost` is ~1 s faster than over 9p
    (6.4–6.9 s against 7.9–8.5 s), neither under 3 s: the built 9p path stays, the
    choice his.
  - J8: Image where the gate says, 28 of 28, the far clone included; after a recompile
    ~0.8 s after the page's paint, 2–3.5 s far into a 338-page document (his Q5 answer
    "Hide", as kept by design §10.5).
  - J9b: right after a ctrl+c elsewhere, WSLg running: copied 20 of 20, no busy line.
  - J2b (2026-11-13, on the rig with his go): pasted onto a blue canvas in Paint, ours and
    Paint's own copy agree within 1 level on all 256 pixels; RichEdit, WinForms and WPF read
    both the same. Snipping Tool and Win+V not tried.

**2026-10-25: a Split View clone its tab left behind no longer saves over the PDF — 923 tests, 27 probes**
(`27d7abd`, an interim patch of the save net's I1 guarantee, design §14.23.17.19 part I). **Measured on master
`7356f85`** (save-net rig, *CLOSE-SELECTED*, 3 runs per arm): master never keys a clone, and after ANY close of the
original (plain ctrl+w, or Close Selected Tabs clean or with a mark, *Ja* or *Nein*) a save of the surviving clone
(ctrl+s, which is Sublime's own there, or Save All) wrote its page lines over the PDF: 138 bytes of CRLF newlines,
3/3 on every arm. Close Selected Tabs fires no close hook at all, so its closed tab's Viewer outlives it. **The fix:**
`on_pre_save` of a view with no key asks whether its buffer is PdfPane's all the same: an OPEN keyed view of it (open
means listed in a window's `views(include_transient=True)`, never `is_valid()`, which 4213 answers True after a
close), a Viewer whose view is closed, or its content (read-only, page lines or the PDF's own bytes, saving to a
`.pdf` in any case, a missing one included, or a file with `%PDF` in its first 1024 bytes). With an open keyed view
it acts for that view; otherwise the save is diverted to a decoy BEFORE the snapshot, so a PDF over `RESCUE_LIMIT` or
one that is gone is diverted too, and the status line says the tab is a leftover view. With no room for a decoy (a
full temp folder) the save is pointed at a file under a folder that cannot exist, under the package's own path, so
Sublime's write fails ("Unable to save") and nothing reaches the PDF; the name comes back at the post, which a refused
save gets on every measured route (the five-second timer covers one without). Declared: under `save_on_focus_lost`,
such a refusal followed by a close was measured on the save net's rig to bring "has been deleted, save anyway?" and
then Save As dialogs; here it also needs a full temp folder, and the alternative is losing the PDF. A raise in the recognition diverts a save named after a PDF and lets any other go on. The belt
first compares the file with its snapshot (an untouched PDF with a BOM before `%PDF` was rewritten and called
"undone"), then master's own five-byte head test: a search for "%pdf" further in, tried in the first round, read page
lines holding the find panel's host line for a search of `%PDF` as a PDF and left them over it (the review's F1).
`save_probe.py` section 5 models one buffer under several views; 28 of its 79 checks fail on `7356f85`, and each part
of the fix, reverted alone, fails one of them (`orphan_of` by a clone whose read-only flag another package cleared).
**Declared limits:** no
adoption (I2): the clone is not made a PdfPane tab, and a closed original's unsaved marks are not saved through it,
only the PDF is kept. A Save As from such a clone is diverted too: nothing is written, and the clone keeps the new
name. What the clone shows after the put-back reads the PDF into it (no Viewer repairs it; auto-open may replace it,
§14.23.17.19 C) is unmeasured on master. The keyed tab's own holes in the list below (File ▸ Save over
`RESCUE_LIMIT`, after a delete, after a rename) are untouched: its body still diverts only after a snapshot, and a
rename still reads as a Save As. A false diversion, contrived: a read-only buffer holding a single non-blank line,
saved to a name ending `.pdf`, reads as page lines and is not written (it says "leftover view"). Not run on the rig
yet; the refusal path's "Unable to save" is the save net's rig measurement, not master's. Evidence: `~/.claude-scratch/pdfpane/master-i1/evidence/`.

**Merged into the save net (branch `save-net-314`), whose 15g supersedes this patch:** there the clone is adopted -- keyed, its Viewer attached, a closed original's marks kept -- at its first event, at the orphan's poll or at its save's own pre, and the same three routes recognise the buffer; the belt keeps this patch's rule (the snapshot, then the head) with one condition more -- a header counts in a file larger than any write of the buffer, so another program's new version of a junk-prefixed PDF is not overwritten -- and so does 15e's alias check. The leftover-view line is not said there: the clone is a PdfPane tab by then. `save_probe.py` section 5 modelled this patch's own `_diverted` path; on that branch its arms run in `savenet_probe.py` rows 216–219, and the section is a pointer.

**2026-10-24: the save net v3.14 is built — 1092 tests, 28 probes** (branch `save-net-314`, a clone of `7356f85`, not
merged; reviewed FIX FIRST at `b2f2dea`, its rounds 1 and 2 fixed below, and the rig acceptance's findings built as
steps 15a–15d, 15f and 15g, and on his word of 2026-10-25 step 15e and step 14, W1, with 14b; for the rest of the dev rig's acceptance,
VERIFY §10b). The design is `~/.claude-scratch/pdfpane/save-net/design.md`
§14.23 through §14.23.17.18, the brief `save-net/build314/BRIEF.md`, the build's record `save-net/build314/REPORT.md`;
`savenet_probe.py` gained rows 141–219, and every new check fails under its named revert (`build314/reverts.txt`).
What a save of a PDF tab does now:
- **A save that cannot write the marks fails at the PDF itself** (IX), as a read-only text file's does: PdfPane holds
  the file against writes (`savenet.hold`, checked by a `DELETE` open, P16) and Sublime's write fails there — U,
  or W then U on a read-only PDF. Elsewhere (missing, a hold that does not check, not Windows, a view saving
  atomically) the T-child as before. A focus-lost close then asks S only, and Escape ends it: F1's cascade of Save
  As dialogs is gone natively (P14). Overwrite on W clears the attribute and writes nothing (R29, 9/9), and the line
  then says *thesis.pdf is writable now -- save again to write your marks* (D-6, his decision).
- **Every view of a PDF tab saves in place** (Y, Windows only): `atomic_save: false` in each view's own layer, since
  false on one view of two still replaced the file (R5 (iii)), and IX runs only when every view carries it.
- **One record per buffer of its open saves** (G′): the keyed view's pre does the work, a clone's counts and does
  nothing (R28: a restored clone has no key), a raise anywhere ends in a refusal (G4), no timers at all, and
  `on_pre_close` touches no open save (every measured close comes after the post, R1, R31 (b)).
- **ctrl+s is synchronous** again, its read-back re-issued after the command; marks are held from a save's first hook
  until its read lands (X), and that read ends where its bytes are taken out (VI′, against what PdfPane last wrote).
- **Save As** writes its copy before Sublime writes the target, then judges the target by what it holds
  (`savenet.only_page_lines`: nothing but what a write of the page lines could leave, in any encoding — R36, R37 47
  runs); every save first clears the find panel's host line, so that is n − 1 newlines (R41 36/36: an edit inside
  `on_pre_save` is what Sublime writes). A target holding anything else is left alone, with a true line; a Save As
  onto the PDF itself under another spelling (hard link, 8.3, subst, mapped, `\\localhost\c$`) is refused (D-12,
  his decision; `same_identity`, R34).
- **The own name without `normcase`** (`savenet.names_the_pdf`): a fold gate the same on every OS, then the filesystem
  by exact names, so a case-only rename on POSIX folders is a save and a different `Thesis.pdf` in a case-sensitive
  one is a Save As; a rename restored without a save is followed at attach (R38's finding, `pdf_pane_identity`).
- **One mutool run per flush, a mark named by its object number** (H1, H2 CONFIRMED 3/3): the script validates the
  whole record and the base, orphans what no longer fits instead of applying it elsewhere, and books what the saved
  file says; Python hides an op the file no longer fits at a re-read and only the flush orphans it. A note's commit
  re-finds its mark by identity and gives his typed text back on every refusal (his decision).
- **Two console lines of every plain save over marks now say what is true** (R38 logged them): *"… is snapshotted for
  this save (N bytes) and will be put back if the save lands on it"* replaces *"a save reached this tab and the refusal
  did not take it"*, a false alarm since every save comes there; and the read-back's rebuild says *"Sublime read … back
  after its save -- rebuilding it"*, while any other repair keeps *"is not one line per page any more"*. The divert's
  line is unchanged. After attach follows a rename, the caption follows too, as a save's does.
- **The review's round 1** (`save-net/review314/REVIEW.md`): a note panel's commit applies M3's whole-record rule to
  the record it opened on, so a number another program gave to another mark is "gone", never written into (F1, rows
  203, 197 (d)); the flush's spec is a literal of its script, so a note with an emoji is edited and removed (F2, row
  204; a JS join of the surrogate halves crashed mutool, MEASURED); a Save As target's cause is never said of the PDF
  (F3, row 205); four rules pinned (F4: rows 149, 169, 187, A30's fresh open); a dangling-symlink Save As target keeps
  the link (F5, row 206); M7 pairs by (page, number) (F6 (a), row 207); open note panels are the buffer's (F6 (b),
  row 208); `pdf_pane_identity` as strings, its write never failing an open (row 209); docs and whole-line pins (F9).
- **Its round 2:** the spec is one string literal JSON.parse reads, which lifts F2's object literal's cap of 505 marks
  per flush (N1, 1,000 additions and removals in one run); a Save As target is kept by its path (N2, row 205 (c)); the
  print names the changes its flush could not fit (F8 4, print_probe T7c); a rectless addition is left out and said
  (F8 7, row 210). And not in the design, from 12b's amend: **an annotation read carries a generation
  (`_annots_gen`), and a read overtaken by a later one is dropped**, so a slow read landing after a flush's own read
  cannot hide what the flush booked (row 196).
- **The rig acceptance's fixes** (design §14.23.17.19; `v314rig/README.txt`, ACCEPTANCE b2f2dea):
  - **15a:** a read-back ends only over the file its read began on. R16 (a) MEASURED a replace 37 ms into a save's
    read-back, the read-back ending at its landing, a mark 50 ms later, and "changed on disk" 2 s on (3 of 9). Now
    `read_back` records the PDF's identity before its revert, and a changed identity at the landing issues the read
    again and keeps the hold (row 211; premise R44, the re-run).
  - **15b:** another program's handle that already denies writes (R43, MEASURED 3/3: the probe answers 32 for a
    writer sharing reading only or nothing, and for a reader sharing reading only, Acrobat's kind; it opens for a
    writer sharing writes and a reader sharing all). Where PdfPane's own hold cannot be had and the probe answers 32,
    the refusal names the PDF with no hold, within `RESCUE_LIMIT`: U, the sha unchanged, 0 D and 0 A in 30 s where
    R19 counted 12 A (row 213). **Declined in SUB+** (F1-ii, his decision 2026-10-30): a snapshot taken under such
    a writer can be torn and was written back under "back as it was" (RA-3 (ii)), and an off inside the save let
    the write land (X-AA, r10x). That shape is now the T-child; row 213 is inverted. **And one belt** (F1-iii, B46):
    `_finish` and 15e's `_alias_landed` put a snapshot back only through `put_back` -- one
    `savenet.hold_for_append` (read and write, sharing reading, never creating a file), which on Windows, against
    Windows programs, cannot be had while another one has the PDF open for writing (off Windows it is a plain open
    for update, and Linux-side writers pass it on a WSL share, RX-3) -- and its line is true per outcome: "back as it
    was before the save" only on a LOCAL FIXED volume (`savenet.on_local_fixed_volume`, an allow-list read from the
    held handle's final path: `GetDriveTypeW` is `DRIVE_FIXED`; any UNC, `\\?\UNC\`, `//`, mapped drive or WSL
    share is not), for a complete snapshot (`%%EOF` in its last 2 KB) and a size afterwards equal to the snapshot's;
    else "was not a PDF after the save; PdfPane put back the N bytes … check the file"; gone (2), denied (5: nothing
    put back), another program's open handle (32) and a write failing midway (not in full) each said as they are
    (row 220).
  - **(C), commit 1 (design `savenet-c/design.md` C-8 to C-10, 2026-10-31): the belt is out of every plain save.**
    The pre reads back each of its retargets before the flush, by the existing name rules, which RS-C1 measured as
    exact (255/255): after the divert the tab must name a decoy (`names_a_decoy`), or the save is refused there (IX
    where PdfPane's hold holds, else the T-child) with "Sublime did not move this save to its temp file -- it was
    refused; save again"; after a refusal's retarget it must name REFUSAL (`names_the_refusal`) or, for IX, the PDF
    (the own-name rule), with ONE re-refusal and then "could not confirm where Sublime will write this save -- it may
    not be refused; check <pdf> after it". A save reaching a keyed tab under a name nothing recognises is refused at
    the T-child (C-9). No plain save snapshots, so nothing is put back after one, and row 220 goes; 15e's Save As
    half keeps its snapshot until commit 2. **X-API (C-10), declared:** a write whose destination Sublime fixed
    before the pre, or that does not follow a retarget the name shows, is seen by no check, and nothing is said
    (rows 218 (c) and (f)). Row 221 checks each retarget's mismatch. Since 2026-11-17 its measured route (a later
    listener pointing the tab back at the PDF) is said, though nothing is put back: *the write-nothing warning*,
    below.
  - **(C), commit 2 (C-1 to C-3, 2026-10-31): every Save As is native.** A Save As onto the PDF under any spelling
    ("same", "unknown" or "different") is the landed Save As: the copy (the PDF as read at the pre plus his marks)
    finished at the pre, Sublime's write, the copy over it at the post -- so the PDF ends annotated. D-12's refusal,
    15e's snapshot, `gap.alias`, `_alias_landed`, `put_back`, `RESCUE_LIMIT` and `savenet.untouched` /
    `on_local_fixed_volume` are gone. **C-2:** `identity_answer(target, pdf)` is asked once at the post, for every
    target, before any unlink (a target Sublime created reads "different"), and drives only the lines: "<pdf> is
    unchanged" for "different" alone; `existed` (the pre's `os.path.exists`) still governs the unlink (row 222).
    Rows 189 and 214 (a), (b) inverted.
  - **(C), commit 3 (C-4, C-5, C-6, C-11, 2026-10-31): the copy-over and its lines.** **C-5:** the copy goes over
    Sublime's write by one byte copy through W1's open (`savenet.copy_over`: `hold_for_append`, sharing READ,
    OPEN_EXISTING; RS-C0 measured it taken 160/160, so N6's fallback is not built); any `OSError` writes nothing more
    -- unless the target already holds the copy's bytes (C-46). The landed test's lower bound: 0 B over several pages
    is not page lines (a writer's truncate reads the same), unless the tab is loaded as Hexadecimal (R37); any byte is
    above it (F9's prefix of a failed write). With no Viewer at the post, the copy goes over a proven "different"
    target only (the mirror keeps the marks); any other target keeps and names the copy with C-7's line. **C-4:**
    `gap.went_over`, set in the statement after the byte copy; `on_post_save`'s finally is the one decider -- the copy
    is deleted only once it went over, otherwise kept and named, by its outcome's line or by the finally's own "did
    not finish -- may hold the tab's page lines" (N4). **X-COPY-LEAK, declared:** a kept copy is never deleted by
    PdfPane (one PDF-sized file in TEMP per Save As whose copy did not go over). **C-6:** every Save As outcome sets
    the tab's `pdfpane_saveas` key (and the console and the status message), replaced at the tab's next save's finish
    -- all but its pointer to a kept copy, which stays ("your annotated PDF from the last Save As is still kept in
    <copy>") until the file is gone (N5; the review's F-A, `_save_as_carry`); the copy clause only while the copy is
    on disk; "<pdf> is unchanged" for "different" alone; after `went_over`, a
    raise in the bookkeeping says "your annotated PDF was written to <target>; PdfPane could not finish updating the
    tab" -- and, for a target that may be the PDF itself, drops the marks the copy holds from the pending list, so no
    later save writes them twice (N3). **C-11:** `index_state` "absent" after `went_over` (not over a build in
    flight). Rows 175 (the bound), 223 (each `OSError` path, the booking raise on "different" and "same", the no-Viewer
    arms, the finally's default, the key, the index); row 153's F9 arms unchanged.
  - **(C), commit 4 (C-7, 2026-10-31): every unload keeps and names its Save As copies.** The unload asks no
    identity to decide: a "save as" record dying with its generation leaves its copy in TEMP (nothing deletes it) and
    writes `pdf_pane_saveas_copy` = [process, generation, copy, target] on every view of the buffer, beside the mark
    (`V.rest_save_as_copy`); in `_HANDED`, so a clone heir takes it; read only while its process and generation are
    the mark's (`V.save_as_copy`); erased with the mark. S-6's line for such a tab is the one true line -- "a Save As
    of v.pdf was interrupted; your annotated PDF is in <copy>. Close this tab without saving, copy that file over
    <target>, then reopen it" -- naming v.pdf's own path for a target proven "same" (`identity_answer` asked once at
    the unload, for the wording only). S-8's Save As line is amended: Sublime writes the page lines to the target he
    named, **which can be the PDF under another spelling** (C-1); that window is X-SA-GAP. Row 224 (a reload in the
    gap onto different, unknown and same; the clone heir; an older generation's note not read).
  - **(C), the review's fix (F-A, F-B, 2026-10-31).** F-A: above, C-6's pointer to a kept copy outlives the next
    save while the file is there (row 225, the review's rv 9001). F-B: where the copy did not go over and the target
    is not proven "different" (`_copy_not_over`, and `_save_as_left`'s "empty" and "something other" lines), the
    target may be the PDF itself, holding what Sublime wrote, so the line is C-7's, naming the PDF's own path:
    "<pdf> now holds what the Save As left; your annotated PDF is in <copy>. Close this tab without saving, copy that
    file over <pdf>, then reopen it" -- "may now hold" for "unknown" -- in `_copy_not_over` only (row 226, the
    review's rv 9002; row 222 (g)). **F-C (the narrow review):** `_save_as_left`'s "empty" and "something other" lines
    describe a target that is NOT what the Save As wrote (rv 9003: another program's newer build written in place in
    the gap), so they keep their true description and, for a non-"different" target, add only the pointer: "<pdf>
    holds something other than what the Save As wrote -- PdfPane left it as it is; your annotated PDF from before the
    Save As is in <copy>" (and "<pdf> is empty -- PdfPane did not put the copy over it; ..."), no overwrite step
    (rows 227, 226 (b)). The kept-copy pointer is in `_HANDED`, so a clone heir carries it (row 225 (b)).
  - **(C), the gates' sitting 1 folded in (RS-C3, RS-C4, RS-C6, 2026-10-31): one rule, C-6's "what the target holds
    is read, never guessed".** F-B's line was chosen by identity, and was false where Sublime's write failed on a
    read-only "same" alias (RS-C6, 6/6: the PDF untouched) and where latexmk truncated the PDF at the post (RS-C3, 3/3:
    following it would put the older copy over the new build). Now, in `_copy_not_over` and `_save_as_left` alike, a
    non-"different" target's line is chosen by `savenet.holds_now`: **page lines** -- "<pdf> now holds the tab's page
    lines from this Save As; your annotated PDF is in <copy>. Close this tab without saving, copy that file over
    <pdf>, then reopen it"; **part of the copy** (a copy-over that stopped part way) -- the same advice; **a PDF**
    (a %PDF head; with %%EOF in its tail it is taken for a whole PDF first, since the untouched PDF is a prefix of
    PdfPane's incremental copy) -- "<pdf> still holds a PDF -- PdfPane did not write it; your annotated PDF from this
    Save As is in <copy>"; **empty** / **something else** -- "... -- PdfPane left it as it is; ..."; "may" for
    "unknown". **RS-C4, by construction:** after a failed copy-over that leaves the PDF holding the page lines Sublime
    wrote, no read-back is issued (its read of page lines would never end one, so K0 never came and the tab read
    clean over a pending mark, 3/3); K0 runs at once. Rows 228 (read-only, 0 B, part way), 226 (K0), 227, 222 (g).
  - **(C), F-D and F-E (the narrow review; his rule of 2026-10-31: a message never infers one file's state from the
    other's).** On a failed or left Save As onto a target that is not "different", the target AND the PDF are each
    read by their own path (`savenet.holds_now`) and each named with what it holds -- once for "same", one file:
    "<target> holds the tab's page lines; <pdf> still holds your PDF -- PdfPane did not write it; your annotated PDF
    from this Save As is in <copy>". "Untouched" is exact: the file equals the copy's first `pre_size` bytes (the
    PDF's size as the copy began, from PdfPane's own copy) at exactly that size; any other strict prefix of the copy
    is "part of the copy" -- also past a multi-revision PDF's %%EOF (F-E); "a PDF" only after. The advice to copy
    the annotated PDF over the PDF, and K0's skipped read-back, only when the PDF itself holds what this Save As left
    (the advice: page lines or part of the copy; the skipped read-back: page lines). Otherwise the read-back runs:
    F-D's "unknown" different target (every `\\wsl.localhost` file) no longer advises overwriting an intact PDF,
    nor brings a C box. The reads happen only on failure (pinned by the tree: exactly one `_what_it_holds` call in
    `_finish_save_as`, inside `if not landed:`, and one in `_copy_not_over`, inside its failure branch -- R-1). Rows
    229 (rv 9004; two revisions cut past an %%EOF), `test_holds_now_by_the_pre_size` (holds_demo). **R-2, declared:**
    a copy-over cut exactly at `pre_size` leaves the PDF's own bytes, and is reported "still holds your PDF -- PdfPane
    did not write it": the bytes are his PDF's as they were; only "did not write" is not literal.
  - **(C), the rig's final re-check folded in (2026-10-31).** The "could not read <target> to check the Save As"
    branch (RS-C2's 9p arm) now reads the PDF by its own path too, for a target that is not "different", and says
    what it holds, with the advice only for page lines or part of the copy: "alias could not be read; v.pdf still
    holds your PDF -- PdfPane did not write it; ..." (row 230 (a)). Two spellings with one leaf giving the same
    clause say it once (class 3; row 230 (b)). The failure-only pin admits the unreadable branch's call by the tree.
  - **(C)'s declared residues.** **X-SA-GAP** (his decision 2026-10-31, in his terms): "If Sublime reloads PdfPane,
    or crashes, in the instant between writing a Save As and PdfPane putting your annotated PDF over it, the file you
    chose holds the tab's page lines instead; if that file was your PDF under another name, your PDF holds them.
    Nothing is lost: PdfPane's copy holds your PDF with all your marks. After a reload the tab tells you where that
    copy is. Close the tab without saving, copy the file over, then reopen it. That manual step is the whole cost.
    After a crash nothing can tell you, and the copy is in your TEMP folder as `pdfpane-saveas-….pdf`." A class-1
    window, accepted because it is recoverable and named. **X-COPY-LEAK** (C-4), **X-API** (C-10), **X-WSLW** (C-5:
    a Linux writer on `\\wsl.localhost` passes either open). Class 3, declared by his severity rule (last review,
    `savenet-c/review/ff/`): **X-LEAF** — two spellings of one PDF with the same leaf and different verdicts read as
    "v.pdf could not be read; v.pdf still holds your PDF" (each clause true); **X-UNREAD-PDF** — when the PDF's own
    read raises too, the line says only "could not be read", with no hint that it may hold page lines;
    **X-LEFT-CLEAN** — a Save As whose target reads as unreadable but whose write landed leaves the tab clean with a
    mark pending (`_save_as_left` always reads back; the copy is kept and named); **X-ALIAS-VIEW** — after a Save As
    onto an alias spelling a forward search opens a second Viewer; the failure-only pin admits any `except OSError`
    handler in `_finish_save_as` (a test weakness; row 230 (a) catches the case it misses).
  - **The write-nothing warning** (batch1 item 1, built 2026-11-17; design `~/.claude-scratch/pdfpane/batch1/design.md`
    §1, attacks `attack.md` 'Item 1' and `attack2.md`). **X-API has a measured route** (the dev rig, 4/4 on 4215 and
    4213, `find-all/rig/README.txt` 'Batch 1 rig questions' RIG-1 and 'Batch 1 RIG-4' 1-F): a listener registered
    after PdfPane's points the tab back at the PDF in its own `on_pre_save`, after the divert; Sublime writes 69 B of
    `\n` over the PDF (the mark just flushed goes with the document), the post enters and leaves on the PDF's name,
    the decoy holds 0 B, and nothing was said. In a Save As the same listener points the tab back at the original:
    it becomes 69 B, the target is never created, and C-6 spoke only of the target. **His decision, 2026-11-17: warn
    only** -- "no restore and no write-protection. Some reviewer will surely bring the edge case up that Sublime
    crashes before making it writable again, so you end up with a readonly file. Also, while writing this, it would
    need a mechanism for checking whether it has been write protected before us". PdfPane writes, protects and
    restores nothing; it notices and says so.
    - **D-1, the capture:** one site, `_capture` in `on_pre_save` after `_pre_save` and its `_fail_closed`, for a
      record that names the document (`gap.is_document`, set where `gap.pdf` becomes the document: the plain save's
      path and `_save_as_copy`'s ours; never C-9's or `_refuse_unrecognised`'s foreign name). It keeps `gap.text`
      (the buffer's text, what Sublime writes; the Save As reads it there too, so `save_as` no longer carries the text
      or the Hexadecimal flag), `gap.hexed`, and `gap.before`: `file_state` of the document -- `save_as[1]` for a Save
      As, `gap.pdf` otherwise, a refused Save As included -- read AFTER the flush. `gap.flushed` is the flush's count.
      `gap.before` only while the buffer is PAGE LINES (review1 F1, class 1): the keyed view's Viewer has a layout and
      `buffer_was_written()` (the buffer is what its `write_buffer` last wrote: the page count, the host line while one
      is laid). Measured before the gate: a read-back's bytes standing in the buffer -- the PDF's own -- written back
      onto the PDF by the later listener, byte for byte, passed `only_page_lines` (its ink is 4 per non-whitespace
      character) and the bar said "was overwritten with this tab's page text". Not `read_back_in_flight`: after an
      overwrite the put-back's read-back over page text never ends (RS-C4) while the buffer is page lines, so a later
      overwrite would go unsaid.
    - **D-2, the detector:** `_check_overwritten` at the record's last post, after `_read_cause_again`, all in its
      own try (a raise is one console line, "could not check X after the save (...)"; `relay_host`, `u_owed_at_post`
      and `post_refused` still run). It fires when the file changed since the capture (`gap.before` None makes no
      claim), holds only what Sublime's write of `gap.text` could put there (`only_page_lines`, unchanged), and is
      not 0 B unless the tab is Hexadecimal. A Save As keeps `gap.landed` from `_finish_save_as`'s read (True, False,
      or None when the read raised): True is C-6's alone, False takes the Save As words, None the cause-neutral ones
      ("by this Save As or another plugin's save"). A line already up is not said again (review1, class 3): it lives
      only while the file is not a complete PDF, so it is still true, and with a listener armed for every save each
      later save rewrites the page text and would say it again without the first one's lost annotation changes; the
      console prints each overwrite's full text. Not `identity_answer == "different"`: the measured target is
      never created and reads "unknown", as every 9p file does. No `complete_on_disk` belt (whitespace cannot spell
      `%%EOF`; it could only add misses).
    - **D-3, the line:** its own key `pdf_overwritten`, which sorts before every `pdfpane*` key, on every view of the
      buffer (`V.say_overwritten`), and copied to a clone's place when it is made (`Viewer.place`). The bar is short
      (what happened, the probable cause, the remedy: at most 180 characters for thesis.pdf), the console has the full
      text; "annotation changes", because the count includes removals and note edits; the 0-B words keep "if no build
      is writing it".
    - **D-4, when it goes:** when the file is a complete PDF again, `complete_on_disk` read then -- at the poll's
      `decide` after its gate (any verdict, CLAIMED included; its own read, never the tick's `complete`, which a
      tick crossing the flush's `_claim` assumed), and at every successful read (`_loaded`, `_reloaded`); never at a
      render delivery, never at `close`.
    - **A refused mark says it** (his decision, 2026-11-18, "as recommended", after the rig's 'F2 box (9fcf537)' run;
      `find-all/rig/README.txt`). After the overwrite the put-back's read-back over page text holds every mark with
      "is being read back -- mark again in a moment" (review1 F2). The design to end that hold (`design-f2.md`, R-F2:
      no read-back over a file holding only PdfPane's lines; R-F3: PdfPane: Reload restarts one) was built on branch
      `f2-wip` (9fcf537) and is DROPPED, unlanded: the rig refuted its premise that the hold outlives a rebuild and
      found it bought nothing. 36/36 runs, 4215 = 4213: no "changed on disk" box at +1, +3 or +10 s or after the
      rebuild on any pin (the model's box, from its `changed_check` counting only a read state as matching, does not
      happen); a REBUILD ends the hold silently (Sublime's watcher reloads the clean buffer -- only on_modified fires
      -- and PdfPane's lines come back), after which a mark works; and on f2-wip the mark was still refused, by the
      disk check's "no %%EOF … a build may still be writing it", so F2's only gain was wording. Built instead: while the
      tab carries `pdf_overwritten`, a refused mark says "PdfPane: thesis.pdf was overwritten -- a mark needs the PDF
      back (rebuild it or restore a backup)" (`V.overwritten_mark_line`, on `tab_of`), in place of the read-back's
      line (`say_reading_back`) and of the disk check's line in any state (`disk_allows(mark=True)`, which also skips
      the CHANGED dialog whose Reload cannot help page text; `read_refused(mark=True)`; `kept_read`'s "nothing was
      highlighted"). Once the line clears the usual refusals return. The routes (a sweep of every mark change): the
      hold's -- Highlight this word (tab or clone), Undo mark, Redo mark, Drop pending, Add a note, its commit
      (Enter in the panel), Remove, the highlight's late answer (`_highlight_done`); the disk check's -- Highlight's
      `disk_allows`, `highlight_at`'s `read_refused`, the one-shot's `kept_read`. **The line is read true first**
      (review1 R2-1, class 1 by the letter: up to one poll after a rebuild the line was false and hid the CHANGED
      dialog): a refused mark reads `complete_on_disk` of the tab's PDF while the key is set (`V.overwritten_gone`,
      shared with `Viewer._overwritten_gone`), and a complete file loses the warning there, so the usual refusal or
      dialog speaks. **After the 1-F Save As** the line ends "; your annotated copy is kept (see the console)", as
      the bar's does (`V.KEPT_COPY_SAID`, one phrase for both; R2-2). Rows: savenet_probe 249 (a)-(f) ((d) the
      reviewer's (r1): a failed Reload, then the PDF rebuilt before the poll -- the warning gone, the CHANGED dialog;
      (e) its (r4), the rig's order: the hold re-issued before the poll -- the hold's own line; (f) the Save As
      shape), each of its nine reverts red. **Declared (class 3), X-MARK-RACE (R2-3):** with no hold in flight (its
      race: the hold ended while the file is still page text), only Highlight checks the disk, so Add a note opens
      its panel and Undo queues the removal of a mark lost with the file, both without the line; nothing is lost, and
      the next save cannot write into page text and refuses.
    - Rows: savenet_probe 247 (a)-(w) (the design's "223" was taken), the model gaining RIG-1's later listener
      (`later_listener`: `OTHER`'s on_pre_save retargets once, or again per save), and (x) (review1 F1: a read-back's
      bytes written back, no line; red without the page-lines gate). Each revert of the design's table turns its arm
      red but three, which could not: (b)'s "gap.flushed not kept" turns (a) red, and (b) is pinned by the bracket said
      whatever the count; (c)'s "gap.text taken after relay_host" stays green (a host line in the text only widens
      `ink`), and (c) is pinned by an exact-bytes test instead; (p)'s one-page 0-B notes.txt arm stays green under
      "is_document ignored" (the change test and the 0-B gate carry it), and (p) is pinned by a 70-page arm whose
      notes.txt the listener writes. (e) also arms the listener for every save: the bar keeps the first line. 218 (c) and (f) keep "nothing put back" and assert
      nothing about the warning. The rig's half: VERIFY §10, RIG-1b.
    - **Declared (class 3, his severity rule):** **X-API-0B** -- a one-page plain tab's 0-B overwrite stays silent: it
      reads like a build's truncate. **X-API-READBACK** -- an X-API save during a read-back writes the decoded bytes
      back: not page text at the pre, so no check (review1 F1's gate) -- nor for a tab with no loaded Viewer at the
      pre (a kept tab, a clone adopted there). **X-API-NOPOST** -- a write with no PdfPane
      post (PdfPane disabled, a crash) is missed. **X-API-UNREADABLE** -- a check refused by another program's handle
      says only a console line. **X-API-NOBEFORE** -- with no state at the pre (the file missing, or a stat error)
      there is no check: PdfPane makes no claim about a file that did not exist or could not be read.
      **X-API-SLOWCOPY** -- a slow copy of an incrementally saved PDF can be caught with an earlier revision's `%%EOF`
      at its end: the line goes early and the tab reloads that revision, then again as the copy grows; true as past
      tense. **X-API-STALESTAT** -- a redirector (9p, SMB) serving a cached stat at the post would hide the change;
      `only_page_lines` misses on the same stale size, so the change test adds no new miss (RIG-1b (h)).
  - **A Save As's failure line names the truth about its file** (batch2 item 1, built 2026-11-18; design
    `~/.claude-scratch/pdfpane/batch2/design.md` §1; class 1, a lying message). RIG-4 1-F and RIG-1b (b): copy.pdf
    was never created, yet the save line said "found it deleted or moved". **1-a:** `_target_cause(gap)` --
    `why_unwritable(target)`, with "missing" turned into a new reason **"not left"** when the target did not exist at
    the pre (`save_as[3]`) -- is what `_save_as_left` and `_copy_not_over` say (Sublime never made it, or PdfPane
    removed what Sublime made after its copy-over failed): "your 1 mark is not in copy.pdf yet -- the Save As left no
    file there; Save As again" (with no loaded Viewer "PdfPane: Reload[ in its other tab], then Save As again"). A
    target that existed and is gone keeps "deleted or moved", which is true. **1-b:** `_refuse` names our PDF for the
    causes about it, `OUR_CAUSES` = "changed", "missing", "not open", "loading" (was "changed" only): "copy.pdf has
    not finished loading" read as the target's. **The coordinator's call, same class:** a Save As whose TEMP copy
    failed (`write_copy` raising) said "found copy.pdf unwritable" although copy.pdf was never touched; it is now the
    reason **"copy failed"**: "… PdfPane could not make its copy for the Save As (see the console); Save As again".
    Both new reasons are in `savenet.REASONS` and `status_line`. Row 205 (c)'s Save As into a folder that does not
    exist now keeps "not left" (it pinned "missing", the old lying reason). Rows: savenet_probe 250 (a)-(h); test_savenet's
    table and `test_a_save_as_cause_says_nothing_was_found_there`. Each revert is red; the one that cannot redden a
    probe arm is "not left" dropped from `REASONS` alone (nothing reads `REASONS` at run time), which the unit table
    pins.
    - **Rig (dev rig, 2026-11-18; the find-all rig README, *Batch 2 (825510c)*):** RIG-4 1-F reads "the Save As left
      no file there; Save As again", 4/4 (master said "deleted or moved").
  - **Every Save As save line true of the file it names, its remedy a Save As** (batch2 1c, built 2026-11-18;
    design §1c, from `~/.claude-scratch/pdfpane/batch2/review.md` B2-1 and B2-2; no attack, the designer's and the
    coordinator's call). Both are **class 1, lying lines about a named file:** **B2-1** -- `_save_as_left` derived its
    line from `why_unwritable(target)`, so every target PdfPane chose to leave alone (holding something else, empty,
    cut short with no Viewer, unreadable) read "the last save attempt found it unwritable", while C-6 beside it said
    "PdfPane left it as it is"; after a copy that WENT OVER a "different" target with no Viewer, the line said the
    marks were "not in target.pdf", which held them; `_booking_failed` said "found orig.pdf unwritable" for
    PdfPane's own bookkeeping. **B2-2** -- a line naming a target ended "save again", but a save writes our PDF:
    measured (the review's 252 (h)), followed, the mark went into thesis.pdf, the target got none, and the line
    vanished -- the bar's last word implied the target had it. **1c-1:** each outcome passes its own reason to
    `_save_as_left` (one fact, one place): "unreadable" (the OSError branch); not landed, the target's own cause
    (`_target_cause(gap, nothing="left")`: missing -- "not left", or "deleted or moved"; held, read-only, denied --
    what stopped Sublime's write, review3 C-1, class 2: the common Windows case, a PDF open in Acrobat or Reader;
    "left" only when it finds nothing, empty included); "left" for C-5's no-Viewer line; and
    after a copy that went over with no Viewer our PDF's "not open" (`ours_named`; nothing said of the target);
    `_booking_failed` says our PDF's "booking"; `_copy_not_over` keeps its found cause. **1c-2:** `status_line`'s
    `target` (set by `set_save_status` when the line is kept `at` another file than the PDF, the refresh too):
    every target line's remedy is a Save As (`savenet.TARGET_REMEDIES`; "missing" of a target: "Save As again"
    without "when it is back"); ours's lines unchanged. `SAVE_AS_SAID` holds the Save As's own words; `REASONS`
    gains "left", "unreadable", "booking". Rows: savenet_probe 253 (a)-(l) (the reviewer's plants; (f) a reader's
    lock taken at the post, `_copy_not_over`'s "held"; (k)/(l) review3's plant 254, a target held or read-only
    BEFORE the Save As: its found cause, red with "left" always); row 250 (c) now expects "Save As again"; test_savenet's TARGET table and
    `test_a_target_line_ends_with_save_as_again` (the ours lines never say "Save As again": "booking" names the Save
    As in its cause, not its remedy). Each revert red. Found, not this item's: row 223 (f)/(g)'s no-Viewer Save As
    draws the model's "changed on disk" box at aef3490 too, hidden by that row's last-case sentinel; 253 (c)/(d)
    clear it with that note.
    - **Rig (dev rig, 2026-11-18; *Batch 2 (825510c)*):** E read "left it as it is" (since batch 4's Q-1 the words
      come from a read of each file, confirmed in *Batch 4 (58d873d)*); B, the target held before, read "left" --
      root cause D-1, fixed in batch 3 (d), now "open in another program". Also seen there, each with its own
      outcome: C2's Overwrite (batch 3 (c), Option S), (6)(c)'s no-Viewer box (batch 3 (e), declared), (6)(d)'s hard
      link (batch 3 (f)).
  - **Batch 3 (b), (c) Option S, (f)** (built 2026-11-18; design `~/.claude-scratch/pdfpane/batch3/design.md`;
    no attack, the designer's call; (a) and (d) are not in this round).
    - **(b) B-1, a status value is one line, PdfPane's sentence first** (class 1). Rig F: a kept heir's `pdfpane` key
      held mutool's raw multi-line stderr; the bar ends a value at its first newline, so it showed only "warning:
      trying to repair broken xref" and hid every key after it, `pdfpane_err`'s "could not open" included.
      `declined.reason(error)` gives " (<text>)" for one line of at most 100 characters, else " -- see the
      console"; the full text always goes to the console. A failed load with an `on_error` handler (both `start()`
      callers pass one) erases the `pdfpane` key, and the handler writes the tab's line; the else-branch says
      "could not open x" + reason. The writers B1-B13 format through it: the load, a render ("could not draw
      page(s) ..."), a reload with the claim unchanged ("could not read x again"), the disk line ("changed on disk
      and could not be read -- see the console; PdfPane: Reload tries again"), the index, page and copy text,
      Copy > Image, SyncTeX, Extract text, Open externally, printing's COULD_NOT_START / COULD_NOT_PREPARE, the Save
      As lines with an OSError, a link the browser could not open, a bad regex. Rows: savenet_probe 255 (b1) rig F's
      heir, (b2) a two-line render error, (b3) a one-line one, and (b4) a model check like row 71's -- no status
      value and no status message holds a newline across every row run; row 236's "raw line beside its own" now
      pins the erase; test_declined pins `reason()`; copy_image_probe 8.9, matches_probe Y2/Y3/R11 and
      synctex_probe follow the new form. Noted: a line of PdfPane's own longer than 100 characters goes to the
      console too -- SyncTeX's "<path> lives inside WSL; a distro name is needed ..." now reads "SyncTeX failed --
      see the console" on the bar (synctex_probe's WSL arm), as the rule says. Reverts red: B1's raw say ((b1), (b4)), B2 raw ((b2), (b3),
      (b4)), the text always dropped ((b3)).
    - **(f) F-1, where the kept copy is the only remedy, the save line says it** (class 1, a remedy that cannot
      work). Rig (6)(d): a Save As onto a hard link of the PDF, the Viewer dropped, wrote the page text through it;
      the visible save line said "PdfPane: Reload, then Save As again", which cannot bring nd.pdf back, while C-7's
      true instruction sat past the window's edge. The new reason **"copy kept"** (no count): "nd.pdf holds this
      tab's page text -- your annotated PDF is in <copy>: close this tab without saving, copy that file over
      nd.pdf, then reopen it", naming the file the copy goes over (C-7's: ours for "same", the target for
      "unknown") and what it holds (`savenet.KEPT_HOLDS`); the record keeps the copy and the holds for the
      refresh (`save_kept`). Its sites: C-5's no-Viewer branch, and wherever `_what_it_holds` finds ours holding
      the page lines or part of the copy (the unreadable target, the not-landed alias, `_copy_not_over`). Rows:
      savenet_probe 256 (f1) the rig's shape, (f2) the copy-over failing, (f3) the copy over (no line), (f4) the
      unreadable alias; 253 (d) now expects it. Reverts red for (f1), (f2), (f4).
    - **(c) Option S, the last Save As's target in the next save's line** (class 2, touching his binding rule
      "nothing written to the PDF outside his own save"; H, honouring Overwrite, is his call after RIG-C). Rig C2: a
      Save As onto a read-only target fails, PdfPane's post puts the tab back on c2.pdf, Sublime's W box comes after
      the post, and its Overwrite starts a new save of the tab -- now c2.pdf -- so the marks go into c2.pdf and
      ro2.pdf stays; once the save line cleared nothing said ro2.pdf was not written. The pre reads the last Save
      As's target line (`_note_left_target`, before the flush clears it); the finish's carry, when this plain save
      wrote the marks, says "the last Save As did not write ro2.pdf (read-only) -- this save wrote your marks into
      c2.pdf; to put them in ro2.pdf, clear that, then Save As again" (`savenet.last_save_as_line`; the kept copy's
      pointer appended), true whatever started the save. Rows: savenet_probe 257 (c1) the model's W and Overwrite,
      (c2) a ctrl+s an hour later, (c3) a Save As that landed (no target fact). Reverts: the plain carry red ((c1),
      (c2)); (c3)'s, the fact said without a left target, red as built, GREEN since S-1 -- an empty target is never
      "different", so S-1's identity check masks it; (c3) still pins the outcome. **S-1 (the review's
      class 1, `batch3/review.md`):** after a refused Save As onto a hard link of the PDF and a save, the mark was
      in the target -- it IS the PDF -- yet the line said "did not write alias.pdf". The carry asks
      `identity_answer(target, pdf)` (`_another_file`): the target fact only for "different"; nothing of the
      target for "same", and nothing for "unknown" (9p; my call: no hedge, the save line named it already). Rows:
      savenet_probe 260 (same), (unknown); red without the check.
    - **S-2 (the review's class 2): PdfPane's own sentences pass whole.** B-1's 100-character cap dropped PdfPane's
      own one-line sentences and their remedy (the review's 258 (u): a UNC load's "map it to a drive letter, or copy
      the PDF somewhere local"; (w): SyncTeX's "<path> lives inside WSL; a distro name is needed ..."). The newline
      rule holds for every value; only a tool's text is capped. `renderer.Said` marks PdfPane's own raised
      sentences (those two; others can join by raising it), `declined.said_text` keeps the mark through `str()`,
      `reason()` passes a marked one-line text whole, and a kept tab's line (and `_open_failed`'s message) carries
      it in place of "see the console; PdfPane: Reload tries again", whose remedy cannot help there. Rows:
      savenet_probe 261 (u), (w); synctex_probe's WSL arm pins the reason on the bar again; test_declined.
    - **Declared (class 3):** B1 erases the `pdfpane` key for a short tool text too (the tab's own line names the
      failure and points at the console; the short text is not on the bar). A "copy kept" line's refresh does not
      re-check that the TEMP copy still exists (it names it until the next save's outcome). After ignoring a stuck
      tab's "restart Sublime" line and closing and reopening the PDF, the next save says "open in another program"
      about PdfPane's own leaked hold until a restart (the attack's per-process record of leaked holds is not
      built). `_rests_held` asks `holds()`, which is true for ANY program's hold, so a stuck tab whose PDF Acrobat
      holds credits the hold to "that save" (restart is then still harmless, and the other program's hold shows at
      the next save).
    - **(a) A-1, a new load start ends the old Viewer's disk line** (class 1; rig F/G; the attack found it sound).
      `Viewer._end_old_lines` -- 2-a's site, one helper for both -- also erases `pdfpane_disk` and
      `pdf_pane_disk_changed` on every view of the buffer, a clone with no place included, with no stuck
      exception; the carried start (a plugin reload) keeps its declined lines. Rows: savenet_probe 258 (a1) the old
      line then a heir's Reload, (a2) "no longer on disk" then the file back (Q-ACT), the other clone without a
      place, (a3) the carried start, a clone without a place keeping its line, (a4) a Viewer's own Reload (scope
      pin), (a5) the new load failing. Reverts: no A-1 ((a1), (a2), (a5)) and A-1 on the live places only ((a1),
      (a2)) red; the design's (a3) revert (A-1 before `_start_carried`) stays GREEN in the model -- the carried
      `_enter` says the line again on every place, and the carry gives the clone its place -- so (a3) pins the
      outcome. Declared (class 3, the attack's): a heir loaded mid-build says `_kept`'s "could not open"
      (existing); a GONE file deleted again in the ms between `attach`'s isfile and the read.
    - **(d) D-1, `why_unwritable` asks Windows the way `holds` does** (class 1; the rig confirmed H-d, 'Batch 3 rig
      questions (825510c)': in the plugin host `open(p, 'r+b')` raises PermissionError errno 13, winerror None, for
      a held file and a read-only one alike; `_winapi.CreateFile(p, GENERIC_READ|GENERIC_WRITE, 1|2|4, 0,
      OPEN_EXISTING, 0, 0)` gives 32 held vs 5 read-only; `_winapi` has no FILE_SHARE_* constants). On Windows, or
      with `create` injected, the probe is that CreateFile, released at once; elsewhere the built-in open, which
      claims nothing. The old unit stub (an opener raising with a winerror) and the model's opener (SharingViolation,
      winerror 32) were stubs copied from the signature, not the behaviour: false passes; both are honest now, the
      model's `why_unwritable` asks the fake `_winapi`. **The attack's class 1 (the coordinator's call):** a
      plugin reload inside a held refusal's gap leaves the dying generation's IX hold until Sublime exits (S-3,
      K-2); S-6's no-mark advice "close this tab and open the PDF again" led to a save saying "open in another
      program" about PdfPane's own handle -- a stuck tab resting at a PDF that still `holds()` now says "restart
      Sublime: that save still holds x until then" whatever the mark count. Rows: savenet_probe 259 (d4) a held
      PDF's plain save, (d5) the cause read after PdfPane's own hold ("writable now"), (s) the stuck tab; 253 (k)
      and row 19 now on CreateFile; test_savenet's d1 (the probe asked) and d2 (the honest FileIO stub claims
      nothing). Reverts red: the opener-based probe (253 (f), (k), 259 (d4), 5 unit tests), the cause read before
      the release ((d5)), the mark count deciding ((s)). Declared (class 3, the attack's): a W1 handle whose close
      failed reads "held" about PdfPane; an alias Save As under a `_protect` hold reads "held"; after a Save As onto
      a held file Sublime's own box names the PDF (its composition after the put-back).
    - **Rig, (b), (c) S and (f) (dev rig, 2026-11-18/19; the find-all rig README, *Batch 3 rig questions (825510c)* and
      *Batch 3 (c51fdca)*):** (b) "could not open k.pdf -- see the console; PdfPane: Reload tries again", whole;
      mutool's text in the console only, 4/4. (c) S: "the last Save As did not write ro2.pdf (read-only) -- this save
      wrote your marks into c2.pdf; ...", 4/4. RIG-C: the Overwrite retry's `on_pre_save` runs inside the one save
      command, its stack equal to the first pre's, unlike his ctrl+s (PdfPane's own key command); neither file's
      read-only attribute is cleared and no U box follows -- for TWO files (ro2.pdf and c2.pdf). On a hard link (S-1)
      Overwrite DID clear it, and Sublime's "Unable to save ... used by another process" followed: PdfPane's own IX hold
      (confirmed in *Batch 4 (58d873d)*, (S1b) below). So H stays his decision: the retry is told apart only as "inside
      the Save As's own command". (f) the "copy kept" instruction shows whole; the second line was cut -> batch 5 (2), dropped.
    - **Rig, (a), (d), S-1 and S-2 (dev rig, 2026-11-19; *Batch 3 (c51fdca)*, *Batch 4 (58d873d)*):** (a) only
      "loading x.pdf..." during F's and G's loads, 4/4. (d) B reads "found it open in another program; close it
      there, then Save As again", 4/4. The leaked hold (ST2): CreateFile RW/share-all fails with 32 at +0, +7 and
      +12 s and after the tab is closed -- it lives until Sublime exits (X-Z, declared); the stuck tab says "restart
      Sublime to save its 1 mark(s) ...". S-1: no line about the link; the U box's "other process" is PdfPane's own
      IX hold, taken by the retry's pre and released by its post before Sublime shows the box. S-2: the faked
      no-distro sentence is whole on the bar. **Declared, unreachable by the rig:** S-2's real no-distro arm (the
      rig's WSL always answers the distro ask; the state needs a broken or missing distro, a change to his WSL) and
      its UNC arm (`\\server\share` with the WSL backend: no share here).
  - **Batch 4** (built 2026-11-19; design `~/.claude-scratch/pdfpane/batch4/design.md`; no attack, the designer's
    and the coordinator's calls).
    - **(Q) Q-1, a Save As line says what a file holds only from a read of it** (class 1). "X holds something other
      than the tab's pages" was said of whole PDFs never opened (`only_page_lines` fails one on its stat alone) --
      the rig's held.pdf (FileShare None), ro.pdf, rw.pdf -- and `_copy_not_over` read a refused read as "an
      incomplete file". Every existing not-landed target now takes its line from `_what_it_holds`, each file read by
      its own path (his rule of 2026-10-31), for every answer; a "different" target byte-equal to ours is "holds a
      PDF that PdfPane did not write", never "still holds your PDF"; a refused read is "could not be read -- do not
      rely on it". The save line is unchanged. Rows: savenet_probe 262 (q1) held.pdf's reads refused, (q2) a
      read-only byte copy, (q3) page text and a writer's bytes (the pin), (q4) the copy-over failing with the read
      refused; test_wiring pins the old sentence gone from core; rows 153, 173, 175 and 177 and the row-176 oracle
      follow. Row 177 now bounds each read and the total, holds_now's own reads of the target (its compare, its
      5-byte head) counted beside only_page_lines' (review follow-up): 5 bytes of the 300 MB target, at most
      3 x (cap + 1) + 5 of the cap one; red with holds_now reading the whole target. Reverts red for (q1), (q2),
      (q4).
      - **Declared, class 3 (review follow-up):** an "unknown" target (no file ID to compare, e.g. over 9p) whose
        bytes equal the PDF's at the pre reads "still holds your PDF -- PdfPane did not write it": likely true (the
        PDF under another spelling, which the answer could not prove), not proven -- it may be a byte copy. Only
        "different" proves another file, and only it says "holds a PDF that PdfPane did not write".
    - **(S1b), Overwrite after a Save As onto a hard link of a read-only PDF: as designed.** The retry is a plain
      save of the PDF the post put the tab back on; its flush fails (read-only) and it is refused under IX's hold,
      so Sublime's write after it clears the attribute meets PdfPane's own handle -- U's "used by another process"
      names the plugin host, as R32 measured for a plain save. Every line true; nothing lost. Pin: savenet_probe
      263 (s1), red with the retry not refused under IX.
    - **(M), master's file dialog on a held PDF's ctrl+s: explained.** Master's `why_unwritable` read a held file
      as nothing (H-d), so the command started a save, and Sublime -- checking the destination before any pre --
      asked for another (inferred from the measured "impossible path" fact). D-1 makes the command refuse with the
      held line first: no save, no dialog. Pin: savenet_probe 263 (m1), red with the built-in open. The residue
      (File > Save, Save All, a build's save_all, a focus-lost save on a held file) is the rig's M-1 (declared below).
    - **P-1 (his eye; the coordinator's call):** on Windows the bar names a kept copy in the TEMP folder
      `%TEMP%\pdfpane-saveas-....pdf` (`V.bar_text`, `V.temp_named`); the console keeps the full path. C-6, C-7,
      F-1's save line, (c)-S's pointer and the stuck C-7 note. Not de-duplicating the two lines. The folder is the
      TEMP variable's own -- what %TEMP% expands to -- not `tempfile.gettempdir()`, which takes TMPDIR first (and
      TMP when TEMP is unset), so a copy kept elsewhere keeps its full path; with TEMP unset nothing is shortened,
      as %TEMP% would not expand (review follow-up). Rows: savenet_probe 264 (p1), (p2), (p3) a copy in TMPDIR's
      folder with TEMP naming another, and TEMP unset; reverts red.
    - **The Deferred sweep's fold-in:** `declined.reason()` takes `clipboard.error_text`'s rule -- an exception
      with an empty message is named by its class (" (Exception)"), never an empty bracket. test_declined pins it,
      red without the rule. R2-1 (a timed-out save writing the marks twice) stays its own design.
    - **Rig (dev rig, 2026-11-19; the find-all rig README, *Batch 4 (58d873d)*):** (Q) B, C1 and E read from a
      read, 4/4. (S1b) the "other process" is PdfPane's own IX hold (above). (P-1) the kept copy's line is whole with
      `%TEMP%\...`; the second line is still cut -> batch 5 (2), dropped.
    - **Declared: M-1, Sublime's own Save As file dialog for a held PDF -- no guard** (his rule: no guard against
      Sublime behaviour). On the build, a held PDF with a mark: File > Save, Save All and a focus-lost save each open
      Sublime's Save As dialog with NO `on_pre_save` (run once each, on 4215); a build's save_all does nothing. With
      PdfPane disabled, a held .txt's ctrl+s opens the same dialog, 4/4 on both builds: Sublime decides it before any
      plugin's pre. PdfPane's own ctrl+s says "open in another program; close it there, then save again" and opens no
      dialog.
  - **Batch 5 (1), ST-1: a stuck tab's bar says only what is true** (built 2026-11-19; design
    `~/.claude-scratch/pdfpane/batch5/design.md` (1), attack `batch5/attack.md`, the coordinator's settlements; class
    1). The rig's ST1/ST2 (4/4 each, *Batch 4 (58d873d)*): beside S-6's line a stuck tab kept the dead generation's
    lines -- "Page 1 / 70 ...", "highlighted maps -- ctrl+s to keep it" (the mark was in d.pdf, and a stuck tab's
    ctrl+s starts nothing), the save line "found it read-only; clear that, then save again" (the attribute was clear;
    the leaked hold stops a save), the Save As line with its remedies -- since `say_stuck` wrote only `pdfpane_err`
    and no Viewer of the new generation ever exists on a stuck tab (S-4) to run any eraser. **Rule ST-1:**
    `V.stuck_clear`, first in `say_stuck` (every route that finds a tab stuck: plugin_loaded's sweep, boot's
    detach sweep, `_stuck_save`, `_put_back_stuck`, the save command), on every view of the buffer: erases
    `pdfpane`, `pdfpane_sync`, `pdfpane_find` (`STUCK_ERASED`), the disk line and its setting (`erase_disk_line`,
    shared with A-1's `_end_old_lines`), the save line and its reason (`clear_save_status`); then `stuck_keep`:
    - **the Save As line (the settlements):** while the copy a Save As kept is still there (`V.kept_copy`, now the
      listener's `_kept_copy` too), it is REWRITTEN to the bare pointer "PdfPane: your annotated PDF from an earlier
      Save As is still kept in %TEMP%\<leaf>" -- no remedy a stuck tab cannot perform -- on the views that carry the
      key; a copy gone, it goes. When S-6 names a C-7 copy (the cut-off save was a Save As), it is ERASED: that copy
      is the newest, never "last" for one that is not;
    - **the write-nothing warning** stays only while the PDF is not complete (`overwritten_gone`).
    - **Re-read:** both keep tests run again at every `say_stuck` and when he activates the stuck tab
      (`retry_on_activation` -> `stuck_keep_on_activation`, on the UI thread; it erases only). Idempotent. My calls:
      the stuck pointer is `bar_text`'s form, whole, as every Save As key (the coordinator's text names the leaf);
      its full path is printed once, when the key is rewritten.
    - **Rows:** savenet_probe 266 -- (st1) ST1's shape with a clone, (st2) ST2's (the save line and reason gone, the
      pointer, S-6's marks form), (st3) the copy deleted, then an activation and then a refused save, (st4) a declined
      tab, (st5) the warning with the PDF still page text, complete again, and complete again before an activation,
      (st6) both reload routes and both orders with a clone, (st7) +7 s, (st8) S-6 naming a C-7 copy, (st9) 3-a, an F-1
      "copy kept" save line erased and its copy still named by the pointer. Reverts red (13): each erase removed ((st1),
      (st6), (st7)), the save line kept ((st2)), the Save As line erased always ((st2), (st9)) or kept whole ((st2),
      (st9)), the keep tests read once ((st3), (st5)), no activation test ((st3), (st5)), the disk setting left ((st4)),
      the warning kept or erased always ((st5)), the tab alone ((st1), (st6), (st7)), the pointer beside a C-7 copy
      ((st8)); (st7) and (st9) pin.
    - **Declared (class 3):** **X-ST-NEWCLONE** -- a clone made after the tab became stuck, and a heir that inherits
      the stuck mark from a tab closed after that, show no S-6 line until a refused stuck save or ctrl+s re-says it
      (`say_stuck` writes the views that exist; no Viewer means no `place()`). An async poll tick of the dead
      generation already running when it retires can finish one `update_status`, a `pdfpane` write, after the sweep
      (one tick; `Place.update_status` writes only a changed line, so likely a no-op). The warning's remedy (rebuild,
      restore) may wait for the restart S-6 names when the dead generation's hold holds the PDF (a rare chain). The
      dead generation's decoy and holds stay until Sublime exits (X-Y2', X-Z), as before.
  - **Batch 5 (2), P-2, the Save As key's bar form: DROPPED by his decision (2026-11-19).** The proposal (design
    `~/.claude-scratch/pdfpane/batch5/design.md` (2), for his eye: past 80 characters the `pdfpane_saveas` key as its
    first clause and "(see the console)", so Sublime's own fields stay on a 1,920 px bar) was built and then needed
    two class-1 fixes in review -- the remedy console-only with no save line on the bar (the reviewer's plant 290 (n),
    (s)), then a hot-exit-restored kept line drawing a line about a copy long gone (290 (r)) -- for a cosmetic item.
    Reverted (the three commits by `git revert`): the key is drawn whole as on master, in P-1's `%TEMP%\<leaf>` form
    (batch 4, which stands on its own); the carry's console re-print of the pointer goes with it (it existed only
    because P-2 cut the path from the bar, which now shows it). The (f) shot's cut second line stays as it is.
  - **R2-1, a save that runs out of time** (built 2026-11-19, branch `r21`; design
    `~/.claude-scratch/pdfpane/r21/design.md`, revision 3 + attack 4's settlements; his decisions 2026-11-19: no
    matcher, no file proof, and FLUSH_TIMEOUT stays 120 s). Master killed a flush at 120 s with every line mutool
    had printed still in its 4,096-byte stdout block, so a save that had written read as "not saved" and "changed on
    disk", and the next save wrote the marks twice.
    - **R-A, the report gets out:** `_FLUSH_JS` prints `SIZE` + a pad of 8,192 spaces (`Array(8193).join(" ")`,
      once), the ops, `SAVING` + pad right before `saveIncremental()`, `SAVED` + pad after; the walk after the save
      visits only the spec's `walk` pages (the ops' pages and every page the tab's read has an edited object on,
      `Viewer.read_pages`; M8/K7), each ending with `WALKED\t<page>`.
    - **The live reader ([A4] class 1):** `_Started._read` loops `read1` into its chunks under the lock;
      `stdout_eof` is set only at the end and `stdout_whole()` reads it (a cut report never passes as whole: R2-5
      stays fixed); `stdout_now()` is a snapshot.
    - **R-C, the grace:** at FLUSH_TIMEOUT (`savenet`, 120) a run whose stdout so far holds SAVING as a whole line
      and no SAVED (`_appending`) gets up to FLUSH_GRACE (30) more, and is killed the moment SAVED arrives
      (`_Started._grace`; only apply_annotations' in-place run, pinned by test_wiring). With no SAVED,
      `_flushed` raises `TimedOut` (only for a timeout; every op line that came is ignored), and flush_pending's
      in-place branch judges the file against its own stat taken just before the run (`V.after_timeout`):
      unchanged (mtime, size; dev and inode where non-zero) -> "timed out"; gone -> "gone" (the GONE line
      stands); changed and ending with `%%EOF`, or not readable to tell -> "cannot tell" (nothing booked, nothing claimed, the
      declined-reload rule speaks); changed without a final `%%EOF` -> "may be damaged". W1's timeout (now at
      FLUSH_TIMEOUT) is "timed out" by construction (`nothing_written`). The Save As copy and the print keep
      master's lines.
      The coordinator's calls on the implementer's two stops: the "cannot tell" line names the context menu's real
      entry with its count ("Discard 1 unsaved change", `savenet.discard_caption`, the menu's own caption too), and
      for the four judged outcomes `_pre_save` prints no "could not write the annotations" line -- the console has
      the save line only, from `savenet.status_line`, as the bar.
    - **R-B, a report cut after SAVED:** SAVED and the op lines are believed, the last line (after the final
      "\n") dropped; an object whose record did not come whole (`_not_whole`: its page's WALKED, or a later line
      after its entry) is read once more on its pages (`_RECORDS_JS`, bounded by FLUSH_GRACE); one that read
      cannot give is booked into neither `made` nor `booked`, and leaves `pending` all the same. Also for a run
      that crashed after SAVED (the implementer's call, below).
    - **Rows:** tests/test_timed_save.py (t1-t7, t11, t14, t15, the crash after SAVED, the grace in the runner),
      test_renderer TestW1 t12, test_savenet t10, test_wiring's grace pin, savenet_probe 265 (t1, t4, t5 + t13,
      t6-t9, t11, t12 W1 and the Save As copy, t16, t17; t4 plants a filler line to place its cut with six notes, below the crash), print_probe's R2-1 t12; real mutool, the 20,000-page
      file generated in the test (attack 2's mkbig.py), the bounds lowered and a spin planted at the script's
      `/*SPIN <point>*/` placeholders. Each row's revert red.
    - **Found while building (measured 2026-11-19, mutool 1.23.10, master 58d873d too):** mutool dies of SIGSEGV
      in the post-save walk after many notes on one page, depending on the script's path length: with the probe's
      temp folders (a script path of 136 characters) 30 notes of 30 characters on one page crashed every time and 10
      did not; at 124 characters 30 notes of 62 did not and 30 of 200 did. On master the save then read "not saved"
      over a file that had the notes (no SAVED out of the buffer, or a record cut), and the next save wrote them
      twice; here SAVED and the op lines arrive, R-B treats a run that died after SAVED as one the timeout cut, and
      a read again that crashes too books the notes into neither `made` nor `booked` -- written once, out of
      `pending`. Not fixed here: its own item. Its cause (the class-1 triage, 2026-11-25): not the path but the
      walk's unheld Page, which the GC freed mid-walk; held since -- "The post-save walk holds its page" above.
    - **The review's follow-ups (2026-11-19):** the "cannot tell" line has one "PdfPane: " prefix; the four reasons
      have no Save As line entry (they are never kept at a target); a changed file that cannot be read right after
      the kill (on Windows, another program's exclusive handle) is "cannot tell", never "may be damaged" -- the
      read says nothing about its end (`V.ends_with_eof` None; row 265 t16u, revert red).
    - **Declared (class 3):** **X-R21-RECUR** a file whose save takes longer than 120 s (+30 s while appending)
      times out on every in-place save; the line says so (his keep-120 s decision). **X-R21-DUP** after "cannot
      tell" and a Reload, a mark that WAS written is in the file and still pending, drawn at the same place, so it
      often looks like one; a save before the context menu's "Discard N unsaved changes" writes it twice -- the
      accepted cost, reached only when SAVED is lost between `saveIncremental` returning and its padded flush, or in
      the wsl relay.
      **X-R21-FREEZE** the editor is frozen for the run (on_pre_save is synchronous), up to 120 + 30 + 30 s (the
      grace, then R-B's read again, bounded by FLUSH_GRACE, inside the same save), and Windows may offer "Close
      the program": master's freeze plus the grace while an append runs; no job sets
      KILL_ON_JOB_CLOSE, so a forced close during the grace leaves mutool to finish its append, and hot exit brings
      the marks back pending over a file that holds them (master's shape for any forced close during a save).
      (X-R21-AUTORELOAD, the poll reloading by itself after "cannot tell" with `reload_file_on_change` off, is
      RETIRED by F1: "cannot tell" leaves marks pending, so the tab asks first and always declines.)
      **X-R21-EOF-SAVED** a run that ends on its own just after SAVED, inside the grace, is reported as a timeout
      (the wait ends at SAVED and the kill comes before its end is seen), so its report is taken as cut: one more
      R-B read, nothing lost (the review measured it: the run ended at 2.03 s, "timeout", SAVED in).
    - **Declared 2026-11-27 (class 3, one line each; the triage, `~/.claude-scratch/pdfpane/triage-1127/newest.md`
      items 002, 005, 093; each re-read on 96d4f2e):**
      - **X-W1-TIMEOUT** (002 S1): in place a save that times out after SAVED lands (R-B); through W1 the same save
        writes nothing and says "timed out ... a save of this file may time out again", which is true. Only a save
        whose walk passes FLUSH_TIMEOUT reaches it, so far only the synthetic 3000-edit save of X-EDIT-GROWTH; not run
        live (`~/.claude-scratch/pdfpane/w1-crash/README.txt` S1).
      - **X-W1-TMPFULL, both halves: FIXED 2026-11-28** (002 S3; class 1 by the letter; branch `w1-tmpfull`, its
        review `~/.claude-scratch/pdfpane/w1-tmpfull/review.md` F1-F5 taken). Reproduced on mutool 1.23.10 with W1's
        temp folder a real size-capped tmpfs (W1's `sh` in a private mount namespace, `unshare -rm`, the tmpfs named
        by TMPDIR, which `_W1_SH`'s mktemp honours), one save per size in 4 KiB steps from exactly the copy's pages up.
        *The cause of the second half and of half the first:* mutool's report sat in WSL's temp folder (`$f.out`),
        and mutool 1.23.10 exits 0 when its stdout write fails. With the folder full just after SAVED the report was
        cut and the tail appended; an edit of a note added and saved this session, cut inside its text, booked the
        cut record, and ctrl+z said "your last saved mark no longer fits x.pdf (it was changed by another program) --
        not taken back" (false, seen); cut before the records, an edit said "never confirmed" and an addition went
        unbooked (ctrl+z "nothing left to undo -- marks made before this session"). With the folder full before
        SAVED but the save fitting, SAVED itself was lost (exit 0, stderr empty, frame 73, "unwritable"). And with
        the folder filled and freed again within one save (the review's F1: another program's temp file), glibc
        dropped the failed block and wrote the later ones: a report with a GAP, which no reading of it can tell from
        a whole one -- a gap in the walk booked a 4 KiB piece of the note ("changed by another program" again), a gap
        before SAVED lost the op lines ("wrote 0 annotation(s)" for 1 written, ctrl+z "nothing left to undo"). An
        R-B read over a W1 report (52722aa) fixed the cut end only, not the gap.
        *Now `_W1_SH` keeps the report in memory* (`out=$("$mutool" run ...; echo .)`, printed from the variable in
        `frame`, its length counted in bytes by `wc -c`): a pipe meets no ENOSPC, so a full WSL temp folder can cost
        the save, never lines of the report. The cut report, the lost SAVED and the gap are gone with it, and with them
        52722aa's exit 75 and W1's R-B read (removed: neither has a shape left; the review's F4 and F5 were about
        them). The report of 3000 commented highlights in one save is 1,533,539 bytes, the same bytes and time
        (3.6-3.7 s) as through the file.
        *First half, the save itself:* `saveIncremental` fails, stderr "Error: cannot fwrite: No space left on
        device", exit 1, frame 73, nothing appended; the bar said "found it unwritable (see the console)". Now
        `_apply_w1` raises `NoRoom` on that line (`save_cause` "noroom wsl", review F3): the bar says "your 1 mark is
        not in x.pdf yet -- the last save attempt found no room in WSL's temp folder (see the console); save again
        when it has room" (with no Viewer: "PdfPane: Reload, then save again when it has room") -- never the
        divert's "noroom", whose temp folder is Windows' and had room -- and the console names WSL's temp folder. A 73
        that is not ENOSPC still says "unwritable (see the console)"; a read-only x.pdf still "read-only".
        Rows: `savenet_probe.py` 1508 (temp full: "save: no room" at 40-44 KiB, and no size loses SAVED; a read-only
        x.pdf; a planted non-ENOSPC 73), 1509 (an addition, an edit: every report whose save fits comes whole, the
        first such size right after one with no room for the save) and 1510 (the review's F1 gaps, in the walk and
        before SAVED, an other-program watcher in the save's namespace); `test_renderer.py` TestW1's 73/74 test and
        "the report never goes to a file" (a planted mutool that refuses a regular-file stdout; a note with U+00E9,
        an emoji and trailing newlines). Red on 5be02d7: 1508's no-SAVED-lost check and its eight line checks, 1509's
        two whole-report checks, both 1510 arms. Reverts, each red: the ENOSPC read -- 1508's "save: no room" sizes
        and the unit ENOSPC case; the report back in `$f.out` -- 1508's SAVED-lost checks, 1509's whole-report and
        cut checks, both 1510 arms and the unit file test; `save_cause` back to "noroom" -- 1508's line checks and
        the unit ENOSPC case. Evidence: `~/.claude-scratch/pdfpane/w1-tmpfull/` (`master-rows.log`,
        `master-1509.log`, `f1-1510-5be02d7.log`, `f1-rows-on-5be02d7.log`, `reverts/`).
        **The review's round 2 (`w1-tmpfull/review.md`, land):** its gap rows 7771/7772 pass on the fix and go red
        with the report back in `$f.out`; `$(...)` keeps 1.5 and 15 MB reports byte-identical under dash and bash, the
        exit status passes through, the EXIT trap runs once. **Declared (class 3):** a report whose last bytes are
        "SAVED" with no newline now refuses with 73 (5be02d7 booked it) -- unreachable (mutool prints its newline),
        nothing written. A W1 run killed by its timeout still leaves its working copy in the temp folder, as on
        master (the 2026-11-25 temp-copies item); one file fewer now, `.out` being gone.
      - **X-EDIT-GROWTH** (005): an edit-only save's time grows faster than its edits (one note edited on each of N
        pages: 800 pages 10.5 s, 1500 pages 59 s, against 8.6 and 58 s before the raw write); at 3000 it passes
        FLUSH_TIMEOUT and is cut after SAVED, which R-B handles. No real workload is known (the raw-edit attack r2,
        `~/.claude-scratch/pdfpane/raw-edit/attack/r2-match.md`, its e3; the 1500-page run on mutool 1.23.10 in
        `r2-m/out-e3/run.log`).
      - **X-R21-KILLABLE** (093, the killable reviews' class-3 residues, `~/.claude-scratch/pdfpane/killable/review2.md`
        R2-2 and R2-3, `review.md` F4 and F5): `_JobApi.adopt` ignores TerminateJobObject's result on its
        resume-failure path, so if NtResumeProcess and TerminateJobObject both fail, a suspended wsl.exe stays alive,
        holding no pipe anyone reads (R2-2); `run_bytes` reads `stdout_whole()` after `collect()` returned, a window
        of microseconds after the grace and a second job kill in which a reader finishing gives an empty output, on
        the failure side only, inferred from the code (R2-3); test_wiring's `until_eof` pin sees only a keyword use,
        so a positional `until_eof` at a second call would pass it (F4); the stuck line says "(pid N) was stopped" for
        a timeout too, which PdfPane did stop (F5).
    - **Rig (dev rig, 2026-11-19; the find-all rig README, *R2-1 (a2fa900)*; VERIFY's three boxes closed):**
      - **RIG-a2b**, 4/4: SAVING reached the host live through wsl.exe at 0.14-0.19 s; the deadline found it
        appending, so the grace started; the kill came within 0-12 ms of SAVED, not after the walk; the bar's
        ordinary "wrote 1 annotation(s)". Confirmed.
      - **RIG-g (a)** big20k in place, 4/4: the grace, SAVED, the kill at once, "wrote 1 annotation(s)", one note
        in the file. The freeze, for his eye: 38-43 s in all from ctrl+s (the save, then the tab re-laying its
        20,000 pages: X-RELOAD-FREEZE). **(b)** the 440 MB scan at the real 120 + 30 s, 2/2: the kill at 150 s,
        the file unchanged (size, mtime, sha), the "timed out" line whole at 1,920 px; one stall of 166 s, for his
        eye (Windows' "Not Responding" ghost). Confirmed.
      - **RIG-t9**, 4/4: the "cannot tell" line is whole, its last clause included, but SECOND, after the disk
        line, and together they push Sublime's own fields off the bar (not as the box worded it). After Reload one
        note is drawn at its place (two stacked exactly, as far as the pixels can tell); the context menu's
        Discard leaves the file's one note, nothing written twice. Confirmed.
  - **The loading line counts the pages read** (built 2026-11-19, branch `loading`; his decision 2026-11-19,
    option A; design `~/.claude-scratch/pdfpane/loading/design.md`, no attack). "PdfPane: loading x.pdf -- 3,200 of
    10,368 pages read" while mutool's geometry script runs: its `P <page>` lines reach the host as mutool flushes its
    4,096-byte blocks (R2-1's live reader).
    - **renderer:** `MuPdfBackend.geometry(progress=)` through `_run_js` -> `run` -> `run_bytes` ->
      `_Started.collect(progress=)`, whose wait then loops on `grew` (`_watch`) and hands each new piece of stdout
      to `progress` (`stdout_since`: only the chunks it has not seen, never the whole stream joined again). With no
      progress the wait is one `wake.wait`, as before (pinned). `LoadProgress` is the parser and the throttle: the
      count is the page number of the last complete `P` line (a cut tail is kept for the next piece), nothing
      before `PAGES n`, never backwards (max), never above the total (min); it posts when the count changed, at
      most every 250 ms (a clock check, no timer). Poppler's geometry takes `progress` and never calls it.
      `Backend.geometry_progress` (class attribute) says a backend's geometry takes it; the Viewer reads it from the
      class, so a stand-in forwarding by `__getattr__` is called as it always was.
    - **viewer:** `start()` says "loading x.pdf..." and the counts (`_say_count`, `LOADING_COUNT`) on every view of
      the buffer (`_say_load`, `buffer_views`) -- a heir's clone without a place showed no line through its load
      (rig 'Batch 3' F) -- and a count is said only for the live generation's Viewer, open, not landed. A failed
      load erases the line from every view of the buffer before its own line.
    - **Rows:** tests/test_loading.py (l1, l2, l5, l7 on a generated 20,000-page PDF, l9) and savenet_probe 267
      (l3, l4, l6a/l6b, l8); `tests/bigpdf.py` is the shared generator (R2-1's rows use it too). Reverts red, l8's
      included (the erase on places only leaves the clone's count); l4's revert removes both the generation and the
      closed guard: with the old Viewer closed, the closed guard alone also holds it.
    - **My calls:** the count passes only the new chunks (not `stdout_now()`, which rejoins the whole stream per
      piece); a count of 0 can show right after `PAGES`; a clone made after the load began shows the counts, not
      the first "loading x.pdf..." line; no "Sublime is reading" line.
    - **A Viewer's own rebuild too (his decision 2026-11-19: "yes, would be consistent. Same for a PDF you just
      open"):** the reload's geometry read (after a LaTeX build) shows the same line under the same rules -- on a
      change, at most every 250 ms, on every view of the buffer -- only while that reload is the live one
      (`doc_gen`) and has not landed (`_reload_hold`); `_say_count(rebuild=True)` resets each place's memory of its
      last line, so the rebuild's page line is written at its landing, or at the next tick after a failure. A fresh
      open is `start()`'s and shows it as a kept tab's Reload does. Rows: savenet_probe 267 l10 (a fresh open), l6b
      (a kept tab's Reload, the heir's clone), l11 (a rebuild, the tab and a clone, a late count), l12 (a failed
      rebuild after a count); reverts red (the rebuild's progress, the memory reset, the landing guard).
    - **Rig (2026-11-19, the rig README 'Loading progress (e626410)'):** L1, L2 and L4 confirmed -- the count about
      3.9/s, rising and never above the total; the heir's clone shows the same line; Sublime shows its own indicator
      on a native open, so no "Sublime is reading" line. It found three things (design 'Round 2').
    - **Round 2 (built 2026-11-19 on bf063b4; design 'Round 2', no attack):**
      - **P-1, the final line** (R2-(1), class 1: the bar said fewer pages read than were read -- the throttle's
        last quarter second never posts, and the layout then holds the UI thread 9.8-13 s on 20,000 pages). When
        geometry() returns its boxes -- a recoverable damaged document included, never on an error -- the read
        posts "PdfPane: loading x.pdf -- 20,000 of 20,000 pages read; laying them out..." (`LOADING_DONE`) before
        `_loaded`, and a rebuild's before `_reloaded`, through `_say_count`'s guards, past the throttle
        (`final`). Rows: savenet_probe 268 p1, p2, p3, p4, p7; reverts red but p3's and p7's (pins).
      - **RIG-P1 measured (the rig README 'Loading round 2 (3e6f3d7)'):** the final line was WRITTEN 12/12 but
        PAINTED only 3/9, never on big20k: posted back to back with `_loaded`, its hold came before any repaint,
        and big20k's bar kept "11,994 of 20,000" through the ~10 s hold. The design's fallback is built: **a frame
        before the landing** (`Viewer._say_final`). The read's own thread posts the final line, waits for its
        write (`LOADING_PAINT_WAIT`, 5 s at most), sleeps `LOADING_PAINT_MS` (100; a module constant read at each
        load, so the rig can set 50/100/200 in memory), then posts `_loaded` / `_reloaded` at 0 ms -- the UI
        thread is free through the frame, and the landing's own guards are unchanged: a load closed or
        superseded in the frame lands nothing, a second load or rebuild there is dropped by its generation as
        before. My call: the frame on the worker, counted from the line's write, not `set_timeout(..., 100)` from
        the worker -- that counts from the post (a busy UI thread could run the two back to back again), and the
        harness's model clock runs no delayed timer inside a probe's waits. Rows: savenet_probe 268 q1 (a fresh
        open: the landing at least the frame after the write), q2 (a rebuild), q3 (a load superseded in the
        frame by a new Viewer: the old one lands nothing), q4 (a rebuild superseded in the frame: its answer
        claims nothing); reverts red (no frame; the frame on start() only; no generation guard; no doc_gen
        guard). nav_probe's reopen arm now closes the earlier session's Viewer of
        the same PDF first: left open, its queued `remember_place` stored its page 9 inside the frame, before the
        reopen read the remembered 7 -- the order that arm assumed, not a change of the rule (the remembered page
        is the last any tab of the file wrote).
      - **The frame measured (the rig README 'Loading paint (afe30bd)'):** 100 ms painted the final line 19/19 on
        4215 and 18/18 on 4213 outside burst rebuilds; 50 ms missed one; 200 ms added nothing. `LOADING_PAINT_MS`
        stays 100. The only misses are locked-file rebuilds whose counts came as a burst behind the repair's hold:
        no value of the frame reaches those.
      - **Declared (class 3): X-LOAD-HOLD** -- a foreign hold of the UI thread longer than `LOADING_PAINT_WAIT`
        (5 s) ends the read's wait without the frame: the final line is written but may not paint before the
        landing. And a burst rebuild's final line does not paint: its counts and the line queue behind the repair's
        hold, part of the open freeze item (R2-(2), RIG-P2).
      - **P-3, the count owns the line until the rebuild ends** (R2-(3), class 2: pgfmanual's rebuild flipped
        count -> page line -> count by itself, every poll tick writing the old layout's page line over the count).
        A rebuild's first count records its doc_gen (`_count_owner`; not `_counting`, which a pin of Find All's
        L17 keeps out of viewer.py); `Place.update_status` keeps the place (`remember_place`) but writes no line
        while that read is live and counting (`count_owns_line`); `_reloaded`, whatever its answer, ends it and
        resets every place's memory, so the page line is written once at the landing or the next tick. This
        supersedes X-LOAD-FLIP: scrolling no longer brings the page line back mid-read either. Rows: savenet_probe
        268 p5 (counts with page turns and poll ticks between them), p6 (after a landing, a failure, a stale
        answer), p8 (a clone's place); reverts red. Clearing `_count_owner` at `_reloaded` is a belt: the
        doc_gen and `_reload_hold` in `count_owns_line` already end the ownership.
      - **Declared (class 3): X-LOAD-TURN** -- a page turn during a rebuild's read is not shown on the bar until
        the landing; the pages themselves still scroll.
      - **Declared (class 3): X-LOAD-SHORT** -- a recoverable damaged document whose read parses fewer pages
        than it reports gets the final line "N of N pages read; laying them out..." with N the pages parsed
        (`len(boxes)`), after counts "... of M"; the damage warning beside the page line then says what is
        missing.
      - **Not built: R2-(2), the rebuild's UI hold** (the counts queue behind Sublime's watcher re-read and/or
        PdfPane's repair pushing every page's phantoms). Which holds the UI is RIG-P2's; options RB-1 and RB-2 are
        his, each with a design and an attack.
      - **Rig (dev rig, 2026-11-19; VERIFY's three loading boxes closed):** RIG-P1 above ('Loading round 2
        (3e6f3d7)', then 'Loading paint (afe30bd)': kept at 100 ms, X-LOAD-HOLD). **RIG-P2** ('RIG-P2 (bf063b4)'):
        the rebuild's UI hold is PdfPane's repair of Sublime's re-read, and inside it `restore_anchor`'s first layout
        query (`layout_extent`): 9.8-14.0 s on big20k, 4.5-6.7 s on the locked file; Sublime's re-read itself held
        0.5 s / 3.5-4.8 s. With `reload_file_on_change` false: no re-read, no repair, the UI free through the read,
        the count shown, and the rebuild landing 4-10 s sooner -- which led to X-RELOAD-FREEZE and F1. **RIG-P3**
        ('Loading round 2 (3e6f3d7)'): no count / page-line flips, 12/12 runs, the page line once at each landing,
        on the tab and its clone. Confirmed.
    - **The rebuild start** (built 2026-11-20, branch `rs`; his decision 2026-11-20 on the threshold: "2s is ok";
      and on the timer it needs -- test_wiring's baseline of delayed timers, "His rule: no timers" -- "the timer is
      fine here";
      spec `~/.claude-scratch/pdfpane/loading/design.md`, 'Rebuild start, round 2', over round 1 and
      `loading/attack-rs.md` A1-A7; ground: the find-all rig README, *RS-2 (a250c99)*). **The trigger:** a Viewer's
      own rebuild of big20k kept the OLD page line "Page 1 / 20000" for 7-9 s, until its first count (*F1 build
      (a250c99)*, RIG-P2 arm B), where a fresh open says "loading x.pdf..." at once.
      - **The rule:** `reload()` posts `_say_rebuild` `REBUILD_LINE_S` = 2.0 s into the read (read at each reload, so
        the rig can set it in memory; at 0 the same post runs before any read can end -- one code path for every
        value). It writes `LOADING_LINE` on every view of the buffer and takes the line (`_count_owner`, P-3) until
        `_reloaded` -- unless the read has ended (`ended`, a closure local the read sets the moment `geometry()`
        returns or raises) or the rebuild is no longer live. One guard, `_rebuild_live(gen)` (`_live()` -- not
        retired, open, the view valid, shared with a fresh open's counts -- the doc_gen, the reload's hold), serves the
        counts, the final line and the timer alike (A3). Its hold term is a belt no row pins: no state was found in
        which it alone refuses (the review's C3-2; a comment at it says why it stays).
        Before the line a rebuild's counts are dropped: the page line on the bar is true, the old version's pages
        being on screen; the threshold's line is always "loading x.pdf...", never a held or a live count (the
        attack's simplification 1; a live `LoadProgress.done` read late could put the bar backwards).
      - **The final line follows the landing's predicted hold** (A1): the read shows "N of N pages read; laying them
        out..." with its frame when the line was shown, or when `landing_holds(pages, changed)` -- 1,000 pages with
        the count changed (pgfmanual's 1,321 pages land in 1.9-2.1 s, RIG-Q1), 10,000 kept (big20k 1.7-1.9 s, the F1
        build); `FINAL_PAGES_CHANGED` / `FINAL_PAGES_KEPT`, set in memory like the threshold. Its write takes the line
        (`take`), so a poll tick in its frame writes no page line over it. The frame is slept only after a confirmed
        write (A5): a wait that timed out, a `say` that raised or one that wrote nothing sleeps nothing.
      - **One string stem:** `LOADING`, `LOADING_LINE` (start()'s inline literal gone), `LOADING_COUNT`,
        `LOADING_DONE`.
      - **What he sees** (RS-2, 3 runs per build; the timer starts with the read, `reload()` posting it as the
        worker's `geometry()` begins): verify and fig10 end their reads within 0.71 s of the copy and land within 0.82
        s -- the page line throughout, and no 100 ms frame before the landing (inferred from the code: none is
        slept); pgfmanual's read takes 1.15-1.55 s on the Windows side, so with 2 s it keeps its page line, and a
        recompile that changes its count gets the final line (1,321 >= 1,000); big20k on the Windows side (a 7-9.5 s read) shows the
        page line to 2 s, "loading big.pdf..." to its first count, the counts, the final line, the page line; the
        locked 10,368-page file the same shape; big20k from the WSL side reads in 0.6-0.9 s and lands silently but for
        the final line (20,000 >= 10,000, kept). Poppler (uncounted): "loading x.pdf..." from 2 s to the landing. A
        kept tab's Reload is a load (`start()`): its line at once, unchanged.
      - **Rows** (savenet_probe 270; each revert red). The arms that time the threshold (rs1, rs2, rs4, rs5, rs6,
        rs7, rs10, rs11) set `REBUILD_LINE_S` to 1.0 in memory, so their "1 s" is that; the built value is 2.0, which
        rs3 runs at. rs1 the page line to the threshold, the line at it on the tab
        and a clone, no page line until the landing, then once (no threshold post); rs2 the same uncounted (the line
        only when counted); rs3 a fast 70-page rebuild: the page line only, no final, no frame, and a superseded
        fresh open's `_say_count` says False (the final written; the frame slept; None returned); rs4 counts at 0.5
        and 0.8 s dropped, the line at 1 s, a queued older count after it, never a count lower than one shown (the
        threshold reading `progress.done` live); rs5 the read ending just before the timer: no line (no `ended`
        guard); rs6 after a shown line -- a landing, a failure, a stale answer -- the owner gone and the page line
        once (the owner kept); rs7 a placeless clone gets the line (`live_places`); rs8 the fresh open unchanged
        (start() through the threshold); rs10 a failure with the timer pending: no line (the timer's guard without
        the hold and the read's end); rs11 the timer after retired and on an invalid view: no line, no owner (its own
        guard lacking either); rs12 a fast read of 2,000 pages changed and 12,000 kept: the final line, the owner in
        its frame, the frame slept; 2,000 kept: none (the final by the read alone; `take` not setting the owner);
        rs13 `_say_final` timing out and its `say` raising: no frame (sleeping on either); rs14 at 0 the line at once
        and the final with its frame; rs9, rs14, rs15 pins (test_wiring: a kept tab's Reload is reopen -> start();
        `REBUILD_LINE_S` read only as the timer's delay; one string stem). The loading rows 267 l11/l12 and 268
        p5/p6/p8/q2/q4, which say counts or a 70-page final during a rebuild, run with `REBUILD_LINE_S` 0 in memory.
      - **Declared, class 3:** **X-RB-BLINK** (A6) a small file whose read lands just past the threshold shows
        "loading..." briefly, then the page line; RS-2's small files ended their reads within 0.71 s of the copy,
        against 2 s counted from the read's start. **X-RB-TWOLINES** (A7)
        PdfPane: Reload on a loaded tab says "PdfPane: reloading" in the window and, from the threshold on, "loading
        x.pdf..." on the tab; both true.
  - **F1: never put Sublime's bytes in a PdfPane tab** (built 2026-11-20, branch `f1`; his answer "ok",
    2026-11-20: PdfPane's own ask replaces Sublime's box for PdfPane tabs, and his Q2 now reads "PdfPane's ask
    decides"; spec `~/.claude-scratch/pdfpane/freeze/f1-spec.md`, folding `freeze/design.md` 'Fix' and 'Fix round 2',
    `attack-f1-stale.md` (S1-S9), `attack-f1-asks.md` (1-10) and the rig's 'F1 arms (2911739)' and 'F3a/F1a
    (2911739)'). It removes X-RELOAD-FREEZE's T1-T3.
    - **The measured ground:** `reload_file_on_change` is the BUFFER's setting (f1-pvcheck x2: set or erased through
      one view, every view reads it). With it False Sublime's stale state for a PdfPane buffer -- never read, the
      decoy's, the old file's -- is quiet, with positive controls: the hot-exit restart R-1 (a), (b) 8/8 against
      (c) 4/4 boxes with it true; a put-back R-1 (iv), (i) and R-4, 32/32; IX's held refusal in CHANGED and its
      read-only variant (R-3), 9/9; the give back with the setting kept (R-2), 4/4; the birth retarget reads nothing.
      Hot-exit survival: RIG-Q3 (iv) and F1a (iii).
    - **1, the setting:** `reload_file_on_change: false` on every PdfPane buffer, in `y_everywhere` on every call and
      every platform (before atomic_save's Windows-only branch, not under the once-per-view guard): `prepare_view`
      before the birth retarget, a clone's activation and `on_clone`, `y_sweep` at plugin_loaded, a heir's attach;
      and in `boot._give_back_group` before `owner.retarget` (the belt for a buffer made while off). NEVER erased --
      not at detach (`_detach_all`, boot.py ~329; the design's "erased at detach" withdrawn: an erase through any view
      takes it off the whole buffer, R-2's erase arm), not at unload, nowhere.
    - **2, the read-back dormant:** `read_back` starts nothing while the buffer's value is False -- one gate for every
      caller (`_undivert`, `_finish_save_as`, `_copy_not_over`, `_booking_failed`, `_save_as_left`, `_attach_skipped`,
      the birth read, `read_back_done`'s re-issue). It reads the actual value: a buffer someone set back to true gets
      today's read-back until the next `y_everywhere` (the belt). `keep_marked_dirty`'s G5 ("dirty only while
      Sublime's state is the PDF's") is ABANDONED: the setting is the single guard; G6 (a Save As failure's K0 waits
      for the read) now runs K0 at once; G7 and G8 survive.
    - **3, PdfPane's own ask:** `Viewer.asks_first()` = unsaved marks (`unwritten`) or
      `always_prompt_for_file_reload`; `decide` uses it with no reference to `reload_file_on_change`
      (`declined.decide`'s `sublime_asks` renamed `asks_first`, its step 4 reworded). A marked tab whose file changed
      goes CHANGED: the declined line, PdfPane's ask at his next explicit action. **Z1 flips:** with Sublime's
      setting off, a marked tab now declines (master reloaded it in place with the warning); disk_probe Z1 inverted.
    - **4, the Revert gate:** `his_reload_landed` = no read-back in flight, the buffer begins with the PDF's bytes,
      the file is not the claim, and it is complete -- no setting test, no dirty test (bytes outside a read-back now
      land only by his explicit act), so his Revert of a clean CHANGED tab is his reload too.
    - **S7, reworded:** no read of PdfPane's own puts Sublime's bytes in a PdfPane tab. His explicit File > Revert or
      Reopen with Encoding still does, followed by the repair and its layout freeze on a big document
      (X-RELOAD-FREEZE). README's promises of Sublime's *has been deleted, save anyway?* box (a focus-lost close of
      an unmet view, a deleted PDF's save) are reworded: on a never-read F1 buffer the model and diag312 v311 give S;
      on the build a deleted PDF's save brought no D or S box at all ("On the build" below).
    - **The harness model** (savenet_probe) gains the measured rule: `reload_file_on_change` is per buffer, and with
      it False the model's Sublime neither re-reads (a retarget, an outside change) nor boxes (C at a put-back, P8's C
      after U); with it true, box-diag's model as before -- row 269 f10's control. The rows of the dormant read-back
      machinery (125, 132, 136, 154, 155, 159, 162, 165, 178, 211, 249 but its arm (f); native_probe 64, 81) run
      under THE BELT (the buffer's setting kept true), where it still acts. Row 249 (f), the 1-F Save As shape, runs
      WITHOUT it (F1's real path, the review's R-2): one poll tick before the press, then the disk check's
      "overwritten -- a mark needs the PDF back; your annotated copy is kept" on the tab, the tab WRITING, no mark
      made or lost (5/5 runs; revert red). Row 172 (b) pins S (a never-read buffer has no file state, so the failed
      save at a missing path asks S, not D: save-net design 14.23.1, diag312 v311; the close still stays). Row 319
      (D19) uses a CLEAN declined tab, so a lost carry reloads it (red on the carry's revert; a marked tab declines
      whatever is carried under F1, the review's R-1). boot_probe's saving-rebuild (a) now checks the read-back
      asked and dormant.
    - **Rows:** savenet_probe 269 f1 (Windows and not: the setting False at the birth retarget, nothing read), f2
      (a clone's activation, a heir's attach, `y_sweep`: written again), f3 (the give back: False before its
      retarget), f4 (the birth, a plain save, a Save As landing and one whose copy did not go over: no Revert, K0 at
      once), f5 (the belt: the read-back runs), f6 (detach and give back keep it), f7 (`asks_first` x
      `reload_on_change`), f9 (his Revert: a marked and a clean CHANGED tab reload, a read-back in flight repairs
      only), f10 (the model's rule and its true control), f11 ("cannot tell", then an outside change: CHANGED, no
      self-reload); disk_probe Z1 (f8, inverted); test_wiring's F1 pins (no erase anywhere, the write before the
      Windows branch, f12's prose); test_declined renamed. Reverts red but f11's and f12's (pins).
    - **Declared (class 3):** **X-F1-K6** a PDF tab's buffer saved as another file while PdfPane was off keeps
      PdfPane's view settings, `reload_file_on_change` false included. **X-F1-BELT** a buffer whose setting someone
      turned back to true: a watcher re-read with the file off the claim reloads the tab even with `reload_on_change`
      off, until the next `y_everywhere` re-asserts it. **X-F1-PLATFORM** F1's quiet stale state is measured on
      Windows (4213, 4215); the setting is platform-neutral in Default's text; his native-Linux and Mac ship tests
      (M9, M10) gain one arm, R-1 (a) and (c). **X-F1-1F-PRESS** a highlight pressed between an outside non-PDF write
      of the file (the 1-F Save As shape: another plugin's save writes page text over the PDF) and the next poll tick
      can leave "looking for the word..." on the tab while it is WRITING, instead of the "overwritten" line; no mark
      is made or lost, and the bar's overwritten warning stays. The race predates F1 (the review's diagnostic row 999:
      3/3 on 2911739 and on F1); F1 only routes the 1-F shape into it, where the belt's read-back hold used to answer.
    - **On the build** (dev rig, 2026-11-20, a250c99, 4215 + 4213, no emulation; the find-all rig README, *F1 build
      (a250c99)*; VERIFY's "F1 on the build" and "F1: a deleted PDF's save on a never-read tab" closed). Every arm run
      passed on both builds. R-1 (a), the hot-exit restart of a marked tab: no "changed on disk" box, 2/2 + 2/2. (c)'s
      control is not possible on the build; in its place the buffer's `reload_file_on_change` was read on every view
      at every checkpoint (the open, the clone, the note, the restart, an unvouched reload) and was False each time;
      the birth read was asked once, on an empty buffer, and stayed dormant. R-1 (iv) x3, a held refusal put back: no
      box, 6/6 + 6/6. R-3: ctrl+s and File > Save give PdfPane's ask (and IX's held refusal first), no box, 2/2 + 2/2.
      R-2, the give back: no box, the setting False after it, 2/2 + 2/2. RIG-P2 arm B, big20k rebuilt under the clean
      tab: no re-read, no repair, the UI free through the worker's read (8.6-9.7 s); the count is shown, but only for
      its last ~0.6 s (its first report comes at 95 pages, about 9 s after the copy; until then the bar keeps the old
      "Page 1 / 20000") -- the rebuild start (above) answers it. RIG-Q2, a plain save of big20k: no read-back, no repair, one stall
      of 2.5-2.7 s (the save's own write), against master's 14.8-19.5 s. **A deleted PDF's save** on a marked,
      never-read tab, (a): ctrl+s is refused by PdfPane before Sublime's save, with a true line ("your 1 mark is not
      in d.pdf yet -- the last save attempt found it deleted or moved; save again when it is back"), 4/4; File > Save
      shows neither D (*has been deleted, save anyway?*) nor S: Sublime's "Unable to save ... path not found" (PdfPane's
      refusal pointed away from the PDF), the mark kept, 4/4; a second File > Save opened Sublime's Save As file dialog
      on 4215 (both runs; not tried on 4213), the mark kept until the rig closed it. So no box's *Yes* was reachable,
      and README's two sentences ("whatever box Sublime shows for it"; the focus-lost close's "own box ... and then at
      most one *Save As* dialog") stay true. The model's S at that save (row 172 (b)) is not what the build showed on
      this route: the build's first File > Save is refused by the redirect, so no S or D box comes. (b), the
      `save_on_focus_lost` close of an unmet view, was NOT run: it needs an app switch, which the rig's jobs do not do.
  - **X-RELOAD-FREEZE: any real rewrite of a big document's page lines freezes the UI** (design
    `~/.claude-scratch/pdfpane/freeze/design.md`; the find-all rig README, *Freeze arms (2911739)* and *F3a/F1a
    (2911739)*). **The fact:** after any real rewrite of the page lines -- Sublime's bytes or not (arm A1: the buffer
    blanked, no read, 7.6 s) -- Sublime lays out every block phantom afresh at the first layout query, about 0.2 ms
    per phantom whatever its HTML (F3a); PdfPane pushed two per page until the fold (an inline title and the block
    page), so ~8 s at 20,000 pages, scaling with the phantom count, not the lines (A8: 100 phantoms 30 ms, none 0.4
    ms); one per page since the fold (built 2026-11-20, below): on the build, after a real rewrite of big20k, the
    first `layout_extent()` took 4.1-4.7 s (by the rig's format the layout alone, its push of 0.5-0.7 s reported
    beside it), against 2911739's 7.7-9.4 s (F3a, the layout_extent alone) (the dev rig's RB-7, *Fold build
    (ca00bdf)*; the stand-in's 3.8-4.2 s, *Fold test (2911739)*).
    **The triggers:** T1 a rebuild (the watcher re-reads the clean tab, then the repair), T2 every plain save (the
    read-back's Revert, then the repair), T3 `attach`'s birth read-back, T4 the fresh open's first layout, T5 a
    reload whose page count changed, T6 a clobber repair (Edit > Undo of a splice) or a clone's rewrite. **The
    fixes:** F1 (never put Sublime's bytes in a PdfPane tab: T1-T3; landed, a250c99); the fold (built 2026-11-20,
    below: one phantom per page, his "B1 looks like today's"; halves T1-T6, measured 3.8-4.2 s against 7.2-7.9 s);
    F3b's tail splice for T5, later; F2 (block phantoms only near the viewport) not planned. **Dropped:** F3c (c), the
    windowed titles, by his choice of the fold.
  - **The fold: one phantom per page, the title its first row** (built 2026-11-20, branch `fold`; superseded the same
    day by inline pages, below: the block, the shipped `font_size: 1` (BS-2, BS-3), X-FOLD-WHEEL and X-FOLD-NARROW are
    gone; what stays is said there; his decision
    2026-11-20: "don't park it. Is it possible for a user to set the tab's font size PdfPane uses? Then I will try
    when it's landed"; spec `~/.claude-scratch/pdfpane/freeze/fold-design.md`, 'Build spec' BS-1..11, over
    `attack-fold-geom.md` and the find-all rig README's *Fold test*, *Fold arms* and *Wheel arms (2911739)*).
    - **One block phantom per page** (BS-1): `apply_phantoms` pushes one `LAYOUT_BLOCK` phantom a page, with
      `_navigate`; its body is the title div, then the page div, then the bands (lifted from the page box's bottom, so
      the row above moves none). The title row is pinned in px, never em: 11 px, `line-height` 12, `padding-top` 1 --
      a 14 px row (`overlay.TITLE_ROW`; the rig's RL: at 11 px any line-height 10-13 gives 13, 14 gives 13.5 and
      doubles the hairlines; 12 is the plateau's middle). Chrome 22.014, the visible gap 22, single hairlines, both
      builds, with the stand-in. No title reads `view.line_height()` any more: `title_metrics`, `TITLE_ROWS`,
      `Viewer._retitle` and `_title_line_height` are gone; `_title_inputs` is (n, paper, pad, scale), and the memo of
      the title divs (`_titles`) is cleared with the bodies' (`_html`) in one statement.
    - **`font_size: 1` in the syntax's own settings** (BS-2): `PdfPane Pages.sublime-settings`, beside the syntax,
      whose only key it is. The line is 4 px. BS-2's "the viewport kept at 845" is WRONG (the dev rig on the build,
      *Fold build (ca00bdf)* RB-2): in two columns the viewport narrows 845 -> 790 px and the fit page 817 -> 762 with
      the shipped file too -- the minimap widens at `font_size` 1 (RF-3), and the width is fixed when the view opens
      (a fresh open 790; a User size 11 written afterwards, removed, a close and reopen: 790 throughout). N7's 845 at
      2911739 was an artefact: the file was written after the view had opened at size 11. Declared X-FOLD-NARROW
      below. It reaches every view wearing the syntax and only those -- a Split View clone from
      birth, Plain Text takes it off. No view's `font_size` is written or erased anywhere (a write costs a full
      re-layout, identical writes included: 0.1-0.15 s on big20k, RX). The syntax layer comes after his Preferences
      and a project's, so the editor's font no longer reaches the tab: **G5's wording** -- the gap is 22 px where
      the face's smallest line is 4 px, and no longer follows the editor's font at all (it is not "today's" for every
      reader). His own size goes in `Packages/User/PdfPane Pages.sublime-settings` (BS-3; README, "The gap between
      pages and the mouse wheel"); the menu route (Preferences ▸ Settings – Syntax Specific from a PdfPane tab)
      opens Sublime's default Preferences beside his User `PdfPane Pages.sublime-settings`, not the package's file (RB-4,
      both builds); README names only the file. **His global `font_size` no longer reaches a PdfPane tab** (RB-10,
      measured, both builds): Preferences 11 -> 14 left the fold tab's line at 4, its chrome at 22.014 and the gap at
      22, where a250c99's tab followed it (line 22, chrome 27.014, gap 26).
    - **The font tick** (BS-4): a change of the line's height -- his file edited with PDFs open -- is noticed by the
      poll, before its readings. Each live place holds the anchor the previous tick read (the old geometry); no
      reading, no refit while the window is open; calibrate's branch keeps the held anchors and restores every view
      when the chrome moved. The height is read again after the extent (the review's C3-1): a re-layout landing
      between the two reads makes that tick the font tick -- its readings put back, the previous tick's anchors held,
      and calibrate takes the new extent with them. The window closes on the first tick, from the font tick's own on,
      whose extent reading is new (differs from the last taken) and is one `Layout.settled` takes, once calibrate has
      adopted it -- or `REGEOMETRY_S` = 10 s after the font tick (C3-2: an unchanged reading is the old layout's, settled
      too, and would close the window before the re-layout arrives). Right whichever y Sublime keeps across a
      re-layout; without the tick the clone landed three pages off even with the pixel y kept (fo8's revert).
      **Measured on the build** (RB-3, both builds; pgfmanual with the tab at p. 299 and a clone at p. 900, big20k at
      p. 4999): Sublime keeps the PIXEL y -- at the re-layout the viewport's y stays and its top line moves (pgfmanual
      299 -> 295 at 1 -> 11, 299 -> 302 at 11 -> 1; big20k 4999 -> 4968 / 5030) -- and the font tick puts the page back
      13-45 ms later; no wrong page at any reading, on the tab or the clone.
    - **The detach erases the pages first** (BS-5): `boot._to_plain_text` erases the buffer's `PHANTOM_KEY` set,
      then Plain Text, in all three branches of `_detach_group`; `PHANTOM_KEY` is viewer.py's, boot's copy pinned
      equal. Otherwise an unvouched unload changes the font under every block: 4-6 s per big document.
    - **The fresh open's missing titles** (deferred 2026-11-19; the *Fold test*: verify's fresh open drew no inline
      title, four runs; an inline title re-pushed with new content was not drawn either, *Fold arms* RF-7 'today')
      **close by construction** (BS-7): no inline phantom is left. The stand-in drew pages 1 and 2's titles at +3 s
      and +8 s, 4/4 on both builds (RF-5); on the build RB-5 drew them 4/4 (below).
    - **On the build** (the dev rig, ca00bdf, 4215 + 4213; the find-all rig README, *Fold build (ca00bdf)*; RB-2,
      RB-3, RB-4, RB-6 and RB-10 are recorded where they belong above and below). **RB-1**, verify p. 2, two
      columns: line 4 (a250c99: 18), chrome 22.014 and the visible gap 22 px as a250c99's (rotated-and-large 22.003
      both), Breakers' hairlines single (rows 537 / 560 in both), the title's glyph rows 11-20 at x 19-265 against
      a250c99's 8-17 at x 23-269 (3 px lower, 4 px further left), 70 phantoms in the set, all `LAYOUT_BLOCK` (a250c99:
      140); shots `find-all/rig/fold-build-gaps.png`. Seen on the way, not the fold's: a250c99's fresh open drew no
      title again; a runtime scheme switch Mariana -> Breakers drew no page edge in either build (set before the open,
      or after a round trip, the edge is there). **RB-2**: the line 4 px everywhere, but the viewport 790 and the fit
      page 762 in two columns (X-FOLD-NARROW; the old box's 845 / 817 was wrong); 1751 in one group; a Split View
      clone at line 4, its extent equal to the tab's (298 x 29,143 both). **RB-5**: verify's fresh open drew page 1's
      and page 2's titles at +3 s and +8 s, and a note's re-push kept the title drawn: 4/4 (a250c99 drew none at the
      same moment). **RB-7**: after big20k's real rewrite, the first `layout_extent()` 4.1-4.7 s (by the rig's
      format the layout alone; the push, 0.5-0.7 s, reported beside it) against 2911739's 7.7-9.4 s (F3a, the
      layout_extent alone) -- about half, a little above the 3.8-4.2 s expected; a rebuild by copy: the worker's read
      8.5-8.8 s, `_reloaded` 0.71-0.72 s (stall 0.67 s), against a250c99's landing stall of 1.3-1.9 s (RS-2).
      **RB-8**: 12 px a wheel notch at the shipped size, 54 px at a User size 11, both builds. **RB-9**: the find
      panel unchanged -- typed "labels" lands on page 2 ("match 1 of 1 on this page"), the decoys folded, Enter and
      F3 leave the selection where it was (as at 2911739), Find All opens its panel; the link click (a click arm) not
      run, VERIFY's box. RB-11 (125 / 150 %) is his; RB-12 is new (X-FOLD-RETITLE), VERIFY's box.
    - **Rows** (each revert red): fo1 one block phantom a page, each body BODY_OPEN + title + page + bands
      (phantom_probe; revert: the inline title kept); fo2 the title's px at a 4 and a 13 px line, the row 13 + 1, no
      `line_height(` in apply_phantoms/title/html (phantom_probe, test_overlay, test_wiring; revert: the title sized
      to the line); fo3 the outline, a scale, a pad and a count each re-title the body, an identical rebuild adds
      nothing (revert: `_titles.clear()` without `_html.clear()`); fo4 a title past its page tightens and the
      re-pushed bodies carry the shorter one (revert: `_title_overflowed` False); fo5 the settings file beside the
      syntax, its base name, exactly `{"font_size": 1}` (reverts: the value 2, the file renamed); fo6 no
      `set`/`erase` of `font_size` in core or boot (revert: a write in `y_everywhere`); fo7 (boot_probe, both unload
      orders; its model erases by key off the buffer, and the core's later close erases the gone ids again, which are
      ignored) the erase before Plain Text in each branch with nothing drawn under Plain Text, the core's close after
      it quiet, the key pinned (reverts: the erase dropped, one branch direct, boot's key or the core's changed); fo8
      (landing_probe, a view laid out at the probe's own chrome) the tab and a clone back on page 300 at 0.4 across
      line 4 / chrome 22 to 18 / 36, the y kept in px or by line, a re-layout inside one tick (the race) with its
      mixed readings put back to the previous tick's, a later scroll recorded, a move of ours inside the window
      winning, the window closing after REGEOMETRY_S (reverts: the tick removed; no second read; the put-back dropped;
      the window never closed); fo9-fo10 pins (no `_retitle` in viewer.py;
      the scroll keys by viewport fractions); fo11 every text of a body under a px font-size (revert: the title's px
      dropped); fo12 the phantom, native, savenet and suffix probes count one a page (suffix_probe's
      `phantom_points` was one more two-a-page reader).
    - **Declared:** **X-FOLD-WHEEL** (his trade-off, to try): at size 1 a wheel notch moves 12 px, 4.5x shorter than
      54, and ctrl+down 4 px (rig RF-4, with the rig's Preferences); every route tried fails (`scroll_speed` has no
      effect; a package mousemap never receives the plain wheel on 4213/4215); shift+wheel and touchpad panning are
      unmeasured. The way out is his own size (BS-3). **X-FOLD-CLICK: closed by his decision** (2026-11-20: "the left
      click everywhere will cover that case anyway, so don't spend time into the click-strip now"; "it can land
      before left click everywhere"): a click inside a phantom never focuses the tab, and at size 1 the strip between
      pages is 4 px; no click work, no rows, no option (c). Class 3: **X-FOLD-FONT-COST** a change of his size with
      PDFs open costs one re-layout per open view, ~0.2 ms a phantom; measured on the build 4.3-4.6 s per change on
      big20k, 1.3-1.9 s on pgfmanual (RB-3); his own act, once.
      **X-FOLD-FONT-MAX** `_chrome_of` accepts 0-200, so a line taller than 182 px (a font around 100 and up) makes
      calibrate refuse every reading; the offsets keep the old chrome. **X-FOLD-RETITLE** (unmeasured; VERIFY's
      RB-12): the outline's arrival, and each `_tighten_titles` step, now re-add the block of every page whose title
      changed -- most pages of an outlined document -- and rebuild every body's html, where until the fold only the
      small inline titles were redrawn; what that costs on big20k with an outline is the rig's to say. **VERIFY §8a**'s
      "[rig] The gaps did not move" (a title costs its line no height) is retired: under the fold the title row costs
      every page 14 px by design, and RB-1 read the chrome (below). **X-FOLD-UPGRADE** the build that first ships
      the file: under Package Control the unload's detach comes first and nothing is paid; in his junctioned dev tree
      a pull while Sublime runs applies the file under the old generation's two phantoms a page: one re-layout per
      big document, once. **Measured** (RB-6, an unvouched plugin reload with big20k open, both builds): the detach
      itself takes 0.14-0.17 s (BS-5's erase first), but the reload as a whole froze the UI 4.6-5.5 s -- inferred
      the new generation's re-attach pushing and laying out the 20,000 blocks again, not the detach. (Its control,
      the erase reverted, took 1.3-1.8 s in `_detach_all` and then the plugin host stopped answering; the in-memory
      revert may itself have broken that reload -- declared, not pursued.) **X-FOLD-NARROW** (class 2 by look: his
      trial decides, together with the wheel): in two columns, at the shipped size, the viewport is 790 px instead of
      845 and the fit page 762 instead of 817 -- pages about 7 % narrower -- because the minimap widens at
      `font_size` 1, and the width is fixed when the view opens (RB-2; RF-3: no per-view key restores 845, the
      minimap is the window's; with the minimap off the viewport is 940). Inferred, not measured: a view that opens
      with his own size already set keeps 845 (views opened at size 11 kept it in RF-3's F11 and N7; RB-2 reopened only
      at size 1).
  - **Inline pages: one inline phantom per page, his gap and title size** (built 2026-11-20, branch `inline`; his
    decisions 2026-11-20: "go inline, 8px gap. As we control the gap without scrolling issues then, we could have a
    single setting for the gap size, and maybe one for the header text size that is capped by the gap size. Then a
    user has full control of the gap"; "yes, font size, 11 by default"; the shield a "good idea"; "does it matter? If a
    user can't read it, he makes it taller"; "I think 30px narrower pages are fine"; "gap 22 / title 11"; on the
    placement, "centred"; spec
    `~/.claude-scratch/pdfpane/freeze/inline-design.md`, 'Round 3 -- build spec' S1-S8 over Rounds 1-2,
    `attack-inline-a.md` and `attack-inline-b.md`; the find-all rig README's *Inline page arms (a08c206)*, *Inline
    pre-build arms (3af4e48)* and *Inline round 2 pre-build (6981c91)*).
    - **One LAYOUT_INLINE phantom per page** (S1), at the page line's start, with `_navigate`: the line grows to exactly
      its content, so the gap is the header alone (rig I1, I2). The body: `BODY_OPEN`, the header, the page div, the
      bands. **The header** (`overlay.header(gap, t)`, the one place its arithmetic lives) is exactly the gap:
      `padding-top: gap - (t + 3)`, CSS `height: t + 3` (measured exact and content-box, RI-2': pitch - image == t + 3
      at every t from 6 to 24), `font-size: t`, `line-height: t + 1`; the title at its bottom, directly above its page,
      at every gap (RI-2' (b)). No title: `padding-top: gap; font-size: 0` (exact for 0-200, RI-3). Nothing is pushed
      while the buffer is not ours: never the one-point state (rig D3: a 9-12 s side-by-side layout on big20k; D4: a
      re-added page moved to the row's end); nobody makes that state today (RI-7), so this keeps it out by
      construction. `shown_page`'s one certain state (an empty buffer with our phantoms up) is therefore never made --
      nor was it since F1 (RI-7) -- so the wait's bar says the dash there; README's *Large PDFs* still promises "page
      1's sheet at the top of the view, `Page 1 / 71 (laying out; going to 56)`", true before F1 only, and the rig never
      saw it on the build (pgfmanual and big20k reopened at a stored page went loading -> counts -> "laying them out"
      -> the page, with no wait line: *Inline build (a27780d)*). README now says the dash the code writes in a wait
      (`Page – / 71 (laying out; going to 56)`), unobserved on the rig's fixtures, which laid out before the landing.
    - **His two settings** (S2), in `PdfPane.sublime-settings`: `page_gap` 22 (2-100: 100 keeps calibrate's reading,
      the gap + 1/n, at half of `MAX_CHROME`, and 200 was refused, RI-3; 2 keeps `page_top`'s margin, attack A8) and
      `page_title_size` 11 (0 for none, 24 at most, RI-2's span). No readability floor: the title SHRINKS to fit
      (`t = min(size, gap - 3)`) and hides only below a 4 px gap. `overlay.DEFAULT_PAGE_GAP` / `DEFAULT_TITLE_SIZE`
      are the one pair, the shipped file and README pinned to them. `viewer.header_from_settings()` reads both once per
      change (plugin_loaded, `_settings_changed`): a bool rejected, a float truncated, "22" taken, "22px" the default
      with the "ignoring bad" line; one console line per value drawn otherwise than written, said again only when
      that changes (the review's F5: any PdfPane setting's edit reads the header again). Viewers read only the stored
      header. A pin holds plugin_loaded's read before any page and `_settings_changed`'s read and `regap_all` (F7). `title_columns` scales the 6.1 px a character by t / 11; `_title_scale` resets when the paper or
      the header changes. **A runtime change** (`regap_all`): a Viewer with no Layout or reading a reload is skipped
      (its landing builds at the new header's height when the GAP changed during its read; a title-only change keeps
      the calibrated chrome, F5); a new GAP holds each live place's anchor and opens the font
      tick's window, with no chrome preset -- calibrate adopts the new extent when Sublime has re-laid out (the pixel
      y kept, RB-3) and restores; a title-only change pushes with no window. A Layout is built at the header's height
      (`_loaded`), so the first offsets are right before calibrate.
    - **The shield** (S3, his "good idea"): `PdfPane Pages.sublime-settings` ships `{"font_size": 11, "font_face":
      "Consolas"}` beside the syntax. With it a ctrl+= in a .tex view with big20k open stalls 62-95 ms instead of 13-16 s,
      two columns keep 845 / 817 at global 11 and 14, a wheel notch is 54 px and ctrl+down 18, and the .tex view's own
      font still changes (RI-S). The face is in the shield, not the title's CSS: the extra pixel a face like Courier New
      adds is the LINE's (RI-9': pitch - image == t + 4, doubled hairlines), which a title's CSS cannot reach. **The
      face is Consolas, not `""`** (the rig on the build, *Inline build (a27780d)* RB-I1/RB-I4, 4213 and 4215): the
      syntax layer's `""` is read as the face '' -- the titles drew SERIF, the gap 23, Breakers' hairlines double --
      while a User shield with `"Consolas"` gave 22.0, single hairlines and a monospace title, and the shield pinned the
      face against a global Courier New with no stall. A face per platform (Sublime's own defaults: Windows Consolas,
      macOS Menlo, Linux Monospace) cannot be shipped: Sublime reads no platform variant of a syntax's settings (its
      settings documentation lists `<syntax>.sublime-settings` alone; only Preferences has `(<platform>)` files), and a
      per-view face write is what fo6 forbids. **X-INLINE-FACE-PLATFORM** (class 3, declared, unmeasured): on macOS and
      Linux, where Consolas is usually missing, Sublime falls back to another face [I] -- the gap may be a pixel larger
      and the hairlines double; his own face goes in the User shield (README names Menlo and Monospace). His own goes in
      `Packages/User/PdfPane Pages.sublime-settings`. fo6 widens: no per-view `font_size` OR `font_face` write.
    - **The font tick stays as built** (S4): RI-9' found a font change still moves the pitch (+1 px a page; with the
      tick off big20k drifted 3-4 pages). Its one trigger left is an edit of the shield (his User copy).
    - **x: one `paper_left()`** (S5) = the html pad + `INLINE_LEFT` (4: the inline phantom draws its content 4 px
      right of a block, constant across font, face, `line_padding`, scheme and `margin`, RI-4), for every x consumer:
      the nine `point_pt` sites, `fit_x`, the h anchor, `restore_anchor`'s x, `scroll_by(across)` (which also clamps
      by PdfPane's own `paper_left + width + SIDE_SLACK - vw`, attack D2), the title detector and `_tighten_titles`.
      **Fit width always reserves the host line** (his "30px narrower pages are fine"): `fit_box` -- the one helper
      behind the placement -- gives `side = max(horizontal_margin / 2, ceil(em + 5) + 1)` (em + 5 the layout's own
      extra after the paper, RI-4) and the host `ceil(3.75 em)` (30-31 px at 11, RI-6), both from `em_width()` read
      at each call; the host's reserve was `ceil(3.75 em)` plus a slack of `ceil(2 em + 1)`, both in `fit_box` (**the
      slack dropped 2026-11-22 by his decision, *The scrollbar slack dropped*: a search may now bring a horizontal
      bar, the fit page 808 at 900 px**): with the
      host laid Sublime draws the horizontal scrollbar once the layout passes about `vw - (2 em + 0.5)` -- `vw - 16.5`
      at the shield's 11 (em 8.25) and `vw - 24.9` at a User shield of 16 (em 11.55), the same on 4213 and 4215 and in
      any scheme (the rig's *Inline fixes (fadfd89)*; a27780d's RB-I5 had drawn one at 1,748 in 1,751, and fadfd89's
      flat 4 px still laid out at `vw - 6.5`, ~10 px over). ib7 held the layout with the host at its measured width
      inside that threshold at every em (since 2026-11-22 it holds the layout WITHOUT the host there, and with it
      inside the viewport). **The placement, his answer
      2026-11-20: "centred"** -- the fit page centred in the full viewport,
      the host's reserve on BOTH sides: `vw - 2 host - 2 side` (772 at a 900 px view and em 8.25: 100 px narrower than
      the `vw - 28` before; 808, 64 px narrower, since the slack went on 2026-11-22). It is ONE switch, `HOST_RESERVE_BOTH_SIDES` (now True), read only by `fit_box`; False
      gives the spec's first placement (`vw - host - 2 side`, centred in `vw - host`, ~16 px left of centre), with no
      consumer touched either way. **X-INLINE-CLONE-CENTRE** (class 3, look; found by native row 92 after the flip):
      the tab's pad now holds the host's reserve on the left too. A clone's own Fit Width wanted (host + side) = 64 px
      each side (host 31 + slack 18 + side 15 at em 8.25; 46 since the slack went, 2026-11-22, and the figures below
      are the slack's -- the current ones are in *The scrollbar slack dropped*), but Sublime lets the view travel only em + 5 + SIDE_SLACK =
      30.25 past the layout, so `fit_x` gives the furthest x it allows (F-1's own rule), the page whole. Re-check R2-2,
      with the final slack (`ceil(2 em + 1)`), from the harness (native_probe's row-92 shape: an 845 px tab fitted, its
      clone narrowed, Fit Width in the clone; the page's offset right of the view's centre, + right, - left; the same
      method gives the earlier figures at slack 0, 15.75 and 7): **centred** (the switch True) -- the tab 0; clones
      830 +7, 815 +15, 800 +22, 700 / 600 / 463 +33.75. **The other placement** (False) -- the tab -24.5; clones 830
      -17.5, 815 -9.5, 800 -2.5, 700 / 600 +9.25, 463 +9.75. So the slack doubled the clone's offset under "centred"
      (~16 -> ~34 px), and the other placement no longer centres a clone either (the clone's own box loses the host
      and slack on its right, and the travel cap holds it ~9 px right). His call after his trial, open. Not a regression,
      a related fact: a clone narrower than its PAGE (the tab's zoom past the clone's width) shows the page at x 0
      with a horizontal scrollbar on master 6981c91 too (the rig's README, *Inline fixes (fadfd89)*). A clone's width fit uses the same room
      (`fit_room`). **The title detector** is False while a host line is laid or no title is drawn, else `width >
      paper_left + paper + em + 5 + 2`, the em read live. A page the box cannot hold but the viewport can (a fit page
      or height, an absolute zoom) is centred in the full viewport (the review's F4: it was left at x 4).
    - **A left press in a PdfPane tab is blocked** (S6, decided; his question 2026-11-20: "can we block clicks in the
      buffer? That would make the move impossible"): inline, the text area right of the paper is the page's page-tall
      line, and Sublime's `drag_select` there moved the caret onto it and jumped the view up to the line's top (RI-C4:
      ~500 px at zoom 0.8). **The package's mousemap** (`Default (Windows|OSX|Linux).sublime-mousemap`, the repo's
      per-platform convention; the rig measured the Windows name) mirrors Sublime's own Default mousemap per platform
      (the review's F2, then re-check R2-1): every entry of build 4215's `Default (<platform>).sublime-mousemap` whose
      press runs `drag_select` -- 20 on Windows, 16 on Linux and on macOS, in Default's order, with its button, count,
      modifiers and arguments: the left press, its double and triple, each with the additive and subtractive
      modifiers (ctrl / alt on Windows and Linux; cmd / shift+cmd on macOS), shift and shift+ctrl, and the column
      drags (alt+shift and ctrl+alt+shift, shift+right alone and with ctrl / alt; the middle button alone and with ctrl / alt on Windows; alt, alt+cmd,
      alt+shift+cmd and the middle button on macOS) -- bound to `pdf_pane_press`, which focuses the view pressed and
      does nothing else. Entries running other commands stay Sublime's: every right-button and macOS ctrl+click
      context menu, buttons 4 and up, the wheel, Windows' left double / triple with the right button held (paragraph,
      select all), and Linux's middle button, `paste_selection_clipboard`: the page view is read-only
      (`set_read_only(True)` after every write), so it pastes nothing [I; unmeasured on Linux, including whether it
      moves the caret first]. Windows' left press with the right button held runs `drag_select` on the press and
      `expand_selection` to the line on release; only the press is bound (no release command), so no line is selected
      and nothing reveals (`expand_selection` is one of findui's measured `_REVEALING_COMMANDS`) -- my call within
      R2-1, a revert pins it. **The context** is `selector` equal `text.pdfpane - text.pdfpane.matches` (the review's F1,
      class 2: `text.pdfpane` alone also matched Find All's list, whose syntax is `text.pdfpane.matches` -- a scope
      selector matches by dotted prefix -- and every single and double press in the list was forwarded to
      `drag_select` by the command's other branch, the double-click's own on_text_command swap possibly bypassed).
      Chosen over a `setting.pdf_pane_view` context because the rig measured the selector key in a mousemap on both
      builds, and a `setting.` key in one is unmeasured; a pin holds that the package's only syntaxes under
      `text.pdfpane` are the pages' and the list's, so the exclusion is complete. The command's forward to
      `drag_select` is then reachable only where Sublime ignores the context (before 4151). Measured (the find-all rig README, *Block the press (6981c91)*, arm B2f, real presses on
      4213 and 4215): the caret, the jump, the double click and the drag all blocked; the tab still takes focus; a .tex
      view under the same mousemap unaffected; the find panel stays open; a press on the paper did nothing, with or
      without the mousemap (whether a LINK on the page still fires under it is unmeasured: VERIFY's RB-I12). The coordinator's call: the mousemap (B2f) over an EventListener swap of `drag_select`
      (B1f) -- declarative, no code on every text command. **How Sublime merges it** [D, not measured here]: every
      package's mousemap after Default's, the User package's last, a later binding winning where its context holds --
      so a `button1` binding of his in `Packages/User` wins over ours, and ours over Default's `drag_select` (B2 fired).
      **Declared, class 3: X-INLINE-PRESS-OLD** a mousemap is read even where the plugin refuses an old build, and
      before build 4151 Sublime ignores its context: a manual install on 4107-4150 would see every left press go to
      `pdf_pane_press`, which there forwards it to Sublime's own `drag_select` with the same arguments (unmeasured). The
      variants beyond the plain press and its double are unmeasured on the rig (VERIFY's RB-I12). The first design, a
      viewport put-back around `drag_select` (`_press_seen` / `_press_put_back`), is gone.
    - **Carried over** (S7): the clone mapping as built (the line's TOP, RI-5; the harness fake answers it); the host
      text lands after the phantom (RI-6); `ViewportRestore` reads the host line's BOTTOM (inline, the text sits at
      the page-tall line's baseline; the landing keeps the top); `boot._to_plain_text`'s erase; fo11; fo8.
    - **Rows** (each revert red; `~/.claude-scratch/pdfpane/inline/work/reverts.py`): ib1 one LAYOUT_INLINE phantom a
      page with `_navigate`, its body BODY_OPEN + header + page, nothing pushed over a buffer not ours (phantom_probe,
      test_overlay; reverts: LAYOUT_BLOCK, the `height` dropped, the not-ours push kept); ib2 `header_from_settings` over
      a grid of gaps -5..250 and sizes -3..40, bools, "22", "22px", 22.7 -- clamped, shrunk, hidden only below a 4 px gap,
      padding + height == gap, one line per value from one call with three Viewers open (inline_probe; reverts: a
      readability floor, no cap, `int(True)`, a line per Viewer); ib3 `settled` at gap 100 on 1 and 1,000 pages
      (test_layout; revert: the top at 200); ib4 the shipped defaults and README pinned to the pair (revert: one side);
      ib5 a regap 22 -> 100 -> 2 with the tab at p. 1300 and a clone at p. 900, Sublime re-laying out 2 s later with the
      pixel y kept: both back on their page and fraction; a title-only change with no window; a reloading Viewer skipped
      and its landing at the new height; the scale reset (reverts: a chrome preset with an immediate restore, no
      RELOADING skip, the scale kept); ib6 `paper_left()`: a press at the paper's left + 1 is x 1, the h anchor across a
      zoom 1 -> 4 -> 1 without drift, the across clamp at PdfPane's own paper, and test_wiring's pin (revert: one
      consumer on `_pad`); ib7 fit width at em 6.05 / 8.25 / 9.0 / 11.55 / 21 inside the viewport with and without the
      host (its MEASURED width), centred in the full viewport, the em read per call (reverts: no reserve, the margin alone, the
      em cached); ib8 the detector (reverts: the constant 12, the host not ignored, the em cached); ib9 the shield's two
      keys and ib10 fo6 widened to `font_face` (test_wiring); ib11 fo8 as built (its tick revert red); ib12 the three
      mousemaps each a mirror of Default's `drag_select` entries on that platform (re-check R2-1: a table copied from
      4215's package pins them, 20 / 16 / 16) to `pdf_pane_press` in the pages' scope only, and the command focusing
      the tab or a clone and moving nothing, a plain view's press forwarded to `drag_select` (test_wiring, inline_probe;
      reverts: the context dropped, the press reaching `drag_select`, no forwarding, a Default variant missing, the
      release command kept); ib13 `ViewportRestore`'s line the host page's bottom (revert: the top); ib14 the
      harness's `_line_top` the line's top (unchanged fake: buffer_view, a pin); ib15 at the floor gap Page Down x5 and
      three reopens on their pages under a view that floors y (revert: the floor 0); ib16 `title_columns` scaled by the
      size (revert: ignored); ib17 phantom_probe checks LAYOUT_INLINE, the other probes count one a page as before.
      **Besides the rows:** 24 harness fakes gain `em_width()` 8.25 (Consolas 11, RI-4); every probe's point on the paper
      is `paper_left() + x`; nav_probe's tab-x pins, native rows 78 / 92, landing_probe's fit and ui_probe's gutters
      follow the new geometry (each by its arithmetic in the code); findui_probe's Sublime re-shows the host line's
      bottom; suffix_probe's foreign edit gets no push. **`fit_x`'s clamp** adds the inline extra (em + 5) to the
      paper: without it a narrower clone's centring was cut short (x 162 for 175.5).
    - **Retired:** X-FOLD-WHEEL and X-FOLD-NARROW (RI-S: 54 px a notch, 845 / 817); the shipped `font_size: 1`.
      **Renamed:** X-FOLD-UPGRADE -> **X-INLINE-UPGRADE** (class 3): a pull in his junctioned dev tree rewrites the
      shield 1 -> 11 under open tabs, one re-layout per big document, once. **The same:** X-FOLD-RETITLE (VERIFY's
      RB-12), X-FOLD-FONT-COST (now a shield edit), X-FOLD-FONT-MAX. **Declared, class 3:** **X-INLINE-REGAP-COST** a
      change of `page_gap` re-lays out every open view, a clone's too; **X-INLINE-TINY** a page whose header + image is
      shorter than the text line gets the line's height, and calibrate spreads the difference; **X-INLINE-TICKWAIT** a
      shield edit that changes `line_height()` but not the extent pauses the poll's readings up to `REGEOMETRY_S`
      (10 s), the bar's page stale meanwhile; **X-INLINE-CARETKEYS** unbound ctrl+home / ctrl+end / Goto Line `show()`
      a page line's top, and Sublime may scroll to the caret's cell at the line's bottom (RB-I13). **Not arising**
      (the shield and the reserve remove them): X-INLINE-FONT-STALL, X-INLINE-HOSTBAR. **A fact (RI-4, unexplained):**
      `line_padding` 4 widened the viewport 1,751 -> 1,765 for good. VERIFY's "The fold, by your eye and in your trial"
      is retired: the wheel it asked him to judge is gone (54 px a notch); its look, the tooltip and RB-11 move into
      "Inline pages, by your eye".
  - **A Hexadecimal tab reads "Western (Windows 1252)" after a save: harmless, no fix** (batch2 item 3; design §3).
    Western after a save is Sublime's re-detection, no guard: PdfPane sets no encoding anywhere; the put-back's
    retarget and read-back revert make Sublime read the PDF again and re-detect it, and verify.pdf natively opens as
    Western. Which of the two steps re-detects is Sublime's (answered below). Why it is harmless (declared, as the
    design proves it): every save reads the encoding at ITS pre (`gap.hexed`) and nothing caches it across saves, so
    the Hexadecimal flag always matches what Sublime will write (Western: the page text; Hexadecimal: 0 B); the
    buffer holds page lines, never the PDF's bytes, outside a read-back's window, so the encoding never decides what
    reaches the PDF (the rig's 48/48 route-runs, Western and Hexadecimal tabs, the PDF intact); a Western tab is the
    common case, the native open's. What the change removes -- a Hexadecimal tab's lossless round trip of the PDF's
    bytes -- matters only where Sublime writes the buffer's bytes to the PDF: no PdfPane route does; X-API during a
    read-back is declared (X-API-READBACK); PdfPane disabled is Sublime's own. Re-reading as Hexadecimal would cost a
    2.5x buffer per read-back for nothing a route uses. Pins: savenet_probe 251 (a) a hex tab saved, re-detected as
    Western, saved again, then overwritten -- both saves intact with their marks, the page-text words; (b) the
    reverse, the overwrite's 0 B -- "is now empty" (red with `gap.hexed` cached from the open).
    - **Rig (dev rig, 2026-11-18; *Batch 2 (825510c)*), the step that re-detects:** the tab is still Hexadecimal
      through the pre, the post, `name_tab` and the read-back's revert, and reads Western ~225-240 ms later, with no
      event -- the revert's own read re-detects it. The second save and a Save As write every mark; the PDF stays
      intact.
  - **A load start ends the line about why there was no document** (batch2 item 2, built 2026-11-18; design §2,
    attack `~/.claude-scratch/pdfpane/batch2/attack.md`, the coordinator's calls). A kept tab's Reload after "could
    not open", a missing file coming back (Q-ACT's retry or Reload), or a renderer found at last started a Viewer whose
    "loading x.pdf..." sat beside the stale `pdfpane_err` until the first clean render (19-26 s on a big file, RIG-2
    (b)); matches.py's reopen took the loading tab for a kept one. **Rule 2-a:** `Viewer.start()`, where it says
    "loading x.pdf...", erases `pdfpane_err` over `buffer_views` -- not only the live places, so an earlier Viewer's
    page line on a clone whose place this Viewer has not made yet goes too (attack 3-a) -- unless the buffer is stuck
    (S-6, the save state across generations; a belt: the attack measured that a stuck tab never gets a Viewer, S-4,
    on both reload routes). The carried start (a plugin reload) erases nothing; a load that fails again says its
    fresh line at its evidence; 2b's `_checked` erase stays. Rows: savenet_probe 252 -- (a) a kept tab's Reload (its
    clone carrying an earlier Viewer's line; a find key says loading), (b) a missing file back, by Q-ACT and by
    Reload, (c) no renderer, then discovery and rebuild_views, (d) the load failing again keeps `_kept`'s fresh line,
    (e1) a stuck tab, real (a plugin reload in a Save As's gap): Reload starts no Viewer, the line stays, (e2) a
    labelled PLANT -- a Viewer on a stuck buffer, its start keeps S-6's line, (f) a link's line erased at a reload's
    success as on master (only `start()` is new), (g) the carried start leaves the tab's line, (h) Find All's reopen
    reads the loading tab as loading ("not ready yet"), not kept. Reverts: no erase ((a)-(c), (h)), the erase after
    `_kept` ((a)-(d)), the stuck exception removed ((e2)), the erase before `_start_carried` ((g)), `unsay` over the
    live places only ((a)'s clone): each red. findui_probe's F1 and matches_probe's L7 (e) pinned the old line still
    on the tab during the load (L-1's review F1); they now check that the start erased it, then say it again by hand
    so the keys' order (the load's line first) stays pinned.
    - **Declared (class 3):** **2-c** -- the clean render delivery and a reload's success erase `pdfpane_err`
      whatever it says, so they would erase S-6's line; but a stuck tab has no Viewer (attach, adopt and
      adopt_survivor refuse it, S-4), measured on both reload routes ("vouched" and "off/on"), so no render or
      reload runs for it; only a plant reaches it, and `_unsay_err` at those erasers is not built. **3-b** -- a
      rebuild_views attach of a tab whose typed password is being checked: the start erases "checking…", the
      passwordless load fails, and `_kept` writes "needs a password" while the check runs (master's `_kept` line).
      **3-c** -- a clone opened after the S-6 line shows none (master's); a press there reads the tab's line through
      `tab_of`.
    - **Rig (dev rig, 2026-11-18; *Batch 2 (825510c)*):** the only live route is the heir; the old `pdfpane_err`
      goes at the load start; the old `pdfpane_disk` stayed -- fixed in batch 3 (a), confirmed in *Batch 3
      (c51fdca)*. The stuck tab renders nothing and keeps its line; its stale lines beside it, measured as ST1/ST2 in
      *Batch 4 (58d873d)*, are batch 5 (1). **For his eye (declared):** the hex bytes on screen during a big Reload.
  - **15c:** auto-open never acts on a view of a PdfPane buffer, so a Split View clone stays through its first read
    (row 212). That bug ships: **master `7356f85` closes a Split View clone at the first save's re-read**, MEASURED
    3/3 (the rig's MASTER-CLONE run: both views get `on_load`, the clone closed about 45 ms later).
  - **15f:** the hand-over finishes inside the original's `on_pre_close` (`V.finish_hand_over`); the tick and its
    "original stayed" branch are gone. R17 and R17-REAL MEASURED 6/6 each that a closed view still answers
    `is_valid()` with its settings after `on_close`, in either order of `on_close` and the tick, so the tick erased the
    heir's keys and auto-open replaced him (row 215; premise: `on_pre_close` fires only for a close that goes ahead).
    The finish runs for a kept original too (F5), each step guarded (F2), and `on_close` records closed ids so a
    close of both never names a closed clone the heir (F1). Row 17's UNREAL "Cancel after `on_pre_close`" is deleted.
  - **15g (URGENT, MEASURED data loss on `437ae58`):** Close Selected Tabs closes a PdfPane tab with NO
    `on_pre_close` and NO `on_close` (the CLOSE-SELECTED pilot, Nein), so no hand-over ran and the Split View clone's
    ctrl+s wrote 69 B of page lines over the PDF. The closed view answers `is_valid()` False within 100 ms and its
    settings read empty by +215 ms (the pilot's samples). **I1** (its own commit, so it can ship alone): every pre
    asks `V.pdfpane_buffer` -- a live keyed view (listed in some `window.views()`, transient included; never
    `is_valid()`, C-57), an orphan Viewer, or the content (a read-only view, C-58, holding the page lines or the PDF's
    own bytes, named after a PDF: the `.pdf` extension in any case or a header within 1024 bytes, so a deleted PDF
    and one with junk before its header count); the first pre does the work as the keyed view, an unkeyed one for a
    live keyed view (order-independent, the attack's F7) or, with none, adopted on the spot (C-60); a raise there
    refuses a PDF's save at the T-child and lets any other go on (row 217). **I2:** the orphan's `poll()` asks
    liveness FIRST, before its `is_valid()` test that closed it with the marks within 0.27 s, and hands itself over
    on the UI thread, finding the survivors by its buffer key (C-59); `on_activated` and the first text command adopt
    too; every adoption re-tests "no live keyed view" when it runs (row 216). The rescue belt and 15e's alias check
    ask one rule since the merge's review (`savenet.untouched`): the file is untouched when it equals its snapshot,
    begins `%PDF`, or holds a `%pdf` header in its first 1024 bytes AND is larger than any write of the buffer could
    be (`8 × (buffer size at the snapshot + 1) + 4`, `page_line_bounds`' cap, recorded with the snapshot). So page lines
    holding the find panel's host line for a search of `%PDF` are put back (master's review F1; row 218 (c), (f)), and
    another program's new version of a PDF with junk before its header, written in the save's gap, is left -- in a
    Save As too, with no false "that is X itself" (the merge review's row 920; row 218 (d), (e)). Each half of the
    rule, reverted alone, fails its arms.
  - **15d:** G4 removes the refusal's decoy first (row 169's decoy arms). R26's leftover decoys (3/3) were the
    plant's doing, checked in the model: its one-shot restored `_unlink_decoy` as a plain function, not a
    staticmethod, so the post's own removal raised TypeError; a plant that keeps the staticmethod leaves no decoy.
- **His word, 2026-10-25** (A40, A26):
  - **15e:** a Save As onto an existing target whose identity is unknown (`savenet.identity_answer`: a zero
    `st_dev` or `st_ino`, every 9p file; a failed stat, `C:\` against `\\wsl.localhost\…\mnt\c`; R34) snapshots the
    PDF within `RESCUE_LIMIT`; at the post, a PDF whose head is no longer `%PDF` gets the snapshot back, and the
    Save As ends with D-12's line (row 214).
  - **The final review's fixes** (`review314/REVIEW-3.md`): 15b names the PDF without a hold only over a snapshot
    taken right then, else the T-child (R3-1; row 213 (e), (f)); each W1 check pinned alone (R3-4); W1's hardening
    -- a write that takes nothing raises, a pre-1970 mtime, the cut-back's fsync line, no in-place fallback when the
    hold would not close, 71's line saying only what is known (R3-5); the print keeps WSL's folder for the pages when
    only the copy does not fit, and removes a failed copy (R3-6). **On his word (2026-10-25), step 14b:** R3-3, the
    copy-in hash `h0` in the frame, and the first L bytes hashed through the held handle in 1 MB reads against it
    before a byte is appended; size and mtime stay the cheap first gate, the hash decides, so the append is checked
    end to end and R30 (b)'s mtime premise is no longer what holds it (TestW1's copy of another head, same size and
    mtime: refused, nothing appended). MEASURED on the rig from the plugin host (R3-3-time): 0.12 s at 50 MB quiet,
    up to 0.23 s loaded; 0.5–0.95 s at 200 MB, on the UI thread with the rest of W1.
  - **Step 14, W1:** a drive-letter PDF in wsl mode whose tool path is under `/mnt/<letter>/` is flushed on a
    WSL-local copy and its tail appended on a deny-write handle (`savenet.hold_for_append`), one tail rule for the
    flush and the Save As copy: W1-H3's script (traps first, the guarded `mktemp`, `cat | tee | sha256sum` with a
    marker per member, 71/73/74, `frame <rc>` on every exit with mutool's whole output), every check before a byte
    is written, `seek(L)`, write, `fsync` on the held handle and `ftruncate(L)` on it only if the write began,
    nothing raising after the `fsync`; 71 falls back to the in-place write with its line. The spec stays the flush
    script's own JSON string literal (33623fd), not W1-H3's file. The print's whole chain runs on its own copy in
    `print_scratch`, made by `cp` inside WSL and never copied back, through the job's runner, so a Cancel kills the
    marks' write (W-7). **Timed** (`tools/harness/w1_timing.py`, W1's own steps through `wsl.exe` on /mnt/c, one
    mark, 3 runs, the machine loaded at 18–19 by other work): 1 MB 0.37–0.38 s, 10 MB 0.64–0.78 s, **50 MB
    1.98–2.08 s**, 200 MB 7.02–7.38 s — W1-H3 LOADED measured 1.94–2.14 s and 6.21–6.69 s (with its 0.06–0.2 s
    append left out); quiet, W1-H3 measured about 1.1 s at 50 MB with the append, not re-timed here.

**Found on the way, in the code that ships today (master), his to decide** (REPORT's open decisions): a removal
matched by contents and the first quad deletes a two-line highlight for the one-line one that shares its first line
(round 1, MEASURED); a direct-dictionary annotation's edit or removal changes nothing, and reports either a false success
(`CHANGED 1` / `REMOVED 1`, round 2 and the review's six cases, the edit appending a rewrite of the same dictionary,
the removal leaving the file byte-identical) or a silent no-op (`CHANGED 0`, H2's control), both MEASURED; and
`str.splitlines()` in `annotations()` cuts a note holding U+2028, U+2029 or U+0085, so master's delete removes nothing
(round 3's K1, MEASURED) — one line to fix on master; and a note or author holding a character outside the BMP
(an emoji, CJK Extension B) is never edited or removed, since the spec's ASCII JSON spells it as a surrogate pair that
MuJS keeps as two characters (the review's F2, MEASURED; fixed on this branch by putting the spec into the script).

**Declared residues** (README says what a user sees; `BRIEF.md`'s list is the whole one): W before U on a read-only
PDF; the sharing-violation text in U; Overwrite writes nothing; a view Y has not reached meeting a focus-lost close
(one false *has been deleted* box and one Save As dialog); the T-child's cascade where IX cannot hold (another
program writing the PDF and sharing writes, a filesystem without share modes, a deny-write handle on a PDF over
`RESCUE_LIMIT`) and on every Linux and macOS refusal (D-9, unmeasured);
a deleted PDF's Ja refused; D-12's misses (`\\wsl$` against `\\wsl.localhost`, 9p aliases, `C:\` against
`\\wsl.localhost\…\mnt\c`) and its false "same" (Samba across datasets, a cloned volume); a typed Save As onto a
case spelling takes the own route; F9 (Sublime's failed in-place write truncates an existing target, which PdfPane's
copy then repairs); a target of whitespace or NULs with at most 4 other bytes is taken as no document; an unlistable
case-sensitive folder folds the case; a direct dictionary is shown, never changed; an old mirror's edit or removal,
and an op that no longer fits, are orphaned with their text in the console; a hidden op keeps the tab dirty until a
save tries it; another package's `on_pre_save` editing the buffer after PdfPane's; the find panel's decoys gone from
a save's pre to its end; a G′ record open at a close on an unmeasured route; FAT, exFAT, cloud drives and symlinks
unmeasured (D-17). Added by 15g: after a plugin reload an orphan's marks are gone with it -- route 3 still guards
the PDF, and the adopted tab has no marks; with I1 alone (no I2) the orphan's own poll closes it within 0.27 s, so
the PDF is guarded and the marks are not; a kept tab's marks (no Viewer) survive a hookless close only if its closed
view's settings can still be read at the survivor's first event (the attack's F4, unmeasured; measured closed views
read empty by +215 ms); the orphan's reading place (page, zoom, invert) goes when its closed view's settings are
unreadable, its marks, path and password coming from its Viewer; another package that clears read-only on a PDF tab
defeats route 3 (F6), C-58's trade -- without the read-only test a writable text buffer of blank lines Saved As over
a PDF would be diverted, his call; a Save As from a survivor no event has adopted yet tests the target (F8): onto a new
name it writes the page lines there (the source PDF untouched), onto another existing PDF it is adopted as that PDF and
Sublime's overwrite confirmation is ignored; a tab whose view no window lists for one tick (a drag between windows,
unmeasured) is re-tested on the UI thread before it hands over; the poll walks every window's views for every Viewer
at each tick, on the async thread. The design's declared residue of a dragged tab reordering the pres is closed by
F7. And the same hole is open WIDER on master `7356f85` (code read; the rig to confirm): it has no hand-over at all,
so once the original closes by any route, ctrl+w included, a save of its clone writes the page lines over the PDF.
Found by row 218: mutool writes no mark into a PDF it had to repair ("Can't do incremental writes on a repaired
file"), so a mark on a PDF with junk before its header is refused as a failed write. Added by 15f: a close that takes both views may start the heir's Viewer that the heir's own
`on_pre_close` stops moments later (F6, accepted); the close routes not measured -- the tab menu's Close Other Tabs and
Close Tabs to the Right, Quick Switch, `close_file` or `close_all` from another package -- rely on `on_pre_close`
firing only for a close that goes ahead (F3); a tab dragged to another window, with a clone (R45, his hands: if a drag
fired `on_pre_close` and the view lived on, its Viewer is closed there today, tick or not); and another package
whose `on_pre_close` raises before PdfPane's skips PdfPane's hand-over, since 4213's `run_view_callbacks` catches
nothing (PdfPane's own steps are guarded so that it never does that to the others). Added by 15a: a PDF rewritten
again and again (a running `latexmk -pvc`), or one whose identity
changes during every read, keeps a read-back's hold, and its marks refused, for as long as it does (R3-7: declared,
and the right wait); a change within the identity's granularity (FAT's 2 s mtime, the same size) is not seen. Added
by 15b (R43 (c), MEASURED 3/3): another program's handle closing in the few milliseconds between the naming and
Sublime's open lets the write land on the PDF; the snapshot belt restores it, and Sublime's "changed on disk" box
follows about 2.8 s later. Added by the review's round 1: a Save As started by another plugin's API inside a plain save's gap
writes page lines at its target with no line (the review's F7; the dialog's route is measured out, R31 (a), and rule
3's third case that would refuse it stays deleted); a mutool run killed by its 120 s timeout after its save
writes its additions again at the next save and orphans its edits (F6 (c)) -- **with a real trigger**: P13 measured
the flush at 50 MB on /mnt/c through WSL at 112.8–123.7 s, and the reopen after the save adds to it (round 2, N3).
Not built: a killed mutool's buffered stdout is lost (MEASURED: `b""` after the kill, and `subprocess.run` gives
`None` on POSIX), so its SAVED cannot be read; a marker file the script writes after its save does survive the kill
(MEASURED), which is a construction for his word. One whose reopen of the saved file fails books no new mark, so
ctrl+z cannot take it back (F6 (d), simulated only); an edit and a removal made through the same page of an object
that is in two pages' /Annots send the removal only (M7), so the object keeps its old text on the other page with
no line (round 2, N4; such files are rare, o7); a
serial-keyed note panel across its tab's close still reads "gone", since `booked` is not handed over (K8); a Save
As target's line keeps its remedy, "save again when it is back", for a target that was never there (F3). Added by
15e: if another program (latexmk) is rewriting the PDF in place between a Save As's pre and its post, the PDF's head
can be momentarily not `%PDF` there, and the snapshot of the PDF as it was is put back over the new output with
D-12's line -- the S1 belt's own race, now on this path too (review round 3, R3-7); and a Save As onto a target of
unknown identity over `RESCUE_LIMIT` takes no snapshot, so its page lines can still
reach the PDF through such a spelling, and the copy then repairs it (A15). Added by W1 (design §14.23.14.1's list):
a power-loss zero fill or a partial tail of 1 KB or more leaves a PDF mutool repairs on read and PdfPane cannot save
again (not a regression: today's in-place save has the same exposure); a tail cut only in `%%EOF` reads as the new
revision; a SIGKILL'd script, or a signal inside `mktemp`, leaves its copy (or an empty file) in the distro's `/tmp`,
cleared at boot on systemd distros only; the VHDX grows by L per save; any failed copy-in takes today's slow in-place
write; a full host disk while the VHDX grows may remount the distro read-only (untested); **the 120 s timeout is the
size ceiling, about 2–4 GB**; a print without `print_scratch` keeps today's slow chain; a program holding the PDF
open for writing makes W1 refuse "held"; native mode on shares is unmeasured; and **W1 runs on the UI thread: about
1.1 s at 50 MB quiet, about 2 s loaded, and the ghost-window risk from about 200 MB** (7.0–7.4 s loaded, D-16),
14b's head hash adding 0.12–0.23 s at 50 MB and 0.5–0.95 s at 200 MB. The
script's SAVED check is doubled on Windows' side, so the script's own check alone can be removed with every test
green (its revert passes; both removed, the no-SAVED test fails).

**2026-10-20: saves on a hybrid-reference PDF no longer hide earlier saves — 923 tests, 27 probes** (`b094972`;
reviewed GOOD with its own resolver, mutool, poppler and Ghostscript). mutool 1.23.10 copies the previous trailer's
/XRefStm into the classic table an incremental save appends (MuPDF bug 707559, fixed upstream in 1.24.0). On a Word-style
hybrid file such as slides.pdf, ISO 32000-1 §7.5.8.4 then has a reader search the ORIGINAL cross-reference stream
before /Prev, so whatever an earlier save rewrote and the newest did not resolved to the original: a save that only
edited a note took every note saved before it off its page, the document's own edited note went back to its old text,
and print copies lost the marks — while every script reported success. Found by the save net's flush measurement
(R9/R9b). Every script now saves through `saveIncremental()` in `_OPEN_JS`, which deletes /XRefStm first, as MuPDF
does upstream; rewriting the page per save was measured insufficient (indirect /Annots, the document's own notes, the
bake). Non-hybrid files: byte-identical output. **Not healed:** a file the old code already damaged keeps its hidden
notes hidden (the bytes are still in it); recovering them would be its own feature. Debt: write_probe's hybrid section
stops at its first FAIL with an IndexError (it still exits 1).

**2026-10-19: three small fixes — 914 tests, 27 probes** (`4bce0d6`, `d80b03e`, `ab3c58a`, `44399ab`; two review rounds).
`poll()` reloads a PDF whose mtime changed in EITHER direction, as the render worker already judged staleness:
before, a PDF replaced by an older-mtime copy (cp -p, rsync -t, unpacking an archive, Explorer's copy-and-replace)
was never reloaded. Size stays out of the identity, matching the worker. *Export page as PNG* and *Extract Text*
pass the tab's password: both failed on every encrypted PDF. `reload_probe.py` and `extract_probe.py` are new,
`export_probe.py` gained an encrypted case; three probes' no-reload guard (`mtime = inf`) held only under `>` and
now stubs `_complete_on_disk`.

**2026-10-18: the save net's kept tab is built** on the branch `save-net-371` (live `71f10e4` plus
`save-net-1`, then the build; *"The save net, stage 1"*, the kept tab, above), for review and the
dev rig's B1–B5 (VERIFY §10a). It fixes three of the live findings below on that branch: a
project's PDF tab gets its pages (K6, R7), a restored encrypted tab is asked in place, a linearized
one too (K2, F5), and a tab whose load fails keeps its marks, dirty, and reopens by *PdfPane:
Reload* or when he looks at it after its file changed. Sublime's own restart box stays (F-BOX,
accepted; B20). 955 tests, 26 probes; `savenet_probe.py` 268 checks.

**2026-10-17: *Export page as PNG* writes the document's own colours — 914 tests, 25 probes**
(`9c6492f`, his Q8). With `invert` on it wrote `mutool draw -I`, the plain inversion: neither the
document nor, under the default `invert_style: "scheme"`, the tinted page the tab shows (white
255 → 0, tab (51,59,68)). An export goes into someone else's document, so it now renders as print
does, never the tint or the inversion. `export_probe.py` (real backend) fails 8 of 20 on the
revert; reviewed GOOD. (It dropped the password, so it failed on an encrypted PDF: fixed 2026-10-19, below.)

**2026-10-17: the password prompt of a restored tab works again — 914 tests, 24 probes** (`48edad6`,
`c07edea`, `f191049`). Sublime loads a package's files in alphabetical order and RE-RUNS a module
another one already imported (4213's `reload_plugin` → `importlib.reload`), so `viewer.py`'s own turn
reset the `prompt_password` hook `pdfpane.py` had assigned into it: since `109cb9a` (2026-08-19) a
restored tab of an encrypted PDF was closed with "could not open … needs a password" and nothing
asked. viewer now looks the hook up in `pdfpane` at the call; `loader_probe.py` runs the real loader
(6 of 13 fail without the fix). Two review rounds; the dev rig showed the panel after a hot-exit
restart 3 of 3, none at `2792a65` 3 of 3. Still without a prompt: a document whose `/Encrypt` lies
outside the last 64 KiB, or whose probe fails for another reason (they re-enter `unlock()`'s gate).

**Also confirmed live on the dev rig 2026-10-17, at `2792a65`, not fixed yet:**
- A PDF tab restored by a project opened MID-SESSION gets `on_load` but no Viewer, and about 2 s later
  shows the PDF's bytes as text for as long as it stays open (native opening's rule 2a is its fix).
- A hot-exit restart raises Sublime's "Has changed on disk. Do you want to reload it?" for every restored
  PdfPane tab with unsaved marks whose file exists, Reload focused; one Enter puts the PDF's bytes into
  the tab (it stays dirty).
- After PdfPane is disabled and enabled (its own `ignored_packages`), the commands keep using the
  viewer module from BEFORE (the package object keeps its submodule attributes), while `sys.modules`
  holds a new one — so a Package Control upgrade may run new code against old modules until a restart.
  Saving `viewer.py` alone while tabs are open re-runs it in place and resets its registries (modelled).
Evidence: `~/.claude-scratch/pdfpane/hook-fix/`, `native-open/rig/`, `save-net/rck/`.

**2026-10-16: print landed** (*"Print: the pages, the way Sublime prints"*, above) **— 902 tests,
23 probes.** Reviewed in seven rounds; the dev rig's J1–J8 passed 3 of 3 and re-measured the speed
on his machine (MuPDF 70 pages in 11 s, 338 in 68 s, quiet). VERIFY §9 is his, in his own editor.

**2026-10-17: the save net's stage 1 is built** on the branch `save-net-1` (*"The save net, stage
1"*, above), for review and the dev rig's A1–A8; stage 2 waits for his decisions. It fixes every
loss in the next paragraph, and the two measured since: a marked PDF that cannot be written
(read-only, held by another program) loses its marks to `ctrl+w` and *Save* or to *Exit* with hot
exit off (`unwritable/`, 3 of 3 each).

**Known data loss, found 2026-10-16 and confirmed live on the dev rig at 0ea7950** (the save net's
own design is next, before native opening): a PDF renamed under its open tab (the palette's *File:
Rename File* or the side bar's *Rename…*) and then saved with File ▸ Save is written over with the
page lines (138 bytes); the same with a pending mark and ctrl+s, whose message then says the vanished
file "is unchanged"; File ▸ Save on a PDF above 256 MB (`RESCUE_LIMIT`) destroys it (283 MB → 6
bytes); File ▸ Save after the PDF was deleted creates a 138-byte junk file; a mark, the original
closed with *Don't Save*, then its Split View clone closed with *Save*, loses the PDF and the mark
(since 2026-10-25, above, only the mark: the clone's save is diverted, modelled, not yet on the rig).
A clone's own save while the original is open is safe (Sublime runs `on_pre_save` for every view of
the buffer, the original first). Evidence: `~/.claude-scratch/pdfpane/save-net/live-check/`.

**2026-10-15: box 25 landed — 788 tests, 21 probes.** A PDF tab wears its own window's
colour scheme, a project's included (item 1, step 4, *"Box 25"*); checked on the dev rig
(`Git Repos/PdfPane-DevRig`) from readings and recordings, 3 runs of 3 per §8f line. The
paragraphs below are the state of 2026-09-23 and stand as written.

**761 tests, 20 probes** since 2026-10-01: a page the backend cannot draw now says WHY
in the console — `could not render page 69: too many separations` — on the plain and the
tinted path, with a death or timeout said first natively and ` (exit N)` beside the line
through wsl.exe, which reports SIGKILL/SIGTERM as a bare 9/15 (measured); the status bar is
unchanged (his decision: console only). Commits `9ca4071`..`06f1c4e`, three review rounds;
`render_fail_probe.py` is the new probe. **733 tests, 19 probes** before it (705 on
2026-09-13; the accent fix added 23, the keymap 4, the README pins 2.) **HEAD `2119695`.** The commits of this round, newest first:

| | |
| --- | --- |
| `2119695` | the restore reads the reader's position in the pre-hook; Find in Files leaves the swap list |
| `be65c5b` | VERIFY follows the code: two recipes it made unreachable, four new boxes |
| `c3874e6` | `left`/`right` scroll the page; a revealed caret is not the reader; the panel swap |
| `d460839` | copied text leaves the two ambiguous accents standing |
| `e93ffce` | the §8 sitting recorded, and what a portable 4213 could measure |
| `8deb5b0` | what his sitting found: composed copies, six find-panel fixes |

**His §8 sitting happened, and it paid for the wait.** He worked through §8b and §8c in
the editor and ticked them with notes beside the boxes. **Four of those notes were
defects**, the round that followed found **two more of the same kind** in the find
wiring, and it found the reason 361 green checks had stood over all six. Everything is
fixed, in the tree, and green. Each one, with his words, is in *"§8 in the editor, and
the round it started"* below; every box he ticked is one row in `docs/VERIFY.md`'s
*Answered*.

| his note | what it was | where the fix sits |
| --- | --- | --- |
| §6 *"`¨a` is not being handled in copy"* | mutool emits a standalone accent BEFORE its letter on a page with no composed glyph | `pdftext.for_export`, at both copy exits |
| §8c *"not reacting on it. Instead, The buttons don't act anymore, as (I guess) Sublime is stuck in the current selection"* | In Selection clamps every search into the park, and a typed landing there was read as a fallback signal | `findui.IN_SELECTION`'s wording, the note the search defers to, and the `anomaly` guard in `landed()` |
| §8c ctrl+h *"nothing in status bar"* | Sublime's own *"N characters selected"* painted the transient line over a tick later | `viewer.set_find_status`, on a key of its own |
| §8c the click *"jumps"* | rule 10's re-park had no restore with the panel closed | `findui.landed` restores either way |
| §8c the arrow after it *"jumps"* | `left`/`right` reached Sublime's own `move` on a caret pages away, and the stray branch read Sublime's post-reveal viewport as the reader's | the three keymaps bind them to `pdf_pane_scroll`, and `findui._REVEALING_COMMANDS` decides the restore — item 1's *"the arrow after a stray click"* below |

**A rig exists now** (`../PdfPane-Rig`): it drives a real, portable build 4213 from
outside and answered ten of `docs/VERIFY.md` §8d's fourteen measurements — two of them in
half — including the two this
file was waiting on — the one beside `Viewer.busy()` and the one beside
`viewport.BOTTOM_SLACK`. What it can **never** answer is a limit on automation, written
down below; everything in that class is his sitting's for good.

**The rig's stage 1b began on 2026-10-10.** Its first batch answered five of VERIFY's
`[rig]` boxes and narrowed two, and it found one live bug: a PDF tab never wears a
project's colour scheme, because an output panel does not inherit a project's settings.
It also measured that the Find menu's rows reach the command hooks on 4213. That retires
a premise this file and the code's comments rest on in many places. All of it is in
*"Stage 1b, batch 1"* below.

**Next, and all of it in his hands:**

* **The boxes left in `docs/VERIFY.md` §8c**: the ones that confirm a fix with one
  press — the arrow key among them now, as a fix to confirm rather than a defect to
  report — the five the round opened, and two standing requests. §8d keeps six, all of
  them things a rig cannot reach.
* **One copy, off `verify.pdf`'s OT1 page** (VERIFY §6). The accent fix is green in the
  harness and has never run in an editor, which is where his `¨a` came from.
* **The arrow key after a stray click is BUILT** (2026-09-23, item 1 below), both halves:
  the keys bound and the restore rule. It was designed first, as a rule should be — the
  rig measured which commands Sublime reveals for, and the answer is not guessable from
  the kind of event (`expand_selection` reveals, `select_all` does not).
* **Nothing from the §8 round is waiting on him** (item 3 still holds older decisions of his: the recompile pixels, pyyaml, the annotation-on-a-link tooltip). He settled all five on 2026-09-23, under *"Decided by
  him"* and *"Decided too"*: In Selection stays as it is (his reasoning names the real gap,
  page text selection), a foreign panel is swapped for the find panel, ctrl+i in the field
  stays Sublime's, copied text leaves the two ambiguous accents standing, and `fold`'s
  accent rule is a follow-up. He then asked for both halves of the arrow-key jump — the
  keys bound, and the restore rule — and for `left`/`right` to scroll the page while we
  were there; **all three are built and green** (item 1 below).

Then his follow-ups (the list after item 5, with *Find All as a list of every match* the
newest), item 2's note editor, item 3's decisions, and M5.

## Where 2026-09-13 left it — the build record

**Overtaken on 2026-09-23 by the block above**, in two lines only: the count was 705 that
day and is 728 now, and *"None of it has been confirmed in the editor yet"* was true then
and is not now. Everything else here is what that date built, and stands.

**705 tests, 19 probes.**

**Sublime's own find panel is PdfPane's find UI, and all of it is built:** item 1's seven
steps below, design B′, "the decoy line". Each step's "Built" note says what the code
does and where it differs from the plan:

| step | commit |
| --- | --- |
| 1 — page titles, empty page lines | 83b66b3 |
| 2 — buffer groundwork | 8799d78 |
| 3 — the decoder | 8089b01 |
| 4 — the colour scheme | 1b71045 |
| 5 — the wiring | b884eb0 |
| the clone fix | 51a8f5a |
| 6 — the edge cases | a9dbae8 |
| 7 — the docs | the commit that carries this section |

Every step went through an implementer agent, my review, and one to four adversarial
reviews, and every check was revert-checked. **None of it has been confirmed in the
editor yet.** That is next, and it was his choice to wait until everything was built.

**Next: his sitting with `docs/VERIFY.md` §8.** It gathers the editor checks of steps
1 to 6: 75 checks in the order he would do them, each with what a working run looks like
and the log line that answers it. Several README sentences depend on those answers, and
their §8 boxes name the sentence to change. What the sitting finds goes into this file
and leaves VERIFY. After it come his follow-ups (the list after item 5, with *Find All as a
list of every match* the newest), item 2's note editor, item 3's decisions, and M5.

## Where 2026-09-11 left it

**520 tests, 17 probes.** *(Updated 2026-09-12, while planning item 1 below.)*

**§08 of the UX review — its whole ordered plan — is finished, measurements included.**
It is a FIVE-item list (this file said "three of six" for a fortnight; count the artifact,
not a summary of it). Items 3 and 5 shipped on 2026-09-07 and both of item 5's
measurements were answered in the editor on 2026-09-08.

**He worked through `docs/VERIFY.md` himself on 2026-09-11** — 23 boxes confirmed, one
real finding, three ideas, and three ticks that turned out not to be passes. The next
section, *"The VERIFY round of 2026-09-11"*, has all of it.

**§08's answers opened a second round of questions about the same surface; three were
left open, and are now dropped.** They were `docs/VERIFY.md` §4, *Phantoms in the prompt*,
one press each with a find prompt open. **He dropped them on 2026-09-12**, together with
§04's mode chips, when the native panel became the only find UI and the prompt a
fallback (item 1 below). They were also the measurements behind one of the note
editor's two candidates, the phantom preview: if that candidate is ever chosen, they come
back with it.

**What IS measured:**

* **A declared `width` applies in a panel phantom, to the pixel** — on Sublime's panel
  (2026-09-08) and on OUR prompt (2026-09-11, `element 'input:input'`, the same
  120.0 px). §04's mode chips get a real fixed-width column.
* **`color(var(--foreground) a(0.12))` renders in a panel phantom** — the first use
  anywhere in the package of the scheme variables §02 of the review argued for. A chip
  can take the reader's own colours instead of a literal computed from `view.style()`.
* **The input panel's box does NOT grow with its text** — only with a phantom. So the
  note prompt promises `shift+enter` and then hides what you type. That is a live defect;
  what to DO about it is open, and two candidates are listed below with neither chosen.
* **A phantom at `Region(0, 0)` HOLDS when the reader types.** This is the good one. It
  removes the M7 design note's only complaint about controls in the prompt — *"has to be
  re-placed as the query changes"* — so a **left-anchored** chip row is *better* than the
  end-anchored design that was already recorded, not a fallback. Two controls there are
  each separately clickable (2026-09-11).

**Never answered, and dropped with the chips on 2026-09-12 (VERIFY §4):** the right-hand control AGAIN, with a query typed first — the
2026-09-11 run was on an empty prompt, where the probe's "end of the text" is offset 0,
so both controls landed on the left and the question was never tested; where a click to
the right of a phantom lands; and the label readout.

**Fixed 2026-09-11 on his go-ahead:** Sentence over a list without full stops now gives
one item — see the next section; `docs/VERIFY.md` §6 asked for it on a real document, and
it came back confirmed with the `¨a` finding beside it (2026-09-23); §6 is gone with the
tick.

**Also fixed 2026-09-11, on his request: ligatures in copied text.** Measured first — only
Poppler ever passed a ligature code point on, and MuPDF never did — then spelled out where
text leaves PdfPane. See *"Ligatures in copied text"* below.

**`tests/fixtures/verify.pdf` landed 2026-09-11** — *the* verification fixture: 70 pages,
one edge case per page, each named by an outline entry so `ctrl+r` jumps to it, a
manifest `verify.json`, and a byte-identical rebuild (`docs/TESTING.md`). **It exposed a
real defect, and he chose to fix PdfPane rather than work around it:** its failed page
also stops MuPDF's text extraction, a chunk comes back short, and `_deliver_index` marks
the WHOLE document unsearchable. Any real PDF with one such page loses search. The fix —
a per-page fallback for text, the way rendering already has one — **was built the same
day**: see *"A page mutool stops at no longer takes the document's text with it"* below.

### The next part is NOT a queue to pick up. It is a decision, in this order

1. **Plan Sublime's native find panel into PdfPane** (his decision, 2026-09-12). **Where
   the planning stands (2026-09-13):** the plan is complete. All seven steps are written
   below under *"The plan, step by step"*. **Built 2026-09-13, all seven steps, in the
   plan's order (his decision)**, each following the same routine: an implementer agent,
   my review, adversarial reviewer agents, then the commit. **What shipped:** the README's
   "The find panel" section; the steps' Built notes below; the editor checks in
   `docs/VERIFY.md` §8, which he works through next. The original entry follows. His design B′, "the decoy line": the panel's buttons dispatch nothing, so
   a folded, invisible suffix of query variants on the shown page's number line lets the
   LANDING of Sublime's own find say which button or toggle was pressed, and PdfPane's own
   search does the searching. One line per page and PdfPane's engine — its folding and
   cross-row phrases — are both kept. The approach, its measured rules and the handler are
   in `../PdfPane-Brainstorming/native_find_panel.md`, worked out in a separate session
   against the probe package `%APPDATA%\Sublime Text\Packages\NativeFindProbe`. **That
   document describes the approach, not an implementation plan** — his words; making the
   plan is next session's work. Rule 10, *"a landing `View.find` cannot reproduce is never
   acted on"*, was added to it on 2026-09-12 after a click that selected the fold was read
   as a toggle. To bring into the plan:
   - **no `find_ui` setting** (his decision, 2026-09-12, which reverses the opt-in first
     recorded here: *"The prompt option was only invented because the native panel had
     useless buttons"*). The native panel is the find UI for every reader. The prompt
     stays only as the internal fallback the self-check sends a tab to (below build 4149,
     the model of Sublime's find failing, vim modes), with a status message naming the
     build. The `bar` mode goes too, and step 4's colour scheme applies to every PDF tab;
   - his self-check and a fallback to the prompt: the anchor prediction on EVERY keystroke,
     rule 10 on every landing, a landing in the current set treated as "the model is
     wrong", a visible fallback that names the build, and a gate on build 4149+ (the
     `FindFlags` it reads options with);
   - the edges agreed to be handleable: In selection, `ctrl+i`, the replace panel,
     `ctrl+d` / `find_under` / `find_all_under` (and their Find-MENU entries, which the
     pre-hook never sees but the landing table decodes by position), vim modes (detect and
     give that tab the prompt), a narrow edit command for the suffix (`pdf_pane_replace`
     rewrites the whole buffer), the per-keystroke rebuild of the text-point cache (measure
     it on his 782-page file), a generated colour scheme in `Packages/User` that follows an
     `auto` light/dark scheme, and the page syntax and `buffer_is_ours` accepting the
     suffix. Measured on Windows, build 4200, only.

   **Decided while planning, 2026-09-12** — the plan itself is not written yet; these are
   its inputs, each agreed one at a time:
   - **The keys stay replaced where a binding can replace them** (enter, shift+enter, f3,
     shift+f3 while the panel has focus). His condition: *"having two paths means they must
     behave the same by construction. If F3 walks differently than 'Find', it is a crucial
     inconsistency."* So ONE entry point, `findui.act(window, verb)`, verb ∈ next / prev /
     all / research, called by the key commands and by the landing decoder alike. Inside
     it and only there: the query (read from the widget), the options (ONE stored state
     per window, written only by decoded toggle landings; the toggle commands going past
     are a cross-check, and `panel_flags` stops being a source), today's "enter straight
     after typing" restart, and the timing (+0 ms always). Scroll and the suffix move
     happen only in `reveal_hit`. Held by a wiring test and a key-vs-landing parity test,
     both revert-checked. The one known asymmetry: a button lets Sublime scroll to the
     host line first; the +0 ms reveal makes the end state identical.
   - **Every other find press LANDS** (amended the same day): the panel bindings need
     `panel_has_focus`, so F3 with the panel closed or unfocused, and Find All's key, reach
     Sublime's own `find_*` — where a hook replacement is recorded NOT to take (*"Adopting
     it properly"*, below). Under B′ the hooks stop replacing `find_next` / `find_prev` /
     `find_all`: they run, land, the pre-hook's name gives the verb, and the decoder calls
     `act`. `_find_afterwards` goes. One `act` per press by construction.
   - **Decode in the landing's frame, act at +0 ms.** In the frame: classify, rule 10,
     infer and store the options, the typing self-check, refold, x to 0, re-park — no
     vertical scroll, no search. Landings are queued (two clicks are two steps); typing
     coalesces at 180 ms as today.
   - **The host line is the reader's page**, set at panel open and moved only by
     `reveal_hit`, never on scroll. At fit-width a page is taller than the viewport, so
     mid-page NO number line is on screen — the common case — and Sublime will scroll to
     the host on every landing. So **after every landing the viewport is PdfPane's
     decision** at +0 ms: the reveal target, or the viewport from BEFORE the landing
     (typing: recorded in the widget's `on_modified`, which precedes Sublime's search;
     buttons: the viewer's last poll). `act` starts from that remembered viewport, not
     `self.visible` — `start_search` begins at `current_page()`. The self-check's anchor
     prediction follows rule 1's origin through our own suffix moves.
   - **The suffix lives as long as the tab has a query**, not as long as the panel is
     open — a closed-panel F3 needs decoys to land on. The panel closing collapses the
     selection. **Escape** (`hide_panel {"cancel": true}`, pre-hook) dismisses AND clears
     the bands, as the prompt's `cancelled()` does; the suffix stays, so F3 re-finds. Any
     other `hide_panel` collapses and keeps the bands. The viewport is recorded exactly
     in the pre-hook and put back at +0 ms if Sublime's cancel moved it.
   - **The page header is folded in, as a step BEFORE B′** (his, *"fold it in before
     B′"*): the `  3 / 338` text drops and the lines stay, empty (item 3 below has the
     header's constraints). Sublime's find then has nothing to hit but the suffix — rule
     9's cause, the `find_highlight`-on-digits item and ctrl+a's `1 / 338` all go.
     `buffer_is_ours` compares the buffer's size exactly (n − 1 newlines, plus the host
     line's space and suffix once step 2 lays one); the syntax scopes the suffix as
     hidden instead of dimming numbers.
   - **Step 0 is measurements in his editor** (done 2026-09-12, results below), before anything is built: typing mid-page
     with the host line off-screen (does a frame flicker per keystroke — the biggest
     risk, because it is the common case); what escape/cancel restores; the suffix moved
     outside a find command's frame; a landing after a page move against the tracked
     origin; whether replaced keys drop queries from the panel's ↑/↓ history; an empty
     line's rendered height against today's; whether minihtml honours a px line-height
     exactly.
   - **A tab that stops being the target loses its suffix at once** (Q5); F3 back there
     re-lays it. His reason: *"keeping it in the old one could introduce edge cases that
     break the search."*
   - **F3 / shift+F3 in a PDF tab are bound again** (his *"restore F3 now"*; see below).
     This amends the "lands" bullet above: F3 with focus in the tab — panel closed, or
     open but unfocused — is a REPLACED key through that binding, not a landing. What
     still lands: the panel's buttons and toggles, typing, Find All's key, and the Find
     MENU's entries (a menu dispatch was taken to reach no hook (measured only for File ▸ Save, on 4200, 2026-08-26; on 4213 Find Next, Quick Find, Quick Find All, Quick Add Next and Replace… all reach a pre-hook, measured 2026-10-10 — *"Stage 1b, batch 1"*; the rest of the menu is unmeasured there)). The suffix's lifetime is unchanged,
     but its reason narrows to those last two: without decoys, a menu Find Next finds
     nothing — cleanly "Unable to find" once the header has emptied the lines.

   **Step 0, measured in his editor on 2026-09-12** (NativeFindProbe rounds 17 to 17h;
   every answer is his eyes plus the log):
   1. **Typing and clicks mid-page.** Sublime scrolls to the decoy line on every landing (it
      centres a found line). Putting the view back is invisible when it takes. It must be
      set at **+0 ms, verified at +16 ms and set once more if lost**: at +0 ms alone about
      half the attempts did not take (cause unknown; a lost set is applied late, at the
      next press), and waiting 16 or 50 ms takes every time but paints the jump — *"[16]
      and [50] are not an option. They flicker."* Not the smooth scroll: `scroll_speed` 0
      changed nothing.
   2. **Every event of ours restores the view**, not only landings. Clearing the query moves
      it without any landing (a minimal scroll, the line to the top edge) and is put back
      the same way.
   3. **Per event, never per time window.** An older restore's bookkeeping suppressed a
      newer one (a probe bug, 17f, fixed in 17g).
   4. **While a restore is pending, nothing reads the view as the reader's position** —
      neither the poll nor a keystroke; both take the pending target, and a restore is
      resolved once verified held. A keystroke outrunning a restore made the probe
      "restore" to the displaced view (17g, fixed in 17h): *"no jump anymore, even when
      aggressive."* With PdfPane's asynchronous search this is the ordinary case.
   5. **Moving the decoys inside the `show_panel` pre-hook kills search-as-you-type** for the
      whole panel session: no landing, no match highlights. Moved one tick after the panel
      opened, typing lands. So the host line moves after `show_panel`, never in its
      pre-hook.
   6. **Typing landings are not guaranteed.** The first keystroke into an empty field never
      landed (Sublime highlighted the matches and moved no selection). The typing flag has
      to expire on its own, and the self-check cannot demand a landing per keystroke.
      Highlight matches on or off made no difference.
      **On 4213 it DOES land** — one landing per letter, decoded `predicted=True` (the rig,
      2026-09-23, `../PdfPane-Rig/ANSWERS.md` item 1). This item was measured on 4200 and
      both readings stand: the builds differ. What survives is the rule — a landing per
      keystroke cannot be demanded, so the flag still expires on its own — and what moves
      is where the typed signal is judged (step 5, *"The typed signal"*).
   7. **Escape** (`hide_panel {"cancel": true}`) puts nothing back: selection and view are
      unchanged.
   8. **Moving the decoys outside a find command's frame does not scroll** (*"no move"*), so
      an asynchronous `reveal_hit` may move them.
   9. **The origin after a page move.** The first keystroke is reproduced from rule 1's
      origin tracked through our own edits (both readings of a point at a replaced
      region's start agree); later keystrokes search on from the previous hit.
   10. **Replaced keys keep the find history** — enter through PdfPane's binding and the
       Find button both leave the query in the panel's history (*"history works, for either
       way"*).
   11. **An empty line is exactly as tall as a numbered one** (80.0 px against 80.0 px with
       the same block below), and a click on it still puts the caret there, so the page
       lines can be emptied without losing click-to-focus.
   12. **minihtml does not take a px line-height as the exact row height.** One 11 px row at
       `line-height: 16px` adds 19 px, 13 px text at the same line-height 20 px, three rows
       48 px, the natural line-height 18 px — identical at +400 and +1500 ms. So the header
       cannot be sized by arithmetic: it is uniform only while its markup is identical on
       every page (one row, one font size, no wrap), and `calibrate()` absorbs whatever that
       height is. Open for the header step: a glyph from a fallback font in a section title
       might make one page's row taller. *(Answered by round 18, item 13: the header moved
       into an inline phantom, where it costs no height at all.)*

   **Round 18, for the header step (2026-09-12, NativeFindProbe; his eyes plus the log, at
   `line_height()` 18).** His decisions first: the title goes in an **inline phantom on the
   page's empty line**, the strip above the page (*"let's check the inline phantom, so it is
   above the page"*), and it says the page number and the section (*"Number plus
   section"*).
   13. **An inline title costs no height.** 11 px, 13 px, a `var()` colour, and a title with
       CJK and an emoji all measured +0.0 px against an empty line. The control, the same
       title in two rows, grew the line by 9.0 px, so growth would have shown. So the gap
       between pages stays as it is, `Layout.chrome` and `calibrate()` are untouched, and
       item 12's fallback-glyph question is gone: the glyphs rendered at the right size and
       changed nothing (*"all render in correct size"*). What remains is one row, never
       wrapped, in a font no taller than the line. By eye, 11 px sits at the top of the
       strip and 13 px looks centred; bottom-aligning it is round 18b. `color(var(--foreground)
       a(0.5))` renders in a view phantom too, not only in a panel.
   14. **A fold that starts at a phantom's point hides that phantom, and the page's with
       it.** The line folded from its first character measured 18 px instead of 80: the
       title AND the block standing in for the page image were gone (*"8 is all folded"*).
       With one character before the fold both stayed (80.0 px). Both phantoms sit at the
       line's start, so under B′ **the host line must keep at least one character in front
       of the suffix**. Today's number text always provided that character, which is why no
       earlier round met this.
   15. **A click on the title does not focus the tab; the strip to its right does**
       (`drag_select`, caret at the line start, the view activated). On a line holding a
       fold, a click puts an EMPTY caret at the fold's end, never a selection over the
       suffix.
   16. **Round 18b: the title bottom-aligns by padding computed from the line height.** At
       three editor font sizes (8, 11 and 15; line heights 13, 18 and 23), an 11 px title
       row was 13.5 px every time, so the title's px do not follow the editor font. The
       largest `padding-top` that keeps the line's height is `floor(line_height − 13.5)`:
       4 px at 18 and 9 px at 23, predicted and measured alike, and each pixel more adds
       one to the line. At font 8 the 11 px row is taller than the line, and even 0 px adds
       1 px. His pick, in the font-15 tab: 11 px at the bottom of the strip, over 13 px
       (*"I prefer 14"*: 10 px there, one pixel past the 9 px that keeps the gap, so the
       same look without the growth).
   17. **Round 18c: a title row is as tall as its font size makes it, whatever the
       script.** Latin, umlauts and ß, Greek and Cyrillic, CJK, emoji, math symbols, math
       letters, Arabic and Hebrew, Thai and Devanagari: every 11 px row measured 13.5 px
       (two-row controls, +9.0 each), and none grew the line at the 4 px bottom-align
       padding. He asked for this measurement rather than a spare pixel: *"of course
       measuring. It doesn't make sense to free some space for guessing."* Latin rows by
       font size: 9 px 10.5, 10 px 12.0, 11 px 13.5, 12 px 14.5. So the rule is: the title
       is 11 px, or the largest of these sizes whose row fits the line, and its padding is
       `floor(line_height − row)`, recomputed when the editor's font size changes. At font
       8 (line height 13) that is 10 px with 1 px of padding. Not covered: rows below 9 px
       (editor fonts under about 7). Another platform's fonts can only change the row the
       same way on every page, which `calibrate()` absorbs; the worst case is a gap a pixel
       off bottom-aligned. By eye, round 18 confirmed CJK and emoji render at the right
       size; the other scripts were measured but not looked at.
   18. **Round 18d: an inline title never wraps; it runs on.** A title of about 320
       characters in words, one long unbroken word, and one with `white-space:nowrap` all
       stayed one row (+0.0 px) and widened the layout past the 1433 px viewport (1971
       and 1989 px, about 6.1 px per character at 11 px): *"it is one long line"*. Only an
       explicit `width:400px` box wrapped, and it grew the line by just 3.0 px where a
       second row should add about 13.5. That is unexplained and not used. So a title's
       length cannot make one page taller; its only cost is width, which past the
       viewport means a horizontal scrollbar.
   19. **Round 19, for step 2: the host line.** Six empty page lines laid out like
       PdfPane's (a title and a page phantom per line, one PhantomSet, a cache of
       line-start points shifted by our own splices). A space and a suffix were put on
       line 3 and folded after the space, then replaced, moved to line 5, cleared, and put
       on line 2. By eye: *"all there, all gaps normal … only the fold marker moved."*
       Three answers from the log:
       - **A phantom at an insertion or deletion point stays at the line start** (5 of 5),
         before the space, so the fold at +1 never hides the page (item 14).
       - **Our own splices need no push.** The shifted cache equalled a fresh `text_point`
         list every time, and the next push kept all 12 phantoms, adding and erasing none
         (3 of 3).
       - **A fold does not follow a replace of its text.** The suffix at (3, 42) was left
         with its fold at (9, 42). Sublime's `replace` diffs old and new text, the fold's
         start moved with the changed part, and six characters of the suffix were unfolded
         until our refold, in the same call, merged it back into one fold. A refold left a
         caret outside the fold where it was.
   20. **Round 20a: without a scheme of ours, only the fold marker shows.** B′ under his
       own scheme (Mariana) showed the fold marker on a yellow background, almost certainly
       `find_highlight` around the folded match; no caret, no selection colour, no text
       flashing on toggles. Under the probe's old hiding scheme the yellow went, but the
       ellipsis stayed black, although that scheme set `fold_marker` to the background.
   21. **Round 20b: where the reader's colours come from, and `"auto"`.** With our scheme
       on the tab, a hidden output panel's `style()` still returned his colours. Taking our
       scheme off, reading and putting it back also read them, but the tab flickered
       (*"flickering a little"*), so that route is out. His scheme's file is no use raw
       (Mariana's background is `var(blue3)`, with a user override on top), and
       `ui_info()` resolves only the application-wide scheme, not a project's. A tab set to
       `"auto"` with its own `light_color_scheme` and `dark_color_scheme` uses them (it
       showed its own dark file). A scheme file rewritten while applied reloaded in 177 ms,
       without an error.
   22. **Round 20c: `fold_marker` colours the ellipsis, at half strength.** `#ff0000` gave
       `#7f0000`, with or without the selection parked inside the fold. A hidden output
       panel set to a named scheme reads exactly what a tab shows (Breakers
       `#fcfdfd`/`#333333`, Mariana `#303841`/`#d8dee9`, the same both times). The run also
       applied a scheme file written a moment before, and Sublime logged *"Unable to
       find"* four times before loading it: 20b's "applied after 0 ms" had only held
       because its files were written 1.5 s earlier.
   23. **Round 20d: the ellipsis is `fold_marker` laid over the background, then halved.**
       Transparent on Mariana looked like the old dark ellipsis; white gave `#7f7f7f`;
       twice the background (`#607082`) matched the background exactly; transparent on
       Breakers gave `#7e7e7e`, half of `#fcfdfd`. So transparency cannot hide it, and only
       twice the background can, and only on a dark background. A new scheme file was
       listed by `find_resources` after 470 ms, all five in one scan, and applying it then
       raised no error. Alpha was never tried before this round: the probe's first scheme
       avoided it *"so no question of how alpha 0 is treated arises"*, I carried that into
       20c, and he asked *"why did the test not include alpha already?"*
   24. **Round 21, for step 6 (2026-09-13).** *In selection:* its button dispatches
       nothing, but its click re-searches like any toggle and, with the option on, stays
       inside the parked selection. It landed in the current set, the decoder read whole
       word and regex that nobody had set, and the wrong regex then stuck to every later
       landing. With the option on, Find landed in the next set, Find Prev on the sentinel
       and enter normally, and the case toggle landed in the current set again; switching
       it off landed in the prev set like any toggle. So a calibration landing (a Find)
       cannot detect it, and a landing in the current set must never write the options.
       **Falsified in part, 2026-09-23** (his run on 4213): Find and enter are clamped to
       the park too, so with the option on *every* search lands in the current set, not
       only a toggle's re-search. The conclusions above survive — a calibration landing
       still cannot detect the option, and a landing in the current set must still never
       write the options — but *"Find landed in the next set, Find Prev on the sentinel"*
       is not what the editor does.
       *A click on the ellipsis* does not unfold the suffix: it leaves a caret at the fold's
       end and sends no unfold command. A double-click selected from the page number to
       the fold's end and a triple-click the whole line, with the suffix still folded; both
       are strays under rule 10. By eye: *"all fine"*.

   **Escape clears the highlights again** (restored 2026-09-12, his *"restore escape
   now"*). Commit 0182fa3 (2026-08-19, *"The input field only"*) rewrote the escape →
   `pdf_pane_find_clear` binding into the alt+w binding, and its message lists everything
   that came out except this. Everything else said it was still there — the command and
   its *"Bound to escape"* docstring, the `pdfpane_searching` context key, the README row
   — so it went unnoticed for three weeks: escape cleared the highlights only while the
   prompt was open. Restored as it was in all three keymaps; two wiring tests, both
   revert-checked: the binding and both its gates on every OS, and **every context key
   `on_query_context` answers is bound on every OS** — the general form, which would have
   caught this. The same commit also dropped **F3 / shift+F3 → `pdf_pane_find_next`**
   under `setting.pdf_pane`, so README's *"f3 / shift+f3 — Find next / previous,
   anywhere"* was false in prompt mode for three weeks. **Restored the same day** (his
   *"restore F3 now"*), with one change: the keys pass `from_key`, so the command's
   `is_enabled` answers True for a key. Its old answer — False while nothing is searched
   — is a gate Sublime consults, and it handed f3 to Sublime's own `find_next` over the
   page numbers; `run()`'s "nothing searched yet, open find" branch was unreachable from
   the key. The palette rows pass no `from_key` and keep their greying. Three more wiring
   tests, all revert-checked: the pair on every OS, `run` and `is_enabled` accepting
   every argument the keys pass, and a key enabled with nothing searched.

   **The plan, step by step** (written from 2026-09-12; each step shown to him before it
   went in). Order: page header → buffer groundwork → decoder module → colour scheme →
   wiring → edge cases → docs. Step 1 stands on its own and can ship on its own: it is
   useful without B′, and it empties the lines B′ writes its suffix into.

   **Step 1 — the page header.** *(Its title half is superseded by the fold, 2026-11-20:
   the title is the first row of the page's own block phantom, pinned in px, and no
   longer follows the editor's font -- see "The fold" under the 2026-09-23 record.
   What follows is the history of step 1 as built.)* The `  3 / 338` text leaves the
   buffer, and the page lines stay, empty. Each page's line carries a title in the strip
   above the page, in his format: `page 3 of 338 · 2.1 Methods`.
   - **Buffer.** `write_buffer` writes `"\n" * (n - 1)`. That is still one row per page,
     so `Layout`, `text_point(i, 0)` and the click strip are unchanged (step 0 item 11).
     `buffer_is_ours` becomes `view.size() == n - 1`, exact and cheaper than today's line
     count plus last line. B′'s groundwork later relaxes it to that plus the host line's
     one character and suffix (item 14).
   - **The title is a second phantom per page**, `LAYOUT_INLINE` at `text_point(i, 0)`,
     in the same PhantomSet as the page and memoised beside `_html`. The markup lives in
     `overlay.page_title(...)`: one `div` in `color(var(--foreground) a(0.5))`, which
     renders in a view phantom (item 13). The title sits on the editor's background, not
     on the paper, so the scheme's foreground is right in dark mode and under tinting. Its
     left padding is the page's `self._pad`, so it lines up with centred paper.
   - **Size and alignment come from a pure `title_metrics(line_height)`.** The title is
     11 px, or the largest measured size whose row fits the line (rows 9 → 10.5,
     10 → 12.0, 11 → 13.5, 12 → 14.5 px; item 17). Its `padding-top` is
     `floor(line_height − row)`, which puts it at the bottom of the strip without growing
     the line (item 16). Below 9 px it is 9 px with no padding: the line grows, the same
     on every page, and `calibrate()` absorbs that. `poll()` watches `view.line_height()`;
     a change drops the title memo and re-pushes.
   - **Length: cut to the paper's width, never wrapped.** An inline title does not wrap;
     it runs on and widens the layout (item 18). So the SECTION part is cut with
     `_shorten`, at a word boundary and with `…`; `page 3 of 338 · ` never is. The budget
     is the paper width over 6.1 px per character, East-Asian-wide characters
     (`unicodedata.east_asian_width`) counted double. That is an estimate, so it is also
     checked: `poll()` already reads `layout_extent()`, and a width beyond the widest page
     plus its padding means a title overflowed, so the budget tightens and the titles are
     rebuilt.
   - **The whole title as a tooltip** (his *"Good idea"*), only when it was cut: `title`
     on the phantom's OUTERMOST element, the placement `band_row`'s docstring records as
     the one that shows.
   - **When the text changes.** The outline arrives after the pages, and
     `_deliver_outline` drops no memo today, so it and reload drop the title memo and
     re-push. A page before the first section shows `page 3 of 338` alone.
   - **Unchanged by construction:** `Layout.chrome`, `calibrate()`, the band maths and
     `page_body` (item 13), and the click strip to the right of the title (item 15). A
     click ON the title no longer focuses the tab, where the number text did.
   - **Syntax.** Its number rule has nothing left to match. The file stays for B′'s hidden
     scope; its comment and `test_wiring.py`'s pattern tests change.
   - **Stale prose, fixed in the same commit:** `write_buffer`'s docstring, the syntax
     file's comment, `prepare_view`'s comment, `nav_probe.py`'s buffer contract, README if
     it names the number line, and the 2026-09-07 section *"The page-number line, dimmed
     rather than moved"* below.
   - **Goes away for free:** Sublime's find matching digits (rule 9's cause), ctrl+a
     copying `1 / 338 …`, and the `find_highlight`-on-digits item.
   - **Tests, each revert-checked:** `title_metrics` at 18b's three line heights (13 →
     10 px with 1 px, 18 → 11 px with 4 px, 23 → 11 px with 9 px) and below the table;
     the width budget with wide characters; the title's markup, and `page_body` untouched
     by it; the buffer shape; in `phantom_probe`, two phantoms per page, the title inline,
     and the memo dropped when the outline arrives. Timing: `apply_phantoms` with the
     doubled PhantomSet at 782 pages, in the harness.
   - **In the editor (VERIFY):** on a real document `layout_extent()` is identical before
     and after the change, the numeric proof that the gaps did not move; titles sit at
     the bottom of the strip and follow a change of the editor's font size; a document
     with no outline; a very long section title is cut, raises no horizontal scrollbar at
     fit-width, and shows whole as a tooltip; a narrow centred page; a dark scheme.
   - **Built 2026-09-13.** The title logic lives in `overlay.py` (`title_metrics`,
     `text_width`, `shorten` moved from `viewer._shorten`, `title_columns`, `title_text`,
     `tightened_scale`, `page_title`); the viewer drops the title memo by comparing its
     inputs (page count, paper width, pad, metrics, scale, and the outline by identity) in
     `apply_phantoms`, which also fixes the outline arriving without re-titling anything.
     The adversarial review found the overflow correction only ever tightening and its
     one-pixel tolerance untested: the width is now re-read on the UI thread when it
     decides, the estimate starts over after a zoom or a font change, and the tolerance
     is tested at paper + pad + 1. Choices the plan did not make, approved by him: the
     estimate tightens by at least 10 % a step, up to double; the tooltip is the whole
     title; the two save messages say the file "holds the tab's empty lines"; VERIFY §5's
     loud-comment check is withdrawn (it tested the dimmed page numbers); the syntax keeps
     its dead page-number rule. And a flaw found while explaining the cut to him: going
     back to the last space dropped a word that ended exactly at the budget, in the status
     bar too since it was written; fixed. His editor checks are VERIFY §8, deferred until
     all steps are built.

   **Step 2 — the buffer groundwork.** Code that puts a folded suffix on one page line,
   moves it and takes it away, knowing nothing about find. Nothing calls it until the
   wiring step, so the reader sees no change; it ships with B′.
   - **The host line's shape:** one plain space (his choice), then the suffix, folded from
     the character after the space to the line's end. Every other line stays empty. The
     space keeps the fold off the line start, where it would hide the title and the page
     (item 14); both phantoms stay before it through every insert and delete (item 19).
   - **On `Viewer`, UI thread only.** `set_suffix(page, text)`: on the same host line one
     splice replaces the suffix; on another line, the old host's space and suffix are
     deleted and `" " + text` is inserted at the new line's start. Then it refolds and
     returns the suffix's region. `clear_suffix()` deletes the space and the suffix, so
     every line is empty again. `suffix_region()` gives the current region. The state is
     `self._host = (page, length)` or None, and `write_buffer` resets it, so every rebuild
     or repair starts clean.
   - **Every splice refolds the exact suffix region, in the same call.** A fold does not
     follow a replace of its text (item 19), so the groundwork never relies on the fold's
     own tracking, and there is no "refold only if lost". Folding moves a caret inside the
     fold to the fold's end (rule 2), so the decoder re-parks after every splice; the
     groundwork does not touch the selection.
   - **A narrow edit command**, `pdf_pane_splice(a, b, text)`. It replaces just that
     region, toggles read-only around the edit the way `write_buffer` does, and refuses a
     region outside the buffer. `pdf_pane_replace` stays for whole-buffer writes.
   - **The point cache shifts instead of rebuilding.** A splice of `delta` characters on
     line h adds `delta` to every cached point after h and to `_points_size`, and keeps
     `_pushed`: Sublime has already moved the phantoms, and the next push redraws nothing
     (item 19). So a keystroke costs one splice, one refold and a shift of the cached
     integers: no `text_point` calls and no phantom push. The size check stays as the
     safety net for any edit that is not ours, such as an external reload. `apply_phantoms`
     is the only cache of buffer points; the other `rowcol`/`substr` readers in
     `pdfpane.py` run on `.tex` views.
   - **`buffer_is_ours`** becomes `view.size() == n − 1 + (1 + len(suffix) if a host
     exists else 0)`, still exact.
   - **The syntax gets its rule:** `^ .*`, scoped `meta.suffix.pdfpane` and coloured in the
     colour-scheme step (folded text does not paint). The old argument that a clobbered
     buffer should look wrong until it is repaired no longer weighs: a repair comes within
     a poll tick (125 ms).
   - **Undo.** Keyboard undo in a PDF tab is already intercepted. Edit ▸ Undo from the
     menu is not, and it can undo a splice. `buffer_is_ours` then fails, `ensure_buffer`
     rewrites, and `_host` resets. *(Corrected at the build: the size alone does not
     catch an undone splice of the same length, so `buffer_is_ours` also compares the
     host line's text.)* The decoys come back with the next `act`, which is the
     edge-cases step's business.
   - **Tests, each revert-checked:** the buffer's shape after set, move and clear; a
     refold after every splice, with the fold equal to the suffix region; shifted points
     equal to a fresh `text_point` list; `_pushed` kept after a splice; `buffer_is_ours`
     true in every state of ours and false after a foreign edit; `write_buffer` resetting
     the host; the splice refusing an out-of-range region; and the keystroke cost at 782
     pages, timed in the harness. The harness's fake view must model a replace that moves
     a fold's start (item 19), or the refold test passes for the wrong reason.
   - **Built 2026-09-13.** `_host = (page, suffix text)` is the one source of truth;
     `set_suffix`, `clear_suffix`, `suffix_region`, `_splice` and `pdf_pane_splice` as
     planned. The harness gained `tools/harness/buffer_view.py`, a view with a real buffer
     that reproduces round 19 exactly (fold (3, 42) → (9, 42)), and `suffix_probe.py`. A
     keystroke on the same host line at 782 pages costs 0.037 ms of the viewer's own code:
     one splice, one refold, no `text_point`, no push. The adversarial review found the
     menu-undo path broken twice. An undone splice of the same length kept the size, so
     nothing noticed it (the Undo bullet above is corrected for it). And in the up to
     125 ms before the next repair, a keystroke could make a splice be refused while the
     fold was still laid, across the next page lines, hiding their titles and pages
     (item 14). Fixed: `buffer_is_ours` also compares the host line's text,
     `set_suffix` and `clear_suffix` repair first, and a splice whose size did not move
     as asked is never folded over. The buffer is rewritten instead and `set_suffix`
     returns None.
   - **Choices the plan did not make, open for his confirmation:** `clear_suffix` unfolds
     the exact region before deleting it, and `write_buffer` unfolds the whole buffer while
     a host exists, because whether Sublime keeps a fold whose text was all deleted is
     unmeasured (one left at a line start would hide that page, item 14; the fake assumes
     it stays, the hostile case). `set_suffix` raises on a newline in the text and on a
     page out of range. `set_suffix(page, "")` clears. And a wiring test that every
     `run_command("pdf_pane_…")` in the package names a defined command.
   - **Carried forward.** To step 5's editor checks: removing the suffix and the repair,
     watched for a one-frame flash, since unfold and delete are two calls into the
     editor. To steps 5 and 7: prose that is true until a host exists and false after
     (the self-check's minimap probe drawing "the page line's newline", README's print
     line and `pdfpane.py`'s save messages saying "empty lines", the `find_next` comment
     about "a buffer of empty lines").

   **Step 3 — the decoder module.** It turns "where Sublime's find landed" into "what the
   reader pressed, with which options". It reads and decides only: no search, no scroll,
   no buffer edit. The wiring step connects it to the groundwork (step 2) and to `act`.
   - **A new module, `decoys.py`, with no `sublime` import**: the probe's decoder, which
     ran through rounds 7 to 17, as pure functions.
     - `variants(query)`: the variant list in the order that makes the first hit
       discriminate (flipped and glued, flipped, glued, exact), with a mutated family in
       front for a query with regex metacharacters (`a.c` → `axc`) so regex mode can be
       told from literal. An empty or multi-line query gets no decoys (rule 8).
     - `layout(query)`: the suffix text and every variant's position relative to the
       suffix's start (the prev, current and next sets, and the sentinel, an exact copy at
       the end of the prev set). Relative, so it does not care where step 2 put the
       suffix.
     - `classify(layout, landing)`: prev-set variant, sentinel, current set, next set,
       host space, or nowhere.
     - `decide(...)`: the handler's table in the probe's order. A key's command name
       seen in the pre-hook decides the verb wherever the landing fell; several regions →
       `all`; typed → `research`; sentinel → `prev`; prev set → `research` (a toggle);
       next set → `next`; current set → `research`, flagged as the "model wrong" signal.
     - Rule 10: an empty selection is never a landing, and a landing decided by position
       alone that `View.find` cannot reproduce is stray (refold, re-park, nothing more).
     - The origin tracker: rule 1's origin moved through our own splices, one reading
       only, since both readings of a point at a splice's start agreed (step 0 item 9).
   - **No page-number lines any more.** Step 1 empties them, so rule 9 (a digit hit on a
     page-number line) is gone. Its only remaining counterpart is a landing on the host
     space, which only a space query can produce: a re-search with the options unknown,
     if it reproduces.
   - **Reproduction through an injected finder.** `reproduce(find, query, landing,
     starts)` takes `find(pattern, start, flags)` as an argument: `view.find` in PdfPane,
     a stand-in in the tests. It tries the eight flag combinations, running literal plus
     whole word as an escaped regex (rule 6's quirk), from the starts the probe measured:
     the current set's end (Find), its start and 0 (a toggle's wrapped re-search),
     reverse from its start (Find Prev), Sublime's last landing (round 9), and the
     tracked origin or the previous hit for typing (step 0 item 9).
   - **When several combinations reproduce a landing** (a query with no case, like
     `123`), the decoder takes the one closest to the stored options, changing as few
     toggles as possible; the probe took the first in its list, which is arbitrary. What
     the landing cannot tell stays as it was.
   - **The options state: one per window, written only by decoded landings.** Every
     landing reads the options, not only a toggle's, because the first variant hit
     discriminates. Today's toggle tracking (`_TOGGLES`, `panel_flags`) stops being a
     source and becomes a cross-check: a toggle command going past without a matching
     decoded change is logged for the self-check. The options reach the search as
     `pdftext.Flags`, which `start_search` already takes.
   - **A calibration landing** (his choice, over accepting a stale state). Sublime's
     toggles belong to the window and are shared with code tabs, and the replaced keys
     (enter, F3) never land, so the stored options can be stale: regex toggled in a `.py`
     tab, then enter on the restored query in the PDF's panel. So one tick after
     `show_panel`, when the host moves anyway (step 0 item 5), and when a tab becomes the
     target again, PdfPane runs Sublime's own `find_next` once, with a flag saying it is
     ours. It lands, the decoder reads the options, and nothing is acted on; the view is
     put back by step 0's rules like any landing. Skipped when the field is empty.
   - **Only build 4149 and later**, the self-check's gate, so the probe's whole-word
     fallback for older builds goes.
   - **What it hands on:** `Decoded(verb, flags, stray, anomaly, reason)`. `act` takes the
     verb and the flags, the handler takes `stray`, and the self-check (edge-cases step)
     takes `anomaly` and `reason`.
   - **Tests, pure, each revert-checked:** variants for mixed case, a query with no case
     (`123`), regex metacharacters, a space, and a multi-line query; every layout
     position; every region `classify` can answer, including the separators and the host
     space; the decision table row by row; rule 10's three cases; the closest
     combination; the origin tracker; `reproduce` against a stand-in finder that emulates
     Sublime's find. That stand-in is an unreal fixture by construction, so it tests the
     logic only: the real engine is measured by the probe, and gets one editor check
     after wiring, together with the calibration landing.
   - **Built 2026-09-13**, in four rounds with two adversarial reviews. The public API:
     `variants`, `layout`, `classify`, `starts`, `reproduce`, `closest`, `decide`,
     `moved`, `witness`. Flags are `FindCall(literal, ignorecase, whole_word, reverse,
     wrap)`, mapped by name to `sublime.FindFlags` in the wiring. `Decoded` carries
     `verb, flags, stray, anomaly, reason, predicted, continued`. The options are handed
     in and out: the per-window state lives in the wiring.
   - **His idea, built in: every variant is laid twice in a row, and the sentinel too.**
     A search that goes on from Sublime's own last hit (round 9) lands on a second copy,
     which a fresh search never reaches. That settles round 9's cases without guessing,
     and `continued` lets step 6 log whether Sublime does that at all. Only adjacent
     copies work: repeating the whole list brings the ambiguity back at the first step.
     In regex mode the sentinel also carries the witness twice, so that every option
     combination's last prev-set match is a sentinel. A regex need not match its own
     text (`\d+ px`), and the second review found Find Prev then landing on a variant,
     and the next toggle lost, on an ordinary path.
   - **The regex witness** is built by walking Python's own parse tree (`re._parser`,
     `sre_parse` on 3.8), capped at 128 characters and refused before it is multiplied,
     and it must match under either case option. It never raises: it runs in the
     typing handler. It also takes an injected `accept(pattern, text)`, through which
     step 5 has Sublime's own engine confirm it in a hidden output panel, because
     Sublime exposes no regex API but `view.find`. The 3.8 path was checked against
     CPython 3.8's source, not run.
   - **Changes from the probe:** among several reproducing option sets, the one closest
     to the stored options wins (the probe took the first, which after a case toggle on
     "Lorem" switched regex on); rule 10 applies to every landing decided by position
     alone, as written above, not only to the current set; a landing that begins in no
     variant (queries of spaces, `.*lorem`) is decided by which kind of search reproduces
     it; several regions count as Find All only if none is empty (a ctrl+click adds a
     caret); case flips are one character for one (`groß` → `GROß`); the glue letter is
     one the query does not contain. **Approved by him:** equally close option sets
     keep the stored ones; an empty selection after a key or keystroke still acts; Find
     All reads no options (a toggle's own landing has read them).
   - **Known limits:** a regex anchored with `^` or `$` never lands on the suffix, so
     the buttons and toggles do nothing for it (typing still searches). For a query
     without metacharacters regex and literal produce the same variants, so the regex
     toggle cannot be read; PdfPane keeps the stored mode, and its literal search folds,
     so it finds at least what the regex would (*"The fact that options are respected
     is all a user needs"*: no status line for the mode). Five chains of searches going
     on from Sublime's last hit remain ambiguous, all listed in `decoys.py`'s module
     docstring; each needs Sublime to ignore the park more than once in a row, which no
     round after 9 has shown. A long pasted query is not capped (the suffix is about 30
     times its length, folded).
   - **Handed on:** to step 5, the engine check through `accept`, a measurement of where
     Sublime starts searching after a keystroke (the "previous hit" start cannot be
     tracked through a whole-suffix rewrite), and `findui.py` into the lint gate. To step
     6, logging `continued` and `predicted`; only if the log shows continued landings is
     a probe round worth it (e.g. re-laying the suffix with another glue letter after a
     detected one).

   **Step 4 — the colour scheme.** A per-view scheme on every PDF tab (there is no
   `find_ui` setting any more, see the list at the top of this item), generated from the
   reader's own scheme, that hides what B′ leaves on the host line.
   - **What it hides** (item 20): Sublime's match highlight around the folded match, and
     whatever paints on the host line in the frames where a toggle has unfolded the
     suffix (probe round 3). So `find_highlight`, `find_highlight_foreground`,
     `selection`, `selection_border`, `inactive_selection`, `selection_foreground`,
     `caret`, `block_caret`, `highlight`, `line_highlight`, `invisibles`, `misspelling`
     and the three guides are the background, and `meta.suffix.pdfpane` (step 2) gets the
     background as its foreground. Hiding a key that turns out not to matter costs
     nothing. `background` and `foreground` are the reader's, so `_tint_colours`,
     automatic inversion and the placeholder keep reading their own colours from
     `view.style()`.
   - **The fold marker is always the background** (his rule). The ellipsis is then drawn
     at half the background (item 23): three faint dots on a dark scheme, a grey on a
     light one, and only on one line, after the title of the page holding the suffix.
     Making it vanish (twice the background) works on dark schemes only, at the cost of a
     second rule and a `fold_marker` brighter than the background wherever Sublime might
     draw that colour at full strength. His reasoning: *"If the glyph color is badly
     readable (close to background), the glyph may not be noticed anyway, as it is just
     three dots."*
   - **The title keeps the dimmed foreground**, `color(var(--foreground) a(0.5))` (step
     1). Giving it the ellipsis colour where that reads well was written into this step
     and taken back the same day, both of us agreeing. It recoloured every title to blend
     three dots on one line; a `…` in the title's own colour reads as "this title was cut
     short", and a title that really is cut would then show two; and the CSS variable
     follows the scheme with no code, where matching needed contrast arithmetic, a literal
     colour per tab and a memo drop. The one real argument for it, legibility (the dimmed
     title is 2.8:1 on Breakers, the ellipsis grey 4.0), is a separate question: if
     light-scheme titles prove too faint in daily use, the dimming changes for every
     scheme alike.
   - **The reader's colours come from one hidden output panel per window** (item 21),
     created when needed and never shown. Its `style()` was taken to give the scheme a normal
     tab in that window would have, including a project's. **It does not: an output panel
     does not inherit a project's settings on 4213**, so a PDF tab never wears a project's
     scheme (2026-10-10, *"Stage 1b, batch 1"*; a live bug). **Box 25 fixes it** (landed
     2026-10-15): the panel takes the window project's scheme keys as its own
     (`_follow_project`), so it draws what a tab in that window draws. For `"auto"`, two more
     panels are pointed at the reader's `light_color_scheme` and `dark_color_scheme` and read
     in the same call (item 22), so the tab is never touched. From now on `view.style()` on a PDF tab reports OUR
     scheme, so every scheme-change check in `restyle()` compares the panel's colours with
     the ones the generated scheme was made from.
   - **The files** live in `Packages/User/PdfPane/` (his: *"This is also how Terminus
     handles it"*): one `Pages.sublime-color-scheme` for a fixed scheme, or `Pages
     (light)` and `Pages (dark)` for `"auto"`, with the tab's own `color_scheme` set to
     `"auto"` and its `light_color_scheme` / `dark_color_scheme` to the two files, so
     Sublime picks by OS mode itself (item 21). The folder comes from
     `sublime.packages_path()`, and the files are applied by resource path.
   - **Timing** (items 22 and 23). A file that does not exist yet is written first and
     applied only once `find_resources` lists it, about half a second; until then the
     tab keeps the reader's scheme. After that the file is rewritten in place when the
     reader's scheme changes: it reloads in about 177 ms without an error, showing the
     previous colours in between.
   - **When it runs:** the Preferences hook, `on_activated_async`, `plugin_loaded` for tabs
     restored from the last session, and since box 25 the three project hooks
     (`on_load_project_async`, `on_post_save_project_async`, `on_post_move`) and each PDF
     tab's own settings callback. The Preferences hook reads nothing inside the set (see
     the 36 of 36 below): it queues a first reading for when the set has returned and arms
     the settle timer. A project hook's pass acts at once when the project moved the
     window's panel. The tab's callback has two wake-ups: in a project window naming
     `color_scheme` it puts back, inside the same set, a scheme someone else put on the
     tab (the picker's preview); elsewhere it wakes a reading once per foreign value, at
     0 ms when every foreign value is one of PdfPane's own files and the tab had no such
     reading in the last `SCHEME_SETTLE_MS` (the rate limit), else a settle timer later.
     The 0 ms reading has two answers: `restyle_all` when a reading can be taken, else the
     settle timer. Every restyle goes through the gate (`_paper_from_tab_allowed`): when
     the tab wears no settled reading, the pages take their paper from the tab only if it
     wears its record, the fixed reading's own file, or (PdfPane having given up on the
     reading's file) only PdfPane's own files; otherwise they keep their paper. Every
     route, what wakes PdfPane for it and the checks that drive it (`viewer.SCHEME_ROUTES`;
     `tests/test_wiring.py` holds the two together):

     <!-- SCHEME_ROUTES -->
     | route | wake-up | checks |
     | --- | --- | --- |
     | Preferences changed, the picker's hovers included | `preferences_changed` | P20 |
     | a project opened into a window | `on_load_project_async` | P1 |
     | the project file saved from a buffer | `on_load_project_async` | P7b |
     | set_project_data, window with a project file | `on_post_save_project_async` | P7b |
     | set_project_data, window without a project file | `on_activated_async` | P7e |
     | a PDF tab moved to another window | `on_post_move` | P9 |
     | a restart into a project window | `plugin_loaded` | P17 |
     | an OS light/dark switch under auto | `on_activated_async` | P19 |
     | the project file edited outside Sublime | `on_activated_async` | none |
     | a scheme someone else sets on a PDF tab | `_tab_scheme_changed` | P23, P30 |
     <!-- /SCHEME_ROUTES -->

     "none": nothing drives that route offline; VERIFY §8f records it by eye.
   - **Tests, each revert-checked:** the generated scheme's keys and colours from a given
     pair of colours; the files and the tab's settings for a fixed
     scheme and for `"auto"`; regeneration only when the panel's colours changed; no apply
     before the file is listed, where the harness's fake `find_resources` must list a new
     file only after a delay, or the test passes for the wrong reason; the folder found at
     runtime, never spelled. In the editor: Breakers and Mariana, a switch between them,
     `"auto"` with an OS switch, and a project with a scheme of its own.
   - **Built 2026-09-13**, in three rounds with two adversarial reviews. `scheme.py` is
     pure (`colours`, `generate`, `text`, `file_name`), and the viewer's colour-scheme
     section syncs a tab. Each window keeps three unlisted output panels, cached per
     window (`find_output_panel` does find an unlisted panel, measured on 4213 since: the
     cache saves a lookup). The first holds the window project's scheme keys as its own
     since box 25 and reads the scheme a tab in that window draws; the other two are
     pointed at the reader's light and dark schemes, and a `style()` read is fresh once
     the set has returned (measured since, below). A window's first reading is acted on at
     once, and so is one taken in a project hook's pass that moved the panel; any other
     changed reading only once a second reading about a second later agrees (box 25's rule
     S); that keeps the picker's hover preview from
     writing a file per hovered scheme. The page colours come from the pair just
     applied, not from a read-back of the tab. All of `restyle` now runs on the UI
     thread, and so does `ensure_buffer` on activation: a pre-existing bug, since its
     docstring always said so. Console lines print once per path per session.
   - **The files are `.hidden-color-scheme`.** The first build wrote
     `.sublime-color-scheme`, and the review found every generated file listed in
     *UI: Select Color Scheme*, where a hover previews one for the whole editor, with no
     caret or selection anywhere. Terminus writes the same hidden type. He deletes the
     first build's files by hand; nothing is released, so there is no migration code.
   - **Confirmed by him (2026-09-13): files named by their colours**
     (`Pages 303841 d8dee9.hidden-color-scheme`) instead of one shared `Pages` file, and
     `(light)` / `(dark)` for `"auto"`. With two windows on different schemes (a project
     with its own), each would rewrite a shared file under the other's tab; both reviews
     confirmed it. The cost is one small file per colour pair ever used, never deleted.
   - **Box 25: a PDF tab wears its own window's scheme** (VERIFY §8f). Landed
     2026-10-15 (his go), from the designs `design-v3.2.md` to `design-v3.6.1.md` in
     `~/.claude-scratch/pdfpane/box25/` (each a delta on the one before; their §1 is the
     rule, §4 the checks, §7 the acceptance criteria), after two review rounds and a check
     on the dev rig (`Git Repos/PdfPane-DevRig`, jobs `jobs/box25/` on its branch
     `box25-jobs`; evidence `~/.claude-scratch/pdfpane/box25/devrig-check/` and its
     `recorded/`): every §8f line the rig can read passes in 3 runs of 3 and fails on
     47589c7, judged from the readings and from 60 fps recordings measured per picture.
     Seen there on both commits, so not box 25's: a redraw blanks the pages for 200–450 ms
     (a placeholder in the scheme's background, then the re-tinted page; the same family as
     *"a recompile still blanks the page"*), and Sublime dims an inactive group in a hovered
     scheme's tint. The reader's panel follows the window's project; the Preferences hook
     reads nothing inside the set; each PDF tab hears a scheme someone else puts on it;
     the pages never take their paper from such a scheme (the gate). Checks:
     `tools/harness/scheme_follow_probe.py` (the design's checks, each under four models)
     and `scheme_probe.py`'s three designed flips, `tests/test_scheme.py`'s keys and
     `project_keys`, and `tests/test_wiring.py`'s route list and wiring rules. Named
     residues, kept as records: Esc straight after a keypress (Sublime's pending preview,
     two redraws); the original's file deleted during a picker session; a tab's load or
     an invert toggle while the tab wears a hovered or foreign value takes that value's
     paper until the next settled reading; a reading whose file cannot be written plus a
     raw scheme a plugin or console sets on the tab (below, RV6); a deferred fighting
     plugin in a project window naming `color_scheme` (open question Q3 of v3.6.1, his). Still his: Q1 (Enter with no
     rest wearing the pick at once) is deferred. The rig's side (capture fields, 25d's
     routes, the activation barrier, `writes_preferences`, jobs 25 to 25d) was never
     built: that rig is frozen (2026-10-14), and the dev rig replaced it.
   - **Costs of the settle rule** (box 25, 2026-10-14; 47589c7's measured 2.0–2.2 s are gone):
     a Preferences change reaches a PDF tab about a second later (about 1.3 s for a colour
     pair never seen, the listing wait added per new pair; measured 2026-10-15); a project's change in its
     hook's own pass; the first PDF tab in a window at once; a project changed with no
     project file at the next activation, then about a second.
     A pick confirmed after resting on it is worn at once. A pick confirmed less than
     about a second after reaching it, once an earlier entry was rested on, shows the
     scheme from before the picker for about a second (1.25–1.6 s when the pick is a
     scheme never used on this machine) around the rested entry's paper, then the pick
     (one redraw), whichever tab had the focus. A reader whose PDF tab wore `"auto"` when
     the picker opened sees about a second of the old pair around the chosen paper on
     every pick confirmed after a rest, unless closing the palette re-activates that tab,
     which then wears the pick at once (it does on 4213, measured 2026-10-15, after a
     blink of 0.1–0.15 s of the old colours). Esc after a rest puts the scheme and the pages
     back at once (one redraw); Esc straight after a keypress leaves Sublime on that
     entry, and the PDF tab follows it a second later. A pick with no rest waits a timer
     after the last hover. Browsing commits each entry left after about a second, in
     every window (accepted, 2026-10-13); the first rest on a scheme never used on this
     machine shows its paper only once Sublime lists its file, about a quarter of a second
     later (0.2–0.25 s, measured 2026-10-15).
     The pages never take a paper from a scheme someone else put on the tab. A raw scheme
     set on a PDF tab outside a project naming `color_scheme` is put back about a second
     later, every time; one of PdfPane's own files at once, at most once a second per tab
     (in the Auto chain a second reset may wait a timer). A plugin that re-sets a PDF
     tab's scheme outside a project window naming `color_scheme` keeps its scheme;
     PdfPane puts its own back about once a second (from its own `on_change`: at each
     activation or Preferences change), and the plugin wins again. In a project window
     naming `color_scheme`, a plugin that re-sets the tab from a deferred callback fights
     PdfPane without pause (a known limit). When PdfPane cannot write or Sublime does not
     list a scheme file, PDF tabs keep the scheme they have, and their pages follow that
     scheme's paper once PdfPane gives up on the file (up to the listing poll's 5 s), with
     one exception, a residue named here and not fixed (contrived: it needs an unwritable
     `Packages/User/PdfPane/` and a foreign set): when the reader's scheme is one whose
     file cannot be written and a plugin or the console then sets a raw scheme on the PDF
     tab, the tab wears that raw scheme around the old paper for as long as the file stays
     unwritable (the gate refuses the raw scheme's paper, and no reading settles that
     would put a file of ours back; `scheme_follow_probe.py` RV6 records it).
   - **Measured on the rig (4213, 2026-10-11, 3 runs):** an unlisted output panel's
     `style()` follows a `set` or an `erase` of its own `color_scheme`, and an in-memory
     Preferences change, **in the same call**: 0 stale readings in 330 + 330 + 198, read
     at once and at 0–2000 ms, primed or not, and none flipped back. `get` sees a set and
     an erase at once; `has("color_scheme")` is true on a panel with no key of its own (it
     sees the parents, so it cannot tell an own key). `find_output_panel` finds an unlisted
     panel, and returns None once it is destroyed. "The same call" means read after the
     `set` returns.
   - **But a read INSIDE a Preferences `add_on_change` callback is stale** (second batch,
     re-read from its raw trace 2026-10-12): the callback fires inside the `set` call, and
     PdfPane's `reader_colours` there read the panel's OLD pair in 36 of 36 Preferences
     changes (4 kinds × 5 runs, +0.7 to +3.3 ms into a 3.6–6.9 ms call); its own timer
     about 1 s later read the new pair in all 36. So HEAD's `_settle_later()` in
     `preferences_changed` is what brings a Preferences change in, not a debounce extra.
     So since box 25 the hook reads nothing; its first reading is queued for after the
     set returns (`_note_readings`).
   - **Measured on the rig, second batch (4213, 2026-10-11, 3–6 runs each, HEAD plus
     prints):** no lag on the other routes either, 0 stale readings. A Pages file
     PdfPane has just written is on the PDF tab's `style()` in the same call as the set
     (24/24) and on fresh panels at 0–2000 ms (32/32); `"auto"` own, swapped and
     inherited (64 trials); a project's scheme on ordinary tabs after
     `set_project_data` (24 trials). So a tab's `style()` does not lag either.
     Further, per question of the box-25 design (`~/.claude-scratch/pdfpane/box25/measure2/`):
     - `project_data()` is already filled at `plugin_loaded` after a restart into a
       project window, and **`on_load_project(_async)` does not fire** for restored
       windows (it fires on opening a project and after a buffer save of the file).
     - **Output panels do not survive a restart**, listed or unlisted, so neither do
       their own keys.
     - `set_project_data` in a window **without** a project file reaches the tabs in the
       same call and fires no project event; **with** a file it updates in the same call
       and fires `on_pre/post_save_project(_async)`, not `on_load_project`. A buffer save
       of the file fires `on_load_project(_async)`, not the save-project events.
     - A project `"color_scheme": null` **masks Preferences**: the tab's `get()` is None
       and it draws `#ffffff` whatever Preferences is.
     - A panel's syntax is Plain Text, but an in-memory `Plain text.sublime-settings`
       layer does **not** reach it (it does reach a Plain Text tab). A settings file was
       not tried.
     - A PDF tab's `add_on_change` fires inside every `set_project_data`, after a buffer
       save of the project file, and on Preferences changes. Since box 25 PdfPane listens
       on it only to put back a scheme someone else set on the tab (in a project window
       naming `color_scheme` inside the set, elsewhere at the next reading); it never
       follows the project through it (QB: a project change with no file waits for the
       next activation).
     - `"auto"` took the OS's dark key everywhere (a light OS and a switch not covered).
     - `project_data()` costs ~0.005 ms on a small project, ~3.3 ms with 2000 folders.
     - Not measurable on the rig: a missing scheme (a dialog can't be ruled out),
       Distraction Free (no rig route), a cross-window move (no drag).
   - **Unmeasured, in VERIFY §8:**
     the minimap's colours on a PDF tab, since the scheme has no `region.*` rules.
     **The minimap half is answered, and cannot be asked again in a PDF tab:** the page
     lines are empty since step 1, an empty line's region draws nothing, and his run
     found nothing there at all — *"funny bro, they can't show at all, as we don't have
     the literal 'X / Y' text anymore, so nothing to highlight"* (§8 sitting; see
     *"§8 in the editor, and the round it started"*).

   **Step 5 — the wiring.** It connects the decoder (step 3), the groundwork (step 2)
   and the scheme (step 4) to the viewer's search and to Sublime's panel, and retires
   today's native-mode hooks. This is the step where the reader first sees B′.
   - **One entry point, `findui.act(window, verb)`**, verb `next`, `prev`, `all` or
     `research`. Every find action calls it and nothing else: the panel's enter,
     shift+enter and F3 bindings (`pdf_pane_find_step`), F3 and shift+F3 in the tab
     (`pdf_pane_find_next`), and the landing handler. Only inside it: the query, read
     from the find field; the options, the one per-window state the decoder writes;
     today's "enter straight after typing" restart (a changed query or changed options
     start a new search before the step); and the timing, +0 ms whoever called.
     `start_search` takes the page to start from as an argument, and `act` passes the
     page of the remembered viewport (the pending restore target, else the last poll;
     step 0 item 4), not `current_page()`, which a landing has just scrolled away.
   - **Scrolling and moving the suffix happen only in `reveal_hit`.** A hit on another
     page moves the suffix there with `set_suffix`; a move outside Sublime's own find
     command does not scroll (step 0 item 8).
   - **The landing handler**, `on_selection_modified` on a tab with a suffix. In the
     landing's frame, with no vertical scroll and no search: `decoys.decide`; rule 10
     (a stray landing is refolded and re-parked, nothing more); the options stored;
     refold, x to 0, and the park reversed over the current set again. Then `act(verb)`
     is queued at +0 ms, in order, so two clicks are two steps. Our own edits and parks
     raise selection events too, and a busy flag ignores them. The calibration landing
     (step 3) goes through the same handler flagged as ours: options read, nothing
     acted on.
   - **Typing** (`on_modified` of the find field): rewrite the suffix for the new query,
     fold and park; record the viewport, since this event comes before Sublime's own
     search; and set the typed flag, which expires with the 180 ms coalescing, because
     a first keystroke's landing cannot be counted on (step 0 item 6: on 4200 it never
     landed, on 4213 it does). After the
     coalescing, `act(research)`; a typed landing only reads the options. A multi-line
     paste clears the suffix (rule 8).
   - **The pre-hooks.** `show_panel` for find over a PDF tab only collapses the
     selection to the suffix's start (rule 1's origin); one tick after the panel opens,
     the suffix is laid on the reader's page, parked, and the calibration landing runs,
     never inside the pre-hook (step 0 item 5). `find_next`, `find_prev` and `find_all`
     going past are no longer replaced: their name is recorded as the expected verb, they
     run, they land, and the handler takes the verb from the name. That covers Find All's
     key; the Find menu was taken to reach no hook, and its landings are decoded by where they fell (on 4213 its Find Next does reach a pre-hook, 2026-10-10 — *"Stage 1b, batch 1"*).
     Escape (`hide_panel {"cancel": true}`) runs `clear_search()` as the prompt's cancel
     does, collapses the selection and leaves the suffix; step 0 item 7 showed escape
     moves nothing, so the restore once planned for it goes. Any other `hide_panel`
     collapses and keeps the highlights. The toggle commands going past are a
     cross-check only (step 3). The unsupported commands (`find_under` and the like) keep
     their messages until the edge-cases step.
   - **F3 after escape re-finds** (his choice, 2026-09-12). Escape drops the search, so
     the next `act(next)` starts again from the find field's query, exactly as a menu
     Find Next landing on the decoys does, and as F3 does after closing the panel in any
     text file. F3 opens find only when the field has no query at all. This changes
     `docs/VERIFY.md` §3's check *"escape, and f3 once more: it opens find"*, which
     tests today's build and stays until this step ships.
   - **Putting the view back** (step 0 items 1 to 4): after every event of ours while the
     panel is open (a landing, a keystroke, clearing the query), set at +0 ms, check at
     +16, set once more if lost; per event, by a generation number, never by a time
     window; while a restore is pending, the viewer's poll and every keystroke read its
     target instead of the view, including `last_anchor` and the calibration anchor in
     `poll()`, which read the view today; resolved once the check sees it held. The
     target is the hit's position if `act` revealed one, otherwise the viewport from
     before the event. A small `ViewportRestore` class driven by a clock that can be
     faked, so all four rules are tested without Sublime.
   - **The suffix's place and life.** The host line is the reader's page when the panel
     opens and moves only with `reveal_hit`. The suffix lives as long as the find field
     has a query. A tab that stops being the panel's target loses its suffix at once
     (Q5); `note_active` already knows the target.
   - **What goes:** `_find_instead` for the three find commands, `_find_afterwards` and
     `_find_sel`; `native_step` and `native_count`, folded into `act`; `findui.mode()`,
     `MODES`, the `bar` mode, `wanted()` and the `find_ui` setting. `pdf_pane_find`
     always opens the native panel, unless the self-check has put that tab on the
     fallback (edge-cases step); the prompt and its bindings stay for that fallback.
   - **Tests, each revert-checked:** `act` is the only caller of `start_search`,
     `step_search` and `count_all` outside the prompt fallback (checked on the source);
     key-versus-landing parity, the same calls on a fake viewer and the same end state
     for every verb; the landing frame neither scrolls vertically nor searches; the queue
     keeps its order; typing coalesces and the typed flag expires; `ViewportRestore`
     against each of step 0's four rules; the `show_panel` pre-hook never moves the
     suffix; Q5; the calibration landing does not act; F3 after escape re-finds, and
     opens find with an empty field. In the editor (VERIFY): step 0's scenarios on a real
     PDF, namely typing mid-page, the buttons, the toggles, Find All, F3 in and out of the
     panel, escape then F3, the menu's Find Next, and two PDF tabs.
   - **Built 2026-09-13**, in five rounds with four adversarial reviews, each of which
     found real bugs. Everything listed under *"What goes"* is gone, the `find_ui` setting
     included. `viewport.py` holds `ViewportRestore`: set at +0, check at +16, one retry,
     per event. At the bottom of the document it counts a view that stopped short of its
     target and within 32 px of the real bottom as held; the 32 is unmeasured. Beyond the
     plan:
     - **The landing handler reads the pending target**, never the last poll, except for
       a stray shaped like a find match (a non-empty selection that is a real match of
       the query inside the suffix). Sublime has already scrolled for that one, so it goes
       back to where the reader was. Anything else stray (a click, a caret) puts back the
       view as it is now.
     - **Calibration** reads the selection straight after its own `find_next` returns and
       takes a predicted landing at once. A later event finds our park and does nothing.
       Any park of ours, or a landing it did not predict, ends the calibration's mark.
     - **`_reshow` does the opening itself:** it collapses, and schedules the lay and the
       calibration, before its `show_panel`. So nothing depends on whether a plugin's
       `show_panel` reaches `on_window_command`, which is unmeasured. A re-show is marked
       before the panel shows, so it cannot loop.
     - **A tab switch with the panel up re-shows** so the toggles read right in the new
       tab, then hands the focus back to the tab if it was there. Otherwise the next key
       (space, `n`, `/`) would replace the query. A queued re-show for a tab that is no
       longer the target is dropped: two tabs activated in one tick ping-ponged 135
       re-shows. **His choice (2026-09-13): keep this re-show**, rather than no re-show
       and a possibly misread toggle in the new tab until the next Find or F3.
     - **Views are compared by id** (`_same_view`). Sublime hands out a fresh wrapper per
       call and per callback, so `is` never matched in the editor: ctrl+f laid no decoys
       and every re-show was dropped. The harness hid it for three review rounds; its
       stub now hands out fresh wrappers too.
     - **Decoder: the start `"prev end"`**, backward from the current set's end. From the
       caret a closed panel leaves (the Find menu's Find Previous) it is a plain `prev`.
       From the reversed park (In Selection's Find Prev) it is `prev` with
       `anomaly=True`. `landed()` passes which was ours as `caret`. A differential fuzz
       (124,512 cases) found no other decoding changed. Since step 6 `anomaly` is not only
       traced: it says what was seen on the status bar and keeps the options. And it is no
       longer harness-only — his 2026-09-23 run on 4213 measured every search clamped to
       the park with the option on, Find Prev included.
     - **`landing_waits()` needs a live watcher.** After a module reload (a Package
       Control upgrade), a suffix nobody laid is taken away rather than freezing the poll.
       Escape also empties the queued presses.
   - **Found in review; his decision (2026-09-13): fixed in its own commit before step
     6.** After a restart, a cloned PDF view has
     its own Viewer. Once one clone lays a suffix, the other's poll takes the buffer for
     a foreign one and rewrites it. Restored clones already got two Viewers; the
     rewriting is new with step 5. The fix is about ten lines (`buffer_is_ours` accepts a
     host laid by any view on the same `buffer_id()`, and clones share one host).
     **Built 2026-09-13**, in two rounds with one adversarial review:
     - **One record per buffer.** The Viewers of one `buffer_id()` share a
       `_SharedBuffer`: the host line, its owner (the view that laid it), a generation
       counter, the busy flag and a rewrite counter.
     - **The generation counter** is needed because moving the host line to another
       page keeps the buffer's size. A cached line start is fresh only at the current
       generation.
     - **The shared busy flag** is needed because an edit through one view moves the
       selection in the other.
     - **Only the owner reads landings and waits for them.** A clone in another window
       that searches takes the line, and this window's buttons do nothing until F3,
       Enter or typing lays its own decoys. He was told and did not object, so it stays
       that way. A late hit in `reveal_hit` moves only a line this view owns.
     - **Folds.** The suffix is folded and unfolded in every view of the buffer
       (`buffer().views()`), because whether Sublime keeps folds per view is unmeasured.
     - **After a rewrite of the whole buffer**, the other clone pushes its phantoms
       again.
     - **Q5 treats a sibling clone as another tab:** its own reading position.
     - **The record goes with the last Viewer.**
     - **The harness** has clones, a per-view fold mode and two windows. 16 mutations,
       each failing its named check. The editor questions are in VERIFY §8.
   - **Harness:** late delivery in one-tick, two-tick and "applied late" modes; a
     time-ordered `advance()` that raises at its limit; fresh View wrappers; a fake
     bottom 3 px off the formula so the clamp cannot confirm itself. 681 tests, 19
     probes, and 73 mutations, each failing its named check. The editor-only questions
     are in VERIFY §8.

   **Step 6 — the edge cases.** The safety net for when the model of Sublime's find stops
   holding, and the panel features and editor habits that do not fit a PDF.
   - **The self-check, and the fallback to the prompt.** Two signals mean the model is
     wrong: a view restore that fails its retry (in step 0 the retry always held), and a
     typed landing away from where rule 1 predicts it. On the first one, that tab uses
     the prompt, with a status message naming the build and the OS (*"Sublime's find
     panel behaved in a way build 4200 on Linux was not measured for; this tab uses
     PdfPane's find prompt"*) and the evidence in the console. It lasts until the tab is
     reopened; a palette entry, "PdfPane: Try the native find panel again", brings it back
     sooner. A stray landing (rule 10) is not a signal: that is a click, not Sublime.
     Builds below 4149 start on the prompt. This is what protects macOS and Linux, where
     B′ is unmeasured.
   - **A landing in the current set** (agreed 2026-09-13). "In selection" produces them
     routinely (item 24), so they are not a fallback signal: the tab says what it saw --
     *"the search stayed inside the selection; if In selection is on, that is why"*, the
     honest wording of 2026-09-23, because nothing here can read the option -- the options
     stay as they were, and the landing is decoded as a re-search. A landing in the
     current set never writes the options, whatever caused it, because round 21 showed one
     misread sticking for the rest of the session.
     **Round 21's reading of Find is falsified** (his 4213 run, 2026-09-23): with the
     option on Find, Find Prev and enter are clamped to the parked selection too, not only
     a toggle's re-search, so they land in the current set like everything else. What
     follows: the calibration landing still cannot detect In selection (it now looks like
     a landing that changes no option either way), and a **typed** landing in the current
     set is not a fallback signal — `landed()` was still treating `predicted=False` there
     as one, and sent the tab to the prompt on the first keystroke with the option on
     (fixed 2026-09-23). Nor does a typed one say the line: with the option off, every
     keystroke after the first lands there (the dev rig, 2026-11-13; fixed 2026-11-14).
     Giving "In selection" a real meaning waits for text selection on a page, a follow-up.
   - **ctrl+i and shift+ctrl+i** (incremental find), and their macOS keys, are bound in a
     PDF tab to the command ctrl+f runs: one panel to support, not two.
   - **The replace panel.** Its `show_panel` is replaced by the find panel and *"PdfPane:
     this is a reader; nothing to replace"*, said on the tab's own keyed status — the
     transient line is painted over by Sublime's description of the park one tick later
     (2026-09-23). The Find menu's Replace… reaches the hook on 4213 and is swapped for the
     find panel like the key (2026-10-10, *"Stage 1b, batch 1"*); the tab is read-only
     either way, so the replace panel's buttons change nothing. Replace and Replace All pressed **in the replace panel's
     own inputs** are refused as well since 2026-09-23: `PdfPaneListener._find_applies`
     asks `findui.is_find_family_widget`, which knows `replace:input:find`,
     `replace:input:replace` and the three `find_in_files:input:*` besides `find:input`.
     The query field's predicate, `findui.is_find_widget`, stays narrow: `find:input`
     alone.
   - **`find_under`, `find_all_under` and Quick Add** are refused from the keys with
     today's messages. From the Find menu they were taken to reach no hook and land, the decoder reading them
     by position (several regions → Find All, anything else through rule 10). On 4213 all
     three reach the hook from the menu and are answered as their keys are (2026-10-10,
     *"Stage 1b, batch 1"*).
   - **Vim modes** (Vintage, NeoVintageous), whose `n`, `N` and `/` search the buffer
     themselves: such a tab gets the prompt, detected from each package's settings. He
     checks it with Vintage enabled.
   - **Folds.** `unfold`, `unfold_all` and the fold-level commands are intercepted in a PDF
     tab and do nothing. A click on the ellipsis does not unfold (item 24), so no refold
     watchdog is needed; double- and triple-clicks across the fold are strays.
   - **Copy and cut.** Nothing intercepts them today, and Sublime copies the whole line
     when nothing is selected, so ctrl+c with a caret on the host line, with the park up,
     or just after a double-click across the fold would put the decoys on the clipboard.
     In a PDF tab `copy` and `cut` leave the clipboard alone and say *"Nothing is selected
     on the page; right-click a word to copy a sentence or paragraph"* (his: fine, and it
     *"could get real use once we have text selection enabled"*). Edit ▸ Copy from the
     menu was taken to reach no hook (unmeasured on 4213) and would then copy the host line; accepted, because the caret
     has to stay where it is for the menu's Find Next to land in the next set.
   - **Edit ▸ Undo from the menu** can undo a splice. Step 2's repair rewrites the buffer
     and resets the host; with the panel open and a query, the suffix is laid again at
     once.
   - **A restored session.** A tab comes back with an old suffix in its buffer: the size
     check fails and the buffer is rewritten. Its saved `color_scheme` points at
     `Packages/User/PdfPane/Pages…`, which PdfPane never deletes, and `plugin_loaded`
     rewrites those files in place.
   - **Find in Files over open files** can match the host line's suffix. Rare and
     harmless; noted, not handled.
   - **Tests, each revert-checked:** each fallback signal switches the tab and a stray does
     not; below 4149, the prompt from the start; a current-set landing shows the message
     and leaves the options alone; ctrl+i, ctrl+h and `find_under` routed as above; the
     fold commands intercepted; copy and cut leave the clipboard alone; menu undo → repair
     → the suffix laid again; a restored suffix → rewrite; the retry palette entry. In the
     editor: In selection on and off, a double-click across the fold, ctrl+c on the host
     line, a vim mode (his check), and a restart with a PDF tab open.
   - **Built 2026-09-13**, in six rounds with four adversarial reviews. Its hardest part
     was keeping the reader's ordinary actions from sending a tab to the prompt: a false
     fallback lasts the whole session. What each plan bullet became:
     - **The restore signal.** A lost retry counts only when the view is back where
       Sublime's find put it. That is either the landing's own viewport (`displaced`,
       passed by landings only), or the same centring on the line that holds the
       selection now, read at check time. A wheel, a zoom, a refit or a reload inside the
       32 ms is not a signal.
       - x counts the same way, but only when it differs from the target.
       - A landing clamped at the top or the end of the document carries no evidence in
         y.
       - Every viewport move the viewer makes goes through `_scroll_to()`, which
         `follow()`s a pending restore instead of fighting it. Every destination reads
         `reader_position()`. This also fixed an older bug: a zoom inside the 32 ms got
         the pre-zoom position written back.
     - **The typed signal** fires only where rule 1 was measured: the first letter into
       a panel opened on an empty field. On 4200 it was judged at the second letter,
       since the first never landed; on 4213 the first letter lands and is the one judged
       — `predicted=True` there, so nothing fires (the rig, 2026-09-23). Since that day
       the shot is spent only on a landing this can read at all: a landing in the parked
       current set is skipped, because it is never predicted BY CONSTRUCTION.
       - Rule 1 is disarmed by any landing that isn't typed (the calibration included),
         by a replaced panel (ctrl+i in the field), by escape, and never armed for a
         reversed panel.
       - While it is armed, a landing the park's starts reproduce counts as a button
         only after exactly one change to the field. The count restarts when the field
         empties.
       - A landing with several regions is never typed. A later keystroke's
         `predicted=False` is only traced.
     - **At a signal:**
       - the tab's decoys go;
       - the status bar names the build and the OS;
       - the console gets the evidence and the last 20 trace lines;
       - the find panel is hidden without cancel, so the highlights stay (his choice,
         2026-09-13).
       On the prompt, ctrl+f, ctrl+i, F3 and ctrl+h open it through one `open_find`. The
       fallback is kept in memory, so reopening, a restart or a plugin reload ends it.
       "PdfPane: Try the native find panel again" is offered only on a fallen-back tab,
       and it re-shows an open panel. Builds below 4149 start on the prompt.
     - **Vim modes:** Vintage or NeoVintageous counts as on when it isn't in
       `ignored_packages` and has `.py` files under `find_resources`. It is re-checked at
       every PDF tab's activation, and the message names the package.
     - **A current-set landing:** it says what was seen — *"the search stayed inside the
       selection; if In selection is on, that is why"* (the honest wording of 2026-09-23;
       nothing here can read the option) — never writes the options, and is acted on. A
       keystroke's landing there says nothing: it is find-as-you-type's own (2026-11-14).
       It is also **not** a fallback signal, typed or not: `landed()` was still reading its
       `predicted=False` as one until 2026-09-23. **Deviation, judged sound in review:**
       In Selection's Find Prev decodes as `prev`, not as the re-search this bullet says.
       Since step 5's `"prev end"` start, the decoder knows that press. (Round 21 read it
       as landing in the sentinel; that reading is falsified — see item 24 — so the
       deviation stands on the `"prev end"` start alone.)
     - **The keys:**
       - ctrl+i and shift+ctrl+i (super+ on macOS) run `pdf_pane_find`.
       - ctrl+h opens the find panel instead, with *"PdfPane: this is a reader; nothing
         to replace"* — on the tab's keyed status since 2026-09-23, because Sublime's
         description of the park paints over the transient line a tick later.
       - **The same swap without a press** (his call, 2026-09-23: *"swap"*, built the same
         day): a replace or incremental find panel left up when a PDF tab
         BECOMES the panel's target, through the same command and onto the same keyed
         status, with *"PdfPane: that panel cannot search a PDF page; the find panel took
         its place"*. **Find in Files is NOT swapped** (his call, later the same day:
         *"find in files is not tab-only, so it should not be replaced"*). See
         *"Decided by him, 2026-09-23"*, item 2.
       - find_under and Quick Add are refused with the existing messages, and only
         over a PDF tab or **a find-family input**: `find:input`, the replace panel's
         `replace:input:find` and `replace:input:replace`, and the three
         `find_in_files:input:*` (`findui.is_find_family_widget`, 2026-09-23). Never in
         the console, incremental find's own field, or another widget.
     - **Find All Under** (alt+F3, and ctrl+super+g on macOS, a key from memory that
       VERIFY asks about): **his decision, 2026-09-13:** F3's search, started from the
       first page, through `act` as a new verb `first`.
       - At HEAD it counted every match. That count stayed on the panel's Find All
         button and in the palette until Find All became the list of every match,
         which replaced it (2026-11-15, follow-ups).
       - From the Find menu it reaches the hook on 4213 and is answered as alt+f3 is
         (2026-10-10, *"Stage 1b, batch 1"*).
     - **Folds, copy and cut, undo, a restored session:**
       - `unfold`, `unfold_all` and `fold_by_level` do nothing in a PDF tab.
       - copy and cut leave the clipboard alone, with the planned message.
       - After a menu-undo repair, the owner re-lays the decoys one tick later.
       - `write_buffer` also removes a fold left from the last session.
     - **Find in Files:** noted, and then DECIDED — it is never swapped (his call,
       2026-09-23: *"find in files is not tab-only, so it should not be replaced"*), so
       nothing is built for it and nothing takes it away. Item 2 above.
   - **Tests:** 699 tests, 19 probes; the findui probe has 361 checks and runs in every
     delivery mode, and 90 mutations each fail their named check.
     The editor questions are in VERIFY §8.

   **Step 7 — the docs.** Each step's docs ship with that step: step 1, which can ship on
   its own, takes its README changes with it (the page title, and one empty line per
   page where the README says the buffer is page numbers). Step 7 is what is left when
   the rest of B′ lands, in one pass.
   - **README.** "What it does": the search bullet describes Sublime's own find panel
     over the page (Find, Find Prev, Find All, the three toggles and search-as-you-type,
     the highlights on the page, and PdfPane's matching kept), plus a bullet for the page
     titles. The keys table: ctrl+f and ctrl+i open the find panel, enter and shift+enter
     step, alt+r / alt+c / alt+w are the panel's own toggles, F3 re-finds after escape,
     and escape closes the panel and clears the highlights. Settings: the `find_ui`
     bullet goes. "What it cannot do": the bullet about the panel's dead buttons goes,
     and B′'s limits come in (measured on Windows 4200 only, with the fallback to the
     prompt elsewhere and below 4149; a search that stayed inside the selection; a faint `…`
     on the search's page line on light schemes; Edit ▸ Copy from the menu copies the
     hidden line; Find in Files over open files can match it). "How it works": one
     paragraph on hearing the panel through landings on an invisible line, pointing here
     for the measurements. And what PdfPane writes into `Packages/User/PdfPane/`, and
     that deleting it is harmless.
   - **The settings file:** `find_ui` and its comment go.
   - **`messages/install.txt`:** the search paragraph names Sublime's find panel, and
     beside "Requires Sublime Text 4107" it says the find panel needs 4149 and older
     builds get PdfPane's prompt. **An update message** (`messages.json` →
     `messages/<version>.txt`) for the release that ships B′: the find panel, the page
     titles, and the generated scheme files in the User folder.
   - **The palette** (his: *"all right"*): out go "Find options", "Find diagnostics (why
     did enter do nothing?)", "Log keys and commands (then press enter in the find
     panel)" and the five "Probe … the find input" rows for the dropped chips, with their
     commands in `selfcheck.py`; in comes "PdfPane: Try the native find panel again"
     (step 6).
   - **The self-check** (his: in this step). "PdfPane: Self-check", which
     `messages/install.txt` asks people to paste into a bug report, names the find UI in
     use: the native panel, or the prompt and why (the build, the signal that fired, a
     vim mode). A fallback on macOS or Linux then arrives with its reason.
   - **`docs/TESTING.md`:** the new test modules (`decoys.py`, `ViewportRestore`), the
     harness's two realistic fakes (a replace that moves a fold's start; `find_resources`
     listing a new file only after a delay), and the NativeFindProbe package as where the
     measurements came from.
   - **`docs/VERIFY.md`:** one B′ section gathering the editor checks of steps 1 to 6, his
     vim check included; §3's F3 check becomes *"escape, then F3: it re-finds"*.
   - **This file:** item 1 closes with a pointer to what shipped, and *"Where 2026-09-11
     left it"* is rewritten for the new state. The brainstorming proposal is marked as
     implemented.
   - **Built 2026-09-13**, in three rounds with one review of the docs against the code
     (the code side was clean). Where it differs from the plan above:
     - **No update message.** His rule: the first release is 1.0, once every todo is
       done (item 5), so `messages/install.txt` is what readers see. It names Sublime's
       find panel, build 4149, the vim fallback and the User-folder scheme files.
     - **The palette.** Out: "Find options", "Log keys and commands" and the five "Probe …
       the find input" rows, with their commands. **"Find diagnostics" stays** (his:
       *"still a WIP"*), captioned "(what the find panel did)", because VERIFY §8 runs it
       from the palette: the palette leaves the find panel alone, and the console takes
       its place. "Count every match (Find All)" stayed until Find All became the
       list, whose palette row replaced it (2026-11-15, follow-ups).
     - **The self-check** names the find UI per tab: Sublime's find panel, or the prompt
       and why (the build, vim, or a signal with that tab's own evidence, which
       `fall_back` now keeps per tab; his OK). The pasteable one-liner carries `find=…`.
     - **Every fold command in Sublime's keymaps is intercepted** (his OK): `fold`,
       `unfold`, `unfold_all`, `fold_by_level` and `fold_tag_attributes`. Edit ▸ Code
       Folding from the menu was taken to reach no hook (unmeasured on 4213), which README says.
     - **Where the plan's claims were wrong,** the docs follow the code instead:
       - the faint `…` is on dark schemes (grey on light);
       - a clone made mid-session has no pages until a restart;
       - deleting the scheme files is harmless only with Sublime closed.
     - **README states several things that only the editor can confirm:** copy and cut,
       ctrl+h, Quick Add's message, a title shown whole on hover. Each has a box in
       VERIFY §8 that names the sentence to change if it fails.
     - **VERIFY:** old §8 to §11 became one §8 (8a to 8k, 75 checks), in the order of one
       sitting; §9 to §11 are retired.
     - **Left for him:** `install.txt`'s Windows route (WSL or winget), which he checks
       once we are done.
2. **§04, which that plan reshapes.**
   - **The find prompt's mode chips — dropped by him on 2026-09-12**, together with
     `docs/VERIFY.md` §4's three presses: the prompt is only a fallback now (item 1), and a
     fallback needs no chips. What was measured for them stays in the record above.
   - **The note editor** — untouched by the find panel and still open. The shipped prompt
     cannot show a multi-line note although its caption promises one. Two candidates,
     neither chosen: make the `pdfpane_note` output panel editable, or a phantom preview
     beside the input (which would bring VERIFY §4's dropped presses back).
3. **Decisions waiting for him:** whether a recompile should keep the previous build's
   pixels until the new ones land (the zoom fix deliberately left it); pyyaml as a test
   dependency; **whether an annotation lying on a link should own the tooltip** (moved
   here from `docs/VERIFY.md` §2 on 2026-10-01, because it is a decision and not a check:
   the press is fixed — `click()` asks `annot_at` before `_link_at` — but the tooltip is
   still the link's, since bands sort by `(top, rank, area)` and rank breaks only an exact
   tie; owning it needs the band emitted after every link it overlaps regardless of
   vertical order, which is the order top-to-bottom exists to keep); three ideas for later — Copy ▸ Table, Copy ▸ Image, a better undo/redo;
   and, once a fourth and now in item 1's plan, **a thin header line above each page** (his, 2026-09-12, from the native-find
   probe's grey banner: *"I like it"*). A one-line phantom row that says which page this
   is, the outline section it starts in, maybe more — so the gaps between pages can become
   true gaps instead of carrying `  3 / 338` in the code font. Constraints to design
   around, not solved: the buffer line cannot go — its rendered height IS `Layout.chrome`
   and its strip is the only place a left click focuses the tab — so "a true gap" means a
   line whose text is invisible or empty, and `buffer_is_ours` and the page syntax learn
   that shape; a header row inside the page phantom adds height, and that height must be
   the SAME on every page — one line, the section title shortened in Python to fit, a px
   line-height (whether minihtml honours it exactly is still to be measured), and the row
   present even on a page with no section. *(Superseded 2026-09-12: the header is now the
   first step of item 1's plan, and round 18 moved it into an inline phantom on the empty
   page line, where it adds no height. The uniformity and chrome constraints in the rest of
   this note no longer apply; see step 0 items 13–15.)* A uniform row is exactly what `calibrate()`
   already absorbs into the per-page chrome, which is itself "line height plus phantom
   padding", and a press still maps to the right point because it is converted through
   that chrome; only the initial chrome estimate (24) should grow with it. *(Corrected
   2026-09-12: the first version of this note said the height must be counted in
   "rather than absorbed by `calibrate()`" — too strong; non-uniformity is the danger.)*
   How the probe does it (`native_find_probe.py`, `page_html`): the first row of each
   page's own phantom, `font-size:11px`, a literal grey, plain text, its height merely
   assumed (16 px in the band maths); in PdfPane it would take `color(var(--foreground)
   a(0.5))`, which renders in phantoms, and the `system` font. His view: *"sounds like a
   cheap feature"*; and the native panel's decoys live on that same number line.
4. **Or §07's ideas instead**, if a bigger single win is wanted. The largest is
   **trimming the margins to the text block** — the review's *"biggest readability win
   available for your actual workflow"* — tagged *measure*, not *yes*.
5. **M5 last, by construction.** Its version floor gains an input from item 1: the
   native panel needs build 4149 for the `FindFlags` it reads options with. **His rule
   (2026-09-13): the first release is 1.0, and only once every todo is worked off** — the
   rest of the UX review, the postponed ideas, his follow-ups. So nothing ships before it
   and no update message is written until then; `messages/install.txt` is what 1.0's
   readers see.

**His follow-ups, once the UX work is done (his list, 2026-09-13):**
- ~~**File ▸ Print from the menu prints the page-number lines.**~~ **Built 2026-10-15**
  (*"Print: the pages, the way Sublime prints"*, above): PdfPane defines its own
  `html_print`, which prints a PDF tab's pages through the browser and hands every other
  view to the `html_print` that would have run without it. `_print_instead`,
  `_PRINT_COMMANDS`, `lpr` and the print verb are gone. The menu's Print was measured on
  4213 to reach `on_text_command` with the focused view (2026-10-15); it was never
  `print`/`prompt_print`, which is why the old catch could not fire by any route.
- **Text selection on a page**, so the find panel's "In selection" means what it says
  and ctrl+c gets a real job (step 6 makes it a message until then), *"if we find a good
  way to integrate the feature"*.
- **Opening a PDF should feel native.** Today Sublime's own tab opens first, then ours,
  and Sublime's closes. Wanted: only our tab opens, and Sublime's only if loading fails.
- **ctrl+click in the side bar** opens a file beside the current tab; for a PDF only the
  PDF tab shows. It should split like any file.
- **File ▸ Split View** should give two independently scrollable views of one PDF;
  PdfPane struggles with loading there. **This is the mid-session clone** (his
  confirmation, 2026-10-10): measured by the rig on 4213, the clone draws page 1 but is no
  PdfPane tab (no viewer, no titles, the application's scheme), because a viewer is
  attached only when a PDF opens and when the plugin loads. The fix is a viewer for a
  clone the moment it is made; *"Stage 1b, batch 1"*.
- **Adding and removing a PDF's password.** PdfPane reads encrypted PDFs but can neither
  encrypt nor decrypt one. Both are possible in principle (writing a copy with or
  without encryption); which tool versions do it is unmeasured.
- **A signature from the context menu**, for example from an image file. Check the older
  "signing feature's second look" (2026-08-28) first.
- **Compose an accent from the page's geometry, not from the string (his, 2026-09-23).**
  A PDF draws glyphs at coordinates: an accent is drawn with almost no advance and overlaps
  the letter after it, while a literal `~` or `^` has its own advance — and the font's
  encoding maps both to the same code point, so the extracted string cannot tell them apart
  while the page plainly can. Composing in the structured-text layer, from the quads, fixes
  `ˆıle` and `˜nombre` AND keeps `˜user/notes`, and it is the only thing that can ever fix
  `` \`a ``, which arrives as an ASCII backtick. It moves `Line.text`, so every hit offset,
  `index_map` entry, highlight rectangle and index probe moves with it: plan it in one pass
  with the `fold` item below, which is the same layer.
- **`fold`'s accent rule, one design pass (his, 2026-09-23: "follow up").** Two symptoms,
  one layer: the ligature table is consulted before normalisation, so a copied `ǣ` no
  longer finds its own page, and the digraph branch looks backwards as well as forwards, so
  `na¨ıve` offers `naeive`. Both only ADD hits. Plan it beside the geometry question under
  *"Decided too, 2026-09-23: the fifth"* — composing an accent from the glyph boxes instead
  of the string is the same layer, and it is the only thing that can fix `` \`a ``.
- **Find All as a list of every match (his, 2026-09-13; built 2026-11-15).** He asked for a
  row per match, page and snippet, preview on moving, Enter to go, Escape to put back,
  bound to the find panel's Find All in place of the count he called useless. Built on
  branch `find-all` from `~/.claude-scratch/pdfpane/find-all/design.md` v3.9, through
  its attack, rig and review rounds; the design is the record of every rule and its
  measurement.
  - **What it is.** Find All (the button, alt+Enter, the palette's *List every match*,
    the widget menu, and the prompt) lists the live search of the find field: a header,
    one row per match in page order (`p. 126:` and a snippet of at most 90 characters,
    80 beside a link column, the match outlined in `region.yellowish`), and the
    status as phantoms at both ends.
    Rows come up to the first page not read (the frontier), from a queue of their own
    below the index and the visible pages, so F3 and the screen are never kept waiting.
    The cap is 10,000 matches, stopped at a page's end with the real count. The count
    and its palette row are gone (his Q3).
  - **Two forms** (his Q1, Q5, Q6): the bottom panel `Find All (PdfPane)`, one per
    window (the default), or with `find_all_results: "tab"` a results tab per Find
    All, opened beside the PDF in its group (`new_file(ADD_TO_SELECTION)`); the panel's
    header has `keep in a tab`. One `List` in core/matches.py; `TabList` is its tab.
  - **His decisions:** a changed PDF re-lists the panel (shown: at once; hidden: when
    next shown) and freezes a tab, `(old)` on its name and labels, its found `.tex`
    links still live, rows never looked up marked (Q2); a hand-over to a clone and a
    plugin reload carry a results tab unchanged; in a tab every row's source is
    looked up in the background, the rows on screen first, the rest only while the
    text worker is idle; inside a results tab the find keys are Sublime's own; in the
    declined state a row's follow and a found link go directly, with no dialog; Q7, a
    build's time carried in the PDF for marks saved on another machine, stays a gap
    (the own-saves record is this machine's); links as underlined text opened by a
    double-click (v3.13, "as recommended").
  - **The calls around them** (the designer's and the coordinator's, not his): the
    panel carries across a plugin reload too (C34); the find keys in the panel hand
    off to the PDF (C20); a tab looks up the rows on screen during reading too
    (review 8); a stale sidecar's dim underline is chosen when a list opens (C79);
    and every class-3 declaration below.
  - **What came with it:** the build's time lives on the Viewer (`built_ns`) and in a
    record of PdfPane's own saves (`own-saves.json`, rule 0.7), read through one
    resolver, `build_time`, by every staleness check, so a marks save never makes the
    build's own SyncTeX data look stale; a list's identity is one slot with nine
    named movers, mirrored in a results tab's view settings for hot exit.
  - **v3.12, after the rig ran it on the build** (design v3.12's step back; its
    attacks v310-ui, v310-scheduling, v311-rules; rig R7-RT14, Q-WS, Q-SG):
    - every Find All posts a PdfPane line through its own window — `-- the list is in
      the panel below` / `in its tab`, or `search first, then Find All lists them`,
      the whitespace-only field too — where the build left Sublime's `Found N
      matches`, which counts the decoys (class 1); it goes when the list is hidden or
      closed within 5 s, and a landing's note that won is never taken down;
    - the panel's *not in front* line is the list's own status message at every
      refused move, and in the header and foot, and no longer the covered PDF's key,
      which shows only once it is false; taken down on the one edge every way back
      passes, only while it is ours and young (`post` / `clear`);
    - while the index builds, the list's line says `waiting for the text index: N of
      M pages indexed` and moves each chunk (rig R7 read a frozen `listed pages 1–1`
      for 40 s);
    - a link's text never changes with the reads state; `source links: from the build
      of …` goes first in the header and the foot outside `claimed` and in a frozen
      tab, which names the freeze's own time apart (C73);
    - one results tab per window and group is PdfPane's, in memory: a new or reused
      tab replaces only that one if it is still selected beside the PDF
      (`select_sheets` with every group's selection, then `focus_view`), so the
      group no longer fills with panes (rig RT10) and tabs he selected stay;
    - with a SyncTeX sidecar and the tool every row carries a reserved run of 24 + 2
      spaces after its label, the column a link's text takes; snippets beside it are
      cut to 80 characters.
    - review 9's fixes: a reused results tab already selected only takes the keyboard
      and leaves PdfPane's record alone, letting nothing go (F2, F6; since 146231a);
      the not-in-front line also goes when the list is hidden or ends (F3).
  - **v3.13, the links** (his answer 2026-11-15, "as recommended"; rig Q-LC): a found
    link is underlined text in its row's run (`trees.tex:12`, cut in the middle so
    `:line` stays), written by a same-length replace, so nothing after it moves; it is
    opened by a double-click -- the hook swaps the double-click's second press when
    it lands in the link's underline region, which Q-LC measured to run the command
    once with nothing selected -- and a single click only moves the caret. `no source`
    and a frozen tab's `not looked up` are text too, dimmed by the list's syntax. A
    sidecar older than the build at the list's opening dims the underline (C79). A
    stale or inert panel keeps its underlines (since 2026-11-17, below); a restored
    tab's are drawn again from its sources. The link phantoms, their title and tooltip, the per-row `…` and every
    redraw of them are gone; no hand pointer. Underlines live in region keys of up to
    256 links, and a freeze or a restore reads the tab's text once (review 10, F1).
  - **v3.15, a lookup is answered only by a clean run** (his decision through the
    coordinator: a failure shown as `no source` was a lying line). `run_synctex`
    answers only for rc 0, no `SyncTeX ERROR`, something on stdout and not wsl.exe's
    UTF-16; anything else is failed with a short reason (`timed out`, `exited with code
    N`, ...), which inverse search, forward search and the SyncTeX status command now
    say as `SyncTeX failed -- <reason>` / `FAILED:`. A failed lookup says `lookup
    failed`, dim, and is retried (twice a row, 10 s apart; 3 in a row or 10 in all
    pause the list, with a cause-true line; Find All again retries). The synctex probe
    is present, absent (cached) or failed (not cached), one at a time, and the UI
    thread only reads its cache. A sidecar alone gives the link column; with the tool
    absent the line says what helps. The load's "no synctex" counts only within the
    probe cache's generation (the coordinator's call): after a settings change Find
    All's lookups and inverse search probe again instead of staying "missing" until
    the tab reopens. A probe that could not run (not "absent") pauses the list with
    `synctex could not be run (<reason>) -- install it or set synctex_path, then Find
    All again`, wsl.exe's own first line as the reason (the coordinator's call,
    review 11).
  - **v3.18, a closed PDF's frozen rows reopen it; the page label underlined** (his
    requests 2026-11-16: "would be good, yes"; "the page link should also be underlined
    as long as the link works"; design v3.16-v3.18, attacks v316-reopen, v317-reopen;
    branch `reopen`). A tab frozen because its PDF was closed keeps its row data
    (page, ordinal, width, rects; ≤ ~7 MB at the cap) until it closes, a plugin
    reload or a restart; every other freeze drops it. Enter, keypad Enter or a
    double-click off a link there reopens the PDF through `pdfpane.open_at` (so a
    password prompt comes first) in the pressing view's window, with the one
    master-path change: `add_to_selection`, off by default, through `open_at` ->
    `open_pdf` -> `_open_pdf`, so `new_file(ADD_TO_SELECTION)` joins his selection
    (`.tex | results | PDF`); every other open's flags are unchanged. It opens only
    while the open tab, or the file on disk, is the version the list read; else one
    true line per case (R1). One pending landing per list, latest wins, each open its
    own token; `opening <name> at p. N…` is a transient that on_ready takes down
    first; the landing is the existing non-live `follow_hit` with Back pushed, its own
    line only where no find session would make `follow_hit`'s tail false. The tab
    stays frozen. A ninth identity mover keeps such a list on our own text-free save
    of the reopened PDF. A row's page label `p. N` is underlined like a link in every
    state (his decision 2026-11-16, in place of design 8.2's variants: "a link is a
    link, whether it works or not"; a follow that cannot land says why): live in its
    own keys (`pdfpane_lbl_<n>`, one per write), copied by `keep in a tab` and to a
    clone, kept in a stale or inert panel, and drawn again from the
    text (`_ROW`, keys of 256 rows) at a freeze -- whose ` (old)` goes in at the
    label's end, RZ (2) unmeasured -- and at a restore. Only where the rows go (a
    re-list, a retired panel) or the tab stops being a list (saved: an ordinary file,
    its links and outlines erased too) does it go. The source links in a stale or inert
    panel: the same since 2026-11-17 (below). Tests: `reopen_probe.py` (Z1-Z25, U1-U10, Va1); open on the
    rig: RZ, RU (VERIFY §13).
    - The landing waits for Sublime to have laid the reopened PDF out whole (the rig's
      R-1 on f7ea55d: pgfmanual's view measured 1,180 px of 1,557,460 at the load's
      on_ready, the landing's scroll was clamped, and the view sat on page 1 under a
      line naming page 90). Since fresh-open landings (below) this is the Viewer's own
      rule: the place parks the match and its poll lands it, with the band, the line and
      the keyboard as the landing's `then`; `awaiting` and `matches.tick`'s re-ask are
      gone. The forward search and the page route into such a PDF land the same way.
    - A closed-frozen tab whose rows were lost names the route that lost them: the
      restart, the plugin reload, or (the review of a57ac5c) a project switch, `…
      was closed, and its matches were not kept when this tab was reopened -- open
      the PDF and Find All again`.
    - **Declared class 3** (design §15; the review of a57ac5c, finding 1, widening
      §15's escaped-prompt line): a landing left owed by a reopen that never called
      back -- its password prompt escaped, or its PDF tab closed during the load
      (the closed Viewer drops on_ready) -- stays pending; if he then opens that PDF
      himself and presses during its load, the press replaces that pending row,
      `opening <name> at p. N…` shows and expires with no landing, and the next press
      lands.
    - **Declared class 3** (review 2): a landing owed until Sublime has laid the
      reopened PDF out whole has no upper bound. It takes the keyboard into the PDF
      only while the keyboard is still in the view he pressed in or in that PDF (the
      rig's RC-1, fixed); otherwise it lands without it.
    - **Declared class 3** (the rig's RC-2): the PDF closed while its landing waits
      for the layout leaves `opening <name> at p. N…` standing until it expires (~3.5
      s): with no Viewer left, no poll comes to take it down.
  - **A stale or inert panel's source links stay links** (his decision 2026-11-17, "yes,
    same behavior for both" as the page labels; branch `stale-links`; design row S7
    reversed). A panel hidden when its PDF changed (stale) or changed under another
    search (inert) keeps its found links underlined -- no region call at the change
    (P14) -- and a double-click on one opens the source stored for it, as a frozen
    tab's does: `path:line`, the isfile check, no new lookup; a file gone says `… is
    no longer at <path>`. A double-click elsewhere on such a row still says why it
    cannot follow. Its header and foot begin `source links: from the build of …` in
    every reads state, as a frozen tab's do (`_dated`; the coordinator's call: the
    lines it opens are that build's). The underlines go only where the rows go (a re-list's `_reset`, a
    retired panel, `_clear`) and at `saved()`. A stale panel is re-listed as soon as
    it is shown, so on screen this is the inert panel's. Tests: `matches_probe.py`
    S7, T8b, F1p.
  - **Declared class 3** (the coordinator's calls under his severity rule):
    - review 9, F1: the 5 s clear can wipe a later status line that did not go through
      `post` -- PdfPane's own landing or reload note, or another plugin's -- posted
      within those 5 s;
    - review 9, F4: the tab form says `<pdf> is not ready yet` on the window's bar for
      a caret move during a reload, before the freeze;
    - review 10, F4: a snippet that began with `no source` or `not looked up` and two
      spaces would be dimmed like a marker; a snippet's whitespace is collapsed, so it
      cannot;
    - review 11, F8: since the probe-generation rule, any PdfPane settings change makes
      a no-synctex machine's sidecar PDF usable for inverse search again until a press
      probes; it costs one probe, and what it then says is true;
    - review 10, F6: answers found in the last two seconds before a hot exit come back
      as plain text, not underlined and not openable (the sources setting is written
      every two seconds).
  - **Tests:** `listing_probe.py`, `matches_probe.py`, `tab_probe.py` (the results tab,
    on a fake built from the tab rig's RT1-RT11), `reopen_probe.py` (v3.18) and
    `include_probe.py` (`\include` with the real pdflatex, mutool and synctex); every
    row revert-checked.
  - **Answered on the rig** (2026-11-15, `docs/VERIFY.md`'s Answered, on d69c443 with
    v3.9's phantom links): R9, R10, RT10, RT13 (`\include` live on Windows), RT14.
  - **Open** (`docs/VERIFY.md` §13 has a box for each): R7's rerun (pgfmanual: the
    index line moving and F3 landing; smooth scrolling is R-PS1's, the parse-stall
    item below); R8 (Windows' mutool and synctex costs, with
    native tools); Q-LC repeated on the build (the double-click on a real link in the
    panel and a tab); RT14's underline through a live scheme switch; rule 0.7's RW
    arms not reached (RW4, an elevated Sublime; FAT, exFAT, SMB and OneDrive); a match
    after a math letter; and his eye.
- **The text worker's parses no longer stall the UI (parse-stall, built 2026-11-16 on
  branch `parse-stall`; his "as recommended", 2026-11-15).** R7i's class-2 stall: on
  pgfmanual the worker's parses held Sublime's UI callbacks 50-140 ms each, ~2 per index
  chunk and ~1 per XML batch. **The mechanism, measured** (design
  `~/.claude-scratch/pdfpane/parse-stall/design.md`, CPython 3.14 and 3.12): a single C
  call holds the GIL for its whole run -- `json.loads` ~23 ms per MB, `ET.fromstring`
  ~20 ms per MB -- while the pure-Python part of a parse, most of its CPU, hands the GIL
  over every 5 ms and never stalls; `sys.setswitchinterval` cannot reach inside a C call.
  **The fix** bounds every such call: `pdftext.load_json` (json.loads with an identity
  `object_hook`, a hand-over per JSON object) in `parse_json`,
  `renderer._json_page_count` and `renderer._join_json` (since round 2, below, the first
  two decode with their own hooks, which run the same hand-over); `pdftext._xml_tree` (expat fed
  `XML_PIECE`, 64K characters, at a time) in `parse_xml`, behind `well_formed` as before.
  Over 46 index chunks and 18 XML batches on 3.14: worst gap 170 -> 27.5 ms (JSON) and
  120 -> 25 ms (XML), none over 50 ms; the cost within noise; every Page field identical
  on all 85 inputs and the same error on 1,700 malformed ones. Kept on purpose: the
  count's duplicate parse (design call 1; a speed item, ~4 % of pgfmanual's index, his
  if he wants it). Declared (class 3): `_join_json`'s `json.dumps`, only on a resumed
  batch, stays one C call (~10-30 ms). The gap left grows with the chunk's size (the
  decoded document freed in one cascade): real 64-page chunks stay at or under 31.4 ms;
  only a chunk over ~6 MB (over ~100 KB of stext per page) nears 50 ms
  (rotated-and-large's whole stext.json, 6.87 MB: 28-52 ms). The hook moves the JSON
  nesting limit by 2-3 levels (52,130 -> 52,127 on 3.14), unreachable: mutool's
  stext.json nests ~6 deep.
  - **Rows:** `test_pdftext.py`'s `TestParsesHandTheGilOver` -- T1 expat gets the XML
    in pieces, T2 the hook runs once per JSON object, T3 every Page field of seven
    fixtures equals the one-call parses' (and in 7-character pieces on the small ones),
    T4 a cut output raises the same type and message; `test_renderer.py`'s
    `TestTheCountHandsTheGilOver` (the count and the join go through `load_json`);
    `parse_stall_probe.py` (P1, the gaps beside a 10 ms tick, against plain parses
    timed in the same run). T1, T2, the count and join rows and P1 revert-checked; T3
    and T4 pass on the revert by design.
  - **Open** (`docs/VERIFY.md` §13, a box each): R-PS1, the stall gone in the plugin
    host (R7i's method on the build, 4215 and 4213, and your eye on the wheel while the
    index builds); R-PS2, a question: do `sublime_api` calls release the GIL, so that
    API-heavy callbacks queue behind any Python-heavy worker -- a separate item if so.
- **Round 2: the convoy and the worker's GC (parse-stall, built 2026-11-16 on branch
  `parse-stall-2`, on c80364d).** What round 1 left (the dev rig's Stream 5, c80364d,
  4215 and 4213): 8-19 gaps over 50 ms per run beside a parse, in two halves. **P:convoy**:
  a UI callback's 2-10 `sublime_api` calls each waited 5-22 ms -- a call gives the GIL
  up, the parsing worker takes it, and the UI thread waits a whole switch interval to get
  it back, per call. **P:gil**: most of those gaps contain a full (gen-2) GC pass, 16-19
  per job, median 32-37 ms, and nearly all on the text worker: its own allocations
  trigger them. Design `~/.claude-scratch/pdfpane/parse-stall/design-2.md` (revised
  against the rig's host premises; `design-2a.md` the first version). **The fix**, in
  three parts and no process-wide setting (`sys.setswitchinterval`, `gc.freeze`,
  thresholds: one value for every package in the host, no owner):
  - **`pdftext.courtesy`**: at the worker's hand-over points (the JSON hook every 64
    objects, `parse_json` and `parse_xml` per block, `_xml_tree` per feed,
    `Viewer._read_hits` per page and per hit), every `YIELD_EVERY` (1 ms) it checks
    `sys._current_frames()`, and while a thread of `_DEFER_TO` is inside Python it sleeps
    `YIELD_SLEEP` (1e-4 s; 0.53 ms in the host). `_DEFER_TO` holds thread ids: the main
    thread's, and the async thread's, which `viewer._tick` registers (`defer_to`) --
    the host's async thread is a new Dummy for `threading` in every callback, so only its
    ident is stable. Idle UI threads have no frame, so an idle UI costs only the check.
    Never `sleep(0)`: on Windows it releases the GIL without waiting (0.4 us in the host),
    and in the model such a release starved the UI (a 20-call poll 500-800 ms against
    c80364d's 126-140).
  - **The count hollows** (`renderer._json_page_count` decodes with `pdftext._hollow`):
    every object but the one holding `"pages"` keeps its keys and drops its values, so
    the chunk's ~52 k dicts (on 3.14 every dict is GC-tracked) die young.
  - **parse_json compacts its text blocks** (`pdftext._text_block`): a block keeps every
    key but `"lines"` plus its `(text, box)` spans, so the line dicts die young; anything
    odd comes back as it came and `parse_json` meets it as before.
  In the design's host model: a 20-call poll 126-140 -> 10 ms (median), an API call 5.5
  -> 0.08 ms; gen-2 passes 6 -> 3 and ~60 % shorter, gen-1 time ~60 % less; cost within
  noise idle (the checks <= 2 %, the hooks +0.7-2.2 %), ~+5 % of parse wall time beside
  a busy UI (an upper bound of ~+22 % at c80364d's in-Python shares: the gate true on
  ~42 % of checks, 0.53 ms each per 1 ms of work; ~+7 % of the index, the parse being a
  third of a chunk). Results identical
  on 3.14.7 and 3.12.3 -- the count, `parse_json`, `parse_xml`, the XML count and
  `_read_hits`, 2,218 outcomes: every `data/` input (57 JSON, 28 XML) whole and in 10
  malformed variants each, and 40 odd shapes; and the whole inputs again with every
  check sleeping. Design calls
  (his to overrule): `YIELD_SLEEP` 1e-4, never `sleep(0)`; `YIELD_EVERY` 1 ms (0.5 ms
  barely better for twice the checks); the hooks keep every key but `"lines"` and fall
  back to the raw dict; the XML pull parser not taken (+4-5 % per XML batch for little);
  no UI-side caching of API calls, the next lever only if R-PS3 still shows P:convoy.
  Declared, class 3 until R-PS3 says otherwise: a callback's first GIL take (<= 5 ms),
  C stretches of <= 17 ms, the GC passes left; threads other than main and async (other
  packages' workers, PdfPane's render thread) are not deferred to. Declared after the
  review of f4c1a1f, class 3, one line each:
  - (a) while a UI thread stays in Python (another package's long callback on main or
    async), every check yields ~0.53 ms per 1 ms of work: about +50 % parse time for that
    stretch; R-PS3's index-end bar is where it would show.
  - (c) P2's arm B came in at 0.62 ms once against its < 1 ms bar (17 of 18 runs 0.09-0.21
    ms): a flake risk, not a wrong bar.
  - (d) two PDFs indexing at once leave ~1.2 ms per API call (one worker ~0.1 ms; the
    courtesy off 5.7 ms); not the shared `_next_check`'s doing.
  - (e) the hooks' extra Python frames move the JSON nesting limit by 1-5 levels (count
    52,121 -> 52,116, `parse_json` -> 52,117 on 3.14; 9,991 -> 9,990 on 3.12),
    unreachable: mutool's stext.json nests ~6 deep.
  - (f) `courtesy()` on a deferred-to thread (the main thread parsing) still moves
    `_next_check`, delaying a worker's next check by <= 1 ms: harmless.
  - (g) the longest gen-2 pass per job is longer with the courtesy than on c80364d: 56-64
    ms against 43-50 (the rig's A/B of ac1b983 against the courtesy alone, 2026-11-17: the
    courtesy alone shows it too, 61-64 ms, so it is the courtesy's, not the GC hooks');
    class 3, its cause not measured.
  - **Rows:** `test_pdftext.py`'s `TestTheParseStepsAside` -- T5 the gate (no sleep
    with no deferred-to thread in Python, one `YIELD_SLEEP` per period with one, never on
    a deferred-to thread, no frame read inside a period; the shipped values), T6 the
    points (hook, `parse_json`, `_xml_tree`, `parse_xml`), T9 the fixtures read the
    same with every check sleeping; `TestTextBlocksAndTheHollowCount` -- T11 `parse_json`
    decodes with `_text_block`, which keeps every key but `"lines"`, T12 the count and
    `parse_json` give the plain hook's outcome on the 20 odd shapes and on the fixtures
    with their malformed variants; `test_renderer.py`'s `TestTheCountHollows` (T10);
    `hits_probe.py` section 6 (T7 `_read_hits`' points, T8 `_tick` registers its
    thread); `parse_convoy_probe.py` (P2, the per-call wait beside a parse with and
    without the courtesy) and `parse_gc_probe.py` (P3, gen-1 + gen-2 collections at
    most 0.6 of the plain hook's: 70 -> 34). All revert-checked; T12 and T9's identity
    pass on the revert by design.
  - **Open** (`docs/VERIFY.md` §13, a box each): R-PS3, the convoy and the GC passes in
    the plugin host (the s5-host job on the build against c80364d, 4215 and 4213, and
    your eye on the wheel while pgfmanual indexes after Find All); R-PS3's `sleep(0)`
    arm, a question: does `sleep(0)` hand the GIL over in the host after all.
- **Fresh-open landings: land when laid out (built 2026-11-17 on branch `fresh-open`, on
  7b92262; design `~/.claude-scratch/pdfpane/fwd-clamp/design.md`, design 3, after the
  attacks a, bc, de, f and g).** A fresh open of a long or byte-heavy PDF reaches on_ready
  before Sublime has laid it out: `layout_extent` is a page prefix (2,460 px) for 1-5.6 s
  (17-40 s for 141-282 MB scans, the third round),
  every scroll is clamped to it, and the read-back's last repair puts y at 0 and restores
  the poll's p. 1 -- FS-1 (the forward line over p. 1, class 1), FS-2 (the store and
  `pdf_pane_page` become 1, class 1), FS-3 (the page route lands p. 1, class 2); and RL-1
  (master, 4 of 16 rig runs, class 1): a move during or right after a rebuild, undone by a
  late repair restoring the poll's anchor from before it. **The rule:** PdfPane does not
  move or record against a view that is not a reading of the pages; what it wants to do
  then is held and done at the first reading that is one.
  - **One predicate, one stored place.** `Place.reads()` = `laid` (one-way, set at the
    first reading `qualifies()`: `Layout.settled` takes the extent, the buffer is ours, a
    clone's rows are the pages') and nothing `owed` and the buffer ours and the rows laid.
    The stored place is master's `last_position` / `last_anchor`: every move of ours writes
    it at once (`_note`, N1), the poll from the view only while `reads()` and only if no
    move of ours came during its read (F6). While not `reads()`, `reader_position`,
    `reader_anchor`, `read_visible` and `bottom()` (the Layout's height) answer the stored
    place, and `remember_place` records nothing.
  - **Parking.** Not laid, `_scroll_to(position, then)` notes the place, sets `owed` (the
    `then`, or True), counts a destination and leaves the view alone; `set_viewport_y`
    (now a Layout y; `_loaded`'s clone call site drops its `from_layout`) and `put_back`
    park too. Laid, the note comes before the write and `owed` is cleared only after it
    (B1); a superseded `then` is dropped. The poll posts `settle()` at the first qualifying
    reading -- one at a time per place (`_settling`, as `_repairing` keeps ensure_buffer
    to one; the build's own call: a UI thread busy across ticks found one queued per
    tick); `settle` reads it again (all three, G-3), sets `laid` and writes the owed
    place with its `then`. `restore_anchor` consumes its anchor while something is owed.
  - **The review of a6d9dd5** (R-1, R-2, class 1, fixed): `put_back` and `set_viewport_y`
    clear `owed` after a laid write -- an Escape or outline cancel that was the first write on
    the whole reading (the rig's RG4 order: keys pressed in the wait run just after the
    whole, before the poll's settle) left the place owed for good; and `restore_anchor`'s
    owed branch moves `last_position` to the new Layout from `last_anchor`, so an arrow key
    after a zoom or refit in the wait acts from the target, not from the old Layout's y.
  - **No bound; one last exit.** The landing stays owed until it takes. A view that never
    qualifies gets one last exit `LAST_EXIT_S` after the poll's first tick that reached the
    check: with the buffer ours and the rows laid, `laid` is set and the owed place written
    once, with no `then` (no line, no band). **`LAST_EXIT_S` = 120 s**, the design's rule
    `max(60 s, 3 × the longest fresh-open wait to the whole)` on the dev rig's third round
    (7b92262): the longest was 37.9-39.9 s (scan300, 400 pages, 282 MB; scan150, 141 MB,
    17.2 s; the 10,368-page PDF was whole at on_ready).
  - **Lines at the landing or not at all [coord].** The forward search's band and line are
    `reveal_rect`'s `then`, guarded by the answer's `doc_gen`; on a laid view they come in
    the same call as master, `_hold_reveal` unchanged there and not armed for a park.
    `reveal_rect` no longer writes `place.anchor` (call 13; safe under N2, F3). The page
    line while owed (W-1; his wording 2026-11-17, his decision A 2026-11-18): `Page 1 / 71
    (laying out; going to 56)` -- the first number is a page ON SCREEN, named **only when
    certain**, else a dash, `Page – / 71 (laying out; going to 56)`; "; going to" is dropped
    when the two are one page (`Page 1 / 71 (laying out)`, Home in the wait). Certain is one
    state (`Place.shown_page`): the EMPTY buffer of a fresh open's wait (the rig, RIG-5 on
    7821baf, 4/4: size 0 from on_ready until it is ours) with our phantoms up
    (`Viewer.phantoms_up`) puts every phantom at point 0 (`text_point(i, 0)` is 0), page 1's
    title and sheet first, so page 1 while the viewport's top is inside page 1's slot (its
    line, one chrome, and its sheet; for a one-page document the whole height). Every other
    state of the wait is the dash. The section and "this page could not be drawn" follow the
    shown page and are left out with the dash. The poll's not-ours branch rewrites the bar for
    an empty buffer (`update_status`, written only when it changed), so a wheel off page 1's
    slot says the dash at the next tick and back at the top `Page 1`. One home,
    `viewer.LAYING_OUT` / `GOING_TO` / `NO_PAGE`; `status_line(page, going_to=None)`;
    `remember_place` is untouched. **How it got here, four rounds on the rig:**
    (1) 7821baf read the page from the view's own rows (`clone_range`) while the buffer was page
    lines -- but in every measured wait the buffer is empty, so the bar said the dash for the
    whole wait over page 1's titled sheet; his decision 2026-11-18 ("as recommended"): the bar
    says what the sheet shows. (2) 0278fbb named the sheet at the view's top by a push-order
    stack model -- refuted (8/8 opens by pixels: page 1's sheet again at slot 2, the target's at
    slot 3; a sheet re-added by its render does not keep its slot), and nothing rewrote the bar
    on a scroll. (3) 2715427: page 1 only in page 1's slot, the dash below it, the poll's
    rewrite -- every clause PASS, but at the turn from the empty buffer to our page lines just
    before the landing the bar named pages no frame showed for 151-682 ms ("Page 93 / 93",
    "Page 47 / 93", "Page 1321 / 1321"; 7 times in 5 of 9 runs). Their writer is
    `Place.update_status`'s owed branch through `shown_page`'s rows reading: the buffer page
    lines again but its rows not laid at the view's y (all line tops still 0, so `clone_range`
    reads the last page), and a tab's `rows_laid()` is True by definition. The third round was
    the stop (CLAUDE.md's review-loop rule): no more patching per finding. (4) His decision A:
    a page only when certain, the dash in every other state -- the rows' reading is gone from
    the wait (partial layouts over page lines and laid clone rows included: none was ever
    measured as certain; RIG-5 found no open with the buffer ours in a partial layout). The
    dash's other states: a read-back's bytes, a clone's rows, an empty buffer below page 1's
    slot or before any phantom of ours is up. Rows: `landing_probe` L1, L3, L-W1..L-W5 (the
    dash over page lines; L-W5's section on page 1 of the empty buffer), L-W6 (the empty
    buffer: y 0, inside the slot, past it and deeper by the poll's tick alone, back at the top,
    Home, the clone, no phantoms up), L-W7 (the turn: the dash, never the rows' page, then the
    landing's line); B1 (i) never names p. 1 as the place. Rig: RIG-5's re-check (VERIFY).
  - **N2: a deferred restore takes a newer move of ours.** Every capture of `place.anchor`
    goes through `hold_anchor(anchor, count)`; the async captures (calibrate,
    `_seen_rewrites`) read `destinations` before the anchor (F5); `restore_anchor` puts
    back `last_anchor` when the count moved and it is not None (F7); `put_back` counts as a
    destination (F4); `rebuild_buffer` always takes `last_anchor` (F8).
  - **Step 2: Find All's reopen on the same rule.** `_reopened` at on_ready keeps the stale-
    token return and the refusals, then pushes Back and parks the match position with
    `then = _landed` (master's landing body: `opening …` cleared, a claim changed in the
    wait says 'changed on disk while it was opening', else `follow_hit`, the find line and
    the keyboard under RC-1's check). A laid view lands in the same call, as master. R3, W4
    and RC-1 are kept; `TabList.awaiting`, the press-while-awaiting branch, the settled gate
    and its re-ask, `tick`'s frozen branch and `listing_now`'s clause are gone. C1:
    `preview_at` and `_tick_moved` both read the place's `reader_position()`. After the
    rig's run of 50c402a (fig's bar showed `… -- page 56; the search was cleared`, then
    `… -- page 56`; master's attack-v316 F3, class 1): with no search in the PDF the
    landing draws by `preview_hit` and writes only its own line, never follow_hit's.
  - **What changes on master, for him** (design §5): (1) a forward search, a page route or
    his remembered page into a PDF not laid out at on_ready lands when the layout arrives,
    however long that takes; until then the view stays at the top (a wheel moves it a
    little and is overridden), the bar says `Page 1 / 71 (laying out; going to 56)` (W-1,
    2026-11-17: the page shown, then the target), and the target's
    pages render first; (2) the forward line and band come at the landing; a replaced,
    reloaded-away or last-exited landing says nothing; (3) reopening such a PDF no longer
    overwrites the stored place with p. 1; nothing is recorded while the view is no reading
    of the pages; (4) PdfPane's keys in the wait act on the target, and Back after a
    forward search into a fresh PDF returns to where he left the document; (5) RL-1 fixed:
    a move during or right after a rebuild stays, the bar and the store true; (6) new: a
    key or zoom in a rebuild's or save's bytes window (F1/A2) now moves from his real place
    and stays -- master silently undid it; (7) a key, an Escape or an outline cancel in the
    instant of a calibrate, or during a reload's read, is no longer undone (N2, F4); (8) a
    view that never qualifies behaves as today after `LAST_EXIT_S` (120 s), silently; (9) Find
    All's reopen shows 9ca563b's bar sequence and jumps once, not twice; (10) a fresh open
    into a minimized or unfocused window lands on the right page.
  - **Declared, class 3** (design §4, one line each): A7, A8/E, C3, D5, D6(i), D7, D8, the
    zoom blanking, a key in a not-laid clone and the clone outline cancel, a click, a
    sideways key or the find panel in the wait, a wheel between a deferred restore's
    capture and the restore, G-7. And from the review of a6d9dd5, one line each:
    - `opening …` is no longer taken down when the PDF closes during the wait (W4): it fades
      as a status message does;
    - a zoom in the wait with nothing owed parks the view's own place: the bar reads
      `Page 1 / 70 (laying out)` for the wait, and it lands where it was;
    - `put_back` counting as a destination (F4) disarms `findui._Revealed` when an Escape
      falls between a Sublime-find hook and its landing (~1 ms);
    - `laid` starts False even for a view laid out by on_ready, so nothing is recorded from
      it until the first `settle`, one poll tick later.
    And from the rig's run of 50c402a, one line each:
    - a Down (any move of ours) in the wait replaces the forward search's landing, so its
      line and band are dropped;
    - a reveal inside a laid view's bytes window says its line ~0.5 s before the repair puts
      the view there (1 of 20 runs).
  - **A1, measured and closed (2026-11-17):** at 125 % and 150 % Windows scaling (dev rig, 4215
    and 4213) Sublime's layout units and minihtml's image pixels are the same DIPs (slope
    1.000), `Layout.settled` holds on every whole extent, and the landings behave as at
    100 % (rig README 'Display scaling at 125 %' / 'at 150 %'). Left for 1.0: on scaled
    displays the page rasters render at the DIP width and look softer (his eye at 125 %).
  - **Untested on purpose:** `set_viewport_y`'s clear of `owed` on a laid write (R-1) has no
    row: only `_loaded`'s restores call it, before anything can park, so it cannot be
    reached today. It is kept so that "a laid write clears `owed`" holds for every writer.
  - **Tests:** `landing_probe.py` (L1-L16, B1, F1, F1b, F1c, F2, N1, N2, F3-F6, F8, C1, and
    the review's RV1, RV2, RV2b, RV3, RV7, RV8;
    F1c pins the rig's third-round transient stores in a rebuild's bytes window) and
    `reopen_probe.py`'s Z25′ (Z26 unchanged), each revert-checked. Step 0: the probe fakes
    that modelled a Sublime that never lays out (a constant extent, none, or no buffer)
    answer the Layout's own height through `tools/harness/laid_out.py` (the harness's
    sublime stub reports each Viewer made); BufferView's `extent = LAID` and
    `row_tops = LAID`; savenet's model tab (which native, picture_scan and copy_image
    run) its Layout's height over page lines and its bytes' rows over a read-back;
    boot_probe's place rows an honest buffer (`honest`); findui's tab open for a tick;
    native_probe row 74 its own extent a few px off the Layout's (H-1: the model's new
    extent had hidden a bottom taken from the Layout);
    native_probe row 81's plant moved to stand before the poll's new size question.
  - **Open:** the dev rig's *Fresh-open landings (BUILD)* (VERIFY §14); his eye on the
    wait, the jump and the wording.
- **Links in side by side and Split View act on the first click (built 2026-11-17 on
  branch `links-fix`, on a3b4906; design `~/.claude-scratch/pdfpane/links-fix/design.md`,
  after its attack `links-fix/attack.md`).** His report (2026-11-17, his words): "1.
  side-by-side with some text file F, with F's tab focussed: 2 clicks on a link (toc and
  weblink, pdf created with pdflatex). First one takes focus, second one follows the link.
  2. split-view of PDF P to P and P' with P focussed. Clicking a link in P' doesn't do
  anything, neither taking focus nor following it". The dev rig reproduced both, 5/5 on
  4215 and 4213 (rig fs-links; the find-all rig README, *Links in split and
  side-by-side*). **The cause:** `PdfPanePageClickCommand.clicked()` asked only
  `active_view_in_group(g)`, which names only the FOCUSED sheet of a group's selection;
  side by side and Split View put both sheets in one group, so the other was never asked
  and the press fell back to the front view: in (1) F, which has no Viewer, so the command
  did not run and the phantom's on_navigate only focused P; in (2) P, whose own geometry
  put the press off its page. **The rule:** a press with an event belongs to the one view
  on screen whose own `window_to_layout` holds its window point; on screen is, for every
  group of the command view's window, its selected sheets (`selected_sheets_in_group`, a
  sheet without a view skipped) and its active view, in that order. A sheet not selected
  (a background tab) is never asked: its geometry goes stale while hidden. The fallback is
  master's, unchanged: with no view holding the point, the press is read in the front view
  (the design's call C2; the attack's S1 found the design's throwaway probe dropping it, and
  row 88 now pins it kept). Only `clicked()` changed; the focus code did not
  (`focus_view` on a selected sheet keeps the selection, measured twice). **What changes
  for him:** (1) and P | Q (two PDFs, Q focused) follow on the first click, the pane
  clicked gets the keyboard and the pair stays selected; (2) the press in P' moves P', P
  stays; F | P | P' likewise; F | P' with the tab P hidden in the group no longer focuses
  the hidden tab (master's model collapsed his selection to P).
  - **Declared, class 3** (the attack's, one line each): A1, a sheet listed as selected but
    not drawn, with stale geometry before the drawn active view, would take the press
    (RQ-T); A2, the opposite order's case, is right as built (RQ-IMG); no static order
    is right for both, and the order matters only with stale geometry (the panes on screen
    do not overlap, inferred from the rig's geometry; the attack's model fuzz: 0 wrong of 3000). A4, a clone in another window: if the command
    runs in the other window's front view, that window's sheets are asked (RQ-W, master's
    risk widened). The context menu reads the press in `self.view`, not by this rule
    (RQ-CM). An image sheet focused beside a PDF may run no command at all (RQ-IMG).
  - **Tests:** `native_probe.py` rows 85-91 (a new `press_in`: the `subl:` command in the
    window's front view, then the PRESSED view's buffer's on_navigate), revert-checked:
    master's candidates fail 85, 86, 87, 89, 90 (not its control); every view of the group
    asked fails 87; the press read and focused in the tab fails 86, 87, 90, 91; the
    mapping through the front view's place fails 85-87, 89, 90; the fallback dropped fails
    88. `click_probe.py`'s FakeWindow answers `selected_sheets_in_group` with its one
    view's sheet; the wiring test pins `selected_sheets_in_group` in `clicked()`.
    Unchanged and still unreal (the design's C2, reported): click_probe's presses below its
    fake pane and row 72's control pass only through the fallback.
  - **Measured on the dev rig, LF-1 (2026-11-17, 8b733c8 against a3b4906; 4215 and 4213,
    2 runs each per pin, real clicks; the find-all rig README, *LF-1 (8b733c8)*): PASS.**
    Click 1 follows in every arm: s1 F | P (TOC and URL), s2 P | P', s3 P | Q, s4
    F | P' | P (the clone and the tab), s5 F | P' with P hidden ([F, P'] kept; master
    focused the hidden P and collapsed the selection to it, model row 87 confirmed), s6 a
    Find All results tab beside P; the pane clicked gets the keyboard and the selection is
    kept. Controls as master: s7 the focused view follows, s8 bare paper does nothing, s0
    two groups. RQ-ORDER: at every press exactly one view of every group holds the point,
    the active view's sheet is always selected, and the hidden P in s5 holds nothing.
    RQ-CM: a right-click on an unfocused selected pane focuses it and runs the context
    menu in it, the same on master, so `layout_point` needs no change and the class-3
    line above is answered. RQ-IMG: with an image sheet in front, Sublime runs the
    `subl:` command nowhere (no active view, `is_enabled` never called) and on_navigate
    carries no position, so the press can only focus P and click 2 follows, on both pins:
    Sublime's behaviour, no guard. Not measured: RQ-W (the rig clicks only into its own
    main window), RQ-T (no side bar on the rig), RQ-MM (VERIFY §15).

### The three things this round should be remembered for

**A surprising measurement is not a decision, and I made it one.** The input panel turned
out not to grow, and in the same turn I wrote *"§04's note editor is a real build, plan
the review's fifth candidate"* into this file as though it were settled. He stopped it:
*"you make decisions way too fast. Something does not work as expected and you treat it as
horror scenario. Please ask me before changing plans."* Reverted the same turn. Two
separate errors in that, and the second is the one to watch: a measurement is a fact and
what it means for the plan is his call — **and ask what a finding PERMITS before declaring
what it forbids.** His very next two questions (a phantom in the LABEL, a phantom on the
LEFT) reopened it immediately, and the second turned out to make the design *better* than
what was already recorded.

### The other two

**A comment explaining why something cannot change had stopped being true.**
`write_buffer` called the page number *"what the user sees if a page fails to
rasterise"*. The placeholder had taken that job over weeks earlier, and the stale claim is
what made the line look load-bearing for a job it was not doing — while hiding a real bug
underneath it. Check the claim before believing it.

**The review named "two dependents" without naming them, and neither was the obvious
one.** They are the line's rendered HEIGHT and its POSITION, not its legibility. Finding
that out turned a "not trivial" item into a syntax file. Read what depends on a thing
before deciding how big changing it is.

### What is unverifiable from here

- **The page syntax parses** — answered 2026-09-11: the console is silent when a PDF
  opens, and the lines carry `comment.line.page-number.pdfpane`. `pyyaml` would still let
  the suite catch a future break; offered, not decided.
- **The failed page** — `VERIFY.md` §5's two checks wait on a fixture. *(All three were
  confirmed in the §8 sitting and §5 is gone with them, 2026-09-23.)* This section used
  to say *"a truncated PDF is the cheapest way to make one"*, and that was never tried. It
  is probably wrong: see *"How to make a page that will not draw"* in the next section.

## §8 in the editor, and the round it started  *(2026-09-23)*

He worked through `docs/VERIFY.md` §8b and §8c in his editor and ticked them with notes.
The notes are the record: four defects, two more the round found in the same wiring, and
the reason a probe with 361 green checks had stood over all of them. Every tick is a row
in VERIFY's *Answered*; this is what they changed.

**The build his sitting ran on was 4200, and nobody wrote that down** — his own paste
carries it. The fallback line he pasted reads *"build 4200 on Windows was not measured
for"*, and `findui.fall_back` builds that string from `sublime.version()` as it prints
it. Every rig number below is **4213**'s. Where the two disagree, the build is the
difference and neither reading is wrong; the first letter of a typed search is exactly
such a case.

### The four he found

**1. `¨a` in a copy** — his note under §6, *"`¨a` is not being handled in copy"*, written
beside a box that was otherwise a pass. mutool hands over the accent BEFORE its letter
whenever the page has no composed glyph, and Copy was the only exit that passed it on.
Measured first, then fixed at the same two doors as the ligatures: see *"Standalone
accents in copied text"* below for the whole of it, including the three limitations
pinned by tests and the one question left for him. **It is the one fix of the four that
has never run in an editor** — `status_probe` drives it through `_copy_done` and the
fixture has an OT1 page now, and that is all — so VERIFY keeps one box for it (§6).

**2. In Selection: the buttons go dead, and the message nobody saw.** His note:

> not reacting on it. Instead, The buttons don't act anymore, as (I guess) Sublime is
> stuck in the current selection

**The guess was right, and it falsifies round 21.** With the option on, Sublime clamps
*every* search into the parked selection — Find, Find Prev, enter and a keystroke alike —
not only a toggle's re-search, which is what round 21 had read (step 0, item 24, now
marked). Three things were wrong on top of it, and all three are fixed:

* **The message was a confident lie.** *"In selection means nothing in a PDF"* told the
  reader their option was on, and nothing in PdfPane can read that option — its button
  dispatches nothing. It says what it SAW now: *"PdfPane: the search stayed inside the
  selection; if In selection is on, that is why"*. The observation is always true; the
  cause is offered.
* **The message was painted over by its own search.** `landed()` posts it and then asks
  `act()` for the re-search, which drains at +0 ms and wrote its own line last. The
  landing's note now travels with the queued press (`_Window.note`, handed to `_perform`),
  wins over the search's line, and is cleared on every route that ends the press — a
  keystroke, a command's pre-hook, the panel opening or closing (escape included), a
  replaced panel, and `act()` itself even when it hands the press back, which a tab on the
  prompt does.
* **A typed landing in the park was read as a fallback signal.** Step 6 decided on
  2026-09-13 that a current-set landing is no signal and changed `decoys.decide`; the
  branch in `landed()` was not changed with it, so the first keystroke with the option on
  sent the tab to PdfPane's prompt. The shot is now spent only on a landing that can be
  read at all (`typed and tab.rule1 and not decoded.anomaly`) — a current-set landing is
  never predicted BY CONSTRUCTION, so disarming rule 1 on it also threw the tab's one
  chance away.

**Why the buttons looked dead, which his words name exactly.** A button carries no
command name, so its verb is decoded by position — and a landing in the current set reads
`research` (`decoys._fresh_kind`: `CURRENT -> "research"`). Clamped into the park, Find
and Find Prev therefore re-search the page he was already on instead of stepping, which
from the outside is a button that does nothing. The keys are not affected: their command
name reaches the pre-hook first and the verb comes from the name.

**What is NOT fixed, and is his to decide:** that is what the option does while it is on,
and the tab can only say so. That is Sublime's doing, and the only lever PdfPane has is one window
command (`toggle_in_selection`) run from the landing path — a press of his, undone behind
his back. Seam 1 below.

**3. ctrl+h says nothing.** His note: *"nothing in status bar"*. `PdfPaneNoReplaceCommand`
opens the find panel and posts a transient `status_message`; `open_find` parks a non-empty
selection one tick later, and Sublime describes that selection over the transient line —
the same writer `viewer.write_buffer` already had to be taught about (*"279 characters
selected for the life of the tab"*). The line was gone before he could read it. It is on
the tab's own keyed status now (`viewer.set_find_status`, `FIND_STATUS_KEY`), with the
same lifetime as `pdfpane_sync` and **not** that key: four of `pdfpane_sync`'s writers
pass `hold=True`, and a held line has no timer to bring it back, so a ctrl+h landing in
the middle of one wiped something that had not finished being true. Two keys compose; one
key is a race. The wording took the package's prefix with it — *"PdfPane: this is a
reader; nothing to replace"* — and README's ctrl+h bullet follows.

**4. The stray click jumps.** His note on the click-far-from-the-search check, in one
word: *"jumps"*. Rule 10 re-parks after every stray, and the park sits on the search's
page line, which after a click several pages away is somewhere else entirely; the restore
that should have put the view back was gated on the panel being open. It is not any more:
nothing about that restore needs the panel, `displaced` stays `None`, so `_undone` answers
False whatever happens and the restore can never fire the fallback's *"lost its retry
too"* signal. A stray with the panel CLOSED had no check of any kind before this day; it
has two now, one per panel state.

**The other half was the arrow key after the click, and it is BUILT (2026-09-23).** Both
of the honest caveats this paragraph used to carry are now answered by the rig rather than
argued about: his note did not say which panel state, and the "three of four orders" had
no probe or rig row behind it. The rig reproduced the whole chain on a live 4213, in
**both** panel states — and found the cause the fix round had not: in a PDF tab `up`,
`down`, `pageup`, `pagedown`, `home` and `end` are all `pdf_pane_scroll`, so they never
move a caret, but **`left` and `right` were bound to nothing** and reached Sublime's own
`move` on the caret parked on the match's page. Right arrow, panel closed: the view went
from 11779 to **y = 0.0**; panel open, from 11774 to **(4.0, 0.0)** — sideways as well,
because with the panel up Sublime scrolls across to the decoy line too.

**Two halves, and the second is the one that generalises.**

*The keys.* The three `Default (<os>).sublime-keymap` files bind `left` and `right` to
`pdf_pane_scroll` with `"across": true`, beside `up`/`down` and in their idiom (0.15 of
the viewport, signed). Sideways scrolling is new, so it is the same method and the same
clamp rather than a second path: `viewer.scroll_by(delta, across=False)`, ending in
`_scroll_to()` like everything else here, so it still follows a pending restore instead of
fighting it. The two extents clamp differently and both numbers are the rig's:
y stops at `layout - viewport` to 0.0 px and Sublime clamps it there itself; x stops
`viewer.SIDE_SLACK` (17) px past that, and **Sublime does not clamp x at all** — asked for
an x nothing can scroll to it answers with it — so `scroll_by` has to. At fit-width the
whole sideways travel is about 4 px: the key takes them and then does nothing more, which
is what `down` already does at the end of the document, and the reason there is no bounce,
no beep and no console line. Now *every* bare navigation key in a PDF tab scrolls the page.

*The restore rule.* The stray branch used to ask what the selection LOOKED like — a match
of the query meant "a find, which has already scrolled", anything else meant "a click,
which has not". That shape test cannot cover a caret move, which is exactly the jump. It
asks the right question now: **did Sublime scroll for this landing before telling us?**
The rig's answer is that Sublime scrolls exactly when the event REVEALS something, so the
signal is the command, held for one tick beside `expect` (`findui._REVEALING_COMMANDS`,
`_moved_caret`, `_Window.revealed`). The shape test stays as the second route, for the
finds that reach no hook (on 4213 the Find menu's Find Next, Quick Find, Quick Find All, Quick Add Next and Replace… reach it, 2026-10-10; the rest of the menu is unmeasured). A landing Sublime scrolled for restores
to where the reader was; a landing nobody scrolled for restores to the view as it is.

**The list is measured, and it is not guessable.** Review inferred that `select_all` must
reveal too, since it moves a selection and leaves the caret at the buffer's end; the rig
measured it and the inference was wrong — ctrl+a's landing carries the reader's own y
(`vp=[0.0, 11700.0]`), Sublime does not scroll, there is no jump. `expand_selection` —
ctrl+l, bound by Sublime's own keymap and refused by nothing here — **does** reveal, and
jumps 10,725 px. So: `move`, `move_to`, `expand_selection`, and `find_next` through the
shape test; `select_all` and `drag_select` measured NOT to reveal. Runs
`20260923-093311` and `-093357`. The rule written beside the tuple is the sentence that
keeps it from growing by resemblance: *it is not about the kind of event, it is about
whether the command reveals something.*

**What it cost, and the PRE-HOOK READING that removed it (BUILT, 2026-09-23).**

*What was measured.* `remembered_position()` answers the last poll when no restore is
pending, so it is up to one poll interval old (`poll_ms`, 120 ms). Review reproduced two
ways that shows: a command that revealed nothing after all (the park sits on the host
line, usually on screen, so shift+left and shift+right scroll nothing) and the reader's
own wheel inside the same 120 ms. Either pulls him back by what he wheeled. That was kept
for one round, because the asymmetry is not close — one poll interval of scrolling against
a jump that is pages and sticks.

*What removed it.* The rig then measured the one place where "has Sublime scrolled yet"
has an answer (run `20260923-095654`, 4213): at `on_text_command` for a `move` the
viewport is the reader's to the pixel (11700.0), and 0.9 ms later, inside the selection
event, it is 0.0 — Sublime scrolls BETWEEN the hook and the event. Two readings taken
independently, the target tab found by `target_of` and the view the hook was handed,
agree, so it is not an artefact of which view was asked. So `_moved_caret` reads
`viewer.reader_position()` **at hook entry** and holds it beside the command name, in one
record with the same one-tick life (`findui._Revealed`: the name, the tab, the reading);
the stray branch restores to that instead of `remembered_position()`. `reader_position()`
and not the raw viewport, so a pending restore's target still wins — the rule everywhere
else in the package, and the two-moves-in-one-tick case is exactly it: the second hook
runs while the first landing's restore is in the air, and reads the target rather than the
view that restore is on its way to undo.

**`move_to` gains exactly the same accuracy as `move`**, and it is worth naming because
nobody wrote it down: `ctrl+End` after a wheel is a `move_to`, it goes through the same
hook and the same hold, and the reader keeps the wheel. The probe drives `move` and
`move_to` as two different commands in one tick for that reason.

*What is left, and why the paths differ.* The SHAPE route — a find that reaches no hook,
which was taken to be the Find menu above all (on 4213 its Find Next reaches a pre-hook,
2026-10-10) — has no pre-hook to read, so it keeps `remembered_position()` and
keeps that route's own staleness, up to one poll interval, undone by a menu find. **It is
now the ONLY stale case left in the stray branch:** the caret route reads its own position
and the un-revealed stray reads the live view, so the poll is nobody else's answer any
more. Bounded, not removed; there is no signal in that handler that could remove it. The
probe pins it rather than arguing it: the same wheel-with-no-poll that the caret path now
survives is driven at a menu find, and the check asserts it goes back to the POLL. The
caret path falls back to exactly this whenever the hold expired, when the reading belongs
to another tab, or when this package overtook it — today's behaviour, not an invented one.

*The two guards on the reading, and what each is for.* A read number cannot refresh itself,
which is the one thing `remembered_position()` has over it, so the record carries what it
needs to know whether it is still the reader's:

- **the tab.** The reading is one view's viewport, so a landing in a SECOND PDF tab of the
  same window must not spend it. No route reaches that today — `_moved_caret` arms only for
  the target, and a target change clears the tab it left, so the other tab's landings
  return early on `tab.layout is None` — so it is an invariant asserted cheaply, and its
  probe check sets the hold by hand and says so rather than pretending to be a scene.
- **`viewer.destinations`**, a counter bumped in `_scroll_to()` and nowhere else (review
  found this one). If this package sends the view somewhere between the hook and the
  landing — a scroll key, goto, a reveal — the frozen reading is of a view nobody is
  looking at, while `remembered_position()` follows `_scroll_to` and is right again. The
  chain needs a swallowed landing and a key of ours inside one ~2.4 ms frame, so no reader
  reaches it; it is the same class that `_scroll_to` writing `last_position` was added to
  close the same day, and a frozen number is exactly the thing that class bites.
  **A COUNT and never the position:** `poll()` rewrites `last_position` from the async
  thread eight times a second, so "the position moved" fires on the reader sitting still
  and would disarm the fix on every landing.

*Revert-checked both ways.* Restoring to `remembered_position()` again fails ten checks by
name; reading the raw viewport instead of `reader_position()` fails four; dropping the tab
guard fails one; dropping the `destinations` guard fails one; dropping the shape
fall-through fails two (X2 among them); arming for `drag_select` and `select_all` fails the
two `select_all` checks; never calling `reader_position()` at all fails six, the round-16
shapes among them; and keeping the FIRST of two holds fails the two-moves check, which was
rewritten to use two different commands and two wheels after review showed it could not.

**The one-tick hold is measured, not assumed.** `hold()` expires on the next tick, and
unlike `expect` — which still decodes by position when it is late — a late `revealed`
restores the bug whole, because the shape test only covers a landing that looks like a
find. With the frame counter on (run `20260923-093440`) shift+right's command, its
selection event and the landing all carry the **same frame number**, 2.39 ms with no
return to the message pump; PdfPane's own 0 ms timer is the next frame.

**Left open, and named:** the modified caret keys — `shift+`arrow, `ctrl+left/right`,
`ctrl+home/end`, `ctrl+m` — still reach `move`/`move_to`, which is what the rule is for
and why it was worth building rather than binding eight more keys. But **with no find ever
opened there is no suffix**, `landed()` returns at its first guard, and nothing restores:
those keys still jump in a tab that has never been searched. Closing that means the viewer
hearing a caret move outside `findui`, which is new machinery and a new rule about where
the reader is when nothing is parked. His call. VERIFY §8c asks him what he sees there.

### And two more, out of the same notes

**5. Incremental find's field was taken for the find field.** `is_find_widget` accepted
`element()` of both `find:input` and `incremental_find:input`, and everything downstream
believed it: PdfPane laid decoys for the incremental query and searched it, and because
`_panel_closing` returns at once when the active panel is not `find`, it kept that widget
as "the find field" after escape — so F3 in the tab searched a query the reader could no
longer see. The rig measured the other half of the same gate on the live tree: one letter
typed into the find field is written into FOUR of Sublime's buffers, PdfPane heard two of
them, `findui.typed` ran twice per letter 1.8 ms apart, and the **first letter sent the
tab to the prompt** — four runs, deterministic, with a query that matches and one that
matches nothing. On the fixed tree each letter produces exactly one landing,
`predicted=True`. His own note pointed at the same door: *"inside the find panel it opens
the original again"*. The fix is two predicates, and the difference between them is the
point: `is_find_widget` names the ONE input a query is read from (`find:input`), and
`is_find_family_widget` names every find-panel input a refused key can be pressed in.

**6. Replace and Replace All were not refused where they are pressed.** His note, under
ctrl+i: *"also, nothing prevents me from opening it in a non-PdfPane Tab and switching to
the pdf tab then, same for replacement"*. `PdfPaneListener._find_applies` asked the query
field's predicate, so with the focus in `replace:input:find` or `replace:input:replace`
both commands reached Sublime unrefused — and only the tab being read-only stopped them,
silently, which is what a broken button looks like. The refusals ask the family predicate
now. **Widening it needed one guard**: Find All Under is the one ACTION among those
commands and it searches the find panel's query, so from any other family input it would
search text the reader is not looking at — bug 5 through the other door. It is answered
from the query field alone; the refusals stay wide, because refusing a key changes nothing
but what the reader is told.

### Why 361 green checks stood over them: the fake was kinder than the editor

Every one of the six passed the whole of `findui_probe.py` as it shipped on 2026-09-13.
The fake was kinder than the editor in four places, and each kindness hid at least one
of them:

* **no status bar Sublime could write to** — `status_message` went into a list nothing
  could clear and `view.set_status` into a per-view dict, so a message the editor paints
  over looked exactly like a message the reader reads. Three of the six were messages
  nobody could see;
* **no "In Selection"** — nothing in the fake could clamp a search into the park;
* **no incremental-find widget** — so nothing could be mistaken for the find field;
* **no stray while the panel was closed** — the one state the click bug lives in.

And `status_probe.py` had nine `FakeView`s all answering `id()` 1, so nine distinct tabs
were one as far as `VIEWERS` or any keyed status could tell. All five are modelled now:
`buffer_view.StatusBar` is ONE bar with Sublime's own writer on it (hostile: the line it
covers does not come back when the selection collapses), the fake find has In Selection
and an incremental-find widget, the strays run in both panel states, and the fake views
have ids of their own. This is the lemma again, in its second direction: **a fixture that
is kinder than the real thing invents passes**, and the probe that says so is worth more
than the fix.

### The notes that were not defects

* **`slides.pdf` HAS titles** — his correction, and he is right: it carries a four-entry
  outline (*"Folie 1: Techniques"* and its siblings, `mutool show slides.pdf outline`).
  The fixture VERIFY should have named is `truncated.pdf`, which shows *"only `page N of
  M`"*, and it does. The check is fixed there, and `docs/TESTING.md` never claimed
  otherwise.
* **The long title's tooltip works** — *"works. I zoomed out until it has been shortened.
  Tooltip correct, ellipsis appears in bounds"*. So **a `title` on a minihtml `div` does
  show a tooltip**, which had only ever been measured on an `<a>` and a bare `<img>`, and
  README's *"shown whole on hover"* stands. It is in VERIFY's standing platform facts now,
  where facts live.
* **The word cut fits the bounds, and is sometimes one word shorter than it has to be.**
  His case, at 26 % on `verify.pdf` page 4: the header *could* read *"Symbol-font list
  (MarVoSym, extracts as..."* and reads *"Symbol-font list (MarVoSym, extracts..."*. His
  verdict: *"is fine, in my opinion. But if you expected something different, I want you
  to know."* Taken as a pass: the direction that was the 2026-09-13 bug — a whole word
  dropped where it ended exactly at the edge — is gone, and what is left errs inside the
  bounds. Why one more word went at that zoom is **not measured**, so nothing here
  explains it.
* **A scheme switch is silent for PdfPane.** The two console lines he saw are his own
  Terminus fork's theme generator (*"Theme adaptive generated: …Terminus.hidden-color-scheme"*,
  twice, one of them into the `Terminus/` subfolder). The check asked for nothing in the
  console; nothing of ours was there.
* **The minimap probe cannot answer any more, and he found it in one line:** *"funny bro,
  they can't show at all, as we don't have the literal 'X / Y' text anymore, so nothing to
  highlight"*. Step 1 emptied the page lines, so the probe marks the one character a page
  line still has — its newline — and an empty line's region draws nothing on the minimap,
  the `HIDE_ON_MINIMAP` control included. So every set reads "does not show" and the
  control cannot disprove anything. The probe's own comment names the only way left,
  `DRAW_EMPTY`, which draws a bar and costs the `DRAW_NO_FILL` question. Whether
  `PdfPane: Probe the minimap` is worth keeping in a package whose page lines are empty is
  his call; the question it was built for — can a PdfPane tab carry a document map? — was
  already closed twice over (*"The minimap in a PdfPane tab"*).
* **The fallback he could not reproduce is diagnosed, not confirmed.** Under the fold-key
  check he pasted a whole fallback report with *"I don't know what I did, as I can't
  repro"*. Two things are in it. The fold keys themselves are answered — the ring shows
  `on_text_command saw fold` and `saw fold_by_level`, each followed by
  `pdf_pane_ignore`, so the hook does replace them and README's fold bullet stands. And
  the fallback: after a `drag_select` over the page, a keystroke landed at `(84, 85)`,
  decoded *"the current set, which no rule predicts"* with `anomaly=True predicted=False`,
  and the old branch read that as the typed signal. It is bug 2's shape exactly — a
  non-empty selection of his own, parked, and Sublime clamping the typed search into it —
  and the guard added on 2026-09-23 skips precisely that decode. Nobody has re-run his
  sequence, so this is the diagnosis and not the proof; VERIFY keeps a standing box for a
  fallback nobody asked for.

### The rig, and what it is allowed to claim  *(`../PdfPane-Rig`)*

A test rig that drives a real Sublime from outside: a pristine profile, a portable build
**4213**, PdfPane junctioned in, AutoHotkey for the keystrokes and the menus, a guarded
step protocol, and a watchdog. Two trees were measured — **live**, `sublime-pdfpane` at
`983d4d0`, and **candidate**, the pinned fix tree — and every run carries its full stamp
in `meta.json`. `ANSWERS.md` has one row per VERIFY item with its run ids and conditions;
`NOTES.md` has the platform facts. What matters here is that each row says whether it is a
fact about **Sublime** or about a **clean Sublime** — no find history, no other packages,
every widget made in that session, one window, one tab, and none of his keymap — and that
distinction travels with the number wherever it is used.

**What it answered** (the ten §8d rows are in VERIFY's *Answered*, with their run ids):
a keystroke's whole dispatch happens in ONE turn of the main loop; Sublime has already
scrolled when the landing arrives (447 px down for a typed find, 695 px ACROSS for a menu
one); five Find ▸ Find Next presses give five landings, panel open and closed, so Sublime
does not apply a find without reporting it; the first letter into the panel DOES land on
4213, and so does the letter after the field is emptied; one letter is mirrored into four
widgets and all twelve panel widgets exist before ctrl+f; a `View` is a new object per
call; the bottom of a document is exactly `layout_extent − viewport_extent` (0.0 px, five
zooms, scrollbar present), the furthest x is that plus 17, and x is not clamped at all
when nothing scrolls; a horizontal scrollbar costs exactly 15 px of viewport height;
`layout_extent` can be read mid-reflow; folding a folded region returns False and moves no
selection; `ui_info()` carries no DPI; a plugin's own `show_panel` does reach
`on_window_command`; the same menu item arrives through `on_window_command` or
`on_text_command` depending on where the focus is; and a modal freezes the worker thread
but not the main loop, while a menu freezes neither and never takes the foreground.

**What it can never answer, which is a limit on automation and not a gap in this rig:**

* **anything whose control is a panel button or toggle.** Sublime draws that chrome
  itself: a window survey finds two `ScrollBar` children and no Win32 control to click,
  and `text_to_window` has no view to convert from. The menu reaches `find_next` and
  `find_prev`; it reaches no toggle;
* **In Selection, in any form.** Its state is readable by nobody — not by PdfPane, not by
  the rig — so a run cannot even show that the option went on rather than off. §8d's
  *"In Selection and Find Prev"* is recorded unanswered for exactly that reason: the
  attempt produced no landing at all, which is equally consistent with "nothing to search
  inside" and with "a find applied without reporting";
* **anything whose evidence is a transient status line.** `status_message` is write-only;
  only keyed `view.get_status` values can be read back. Every check that says *"the status
  bar says …"* is his;
* **anything whose evidence is the eye** — a one-frame flash, "dim enough to read", a
  tooltip on hover, crisp stripes against grey mush;
* **anything about his keymap or his packages.** His bindings load last and win, and
  command hooks stop at the first listener that answers, so in the rig PdfPane is always
  first and always alone: every "the hook holds" check is green there by construction.

### The sentences it retired

* `viewer.py`, `Viewer.busy()`: *"That assumes Sublime delivers the event during the call
  that caused it, **which nothing has measured**"*. It is measured: one turn of the main
  loop, 5.85 ms, with no return to the message pump, and the next turn begins with
  PdfPane's own 0 ms restore. The `select()`-changes-nothing guard stays anyway.
* `viewport.py`, beside `BOTTOM_SLACK = 32.0`: *"a scrollbar is some 15 px at 100 %, so
  twice that"* and *"**How much a little is was never measured**"*. Vertically it is
  **0.0 px** — the scrollbar does cost exactly 15 px, but of `viewport_extent`, so the
  extents already account for it, and the reason the comment gave was wrong. The slack
  that is real is sideways, and it is a constant: **+17 px**. The 32 stays, because what
  is left for it — rounding, and extents that moved under a target computed before a zoom
  — is still unmeasured.
* `docs/VERIFY.md` §8d's own premise, *"The first letter never lands"*, and this file's
  *"judged at the second letter, since the first never lands"*: 4200's behaviour, not
  4213's. Two boxes rested on it.
* Round 21's reading of In Selection — *"Find landed in the next set, Find Prev on the
  sentinel"* — falsified by his own run, and marked at step 0 item 24 and at *"A landing
  in the current set"*.

### Stage 1b, batch 1: eight boxes on the rig  *(2026-10-10)*

Rig `main` at `8c0b142`, this tree at `19c05ae`, build 4213 on a clean profile. Every
job ran at least three times: once for the implementer and twice for a separate
verifier, who also wrote two probes of its own. The runs, the readings and the
photographs are in the rig's scratch evidence. Each answer is a row in VERIFY's
*Answered*.

**Working as VERIFY says:**
- **F3 walks** (VERIFY §3). One `act next` per f3 and `act prev` per shift+f3. After
  escape, f3 re-finds rather than steps. With the field emptied, f3 opens find.
- **A caret key after a stray click** (§8c). The click does not move the caret, and
  `shift+right` and `ctrl+l` leave the view where it was, with the panel open and
  closed. Inside each landing Sublime had scrolled (y 17576 against the reader's 28301),
  and the restore put back the pre-hook's reading. A wheel and `shift+right` together
  end exactly where the wheel left the view (+108 px, two notches), both times.
  `ctrl+left`, `ctrl+home` and `ctrl+end` are not yet chords the rig may send.
- **ctrl+a** (§8c). The view does not move, one `stray` landing, and no `pre select_all`.
- **x is kept after Sublime's find** (§8d, the zoomed half). At zoom 2.0, Find ▸ Find
  Next scrolled x to 681.7 and then 656.7, and the view came back to exactly 520 both
  times, with no fallback. That was measured once, in the verifier's probe. The rig's
  own job for the box takes the wrong route: f3 in the field is `pdf_pane_find_step`,
  PdfPane's own search, which never lands. The job is to be fixed, and the race half
  of the box stays open.

**Answered differently from what VERIFY expected:**
- **A caret key with no search** (§8c) jumps: y 11700 to 975, page 1. Its log is not
  *"none"*: the pre-hook traces `pre move: … the reader is at (0.0, 11700.0)`, because
  `target_of(window)` is set on activation, and `landed()` stops at
  `suffix_region() is None` (`findui.py:1262`). So the reader's position is already in
  hand when no search is up. That helps the design step the box asked about.
- **Find ▸ Quick Find All from the menu** (§8c) reaches the hook. With the focus in the
  tab it arrives through `on_text_command`, and with the focus in the field through
  `on_window_command`. Either way it is answered with `pdf_pane_find_first`, exactly
  as alt+f3 is: the reader goes from page 12 back to the match on page 0.
- **A clone made mid-session** (§8i) is no PdfPane tab: `pdf_pane` is None, and
  `color_scheme` is `Mariana.sublime-color-scheme` where A's is ours. But it does NOT
  show empty lines. Its photograph shows page 1 drawn, no title line, a gutter, and
  *"Line 1, Column 1"* in the bar. Its `layout_extent` height is A's, 67302. The
  clone wears the pages without the viewer behind them.

**A live bug: a PDF tab never wears a project's scheme** (§8f). In a window whose
project sets Monokai, an ordinary tab is Monokai and the PDF tab is Mariana, the
application's scheme. The cause was measured, not read. PdfPane's hidden scheme panel
in that window answers `color_scheme` Mariana, None for a setting only the project
sets, and background `#303841`, while an ordinary view in the same window reads the
project's setting. **An output panel does not inherit a project's settings on 4213.**
`reader_colours` (`viewer.py:6026-6061`) rests on the premise that it does: *"its
style() is the scheme a normal tab in that window has, a project's included"*. That
premise is false, so every project's scheme is ignored. Fixed by box 25 (landed
2026-10-15; its design v3.2 to v3.6.1; item 1, step 4, *"Box 25"*).

**What the Find menu reaches on 4213.** Every row measured reaches a pre-hook, under
three conditions: the panel closed, the panel open with the focus in the tab, and the
focus in the field. Each is answered as its key is:

| row | command | answered with |
| --- | --- | --- |
| Find Next | `find_next` | a landing, `act next` |
| Quick Find | `find_under` | `pdf_pane_find_unsupported` |
| Quick Find All | `find_all_under` | `pdf_pane_find_first`, `act first` |
| Quick Add Next | `find_under_expand` | a replacement |
| Replace… | `show_panel` replace | `pdf_pane_no_replace`: the find panel, the view kept |

Find…, Find Previous, Incremental Find and Find in Files are unmeasured: the rig's menu
step presses Down before its first commit, so it cannot reach the first item, and the
others were not in this batch. Nothing outside the Find menu was measured.

**What that retires, and what it leaves stale.** The prose below and the code's comments
said a menu dispatch *"reaches no hook"*. That was measured once, for File ▸ Save on
4200. For the five rows above it is false on 4213.
- **This file:** corrected in place for those rows. The claims about other menus
  (Edit ▸ Copy, Edit ▸ Code Folding, Incremental Find) stay, marked as unmeasured on
  4213. File ▸ Print was measured on 2026-10-15: it is `html_print` and reaches
  `on_text_command` with the focused view.
- **VERIFY:** the recipe of *"Replace and Replace All from the replace panel's own two
  inputs"* and the replace half of the *alt+f3* box go through Find ▸ Replace…, which is
  now measured to be swapped for the find panel. No route to those inputs over a PDF
  tab is known. **Declared 2026-11-27 (the triage's D10, `~/.claude-scratch/pdfpane/triage-1127/older.md`),
  X-REPLACE-INPUTS (class 3, test-only):** on 4213 no route reaches the replace panel's two inputs over a
  PDF tab (Find ▸ Replace… and ctrl+h are swapped for the find panel), so the "Replace -- this is a
  reader" refusals stay as a net that no live box checks. The box that could not be run left VERIFY the
  same day (VERIFY is the open list only), and so did the replace half of the *alt+f3* box, which keeps
  its incremental-find and Find in Files halves.
- **The code's comments, not edited** (they go with whatever code change follows):
  - `pdfpane.py:545-560`;
  - `pdfpane.py:515-523`, whose *"A menu dispatch does not reach on_text_command"* is
    general (it is about Edit ▸ Undo, which is unmeasured on 4213) -- corrected with
    print, 2026-10-15;
  - `findui.py:166-174` (Find… itself is still unmeasured);
  - the stray branch's *"blind to a route that reaches no hook: the Find menu is one"*
    (`findui.py:1348`), and the SHAPE route's *"the Find menu above all"* (`findui.py:1395`,
    `:1432`).
  - Corrected 2026-11-27, comments only (the triage's D8): the stray branch's line, findui's
    `hooked` comment on Find… from the menu, and pdfpane.py's Edit ▸ Copy and Edit ▸ Code
    Folding lines now say "taken to reach no hook" and "unmeasured on 4213"; and (the review's
    round 1, finding 6) pdfpane.py's Find-menu comment (~1524) names the five rows measured on
    4213, its Replace… comment (~1531) says it reaches the pre-hook and is swapped, and
    findui.py:236 says Find… "is taken to" reach no hook, unmeasured on 4213. The SHAPE
    route's *"the Find menu above all"* stays.
- ~~**README:52** gives *"a command chosen from a menu reaches no package"* as the reason
  File ▸ Print prints the buffer.~~ Gone with print, 2026-10-15: File ▸ Print prints the
  pages now.

**Questions this batch leaves for him:**
- ~~Which is meant for F3 with a live search?~~ **Decided by him, 2026-10-10:** *"it should
  behave the same as in usual text files, so it continues from the current match"*. That
  is what it does: with the reader on page 12, the first f3 went to page 4, the next
  match. The code stands; the comment at `pdfpane.py:556` (*"as F3 does from the reader's
  page"*) was wrong outside a new search; corrected 2026-11-22 with the stale find line
  (it names each origin: the current match, the start page, the reader's page).
- **Where a find's restore takes its number from** (read-only check, 2026-10-10, at
  `2571820`). Every find that lands restores to `before = viewer.remembered_position()`
  (`findui.py:1465`, used at `:1503` and `:1546`): a pending restore's target, else the
  last poll, up to `poll_ms` (120 ms) old. That holds whatever dispatched it, hooked or
  not. The pre-hook for `find_next`, `find_prev` and `find_all` (`_expect`,
  `findui.py:1953`) holds only the command's name. It is the caret moves alone
  (`_moved_caret`, `:1914`) that also hold `reader_position()` from the hook. So the menu's
  Find Next, now measured to reach that hook, is not on the SHAPE route, yet it keeps
  that route's staleness. So do the field's enter and shift+enter. A wheel inside the last
  120 ms before such a find is partly undone, x above all (rule 4). `_expect` could hold
  the reading the way `_moved_caret` does. That first needs one measurement: is the
  viewport inside `on_text_command`/`on_window_command` for `find_next` still the
  reader's? It is measured only for `move`. The comments that call the SHAPE route the
  ONLY stale reading (`findui.py:1395-1405`) understate it. The panel's buttons still reach
  no hook, so the SHAPE route stays.
- ~~Is the clone his Split View follow-up?~~ **Yes** (his, 2026-10-10: *"I mean exactly
  this split view feature"*): one item, in his follow-ups as *File ▸ Split View*.

### Decided by him, 2026-09-23

Four of the five, put to him with what each would cost. Each was marked in the code with a
`SEAM` comment beside the place it would be made.

1. **In Selection stays as it is: LEAVE IT** — the message explains it and nothing is
   undone behind his back. **His reasoning, and it is better than the question:** *"There
   is no selection, so it's actually correct behaviour with a meaningful status hint. Would
   be a gap if we were able to select the PDF text."* So the defect is not in the find
   panel at all: it is the missing feature, and it is already his follow-up **text
   selection on a page** (the list after item 5). When that lands, In Selection stops
   meaning nothing and this branch becomes a real search inside a real selection. Until
   then the honest line is the whole answer. The `SEAM` goes; this paragraph replaces it.
2. **A foreign panel is SWAPPED for the find panel** when a PDF tab becomes the panel's
   target (`findui._target_changed`), exactly where the find branch already goes, with the
   keyed message — the transient one cannot be seen at that moment, because a swap happens
   just as PdfPane parks a non-empty selection.

   **WHICH PANELS, and it is TWO — replace and incremental find (his call, later the same
   day).** The round that built this counted find in files as foreign too, reasoning that
   it can replace across the OPEN files. He reversed that: ***"find in files is not
   tab-only, so it should not be replaced."*** That sentence is the rule, and it is the
   right cut. Replace and incremental find are TAB-SCOPED — they act on the tab in front,
   which over a PDF is a page of pixels with no buffer their buttons could touch, so a
   panel of theirs left up over a PDF tab is dead chrome and taking it away costs the
   reader nothing they had. Find in Files is aimed at files on DISK and writes its own
   results tab, so becoming this tab's panel does not point it at this tab.

   **And the reason is NOT "it can never reach the page" — it can, and this file has said
   so since step 6:** *"Find in Files over open files can match the host line's suffix.
   Rare and harmless; noted, not handled"* (above, and README's *"The find panel leaves a
   trace"*). What makes that harmless is what makes the *Find* menu's own Replace…
   harmless: the reach is cosmetic — a hit on a hidden line nobody looks at — and the tab
   is READ-ONLY, so a replace across the open files changes nothing here. The swap was
   never what stopped it, which is exactly why removing the swap costs nothing. Written
   down because the invented justification ("its buttons never reach the page") is the
   sentence a later round would reason from, and it contradicts the record.

   **What a swap costs, in general.** A panel the reader opened somewhere ELSE goes away
   the moment they click a PDF tab, with whatever they had typed in it. That is the price,
   he accepted it, and it is what ctrl+h has always done — acceptable for the two, because
   what is taken away is a panel that could not have worked here anyway. For Find in Files
   the same price bought nothing and took something real, which review measured: open Find
   in Files from the PDF tab, glance at a code tab, click back, and the swap takes the
   panel away with the *Where* path in it.

   **BUILT, 2026-09-23.** `findui.FOREIGN_PANELS` names the two, an `elif` beside the
   `"find"` branch in `_target_changed` arms it, and `_swap_panel` runs one tick later, as
   the re-show does. It runs **`pdf_pane_no_replace`**, the command ctrl+h's `show_panel`
   is already replaced by, so ONE place opens the find panel (`findui.open_find` —
   Sublime's, or the prompt for a tab on the fallback) and says one thing; its new
   `swapped` argument names the panel that was up and picks the message. The reader
   pressed nothing here, so the message has to say what happened as well as why:
   **`SWAPPED_FOR_FIND`**, *"PdfPane: that panel cannot search a PDF page; the find panel
   took its place"*, on `viewer.set_find_status` for the reason above. What the earlier
   rounds measured, held: the swap's own `show_panel` is for `"find"`, so the pre-hook
   takes it as an ordinary panel opening — rule 1 armed as for any ctrl+f and disarmed
   again by the calibration a tick later, the session state, calibration and one-shot note
   reset there as always — and it moves no target, so nothing brings the arm back. The
   swap is dropped when the panel or the target moved inside that tick (two tabs activated
   in one tick queue two swaps, as they queue two re-shows — X1) and for a tab with no
   layout, so nothing is announced that `open_find` would not perform; the focus goes back
   to the tab the reader clicked, for the reason `_reshow`'s `keep_focus` gives. **What it
   does not touch:** a find-family panel opened from the *Find* menu while the PDF tab is
   already in front — no target changes, so nothing swaps, and the tab being read-only is
   what stops its buttons. That is now the only route to the state `docs/VERIFY.md` §8c's
   Replace / Replace All and alt+F3 boxes ask for, whose recipe ("open the replace panel
   over a code tab, switch to a PDF tab") the swap has taken away. Checks in
   `findui_probe.py`, each revert-checked against mutations — no arm, no target guard,
   no `keep_focus`, the transient line instead of the keyed status, `"find"` counted
   foreign, no layout guard, any panel counted foreign, no
   tick, and ctrl+h's message used for a swap — every one noticed by name. **And the
   NEGATIVE, since his call:** find in files up over a code tab, the PDF tab clicked, and
   the panel is still up with what was typed in it — no `pdf_pane_no_replace`, no decoys,
   nothing said. It is driven through the harness surface `findui` no longer names, so
   putting `find_in_files` back in `FOREIGN_PANELS` fails five checks by name (and the
   inverse, swapping only find in files, fails eight). The harness keeps all three panels
   as surfaces of their own (`Window.PANEL_INPUTS`, `Window.open_find_family`) and
   dispatches `pdf_pane_no_replace` by name; the swap loop is driven off
   `findui.FOREIGN_PANELS` itself, so a panel it stops calling foreign is noticed rather
   than quietly losing its checks. The README bullet beside ctrl+h's quotes the message
   and a second bullet promises Find in Files stays, unconditionally;
   `TestTheDocsSayWhatTheFindPanelDoes` pins the message to the code like the other three —
   **and the two bullets as well, which nothing held before.** Review caught that: the
   class pins quoted status lines, the new bullet quotes none, so deleting it left the
   suite green. Two tests now read `findui.FOREIGN_PANELS` and hold the list to the prose
   in both directions — the swap bullet must name exactly the panels that are swapped (no
   more, so a panel the reader was promised to keep cannot quietly start being swapped; no
   fewer, so one that is swapped cannot go unmentioned), and a panel findui does NOT swap
   must have a bullet promising it stays. The promise is unconditional now, and an
   unconditional promise nothing checks is exactly how the sentence this round replaced
   went stale.
3. **ctrl+i in the find field stays Sublime's: LEAVE IT.** Since the query field narrowed
   to `find:input` (2026-09-23) incremental find can no longer poison the query PdfPane
   reads, so the key does nothing useful over a PDF and nothing harmful. Binding it would
   have made one key mean two things and still not have caught the Find menu's own
   Incremental Find, which was taken to reach no hook (unmeasured on 4213).
5. **The `fold` rule behind `na¨ıve` and `ǣ` is a FOLLOW-UP** (his: *"follow up"*), and it
   goes on the list after item 5 as one design pass over both, not two patches: the
   ligature table is consulted BEFORE normalisation, so a copied `ǣ` no longer finds its
   own page, and the digraph branch looks backwards as well as forwards, so `na¨ıve` offers
   `naeive`. Both only ever ADD hits, which is why neither surfaced. Worth planning beside
   the geometry question in item 4 below: they are the same layer.

### Decided too, 2026-09-23: the fifth

4. **The two accents OT1 also uses for a literal `^` and `~`** (`pdftext._AMBIGUOUS_IN_OT1`)
   — **his decision: DROP them** (*"drop it and add the follow-up"*), so `˜user/notes`
   survives and `ˆıle` keeps its accent standing. One line: the `_COMBINING.update(...)`
   that composed the pair is gone, `TestTheTwoAmbiguousAccents` pins the answer that is
   live, and the suite stayed at 728.
   They are composed as it stands, which fixes *"ˆıle"* and *"Se˜nor"* and turns
   *"˜user/notes"* into *"ũser/notes"*. Dropping them is deleting one line, and
   `TestTheTwoAmbiguousAccents` asserts the whole of either answer, so the flip costs that
   line and one branch — proved by the thirteenth break, which must leave the suite green
   and does.

   **His question, 2026-09-23: *"how is it being rendered if they can't be distinguished?"***
   Because a PDF does not render text, it draws glyphs at coordinates. The content stream
   says *put glyph N of font F here*; for `ñ` TeX draws the tilde with (almost) no advance
   and then the `n`, so the two overlap, and for `˜user` it draws the same glyph with its
   own advance, standing alone. **The character only appears at extraction**, where the
   font's encoding maps that glyph to a code point — and it maps both to U+02DC. So the
   PAGE distinguishes them by geometry and the extracted STRING cannot, which is the whole
   of this item.
   - **So there is a third answer, and it is the honest one:** compose in the text layer,
     from the geometry — an accent's box overlaps its letter's, a spacing tilde's does not
     (measured 2026-09-23; the two share one quad in `stext`). That fixes `ñ` AND keeps
     `˜user/notes`, and it is the only thing that can ever fix `` \`a ``, which arrives as
     an ASCII backtick. The cost is why it is not in the fix round: it changes
     `Line.text`, so every hit offset, `index_map` entry, highlight rectangle and index
     probe moves with it. **That is the same layer as item 5 above**, so the two want one
     design pass, not two.
   - Until then the flip above is the whole choice: compose (as it stands) or drop the pair.

### Still unexercised

**Step 6's `"prev end"` decoder branch** — the caret a closed panel leaves. The rig's five
closed-panel menu finds did not reach it, and neither has anything else: the decoder takes
the verb from the command name that preceded the landing, so it never has to read the
caret. It is the one path in the decoder that has no live exercise behind it.

## The VERIFY round of 2026-09-11

He worked through `docs/VERIFY.md` himself, ticking and commenting inline. 23 boxes are
confirmed and moved to *Answered*; §2 emptied and went, so the sections renumbered — the
phantom checks are §4 now, the page-number and failed-page checks §5. What matters beyond
the ticks:

### Sentence over an unpunctuated list — it bit, and is fixed

*"indeed, sometimes I get multiple list items with their bullets."* That is exactly the
case "Left as it is, deliberately, 2026-08-29" (in *Copy: sentence and paragraph* below)
was waiting for, and its reason for waiting — "a guess at a problem nobody has hit" — no
longer held. He said go the same day.

**What it does.** `sentence_at` now cuts a block at every row that begins a list item and
runs the punctuation rule between the cuts (`sentences(text, cuts)`), so an item is a
sentence, and an item with sentences of its own keeps them. A bullet is left out of the
answer; an enumerator stays, because "2." is part of what the item says — *"keeping
numbered bullets is fine"*, he confirmed. `paragraph_at` is untouched: Paragraph over a
list is still the whole list.

**What counts as an item start** (`_marker`, `_item_starts` in `pdftext.py`):

* a row whose first character is neither a letter nor a digit, nor a quote, bracket or
  punctuation — `•`, `◦`, `▪`, `–`, `*`, a symbol font's private-use bullet — **glued or
  spaced**. `_merge_spans` joins a row's runs with nothing between them, and a bullet is
  usually a run of its own, so `"•Item"` is a real shape;
* an enumerator followed by a space — `1.`, `2)`, `(3)`, `a)`, `(b)`, `iv.`. A single
  letter counts only with a bracket, because `z. B.` and `S. 12` start rows of German
  prose;
* and only when some marker starts **at least two** rows of the block, because a prose
  row the typesetter began with a spaced dash has no sibling. Once a block is a list,
  every marker row counts, so a nested list's single sub-item is still an item.

**What I pitched and did NOT build, and why.** Said here so it is not a silent deviation.
I told him two glyph-independent signals would carry it: the marker, and a **hanging
indent**. Worked through, the indent is weaker than I claimed. When the bullet is in the
text layer, the marker already finds the item and the indent adds nothing. When it is
not, the indent is the mirror image of an ordinary paragraph's first-line indent: "a row
at the left edge after an indented row" marks every second row of a `\parindent`
paragraph as an item, which would be far worse than the bug. So only the marker ships.
Two cases it therefore still misses: a symbol-font bullet that extracts as a LETTER
(Wingdings' bullet is `l`), and a bullet that is not in the text layer at all (drawn as a
vector or an image). Both need geometry that can tell a hanging list from a paragraph
indent, which is to be decided on real documents, not guessed now.

15 tests, each revert-checked: eight distinct breaks, each caught by the test written for
it. One test that could not fail — "a cut at either end changes nothing", when removing
the filter it named was harmless — was replaced by one that guards the join's space.

### Ligatures in copied text — measured first, and only Poppler had them

The review said *"a quoted sentence pastes as diﬀerent"*, from reading the code: search
folds ligatures and extraction does not. Measured before fixing, 2026-09-11, because MuPDF
spells ligatures out by itself unless told otherwise, and the renderer passes it no `-O`
at all:

* **None of the fixtures contain a ligature code point.** The control, `-O
  preserve-ligatures`, is zero on all of them too, so they could neither confirm the
  claim nor refute it.
* A probe PDF drawing Helvetica's `fi`/`fl` glyphs by NAME comes out as the two letters
  from both backends, preserve or not.
* A probe whose font's **ToUnicode maps those glyphs to U+FB01/U+FB02** is the real case.
  **Poppler's `pdftotext` hands over `deﬁned the ﬂow of ﬁles`; MuPDF spells them out in
  every form the renderer reads**, even with `-O preserve-ligatures`.

So the review was **wrong for MuPDF** — Word, Line, Sentence and Paragraph were never
affected — and **right for Poppler**, where *All text on this page* and Extract text
pasted ligatures.

**The fix sits where text leaves PdfPane, not in a backend**, so it holds whatever a
backend, or a future mutool, does: `pdftext.expand_ligatures` at `_copy_done`, the one
door every PDF-text Copy unit goes through, and on Extract text's body. (Both sites
now call `pdftext.for_export`, which runs `expand_ligatures` first and then composes
standalone accents — see the next section. `expand_ligatures` is unchanged, and this
paragraph describes what it still does inside it.) A note or a link
is copied as its author wrote it. It spells out the seven typographic ligatures and
nothing else: `_LIGATURES` was split into `TYPOGRAPHIC_LIGATURES` and the letter folds
only search wants, because `ß`, `æ`, `œ` and `ĳ` are letters, and a copy that turned
"Straße" into "Strasse" would be a new bug in his own language. Search lost nothing in the
split, and a test holds it to that.

Six checks, each revert-checked. One break first looked uncaught — skipping the call in
Extract text — and was not: the runner stops at its lint pass (`pdfpane.py:22: '.pdftext'
imported but unused`, exit 4) before any test runs, so there was no test name to count,
and the wiring test fails on that break when run alone. The harness read names and not
the exit code. That gap was mine, not the check's.

### Standalone accents in copied text — the same exit, the same blind spot

Reported from the editor, 2026-09-2x: copying "Größe" out of a PDF pasted
"Gr¨oße". Measured before fixing, 2026-09-23, mutool 1.23.10 and pdftotext 24.02.0:

* **The backend splits it, not PdfPane.** A pdflatex page set without `fontenc` has no
  composed "ö" glyph at all — TeX builds it with `\accent` — so the text layer really
  contains **U+00A8 DIAERESIS, a spacing character and not a combining mark, BEFORE its
  letter**. At stext level the two characters share one quad. Accent-then-letter is the
  only order there is: lmodern, Computer Modern, Times and Palatino all emit it, and the
  reverse order a comment in `fold` claimed was **never reproduced in any probe**. That
  comment is corrected; `fold`'s behaviour is not, because dropping the mark either way
  costs nothing.
* It is not only the umlaut. Acute, cedilla, caron, breve, dot, ring, ogonek, tilde,
  double acute, macron and modifier circumflex all behave the same, and the letter under
  one is often **U+0131 DOTLESS I** — "na¨ıve".
* Poppler reads the same page the other way: base letter followed by a **combining**
  mark, and it keeps "ﬂ" where MuPDF does not. One function has to cover both.

**Copy was the only exit that was wrong.** Search already folds the accents away on both
sides, page titles and the outline come from the PDF's own strings, and the decoys are
built from the reader's query.

**The fix sits at the same two doors as the ligature one**: `pdftext.for_export` at
`viewer._copy_done` — every Copy unit, and the status echo is built from the same string
— and on Extract text's body. It runs `expand_ligatures`, then re-attaches a standalone
accent to the letter after it, then **NFC, never NFKC**: NFKC asks what a character means,
which is search's question, and would take "½", "²", "…" and a lone "¨" apart in a
quotation. `_DOTLESS` is reused, so "na¨ıve" becomes "naïve".

Two rules it must not break, each found by trying to break it:

* **Never emit a bare combining mark.** An accent that composes with nothing is left
  exactly as it was. A bare mark is invisible, unsearchable, and lands on whatever
  character precedes it — worse than the input.
* **"Composes" means "composes into a LETTER."** A length test alone is not enough: a
  sweep over every code point found three pairs that make a single **non-letter**, all
  from the acute, the worst being U+00B4 + U+0308 → **U+0385 GREEK DIALYTIKA TONOS**. An
  accent stacked on an accent — `\'{\"o}` — is exactly how a page produces it, and it also
  folds to a stray space, so the page stops finding itself. `unicodedata.category(...)
  .startswith("L")` rules out all three.

**The fixture had the same blind spot that hid the ligature bug**: `verify.tex` is set
with `[T1]{fontenc}`, which has a composed glyph for every accented letter, so no page in
the corpus carried a standalone accent at all. `verify.pdf` now has a
`standalone-accents` page built in a group that drops back to OT1. It cost no page — the
padding loop pads to a fixed page *number*, so the document is still 70 pages and the
failed page is still 69 — and the rebuild is still byte-identical, checked twice.
Eleven of the twelve accents are on it; the twelfth, the ogonek, cannot be, because `\k`
is undefined in OT1 and pdflatex halts on it.

**Three limitations are pinned by tests rather than fixed**, because each is a rule in
the search half or a design question, and a rule gets designed before it is implemented:

* **`na¨ıve`.** `fold`'s digraph form looks *backwards* as well as forwards for the
  letter a standalone diaeresis belongs to — the branch the unmeasured comment justified.
  On "na¨ıve" the "a" in front of the accent takes the digraph "e", so form B offers
  **"naeive"** for a French word with no German digraph in it. It only ever *adds* hits,
  which is why nobody saw it.
* **`¯æ` → `ǣ`.** A macron on an "ae" is real Old English, and it composes. `fold`
  looks `_LIGATURES` up *before* it normalises, so the precomposed U+01E3 never reaches
  the `æ → "ae"` entry and a raw "æ" lands in the folded haystack. Copy the word, paste
  it into find, and **the page no longer finds itself**.
* **Poppler's dotless i.** `pdftotext` reads "naïve" as U+0131 + U+0308, for which there
  is no precomposed letter, so NFC leaves two characters. It renders correctly but is not
  byte-equal to MuPDF's. Fixing it means the rule "a dotless i carrying a combining mark
  is an i".

**And one question left open for the owner rather than answered here.** U+02C6 and U+02DC
are both the circumflex and small-tilde accents *and* what an OT1 document sets a literal
"^" and "~" as — including inside `\verb` and `\lstinline`, which was measured and is
**not** what the review assumed. So composing them fixes "ˆıle" and "Se˜nor" and turns
"˜user/notes" into "ũser/notes": a plausible-looking wrong word where the input was a
visibly odd one. They are composed today, in `_AMBIGUOUS_IN_OT1`; dropping them is
deleting one line, and `TestTheTwoAmbiguousAccents` asserts the whole of either answer,
so flipping it costs that line and one branch. The ASCII backtick is a different case and
stays out: OT1 sets **both** `\`a` and a literal backtick as U+0060, so that exclusion is
real protection, paid for by "`a" not composing.

23 new tests. **Twelve** ways of breaking the shipped code were applied one at a time and
every one was caught by a named test, plus a thirteenth that is not a break at all —
dropping `_COMBINING.update(_AMBIGUOUS_IN_OT1)` — which must leave the suite **green**,
and does: that is the proof that the open question above costs one line and no test edit.
Reverting the fixture to the pre-OT1 corpus is caught too. Baseline and restored runs are
both green. The suite went from 705 to 728, all 19 harness probes pass, and `status_probe`
drives the umlaut through `_copy_done` itself rather than through the pure function.

### A tick is not always a pass

Three ticked boxes went back to open, each with the reason written on it:

* **BOTH sides.** *"both appear before the query."* The probe reads the end of the text at
  the moment it runs, and `ctrl+f` opens with the tab's last query or with nothing — so on
  an empty prompt "the end" is offset 0 and both controls land there. The width run the
  same day started from `(0.0, 19.0)`, an empty prompt. What was seen is two controls at
  one offset; the right-hand question — does a control after the text follow it, and does
  it slide — was never tested. Re-run with a query typed first.
* **The two failed-page checks**, ticked with *"for such things I need fixtures. How to
  verify this, the PDFs I have are fine?"* — i.e. not verifiable yet. Below.

What the same runs did confirm: **each of two controls in the prompt is separately
clickable** (`CLICK pdfpane:probe/left`, `.../right`), and **`width` applies on our own
prompt** — `element 'input:input'`, 120 px declared → 120.0 measured, the same as on
Sublime's panel. The wide run's height stayed at 80 instead of growing to 141: the
PhantomSet fix, replace rather than stack, holding in the editor.

### How to make a page that will not draw

The honest answer to his question is that nobody has made one, and the old advice — "a
truncated PDF is the cheapest way" — was never tried. What `self.failed` actually records
narrows it down:

* `MuPdfBackend.render` draws a batch; when the PNGs do not line up with the request it
  falls back to **one `mutool draw` per page** and keeps what works (`renderer.py:1639`).
  So a failed page is one where `mutool draw` on that page ALONE produces no PNG.
  `render_tinted` is the same: no output file for that page.
* A **batch** that times out raises instead of falling back, and a **vanished file** is
  caught as stale in `deliver()` — the batch is dropped and nothing is marked failed.
  Neither makes a failed page.
* mutool is very forgiving. Most corruption renders blank with a warning, which is a
  *drawn* page, not a failed one; a truncated file is usually repaired whole or refused
  whole. Neither gives one bad page among good ones.

So the fixture has to be **built and then tested against mutool here** until one page
reliably produces no PNG while its neighbours draw. Candidates, untried: a page whose
content stream names a broken filter, or a page object with no usable MediaBox. Once one
works it belongs in the test fixtures, which also gives the renderer its first headless
test of the single-page fallback. **Built the same day by an agent** — every candidate above
drew a page; what finally refused was 65 unused `/Separation` colour spaces. See *The
verification fixture* below.

### A zoom no longer blanks the page  *(2026-09-11)*

The review's §05: *"Zoom, resize refit, invert and every LaTeX recompile drop the
rasters, so the page you are reading becomes flat rectangles for a few hundred ms."*
`invalidate()` dropped every raster, for every reason.

For a change of **size** — a zoom, and the resize refit, which is the same event — the old
raster is still the right picture, only the wrong size. So `invalidate(stretch=True)`
keeps the rasters of the pages in view and one either side, drawn at the new size, until
their re-render lands: blurred for a moment on the way up, never blank. Safe for the
layout by construction — a phantom declares its width and height and the image is drawn
to that box, which is how the 1×1 placeholder has always filled a whole page.

* Bounded by the viewport, not by the cache budget: a stretched copy of every resident
  page would double the memory for pages nobody can see. `evict()` lets a stretched copy
  go once its page scrolls out of view, and a landed re-render retires it.
* A second zoom before the first re-render keeps whatever the pages show — finished or
  already stretched — so two quick presses of ctrl+= do not blank at the second.
* `poll()` schedules `refit()`, which stretches, instead of a plain `invalidate()`.

**Not for a change of colour or of document.** Invert, a new tint and a reload still drop
everything: there the old pixels are not the wrong size, they are the wrong pixels. The
review listed the **recompile** with the zoom, and it stays as it was — deliberately, and
as a question for him rather than a default: showing the previous build's pixels until
the new ones land is what live-reload viewers do, but a recompile can move content from
one page to another, and a stale page that is *plausible* is worse than a blank one.

12 checks in `ui_probe.py`; every one fails under a break aimed at it. Two of the breaks
first went unexercised — one by a wrong anchor in the revert script, one because no break
targeted "the stretched copy is not mistaken for a finished render" — and both were run
before this was committed.

### A page mutool stops at no longer takes the document's text with it  *(2026-09-11)*

Found by the fixture, and he chose to fix PdfPane rather than work around it. `mutool
draw` stops AT a page it cannot handle and hands over every page before it; the index
refused the short chunk — rightly, since the JSON form carries no page numbers — and
search was off for the whole document.

**The fix: resume after the page.** Because the answer is a prefix, the first page
missing IS the unreadable one. `renderer._resume_short` leaves it empty and marked
`unreadable` in its own slot, and runs one more batch from the page after it — a call per
bad page, where `render`'s page-by-page retry costs a call per page. `stext()` splices the
resumed calls back into one document of the same form; the XML keeps each page's real id,
because `_read_hits` pairs `page_numbers()` with the parsed pages and refuses a mismatch.
`text()` does the same per page and restores the leading newline a page has inside one
uninterrupted call. When nothing stops, the output is mutool's, untouched.

**Robustness, which is why this was chosen over the alternative.** It never resumes after
a call that ran out of clock, and on the first call that makes no progress at all it asks
the document whether it opens, once. That rule was first written as "only when a call
returns nothing", and a junk file slipped through as three unreadable pages: the
structured forms write an empty document around zero pages. A test now holds a broken
document to failing as a whole.

**What the reader sees.** Search works on every other page, the one after it included.
The index records the unreadable pages, and a *no match* and Find All's total say so —
*"(page 69's text could not be read)"* — bounded, as he asked: one page named, up to three
listed, more than that only counted, because *"imagine we have 20 erroneous pages and get
a bible in the status bar"*. A hit carries no note, and a document whose pages all went
unreadable is no longer called *"probably scanned"*.

**Measured first, and declined: `mutool convert`.** It writes structured text through a
path that survives page 69 and even returns its text — parse-identical to `draw` on 192
JSON and 128 XML pages, as fast or faster, with identical password errors. He weighed it:
*"We pay more than we get and may lose robustness. Also, searching for terms we cannot
even show doesn't make really sense anyway. And it is a rare case."* It would have needed
a temp file on every text call against the renderer's stdout-only rule, a version check
(1.23.10's usage does not even list `stext.json` for convert), and the resume code behind
it anyway. `convert -F text` has no page separators, and `convert` cannot DRAW page 69
either. The script route — `mutool run` walking `StructuredText` — has no `asJSON` or
`asText` in 1.23, splits lines differently and is slower. Kept here in case a real
document ever makes undrawable-but-readable pages matter.

Checks: six `_resume_short` unit tests with a fake mutool (the timeout rule has no fixture
that could trigger it), six on `verify.pdf` including a batch that starts AT the bad page
and a junk document, two parser tests, and an end-to-end section in `hits_probe.py`
through the real worker. Thirteen breaks, each caught by the check written for it.

### The verification fixture, and what it found

`tests/fixtures/verify.pdf`, built by an agent on 2026-09-11 and checked by reproducing
its claims through the real renderer before it was committed. What it established beyond
the fixture itself:

* **Page 69 is refused by `mutool draw` and drawn by everything else.** MuPDF keeps at
  most 64 separations per page and collects them before drawing; the page declares 65 and
  uses none. Every other candidate — broken filters, missing or absurd MediaBoxes,
  contents pointing nowhere, garbage operators, a recursive form — drew a page, usually
  with a warning. `render` over 67–70 returns 67, 68, 70 through the single-page
  fallback. `render_tinted` (scheme-matched dark mode) draws 69: its JavaScript path never
  counts separations. So the failed sheet shows in plain and inverted mode only.
* **It takes structured text down with it, and that is the defect he chose to fix** —
  fixed the same day, in the section above.
  `stext` over 65–70 returns 4 of 6 pages — 69 and everything after it in the range —
  with `rc=1` ignored; `text()` over 67–70 loses 70 as well. `_deliver_index` treats a
  short chunk as fatal, because `parse_json` carries no page numbers and a short chunk
  would shift every later page's probes. Its own comment already knew mutool aborts a
  batch mid-way and that rendering falls back per page for exactly this.
* **The two stext forms disagree on lists.** In the XML form (what Copy reads) a list is
  one block; in the JSON form (what the index reads) every item is its own block. And
  MuPDF starts a new block at any row that begins left of the row above — so a list with
  a *mid-list* wrap arrives as two blocks, split at the item after the wrap. Neither
  hurts the bullet rule; both are worth knowing before anything else builds on blocks.
* **An expanded ligature's second letter has zero width** (`diﬀ` gives `f` at 6.36 and
  `f` at 0.0). Harmless to copy; worth knowing for anything that hit-tests glyphs.
* **A second fixture is available if wanted:** a malformed object inside an object stream
  takes out every object in that stream, and in the stream holding the page-tree root it
  made mutool refuse the whole document ("malformed page tree"). A "document mutool
  cannot open" fixture, not built.

### Three ideas, for later

* **Copy ▸ Table.** *"Is there a way to detect whether text is a table or not?"* Not from
  the file's structure: a PDF carries no table unless it is a tagged PDF, and LaTeX output
  usually is not. It would be a heuristic — words whose left edges line up in columns
  across several rows — the kind of guess that needs real documents to judge.
* **Copy ▸ Image** — on no list before. *Built 2026-11 (see "Where 2026-09-23 left it").*
  "Knowing WHERE is solved" was wrong: the text gate knows where text is, not where a
  picture is, and since his decision of 2026-11-10 Image shows over text too. Where the
  pictures are is a scan of its own: a JS device on MuPDF's display list records each
  placement with its clip.
* **The undo/redo system** — *"I think it can become better."* Nothing specific yet;
  worth an exploration before any design.

## Where 2026-08-29 left it

43 commits. **467 tests, 17 probes, tree clean.**

**The UX review is NOT worked off, and saying otherwise was wrong** — corrected the same
evening when he asked. Its CORRECTNESS half is done; its IDEAS half largely is not. The
artifact is at
<https://claude.ai/code/artifact/a960f09d-88dc-4d64-aa41-90b2db01c3d6> and is the list,
not this file.

Of §08, the review's own ordered plan, **three of five** — it is a five-item list, and
"three of six" here was wrong for a fortnight: the `report_file_name` blocker, the four
seamlessness trivia, and the outline. Left: **dim or re-home the page-number line** (with
its two dependents, which is why it is not trivial) and **the two measurements** — does
`width` apply to an inline-block in a PANEL phantom, and does the input panel's box grow
on shift+enter. §08's closing paragraph puts **the find-prompt controls and the note
editor** behind those, which is what he asked about in the first place.

*(Both of the remaining two are done as of 2026-09-07 — see below.)*

Of §07, the fourteen ideas nobody had considered, **three**: our own right-click menu,
the section breadcrumb, and Copy-the-line (extended well past what was asked). The
largest one left is **trimming the margins to the text block** — the review calls it *"the
biggest readability win available for your actual workflow"*, because an A4 page in a
half-width split spends ~35% of the pane on white. Also open: the annotation index,
matches as a list, hovering a `\ref`/`\cite`, project and per-view settings, PRINTED page
numbers (his roman front matter reports as `Page 5`), recent PDFs, a reading band that
stays, named marks, transient report sheets, follow-the-caret.

Much of what shipped was NOT in the review at all: annotation signing, Save-As-a-copy,
Copy sentence/paragraph, the menu gates, Back/Forward in the menu. The minimap was built
and rejected, with reasons, in `## The minimap in a PdfPane tab`.

**His verdict, unprompted:** *"PdfPane is already better than the viewer I usually
used."* The two features he named are worth reading before choosing what to build next,
because neither is a PDF feature — both are Sublime's own idioms applied to a PDF:

* **The outline is a quick panel, so it is searchable.** Type a chapter name, jump to it.
  *"a feature I didn't even know I missed in my Viewer, and it works just because we
  integrated it so well in Sublime."*
* **Back and Forward after following links** in a 700-page document, where his own reader
  made him remember the page he came from — worse across several jumps.

So the thing that makes this package worth publishing is not the feature count. It is
that a PDF gets the editor's idioms. When the next feature is chosen, the question to ask
first is what Sublime already does for text, and whether a PDF can have it.

**Still on the list, and the ORDER is not free.** M5's mutool version floor is derived
from the calls `renderer.py` actually makes, so it cannot be settled while features are
still being added — *"something to check when all features are known"*, 2026-08-29. That
puts it LAST by construction, after the UX review's remainder, not before it. The signing
feature's second look is not urgent either.

So the next session plans a part rather than picks up a queue, and the candidate list is
the review's: the page-number line, the two panel-phantom measurements, then the
find-prompt controls and the note editor — or the margin trim, if the biggest readability
win is worth its own session. Then M5, once nothing else will change what `renderer.py`
asks of mutool: the version floor and the README heading pass.

### The page-number line, dimmed rather than moved  *(2026-09-07)*

*(Superseded by step 1 of the native-find plan, 2026-09-12: the line's text goes, the page
lines stay, empty, and the title moves into an inline phantom that measured to cost no
height, so `chrome` and the click strip are untouched after all. What follows is the
history of why colour was once the only lever.)*

§08 item 3, and the answer turned on finding out what actually depends on the line. The
review named "two dependents" without naming them, and they are **not its legibility**:

1. **Its RENDERED HEIGHT is `Layout.chrome`.** `chrome ≈ line_height 19 + ~5 phantom
   padding = 24` (`layout.py:8`), calibrated from a real reading (`layout.py:122`), and
   every vertical thing is derived from it — `page_span`, `offsets`, `page_top`, the
   anchor round-trip, and the **click→page mapping** (`layout.py:236`). Outside layout:
   reveal and SyncTeX, `visible_slice`, the search-hit scroll, fit-height and fit-page.
   The font-size commands are intercepted (`pdfpane.py:426`) for this reason alone.
2. **That strip is the only place button 1 reaches Sublime.** It is the one piece of real
   buffer space in a PdfPane tab, so a left click there focuses the pane natively.

And `buffer_is_ours` re-derives the exact string, so the FORMAT is load-bearing too.

**So the only safe lever is colour.** Deleting, moving or shortening the line changes
`chrome` and silently moves every offset, scroll target and click in the document — the
worst failure shape available, a wrong answer with a plausible type.

`PdfPane Pages.sublime-syntax` scopes the line as a **comment**, and every colour scheme
dims comments for free in light and in dark. No Python, no colour arithmetic of ours, and
nothing to recompute when the reader switches scheme — the platform lever §02 of the
review spent its length arguing for, applied to the one surface it fits exactly. Not the
fix the review ruled out: a per-view `color_scheme` override with a transparent
foreground, which `_tint_colours` reads back as dark mode's ink.

The path is **found, not spelled**. `Packages/PdfPane/…` is only right when the folder
happens to be called PdfPane; `sublime.find_resources` asks Sublime where the file
actually is, and falls back to Plain Text when there is none, because Sublime does not
report an `assign_syntax` to nowhere — the tab would simply keep its full-strength page
numbers and look like a scheme with a loud comment colour.

### A page that will never arrive stops looking like one that will  *(2026-09-07)*

Found while doing the above, and it is why the line looked load-bearing for a job it was
no longer doing. `write_buffer`'s docstring called the page number *"what the user sees if
a page fails to rasterise"*. **That stopped being true when the placeholder landed** —
`page_html` falls back to `self.placeholder` — and `self.failed` was read in exactly one
place, to stop re-requesting the page. So a page the backend could not produce showed
blank paper **forever**, pixel-identical to one arriving in a moment, and the only record
was a console line printed at the moment it happened, long gone by the time the reader
scrolled to it.

Three states now, not two: resident, on its way, and never coming. `_failed_paper` derives
a sheet from the paper by the same rule as the edge hairline — light paper darkens, dark
paper lightens — so it is visibly different in all three modes and never becomes the
editor background, which is what a *hole* looks like. `update_status()` names it beside
the page it is about, and scrolling off takes the message with it.

The trap in it was the memo. `self._html` is keyed per page and every writer of the cache
must drop the matching entry; **entering `failed` is now such a writer**, because it
changes what the page looks like. The delivery loop dropped the html of the pages that
*arrived* and not of the ones that did not, so without the extra pop a failed page kept
the placeholder it was built with.

### The two measurements, as probes  *(2026-09-07)*

§08 item 5. Both are one press, both are in the palette beside the seven probes already
there, and both have a numeric half as well as a look — a probe that can only be squinted
at answers nothing on a bad day.

* **`PdfPane: Probe a panel phantom's column width`** — three rows, each a fixed-width
  inline-block cell then text of a different length. Aligned second columns mean the width
  took; ragged means the cell is only as wide as its content. Run it narrow and wide and
  it prints both `layout_extent`s and the verdict. **Say what changed before building on
  it:** the review asked this for the proposed TOC row layout, and *that consumer is
  gone* — the outline ships as a quick panel where `QuickPanelItem(annotation=…)` makes
  Sublime draw the column. What is left waiting is the find prompt's mode chips. So the
  answer chooses a chip layout and its fallback, and blocks nothing.
* **`PdfPane: Probe whether the input panel grows on shift+enter`** — opens its own input
  panel, so no live prompt is disturbed. It inserts a newline for you (does a newline in
  the BUFFER grow the box?) and then asks you to press shift+enter yourself (does the KEY
  reach the widget?), printing `layout_extent` after every keystroke. If it grows, §04's
  note editor is largely answered by the prompt that already ships.

Already settled, so nobody re-opens it: the note prompt **no longer arrives fully
selected** — the caret is put at the end (`pdfpane.py:2613`). The review's *"live bug
either way"* was fixed on 2026-08-28.

### Width in a panel phantom: yes, to the pixel  *(measured 2026-09-08)*

§08 item 5, first half, answered in the editor on Sublime's find panel.

| cell declared | panel `layout_extent` |
| --- | --- |
| 40 px | (136.0, 80.0) |
| 160 px | (256.0, 141.0) |

**120 px declared, 120.0 px measured.** Not "roughly" — exactly, which is what makes it a
layout tool rather than an approximation. His description of the screen agrees from the
other side: *"a gray rect first, with three rows (1,22,333), and next to it a transparent
rect with three rows (one, twenty-two, three hundred)"* — three cells of the same width
read as ONE continuous column, and the second column starts at one x for all three rows.
That is the alignment the numeric half cannot see and the eye can.

**So the find prompt's chips get a real fixed-width column** and the padding-only fallback
the review named is not needed. Nothing else was waiting on this: the TOC row layout it
was originally asked for is gone, because the outline ships as a quick panel where
`QuickPanelItem(annotation=…)` makes Sublime draw the column.

**Three more facts came out of the same screen, and two are worth more than the answer:**

* **`color(var(--foreground) a(0.12))` rendered.** The scheme variables and the `color()`
  adjusters §02 of the review found are real *in a panel phantom*, and this is the first
  use of any of them in 19,500 lines. If the declaration had failed to parse there would
  be no grey rectangle at all — so a control can take the reader's own accent instead of
  a literal computed in Python from `view.style()`. That is the whole of §02's argument,
  confirmed on the surface §04 will build on.
* **Phantom text is not selectable** — *"selectable text is only my query"*. So a phantom
  is never a place to copy text out of, on any surface.
* **The probe stacked instead of replacing, and that is a bug in the probe.** A fresh
  `PhantomSet` with an existing key does not erase the previous one's phantoms — a set
  owns only what it put up itself — and `_keep` held the old one alive so it never
  collected and never erased either. The wide run's `before` was therefore the narrow
  run's `after`. **The answer survives it**: overall width is the max of the two rows, so
  the 120 px delta is still exactly the declared difference. It is worth writing down
  that a probe defect made the answer MORE obvious rather than less — two columns side by
  side — because that is exactly how one survives unnoticed. Fixed: one PhantomSet per
  view, kept and reused.

### The input panel does NOT grow, and the note prompt is lying  *(measured 2026-09-08)*

§08 item 5, second half. **The two halves of the measurement disagreed, and that is the
finding** — the console alone would have said yes.

| event | `layout_extent` height |
| --- | --- |
| empty | 19.0 |
| an inserted `\n` | 37.0 |
| his 1st shift+enter | 55.0 |
| his 2nd shift+enter | 73.0 |

Exactly 18 px per line, and **shift+enter really does reach the widget** — nothing of
PdfPane's took it, which also confirms the mark discipline holds for a panel that sets no
`pdf_pane_find_prompt`.

**But `layout_extent` is the CONTENT, not the box.** From the editor: *"No matter how
many lines I add, the panel (prompt) does not grow. I also don't get a scroll bar, I need
to use my arrow keys or mouse+text_select."*

So the platform fact is an asymmetry worth stating on its own: **an input panel's box is
sized to one line whatever its content, but a `LAYOUT_BLOCK` phantom DOES make it
taller.** The width probe's two phantom rows were both visible under the query. The box
follows phantoms and not text.

**And that makes the note prompt a live defect, not a gap.** `pdf_pane_note_here` captures
a note with `show_input_panel` and its caption promises *"shift+enter for a line break"*
(`pdfpane.py:2591`). It is telling the reader to type something they then cannot see.
Worse for an EXISTING multi-line note: the caret is deliberately placed at the end
(`pdfpane.py:2613`, and rightly — it was fixed there so the first keystroke stops wiping
the note), so opening one shows the reader its **last** line with nothing to say there is
anything above it.

**What it does NOT settle: what §04's note editor should be.** That is an open question
and it is being discussed rather than decided — the first version of this section drew a
conclusion from one measurement and named a candidate to plan, which was a plan change
made without asking. The measurement above stands; the conclusion came out. What is on the
table, none of it chosen:

* **The review's fifth candidate** — make the `pdfpane_note` output panel editable
  (`ANNOT_PANEL`, `viewer.py:279`, built at `viewer.py:2950`). It is unlisted, already
  anchored to the reading flow, already reused and escape-dismissed, already word-wrapped,
  and already a real multi-line view. Read-only today; its open question was the commit
  gesture.
* **A phantom in the prompt**, which is what the asymmetry actually points at — the box
  follows phantoms, so the surface is not as fixed as "one line" makes it sound. Two
  questions were asked from the editor on 2026-09-08 and neither is answered yet:
  1. **Can a phantom go in the prompt's LABEL?** Almost certainly not, and we measured it
     without noticing: the growth probe's empty panel reported `layout_extent` **(8.25,
     19.0)** under a **45-character** caption, which would be ~315 px if it were in the
     view. So the caption is drawn by the panel container, not by the widget — the same
     kind of chrome as the find panel's dead buttons — and a phantom needs a Region in a
     buffer. Strong, but it is an inference from a number taken for another purpose, so
     **every probe run now prints `buffer size` and `buffer text`** and says it directly.
  2. **Can a phantom sit on the LEFT while typing happens to its right?** **Yes, and it
     does not move** — confirmed in the editor 2026-09-08 on our own prompt. Both existing
     phantoms anchor at `Region(end, end)`, which is why the M7 design note says the
     phantom "has to be re-placed as the query changes". `Region(0, 0)` holds under
     typing, so **the re-placing goes away** — a left-anchored chip row is *better* than
     the design already recorded, not a fallback for a failure. Still open on that
     anchor: whether a click to its right lands at the offset the reader aimed at.

**And then he asked the better question again: a control at EACH end, with the query typed
between them?** Structurally yes — two phantoms, two regions, both inline. The two ends
are not symmetric, though, and the asymmetry is the whole of it:

* **Left, `Region(0, 0)`** — measured to hold under typing. Free, forever.
* **Right *of the text*, `Region(size, size)`** — must be re-placed on every change.
  `Prompt.typed` already coalesces at `TYPE_MS = 180` so the hook exists and the cost is
  nothing; the objection is UX, not cost. **A chip that slides left and right while you
  type is worse than one that sits still**, which is an argument for putting everything on
  the left and letting the query start further right — the leading-icon search box every
  other program has.
* **Right *edge of the panel*, flush** — a different and harder thing. No percentages, no
  flexbox, and `text-align` is a measured no-op on a shrink-wrapped box (`overlay.py:147`).
  Only plausible at all because px `width` now applies exactly: emit a spacer of computed
  width. **The trap is that `layout_extent()` INCLUDES the phantoms** — the width probe
  went (136, 80) → (256, 141) and the growth *was* the phantom — so "space remaining =
  viewport width − text width" cannot be read off it while your own phantoms are up. The
  arithmetic contains what it is trying to place, and it changes on every keystroke.

`at="both"` draws one at each end (light band left, orange right) so this is measured
rather than reasoned about. *"Good to verify before dropping."*

**Every probe now defaults to PdfPane's OWN prompt, and that is a correction.** All three
measurements on 2026-09-08 reported *"surface: Sublime's find panel"*, because
`_live_widget` asked `findui.find_widget` first — and that helper only ever returns
Sublime's panel: its gate is `element()` in `("find:input", "incremental_find:input")`
(`findui.py:257`), while our prompt is `"input:input"`. (That gate was **narrowed to
`find:input` alone on 2026-09-23** — its width was bug 5 of that day — so the quoted
pair and the line number are the state of 2026-09-08, not of today.) Worse, `_WIDGETS` is **sticky** —
filled when a find widget is activated, cleared only when the window closes — so a probe
could measure a panel the reader had already dismissed. `Prompt.widget` has neither
problem: `release()` nulls it on every close route, so non-None means genuinely open.

It matters because **ours is the surface that ships** (`find_ui: "prompt"`) and the one
the chips are for. The review's own judgement on Sublime's panel is that its dead buttons
cannot be hidden, so controls of ours there would sit beside three inert ones. A
`surface=` argument now pins it — `"prompt"` (default), `"native"`, `"any"` — and every
report prints `element` so a measurement can never again be silently about the wrong view.
The width fact almost certainly transfers between them, but it was measured on the wrong
one and re-running it is one press — done 2026-09-11, the same 120.0 px on `'input:input'`.

**The probe now answers both** — `PdfPaneProbeInputPhantomCommand` gained `at="start"`,
which anchors at `Region(0, 0)`, and `recheck=True`, which draws nothing and reports where
the phantoms actually ARE plus where a click landed. It takes two presses because no
single press can watch the reader type: draw it, type, then recheck. `phantom regions`
still `[(0, 0)]` means a left anchor holds under typing; anything else means an insertion
pushes it and the end-anchored design stands. The checks are `docs/VERIFY.md` §4, *Phantoms in the prompt*.

Fixed while in there: this probe had the same stacking bug the width one did — a fresh
`PhantomSet` with an existing key does not erase the previous one's phantoms. One set per
widget now, kept and reused.

Only the chips half of §04 is settled by these measurements. The note editor is not, and
nothing in this file should read as though it were.

### The rule the right-click menu is built on  *(named 2026-08-29)*

*"it is a 'Context' menu, not the command palette."*

His words, and they settle a question that had been answered case by case
all day. The two surfaces are not two places to put the same list:

* **The command palette is searched BY NAME.** The reader already knows
  what they want and is looking for the word. A name that is not there
  reads as a package that cannot do the thing — so the palette lists
  everything the package can do, whether or not it applies right now, and
  an entry that cannot act says why when it is run.
* **The right-click menu is READ IN PLACE.** Nobody searches it; they open
  it over a spot on a page and read what is offered about that spot. So it
  shows only what applies HERE, and every entry that cannot act is a line
  of noise over the document — and worse, a claim about the page that is
  not true.

Everything the menu does follows from that, and the exceptions are visible
because the rule is stated:

| entry | shown when | because |
| --- | --- | --- |
| Highlight, Copy ▸ Word/Line/Sentence/Paragraph, Open the source | there is TEXT here | they act on words |
| Copy ▸ Image | a picture is here (with or without text in front) | it acts on that picture; text in front of it does not hide it, his decision of 2026-11-10 |
| Back, Forward | that stack has somewhere to go | each is about this tab's history |
| Remove this highlight | an annotation is here | it acts on that annotation |
| Add a note here | a page is here | a sticky note goes on bare paper ON PURPOSE |
| Copy ▸ All text on this page | always | a submenu's parent carries no command and cannot hide itself, so Copy needs one child that is always right |

The last two are the interesting ones. Both look like the rule being
broken and are the rule being applied: what "applies here" means for a
sticky note is a place rather than a word, and the always-on Copy child
exists because of a measured Sublime limitation rather than a preference.

### Back and Forward reach the right-click menu — 2026-08-29

*"at this page count, the Back feature is really worth it"* — at 782 pages,
after an outline jump into a document nobody can scroll back through. It
existed and was keyboard-only (`alt+left` / `alt+right`).

**The two surfaces want opposite things**, which is the whole design here.
The command palette lists both always: a reader searching by name reads a
missing name as a package that cannot do it. The right-click menu shows
each only when ITS OWN stack has somewhere to go: nobody searches a menu,
they read it, so an entry that cannot act is a line of noise over the page.
An `in_menu` argument is what tells the two apart.

Each gates on its own stack, and that is not a detail: the palette had
exactly this bug. `is_visible`'s base signature took no `forward`, so
Sublime called it without one and "PdfPane: Forward" was shown or hidden
according to the BACK stack — and going back empties that stack, so the
entry vanished from the palette in the same keystroke that filled the
forward one. Every parameter a caller can pass has to be in every one of
these signatures, `run` included.

**And the probe that checked it made another probe flaky.** Sitting in the
middle of `nav_probe`, the block kept a viewer registered and alive long
enough for its poll to write its page into the remembered place before the
next viewer read it, and "a reopened document lands where it was left"
failed one run in four on unchanged code. Six clean runs without the block
identified it; it lives at the end of the file now, where nothing follows.

**The rest of that flake was the product's (2026-11-21, branch `navfix`).** The arm still landed on page 9 after the block moved
and after afe30bd closed the earlier Viewer first: 1 run in 3 alone on 7ce192e, 1 in 5 on 6981c91, once in a full
run, and 4 in 40 alone in a fresh clone of 7ce192e. A trace of
every place-store write showed the closed Viewer itself writing its page 9 ~45 ms after `close()`: close bumps
`generation` first and sets `_stopped` last, a render worker woke in between and took a batch under the NEW
generation, and `deliver` -- which asked only the generation -- passed it; its `update_status` -> `remember_place`
put the closed tab's page into the store over the 7 written after. The fake's closed view answering `is_valid()` is
not the cause: 4213's closed view does too (pdfpane.py `on_close`). Fixed: `deliver` drops a delivery for a closed
Viewer (C4), close()'s comment corrected; nav_probe's "a delivery to a closed Viewer writes no place and no status"
hands one to `deliver` directly (red with the guard removed); 0/60 runs fail with it. Class 3 in the editor: the
late write carries the closed tab's own page, which its close already stored, and a live tab of the SAME document
re-stamps on its next poll. The text worker had the same window (the review's F1): `_run_text` takes a job under the
`doc_gen` close() has bumped, and `deliver_text` asked only `doc_gen` -- a find walk's hits landing after the close
scrolled the view and rewrote `pdfpane_find`, an index error said "could not index the text" on it; `deliver_text`
asks `_closed` too, nav_probe's "a text delivery to a closed Viewer moves nothing and says nothing" (red on the
revert). Found with it:
`remember_page`'s early return was inverted against its comment -- the same page at the front re-inserted and
dirtied the store on every status tick, and the same page behind another document's never moved to the front, so
PLACES_MAX evicted by a stale order. `==` now; two nav_probe rows (red on the revert).

### Copy: sentence and paragraph — built 2026-08-29

The last two units of the Copy submenu, and the two that need text a PDF
does not store. A PDF has rows; it has no sentences and no paragraphs.

**Where a paragraph comes from.** mutool's stext BLOCK, which both parsers
were already careful to keep intact for reasons that have nothing to do with
copying — the JSON one because merging rows across blocks fixed one search
and broke twenty-two, the XML one because joining across a block would match
text the JSON index can never propose. Both walked the boundary and threw it
away; `Page.blocks` keeps it, as index ranges into `lines`. A block is not
always a reader's paragraph (a heading is usually its own, a column can be
one whole block) but it is a real structure in the file rather than a guess
made from whitespace.

**Rejoining rows.** `join_rows` returns the text and where each row starts
in it. A row ending in a hyphen runs into the next with NO space, and the
hyphen itself goes only when the next row starts in lower case — the
typesetter put it there. In German that is close to exact both ways:
`Zusammen-/setzung` rejoins as one word, `E-/Mail` keeps its hyphen because
`Mail` is a noun and capitalised. The suite caught the first version giving
`E- Mail`.

**Sentences are a heuristic and the tests say which one.** A terminator ends
a sentence when the next word starts with a CAPITAL, and not when the
terminator follows a digit (`3. Kapitel`, a numbered list), a single letter
(`F. Sill`, and half of `z. B.`), or one of fifteen abbreviations. Requiring
a capital costs the rare sentence opening with a numeral and saves every
`Abb. 3` and `S. 12` in a German thesis. The abbreviation list is short on
purpose: a longer one is a bigger thing to be wrong about, and a missed
boundary gives one sentence too many, never a wrong one.

**A press becomes an offset.** `_nearest_index` gives the row, `_char_index`
the character within it, `join_rows`'s offsets the position in the block —
so the sentence containing the press is a span of the joined string, and it
comes back whole across rows. Without glyph boxes the press resolves to the
start of its row, the same degradation `word_at` already has.

**A block with no terminator at all** gives the whole block, so Sentence
degrades to Paragraph there. Measured on the fixture pages, every such block
is a heading (`1 Alpha`), a page number (`1`) or a short clause ending in a
colon — and the whole block is the right answer for all of them. The shape
that would break it is on the same page: block 4 of `inherited-box.pdf` is
**30 rows of bullets in one block**. It has full stops, so a press finds one
bullet; an unpunctuated list of that size would hand over all thirty under a
menu entry saying "Sentence".

Left as it is, deliberately, 2026-08-29. Two refinements were weighed and
both rejected for now: treating a bullet marker as a boundary (a guess at a
problem nobody has hit), and falling back to the ROW when a block has no
terminator (bounds the worst case, but makes the common cases wrong — a
two-row heading would come back as half a heading). `VERIFY.md` asks for the
list-without-full-stops case against a real thesis; that evidence is worth
more than either guess. **It came on 2026-09-11, and it bites** — see *The VERIFY
round of 2026-09-11* near the top of this file.

**A sentence that continues into the NEXT block is cut at the block edge.**
`join_rows` never reaches across, deliberately: the block boundary is the
one structure in the file worth trusting, and it is the thing both parsers
already go out of their way to preserve.

**The entries hide off the text now**, which they did not at first: the
gate asked whether a PAGE was under the pointer, so all four showed over a
margin. Reported the same day — *"I thought it is dynamic"*.

`text_near` answers it from `line_boxes`, the packed row geometry the index
already builds. That cache used to be kept only when inverse search could
run, because inverse search was the only thing that asked; it is kept for
every document now. The cost is what made that affordable — an `array('f')`
is 19 bytes a span against 186 for tuples, about a tenth of what the probe
strings already cost. And the alternative was worse than the bug: a cache
that exists only on a LaTeX build would give one menu on his thesis and
another on every other PDF, which is exactly the trap `copy_unit_at`'s
docstring named when it declined to use this cache at all.

Three answers, not two. `None` means the page is not indexed yet, and the
entry is then SHOWN — the index builds in the background, and hiding the
entries on a freshly opened document to restore them a second later looks
broken in the way an empty menu does.

**And Highlight has the same condition**, which he said before I did.
`PdfPaneBase.text_under` is the one gate now, and highlight and the four
Copy text units all ask it. The comment it replaces recorded the belief
that made the bug: *"Whether there is a WORD cannot be known here — it
needs the page's character boxes, which is a subprocess, and a menu must
open now."* True when written; false once the row geometry was kept for
every document, and nothing went back to check.

`pdf_pane_source_here` asks it too, added the same day: the entry says
"this line" and the refusal behind it says *"no text there — inverse
search needs a line"*, so over blank paper it was promising something its
own error message knew it could not do. The gate uses `span_at` through
`text_near`, which is the same snap `inverse_search_at` applies to the
press — so the entry appears exactly where a press would find a line, gaps
between rows included.

`pdf_pane_note_here` deliberately does NOT ask it: a sticky note goes on
bare paper on purpose, so a page under the pointer is the right condition
there. Six entries, one gate, one exception — and being one gate is what
makes that exception visible instead of accidental.

**And every document indexes on open now**, which is what the gate turned
out to need. The first version read `line_boxes`, which had just been made
universal — but nothing ever FILLED them on an ordinary PDF: `start_index`
ran only for a document with synctex data, or lazily on a first search. So
`text_near` answered None everywhere and the gate never fired. Reported the
same day: *"what means blank paper? No word nearby? Then it does not work"*.

That is the same trap twice in one day from opposite sides — a cache kept
only for some documents, then a cache filled only for some documents — and
both produced a menu that behaved one way on his thesis and another
everywhere else. Indexing everything removes the class, not just the case.

Measured before choosing it: 21 pages cost mutool 134 ms and the parse
62 ms; 338 pages cost 2.1 s and 1.1 s, with 516 KB of boxes. It runs on the
text worker in chunks of 64 pages, so the pages being read gate correctly
long before the sweep finishes — and the first search no longer pays for
the index, because it is already there.

**Checked afterwards on a 782-page document**, with the call disabled and
then enabled: *"Speed feels same because the initial load takes some
seconds in both cases."* The index disappears into a load that was already
seconds long. If a bigger one ever stutters, the fallback is to sweep
outward from the viewport rather than front to back.

One more distinction the first version got wrong: an EMPTY box array is a
page that was indexed and has no text — a scan, a full-page figure — and
`if not boxes` read it as "not indexed yet" and showed every entry. That is
the one case where the answer is most certainly no.

**And the menu is tied to the code now.** `UNITS` and the Copy submenu are
edited in two files and nothing paired them: a unit with no entry is a
feature nobody can reach, an entry naming a renamed unit is a menu item that
does nothing. Both were one hand-edit away while this was being written, so
`test_wiring` asserts the two sets are equal in both directions.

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
the command hooks** (on 4213 the menu's Print does, 2026-10-15). `command: save {"async": true}` was logged and the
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
the Viewer *before* returning, so the `mtime > self.mtime` check [since 2026-10-19 `!=`: poll reloads on any change] at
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
(measured for File > Save; on 4213 the menu's Print does, 2026-10-15). `ctrl+z` does.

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
- **Build floor `>=4213`** (raised from 4107, his decision 2026-10-26): the
  reload's captions need `set_name` to keep `file_name()`, which 4213 does
  and 4200 does not (measured). M3 needs 4085 for `inline-block`/
  `text-align`, and every measured fact covers ST4 only.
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
  "releases": [{"sublime_text": ">=4213", "tags": true}]}`. A missing
  `sublime_text` key defaults to `*`, which would load the package into ST3's
  3.3 host where `subprocess.run` does not exist. The `plugin_loaded()`
  version guard is already in place as belt and braces.
