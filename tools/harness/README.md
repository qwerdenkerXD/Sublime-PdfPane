# Driving the viewer without Sublime

`core/viewer.py` and `core/pdfpane.py` import `sublime` (through
`core/host.py`), so the headless suite in `tests/` deliberately never touches
them — `tests/run.py` asserts that `sublime` is *not* in `sys.modules`, which
is what keeps `renderer.py`, `layout.py`, `pdftext.py` and `overlay.py`
honest.

That leaves the scheduler, the search state machine's interaction with the
viewer, the html memo and the threading unexercised. Two real bugs shipped
into that gap and neither was visible to 216 passing tests or to careful
reading:

- search worked exactly once per tab, because the index lived only inside a
  `SearchSession` that each new query threw away;
- starting *or clearing* a search during the link pass discarded every
  hotspot for the life of the tab, because the links job was stamped with
  `search_gen`.

Both were found by *running* the code with `sublime` stubbed. This directory
is that stub, so the next one is cheaper to find.

## Use

```sh
D=$(mktemp -d)
ln -s "$PWD" "$D/PdfPane"                 # the package must be importable by name
cp tools/harness/*.py "$D/"
cd "$D" && python3 your_probe.py
```

`PdfPane` is a symlink because the package uses relative imports (`from .
import overlay`), so it has to be imported as a package — and the directory
name has to be a valid identifier, which `sublime-pdfpane` is not.

## What the stub gives you

`sublime.set_timeout` and `set_timeout_async` **queue** their callbacks
instead of running them; `sublime.drain()` runs the queue. That is the whole
point: deliveries are marshalled to the UI thread with `set_timeout`, so
draining by hand is what lets a probe control the interleaving and see a race
deterministically rather than hoping for one.

A probe looks like this:

```python
import sublime
import PdfPane.core.viewer as V
from PdfPane.core.layout import Layout

v = V.Viewer(FakeView(), "/tmp/x.pdf", FakeBackend())
v.layout = Layout([Box() for _ in range(20)], chrome=24.0)
v.layout.set_width(600)

v.start_search("beta")
for _ in range(40):                       # let the worker run, then deliver
    with v.text_cond:
        v._text_wake = True
        v.text_cond.notify()
    time.sleep(0.01)
    sublime.drain()

print(v.search.cursor, v.view._status.get("pdfpane_find"))
```

You supply `FakeView`, `FakeBackend` and `Box`; only those three and
`sublime` are fakes, and every `Viewer` method under test is the shipped one.
Make the fake backend block on an `threading.Event` when you want to hold a
job in flight — that is how the links race above was reproduced.

## The probes here

- `example_probe.py` — a search, with the backend faked. Caught "search
  works exactly once per tab".
- `synctex_probe.py` — the whole of M4 with the backend, the PDF and the
  `synctex` binary all real. Also forces the WSL branch, including a
  document built under `/home` whose recorded paths Windows cannot open.
- `phantom_probe.py` — what `apply_phantoms()` costs at 338, 782 and 1000
  pages, against Sublime's **own** `PhantomSet.update()` copied out of
  `Lib/python33/sublime.py` -- the harness stub's `PhantomSet` since
  2026-11-23 (it was a one-line no-op, which hid the diff, the interesting
  half of that question). Answers "does the diff already make this cheap": yes for the redraw,
  no for the O(pages) paid to reach it. Also holds the page titles: two
  phantoms per page, the title inline and first, re-titled when the outline
  arrives, the line height changes or a title runs past its page.
- `suffix_probe.py` — **the find panel's host line** (step 2 of the native
  find plan): a space and a folded suffix put on one page line, replaced,
  moved and taken away. The fold must equal the suffix after every splice,
  no fold may start at a phantom's point, the cached points are shifted
  rather than rebuilt and still equal a fresh `text_point` list, a keystroke
  pushes nothing, and Edit ▸ Undo from the menu is repaired with the host
  reset -- a same-length splice undone included, and a keystroke that
  comes before the repair. Also times a keystroke at 782 pages.
- `scheme_probe.py` — **the colour scheme a PDF tab wears** (step 4 of the
  native find plan): the file written where `packages_path()` says -- a
  path with a space, away from the harness -- and nowhere else, as a
  `.hidden-color-scheme` the scheme picker does not list; a window's first
  reading acted on at once, any later change only when a second reading a
  settle timer later agrees, so hovering thirty schemes in the picker
  leaves no file; never applied before `find_resources` lists it, and one
  poll per file; nothing opened, written or set while the reader's colours
  stand still; a switch noticed through the hidden panels although the
  tab's own `style()` reports ours; with views whose `style()` answers the
  old scheme once after a set (refuted on 4213, kept to show the cost), the
  pages still follow the scheme just applied, `"auto"` still reads right
  and no stale file is set; an OS switch through the real activation; two
  windows with two schemes; a tab still loading; a restored tab; a console
  line said once; and no file ever deleted. The stub lists a file under
  `User/` only when the probe calls `sublime.index_resources()`, the scan
  catching up (about 470 ms in the editor): a stub that listed it at once
  would let a scheme applied too early pass.
- `scheme_follow_probe.py` — **box 25: a PDF tab wears its own window's
  scheme.** A project's scheme through the three project hooks and the
  move hook; the Preferences hook that reads nothing inside the set;
  Select Color Scheme's hovers, Enter and Esc through a model of
  `Default/ui.py`'s picker line by line, in a project window (the PDF tab
  does not preview) and without one (Enter and Esc wear the right scheme
  at once, the pages never take a paper from a hovered or foreign scheme);
  a scheme someone else puts on a tab put back, at once or a timer later,
  and a plugin that fights for it bounded; and a file PdfPane gives up on.
  About 130 checks, each under four models (whether a Preferences set
  fires every PDF tab's own callback, measured yes, and whether a
  same-value set fires the hook, unmeasured), with a real clock, the tab
  activated when the palette closes, a listing that lags and a 300-history
  fuzz. Each label starts with its id in the box-25 design, which names
  the revert it must fail under.
- `scheme_fixture.py` is not a probe: it is the fake Sublime both scheme
  probes drive. Views resolve their scheme as Sublime does, the
  Preferences hook runs inside the set with every inheriting view still on
  the old scheme, a view's own callbacks fire inside its set, and an output
  panel does not inherit the project -- each as measured on 4213.
- `findui_probe.py` — **Sublime's find panel over a PDF** (step 5 of the
  native find plan), and the prompt that is its fallback. A fake Sublime
  lands on the decoys where the probe rounds measured it landing, with the
  stand-in the decoder's tests use; the checks are that a key and a
  landing make the same calls and leave the same end state for every verb,
  that the landing's frame neither scrolls nor searches, that the view is
  put back after every event, that typing coalesces, that escape and F3
  behave as planned, that a tab losing the target loses its decoys, and
  that Sublime's regex engine, not Python's, has the last word on a
  witness. The checks that depend on when Sublime reports a selection
  change run twice: with the event during the call that caused it, and on
  the next tick. Views and windows reach the code as fresh handles, equal
  by id and never the same object (`sublime.Fresh`), as Sublime hands them
  out: code comparing them with `is` fails here as in the editor. Where the
  fake is unreal is in the probe's docstring. Its step 6 section holds the
  edge cases: each of the two fallback signals sends a tab to the prompt
  in every delivery mode, and nothing the harness knows to be benign does
  (strays, calibration, clones, two windows, a reload); what a tab on the
  prompt then does, and the palette entry that brings the panel back;
  below build 4149 and a vim mode; a landing in the current set, which a
  press says "In selection" on and typing never does (the fake's one find
  start follows rule S, so its typing lands in the prev set, as the dev
  rig measured on the suffix laid by insert-then-erase, le-rig8; the rows
  of a keystroke's landing in the current set plant the park start the old
  in-place replace carried there, as the rig saw on 2026-11-13); F-OPT's
  rows, the panel's toggles read after typing, by key and by click; the
  replace panel, find_under and friends, the fold commands, copy and cut;
  Edit > Undo from the menu repaired and the decoys laid again, clones in
  one window and in two; and a restored suffix, folded or not. And the
  review of step 6's false fallbacks: the reader's wheel, a zoom, a
  refit or a reload during a restore after every kind of event, a Find
  click before the first keystroke landed, the first letter after a
  find of Sublime's own, and ctrl+i in the field -- none of
  them may send a tab to the prompt. And what PdfPane: Status says about
  it (step 7): the prompt and its reason for a tab a signal sent there,
  each tab's own evidence, two tabs included, the build, and a vim mode. And
  its second review's: a second letter searched from
  the park after a first that did not land IS the signal; a reversed panel
  arms nothing; Find All in the typing window counts; Sublime re-showing
  the selection on the step's new page, or keeping its own x, is the
  signal, the reader's sideways scroll is not; our own zoom ends where it
  put the view; find_resources is asked on activation only; escape
  disarms rule 1.
- `buffer_view.py` is not a probe: it is the view those checks need, with a
  real buffer whose `replace` moves phantoms, folds and the selection the
  way the editor was measured moving them, and its named points (FakeFind's
  find start) by rule S's map, inferred from the dev rig's landings, a
  point at an insertion point pushed past the new text (le-rig8 S0-D6),
  and clones of
  it (`clone()`: two views on one buffer, as File ▸ New View into File
  makes), with folds kept by the buffer or, in a second mode, by each view (a fold that
  keeps its start through a replace would let a missing refold pass), a
  `find` through `tests/find_stand_in.py`. Its phantoms are its Buffer's:
  the harness's one fake of the view's side of phantoms
  (`sublime.ViewPhantoms`, below), timed as the fake's and taken off every
  timing, so the numbers stay the viewer's own.
- **Phantoms in the harness** (`sublime.py`, 2026-11-23): `Phantom` (its `id`
  None until added) and `PhantomSet` are Sublime's own; `ViewPhantoms` is
  the view's side, shared by every probe's view: `add_phantom`,
  `query_phantoms` (an unknown id answers (-1, -1)), `erase_phantom_by_id`
  and a buffer-wide `erase_phantoms(key)`, all on the BUFFER's store (found
  by `buffer_id()`, as `viewer._buffer_key` finds a buffer), as measured
  (rig "Phantoms across views"). `sublime.API` counts the calls (queries per
  id), `QUERIES` each query's id count, and `PUSHES` classifies every
  Viewer push: a trusted push (apply_phantoms' trusted path: no PhantomSet
  update, one query of one id) or a full one. A probe that pushed prints
  `harness: pushes trusted N, full M, none K` at exit.
- `trusted_probe.py` — **apply_phantoms' trusted path, the bulk, close by
  the key and the activation that keeps the memo** (rows ap1-ap3, ap5-ap9,
  ap6b-ap6e, ap8b, ap11, ap12): one changed page costs the canary's one
  query, one add and one erase; a drop or a collapse behind the Viewer is
  repaired; every page changed is one erase by key; close is one erase
  through a view still open; restyle keeps the memo unless what it bakes
  moved; a memo audit after every writer; and a differential against
  43c4175's four functions -- what a page shows is master's. Rows ap0
  (phantom_probe, suffix_probe) and ap4 (suffix_probe) beside it.
- `sheet_probe.py` — **C6: a page's bands come with its picture** (rows
  c6-1..c6-7, c6-9; c6-8 is test_wiring's
  `TestTheSheetIsAMemoInput`): the placeholder carries only the flash and
  the pending marks, every other band and anchor
  comes with the raster, the stretched raster or the failed sheet; they
  arrive in the raster's own push and go with an eviction; a zoom keeps
  them on the stretched pages, also with the reads gate closed (through
  `_enter` and `_pause`, never a bare `reads_open`); a memo audit after
  every sheet writer; the links push redraws only resident pages; the find
  line's cap note; Status's census line through `status.synctex_lines`.
- `bands_probe.py` — **the marks' bands follow the paper each page landed
  on** (rows bands-0..bands-6): through the real render worker and
  `deliver()` on the real MuPDF, every `page_appearance` value on Breakers
  and Mariana, the paper read from each delivered raster's pixels: each
  page's bands are that paper's palette, within 10 % of its promise
  (CIEDE2000) on a near-grey paper; the placeholder and the failed sheet
  take their own colour's; a stretched raster keeps its render's; a page
  landed again (an appearance change, a zoom, a reload) takes its new
  paper's; an unreadable PNG takes its render's assumed paper (bands-5, 6).
- `pages_fixture.py` is not a probe: the page fixture trusted_probe and
  sheet_probe share (`make`, `raster`, `Calls`, the search `Session`,
  `hits_on`, `memo_stale`).
- `interop.py` is not a probe: WSL's interop outage told from a failure
  (`down`, `carries`). A mutool.exe 1.28.5 arm of savenet_probe or
  bands_probe whose error carries interop's signature prints NOT RUN
  (interop down) and RESULT lists it; any other error stays a FAIL, which
  each probe's `[instrument]` control proves.
- `status_probe.py` — how many of `poll()`'s eight-a-second status-bar and
  settings writes say anything new. 240 polls, 12. And that a
  `sublime.status_message` patched after the product's import is the one it
  calls: `core/host.py` binds late (SUB+ G-7), so every probe's patch of the
  stub reaches the code. And that `page_appearance: "auto"` follows a
  scheme change and drops the rasters drawn in the old look.
- `report_probe.py` — **PdfPane: Status and PdfPane: Report a bug**
  (status-report rev 3.1, rows P-1..P-7): the snapshot from memory, each
  line its writer's (every place's tools, the network shares' block, the
  tabs' own bar values, SyncTeX for the file in front); the place's synctex
  setting in every remedy; both commands refuse over an input panel; Escape's
  context; the Report's sections, version line on hostile installs, OS by
  build, display lines, size line, and its scratch tab turned normal at the
  first edit; and no thread, timer, probe, lookup or document file touched.
- `hits_probe.py` — what a highlight band costs in phantom html at real
  densities (where `MAX_HIT_BANDS` comes from), and what one unreadable page
  costs the seven batched with it. Its section 6 holds parse-stall round 2's
  T7 (`Viewer._read_hits` reaches `pdftext.courtesy` once per page and once
  per hit) and T8 (one `viewer._tick` run on a thread adds that thread's id
  to `pdftext._DEFER_TO`).
- `close_probe.py` — that `close()` is final. `_ensure_text_worker()` cannot
  tell "the thread died" from "close() stopped it", and used to start
  another one on a tab that was gone. Also the exit sweep's E2 (both workers
  stopped at `_lists_closing` and at `save_places`, an index asked there
  spawns nothing) and E3 (a closed Viewer's queued answer neither lands nor
  asks again; `dropped` still runs). And R-READ-END (perf2): C9-C11d, each
  reading path's tool (geometry, render, index, links, annotations, outline)
  a real sleeper that close() ends with no wait; C12, a read after close()
  starts nothing; C13, a writer in flight at close() runs on.
- `close_memory_probe.py` — what a closed Viewer still holds before any
  collection (perf2, item 2): a generated 320-page PDF of text and links,
  read whole with the real mutool, then closed with the collector off.
  M1, every big store an empty dict; M2, traced memory back near the
  baseline at the close.
- `twin_probe.py` — one document open in two windows, which used to mean two
  Viewers, two render workers and two text indexes over one file.
- `stale_probe.py` — **rule R: is the SyncTeX data this build's?** The
  judge's matrix (F1-F5, S1-S3, C1) as folders of real TeX Live 2023 builds
  (`tests/fixtures/stale`, mixed and stamped per row), each read through
  forward search, inverse search, Find All's note and link scope, and the
  SyncTeX check; a Find All list across a plugin reload; the build's facts
  kept across our own saves and a rebuild's half-written log. It uses no
  API the rule added, so it runs on master too and shows where the old
  clock rule lied (PLAN "Rule R").
- `windows_probe.py` — **what PdfPane would run on Windows**: `os.path`
  becomes `ntpath`, the tool becomes a wsl-mode ToolSpec, and `run_synctex`
  records the argv instead of running it, so the exact command line is
  printed and checked. It exists because `os.path.normpath` applied to an
  already-translated `/mnt/c/...` path is a no-op on Linux and mangles it on
  Windows — which shipped, and looked exactly like "the feature does
  nothing".

- `save_probe.py` — **the one thing here that can destroy a file.** A PdfPane
  tab reports the PDF as its file name, so Sublime will write the buffer —
  one line per page — to it. Holds both layers to their contracts: the
  refusal that rewrites `save`, and the `on_pre_save`/`on_post_save` net that
  every route runs through whatever started it. It exists because the two
  disagreed about what a PdfPane tab *is*: the refusal asked for the runtime
  Viewer, a plugin reload empties that dict, and for the seconds after an
  upgrade — exactly when a session is being restored and a Save All is
  likeliest — a save walked straight past it. Its section 5 was master's
  interim patch for the Split View clone a closed tab leaves (measured
  2026-10-25: its save wrote the page lines over the PDF); on this branch
  the build's 15g replaces that path, and its arms run in
  `savenet_probe.py`, rows 216-219.

- `click_probe.py` — **a press on a page, told where it landed.** Drives
  `pdf_pane_page_click` with synthetic event dicts and follows the whole
  chain: window coordinates → layout → page → stext points → a span, a link
  or nothing. It is the first piece of M8, whose point is that identity now
  comes from the coordinates rather than from which of 76–103 anchors was
  hit — so what this holds to contract is the arithmetic and the three
  rules that replace emission order: a press in the gap between two spans
  still finds a line, a press on blank paper finds nothing and says so, and
  a press focuses the pane whatever else it does.

- `annot_probe.py` — **the annotations a file already has.** M8 phase 2:
  the whole-document pass off the text worker, the hit area and tooltip an
  annotation with a comment gets, the press that opens its text, and the
  backend that declines. It builds its own three-line highlight, because no
  shipped fixture has a text-markup annotation and that is the kind with one
  rectangle per line — but the `/Text` note it also reads is real, and was
  sitting in `inherited-box.pdf` unnoticed the whole time.

- `write_probe.py` — **making an annotation, and the save that commits it.**
  M8 phase 3, and the first thing this package writes into a reader's file,
  so most of what it checks is that nothing is written: a mark is pending
  until a save, the tab goes modified, the save guard stands aside *only*
  while there is something to write, the write is incremental with the
  original bytes intact at the head, a failed write keeps the marks, and a
  plugin reload does not lose them. And print's half of it: the marks
  written into a print's copy through `write_pending` leave the tab's file,
  buffer, pending list and every annotation's text alone, and a note
  edited, printed and then saved lands in the file.

- `print_probe.py` — **Print.** PdfPane's `html_print` and what it hands
  on to: a recording stub registered as Default's `html_print` in
  `sublime_plugin.text_command_classes` (which the stub module keeps for
  this), views with 4213's shapes (a widget's `sheet_id()` is 0 and its
  `sheet()` truthy, an output panel known by `element()` alone), and every
  route: ordinary tabs and panels delegated with their own view and
  arguments, a fault sweep that makes every stub function and every
  callee before the hand-over raise in turn, the delegate order, a reload
  that has nothing to hand on to, clones, the find family's fields, input
  panels, every reader state. Then the job with a fake backend and a
  recording browser: the URL before the first page, a browser that does
  not open, the progress line, cancel off the UI thread and between two
  processes, the final-state rule, ENOSPC, the free-space and permission
  refusals, the range prompt, the memory budget. Which finished folders a
  new print, an unload and a load remove (the newest done one stays until
  the next load), what a failed write says, and the WSL-side folder a
  wsl.exe MuPDF puts its PNMs in, with every way it is removed. And once
  with the real mutool: unsaved marks print as saved. EOF-P1 (EOF, the
  review's F1): a pdfunite output and a cut file print on the verdict's
  boxes. C-L8, real mutool, every PDF the job unlinks kept and the copy
  the pages were drawn from read: EOF-P3 a pdfunite merge of hyperref PDFs
  (links without /F) prints in place and through a stand-in wsl.exe (the
  chain on WSL's /tmp), with and without a mark -- its copy written whole,
  every link hidden, the mark in it, the tab's file byte-identical, no
  copy left; EOF-P2 a repaired file with a mark prints WITH it; EOF-P6
  unrepaired files that need the bake keep the append (the copy drawn is
  source.pdf with the tab's bytes at its head, no other PDF made).
  Reverts: the fallback removed (EOF-P3/P2 red); always on (EOF-P6 red).
  EOF-P7: a stand-in mutool that writes CRLF, as a Windows mutool.exe
  does, natively -- a clean and a repaired file print, their links hidden
  (revert: `_decode` without its "\r\n" -> "\n", both red).

- `print_instances_probe.py` — **two Sublimes, one temp folder.** Two
  real processes on `print_fixture.py` (the fakes `print_probe.py` runs
  on, not a probe itself): B's sweeps never take live A's running or
  finished prints, B's own print survives a sweep that read `running` too
  early, and once A is SIGKILLed B's next sweep takes all of A's.

- `exit_probe.py` — **Sublime's exit** (exit cleanup, 2026-11-22). At a
  normal exit neither `plugin_unloaded` nor atexit runs; with `hot_exit`
  'always' only the listeners' `on_exit` runs, with it false every view's
  `on_pre_close` and `on_close` run first; `on_exit` runs after the API is
  shut down. Each row in a child process of its own, on `print_fixture.py`,
  with a recorder over the harness `sublime` module and every class of
  the fakes that raises on the main thread: the scratch folder and the
  print instance lock go, a running print is ended (its tool killed,
  its page told what was claimed, under one state lock), a raising
  step leaves the next to run, twice and after an unload is harmless,
  and through Sublime's own dispatch (read from
  `PDFPANE_SUBLIME_PLUGIN`, SKIPPED without it) the next package's
  `on_exit` still runs. The start gate (E1, X9-X9c, on
  `tests/windows_fakes.py`'s Windows stand-ins): a wsl.exe start parked
  between its suspended Popen and its resume is resumed before `on_exit`
  returns, a later one is refused with nothing made or printed, and a
  refused password probe ends silently. R-READ-END (X10a, X10b, perf2): a
  Viewer's reader in flight is killed by `on_exit` with no wait and none
  starts after; a writer (an in-place save's run) runs on.

- `render_fail_probe.py` — **why a page did not come back.** Through the
  real render worker and `deliver()`: verify.pdf's page 69 with the real
  mutool prints `could not render page 69: too many separations` in the
  console while the status bar keeps its old line; the tint script's own
  error reaches it on the dark-mode path too; stub backends cover a
  timeout, a batch with mixed reasons, no reason at all (the line exactly
  as before), and the 6-page cap with a bounded line.

- `export_probe.py` — **Export page as PNG writes the document's own
  colours.** Through the real command, Viewer and MuPDF backend, on a tab
  in the invert and the scheme appearance, through the setting, and on both
  polarities of paper (verify.pdf's white page, slides.pdf's dark slide):
  the file written is byte for byte the plain render, and its corner the
  document's pixel. It passed the tab's inversion on until 2026-10-17,
  which turned verify.pdf's white corner black. And on an aes-128 copy of
  slides.pdf on a tab opened with its password: the export dropped the
  password until 2026-10-19 and failed on every encrypted document.

- `boot_probe.py` — **boot.py and core/ under Sublime 4213's real plugin
  loader** (SUB+). The loader is Sublime's code and never in this repo: the
  probe reads it from `PDFPANE_SUBLIME_PLUGIN` (the dev rig's 4213 copy of
  `Lib/python314/sublime_plugin.py`) and, without it, prints "SKIPPED (no
  PDFPANE_SUBLIME_PLUGIN)" and exits 0 -- which is how probes.sh runs it,
  so its rows count only in a run with the variable set. With it, every row
  runs on both unload orders (py314 pops the module first, py33 runs the
  hook first), each in a fresh folder over a copy of the tree, or
  `boot_probe.py ORDER ROW` runs one. A control row must fail as designed.
  Its `start` row holds what `loader_probe.py` checked before core/ existed
  (the save net's row 77): after the real loader, a locked document's
  `_open_failed` keeps the tab and asks for its password in place, through
  pdfpane's `prompt_password` found at the call and given THAT tab (K2).
  Its model of Sublime, as measured: a window has one input-panel view and
  one panel up in it, a new panel cancelling the old one (rigcheck-1017); a
  buffer named under a folder that is not there is not saved at all -- the
  Save As dialog, no hook (RC-S); a buffer always holds page lines, except
  where a row says `holds_its_text`, which keeps what PdfPane writes so
  that a Viewer can tell its own page lines (the read-back and poll rows).

- `reloads.py` -- the reload's routes for savenet_probe, through the
  harness `sublime_plugin`'s model of 4213's loader (`reload_plugin`,
  `unload_plugin`, `load_plugin`): `vouched()` (boot.py reloaded with its
  bytes unchanged), `off_on()`, `restart()` (a new plugin host), each in
  either unload order, and `install(ns)`, which puts the probe's patches on
  every new generation before its `plugin_loaded`.

- `w1_timing.py` — W1's own steps timed (step 14): `python3 w1_timing.py
  <repo> <exact new folder> [MB ...]`, through `wsl.exe`, one mark, three
  runs per size; the folder is made and removed by the script. Not a probe:
  probes.sh does not run it.

- `savenet_probe.py` — **the save net**, rows 1-219 of its design (stage 1,
  the kept tab and v3.14 with its review's rows, docs/PLAN.md), against the real pdfpane.py and
  viewer.py, real mutool writes and copies of verify.pdf in folders whose
  names have spaces. The Sublime around them is built from what the rig
  measured on 4213 and nothing kinder: the save hooks per view, the close,
  window-close, exit and Save All chains, a read-only buffer that refuses
  an edit, an identical replace that is no change, one input panel per
  window. What is not measured is a model option, and its row says so
  ("UNREAL option", "[model]"). A hookless close (Close Selected Tabs,
  15g) is `hookless_close`: as measured, the view gone from its window and
  its buffer, `is_valid()` False and its settings empty; `lingering`, the
  routes still being counted, guessed as R17's ctrl+w. A listener after
  PdfPane's is `OTHER`; `later_listener` plants in it RIG-1's measured one,
  which points the tab back at the PDF in its on_pre_save (row 247, the
  write-nothing warning). A mouse drag of a tab is `drag()`, as vhG and
  movecal measured it on 4215 and 4213: `on_pre_move` with the view
  listed; then no window lists it (`window()` None, `is_valid()` True, its
  buffer and settings unchanged) while `during` runs -- what Sublime runs
  inside the gap: the group's previously active view's activation, and in
  a tear-off the new window and its placeholder's pre_close/close; then
  the view listed in its target, its own `on_activated`, and
  `on_post_move` (none with `stale`, a model of a bracket that never
  ends). No `on_pre_close`, no `on_close`. Rows 1700-1702: a keyed tab
  with a clone dragged keeps its Viewer (1700 (a)-(e): R28, R45, a
  reorder, a kept tab, save_on_focus_lost), a dragged clone keeps its
  Place (1701), and the closes after a drag or a stale bracket still adopt
  (1702 (a)-(e)). `python3 savenet_probe.py 42 47` runs those rows only.

  Rows 9901/9902 (S1), 90029 (S7), 99202-99251 and 99232 are the repaired
  Save As's (docs/PLAN.md, *Save As of a repaired PDF writes a whole new
  file*): the whole write in place, through WSL's scratch (switch_world's
  fake wsl.exe runs it here, /tmp standing for WSL's) and the slow write,
  each label naming the revert that turns it red.

  Liveness is a window listing the view (15g), so every probe's fake view
  is open in a window: `sublime.made(view)` puts it in the fake editor's
  one window, and every fake window's `views()` takes `include_transient`.

  Rows 306-340 are the declined-reload rule's save-path rows (row 300 + N
  is the design's DN): on the model above, plus the world its 1.5 rests on
  as RJ16 pre, RJ16c and RJ16e measured it (M1-M8 in the probe): our
  dialogs deactivate the active view, Sublime's own focus-loss save nested
  in them with save_on_focus_lost on, Default's SaveOnFocusLost (verbatim)
  on a real async thread whose run_command('save') waits while the UI
  thread saves, so the real code reads real stacks; Sublime's boxes, S and
  U, deactivating the active view; closes, switches and builds.

  Rows 8804, 9901-9912, 9990 and 9991 are EOF's save side (docs/PLAN.md, "EOF";
  2026-11-25), on real mutool and the committed tests/fixtures/eof/: a file
  mutool had to repair (verify + 1 note with a stale startxref, 9901; a
  pdfunite output, 9902), in place and through W1 forced -- the load line
  the fact only, a mark through the real Highlight command accepted, ctrl+s
  and Save As each the short refusal with mutool's sentence on the console
  and "a copy of x.pdf", never the temp copy; a cut append under an open
  tab, WRITING then Reload's both-facts line and the refusal (9903); ctrl+s
  and Save As in WRITING over E1's LuaTeX leftovers, the "no eof" line with
  no Reload (9990, 9991); a real second ctrl+s in the stopped tier (9906);
  `_verdict`'s "opens" (9907); an unreadable moment at the save, "unread"
  (9908); the ask's answer -- a build began writing, the put-back of a claim
  without %%EOF, the file unreadable (9909 A-C); a lazily repaired file that
  saves (9910); Q-ACT on a cut file (9911); his_reload_landed on a cut file
  (9912); and the held "no eof" line once the build ends with a complete
  file, still the attempt's true finding (8804). Each check names its
  revert.

  Rows 1506-1507 are the class-1 triage's (A) and (B) (2026-11-25), on
  real mutool. 1506: one highlight saved on a page of commented highlights
  (`commented_highlights`), in place and through W1 (`REAL.w1_applies`
  forced, so the real `_W1_SH` runs through sh natively) -- 200 comments,
  60 with a collection planted in the walk (`gc_in_walk`), and a control of
  5: written once, booked, no save line (red until the walk held its page:
  mutool's SIGSEGV after SAVED). 1507: the tab's annotations read after a
  save, planted to time out and to exit 1 after page 1
  (`annots_read_planted`), and a control: the tab keeps its read, nothing
  hidden, no "do not fit", "could not read annotations" on the console
  (red until annotations() raised on a timeout or a non-zero exit). 1519 is
  its twin for the links read (triage 018 (c)), on inherited-box.pdf (links
  on 8 pages), the same plant on `_LINKS_JS`: the tab keeps its links,
  `links_state` "failed", "could not read links" and why on the console (red
  until links() raised the same way).

  Rows 1511-1518 are undo's line (docs/PLAN.md "undo's line"): the real
  ctrl+z and ctrl+y commands, the line each says, then a save with one
  more mark elsewhere, and what the file holds after it -- a removal
  taken back (RV9905; ctrl+z twice on a saved mark), an edit taken back
  and put back, the two refusals of a stale entry (row 198's world), the
  lines that were already true, and Remove's own sync line taken down by
  the ctrl+z (1511) or ctrl+y (1518) that undoes it, a newer line left up.

  Rows 1521-1535 are ctrl+z of an edited mark (docs/PLAN.md "ctrl+z of a
  mark PdfPane made and then edited"): a mark made this session, saved,
  its text edited by PdfPane and saved, then the real ctrl+z and a save
  with one more mark elsewhere -- "will be removed" and the save removes
  it, under default, keep and claim, read landed or not, in place, W1 and
  Save As (1521); several edits then z z z z y (1522); edit then Remove
  (1523); a failed save and an orphaned edit rebase nothing (1524);
  another program's change before or after ours stays refused (1525); one
  object on two pages and a panel on the serial (1526); an edit written
  and never read back, refused with "a save of that mark in X was never
  confirmed", and its neighbours (1527, the walk cut by `slow_save`); a
  write in the gap between SAVED and the re-open (1528); an object moved
  to another page (1529); a "cannot tell" save, Reload, then z z (1530);
  1527's and 1530's states across a plugin reload, through the real
  carry_out, attach and take_carry (1531); from the review: an edit made
  after Discard, never sent (1532), ctrl+y after a "cannot tell" take-back
  (1533), a "may be damaged" save whose cut append reads, Reload, z y z
  (1534); and the orphan of PdfPane's own earlier write (orphan-unsure):
  a "cannot tell" or "may be damaged" save whose append landed, Reload,
  a save without the Discard -- the resent edit's console line and the
  tab's line say PdfPane's own earlier save may have changed it, never
  "another program", also under "keep" and for an edit amended before the
  Reload; a mixed batch says each op's own cause on the console and none
  on the tab; an unsure edit whose note another program's file no longer
  has says "another program" (1535). Each docstring names the reverts
  that turn it red.

  Rows 1560-1562 are the note edit's raw write (docs/PLAN.md "The note
  edit: a raw write"), on generated fixtures (`foreign_pdf`, `noap_pdf`,
  `popup_pdf`) and a raw dictionary dump of every annotation (`DUMP_JS`):
  mutool 1.23.10 through the tab, and mutool.exe 1.28.5 through
  `write_pending` on the exe `PDFPANE_MUTOOL_WIN` names -- unset, each
  1.28.5 arm prints NOT RUN, never a PASS, and RESULT lists them, so the
  gate exports it and counts 0 NOT RUN lines (or only interop-down ones:
  `interop.py`). Another program's marks
  edited in one save write exactly rule 2's keys (an equality, by mode),
  their read rects stay, a FreeText is redrawn with its read rect kept,
  and a resend is orphaned "edited" under keep, "another" otherwise
  (1560); every removal and edit on a page of marks without /AP is
  matched before the first write, none orphaned (1561); the mark's own
  popup takes the copies it carries and loses its /RC, a plain popup
  stays as it was, and a popup F2 shares but F1 owns is untouched by
  F2's edit (1562). Each docstring names the
  reverts that turn it red.

  Rows 1540-1557 and 1580-1587 are the note panel's Enter (docs/PLAN.md
  "The note panel's Enter"): what counts as the same note (its kind,
  place and colour) and who changed it. Another program that edits the
  text, re-signs or re-dates the note, or hands its number to a twin:
  "changed or replaced by another program", theirs and his text in the
  console, nothing written (1540, 1541, 1556, 1581, 1583); one moved,
  recoloured or replaced by a different mark: "moved, recoloured or
  replaced" (1541, 1551, 1554; and 198, 203); deleted, renumbered or
  hidden: "removed or hidden". After PdfPane's own unconfirmed save -- "cannot tell", "may be
  damaged", or a read-back that missed the mark (R-B), on foreign marks
  and /UserUnit pages too -- the own line and a reopen, and the next save
  writes his text (1542, 1545, 1546, 1550, 1580), but only for a change
  PdfPane's own write could have made (1586), and a text only when it is
  the text that write sent (1587); the own flag is cleared by
  a later read that shows the note as the panel has it (1543, 1582, the
  heir's read numbers from one counter), by a confirmed rebase (1585),
  and a panel opened after such a read carries none (1584); a read begun
  before the save never clears it (1552). Another program's write in the
  gap between SAVED and the re-read, on an edit or an addition, is never
  taken as PdfPane's (1544, 1555), and ctrl+z of such an addition is
  refused, their note kept (1557). 1553 declares a reordered page's
  "removed or hidden". The reverts that turn each red, one per rule, are
  listed in that PLAN entry. Row 12081 is Enter right after PdfPane:
  Reload (R40 cause 2): in the reload and before its marks are read
  again, "has not finished loading" and the panel back; once read, the
  edit, or "removed or hidden" for a note another program removed. Its
  failure arms, and row 12083 (ctrl+z): with no read coming -- the
  annotations read or the Reload failed -- nothing is held, and the line
  is that state's own fact (rows 5, 6, 7 of the design below).
  Rows 12100-12118 are *Marks not known* (docs/PLAN.md;
  `~/.claude-scratch/pdfpane/triage-fix/unverified-design.md` rev 2.2): one
  arm per row of its table -- the reads closed with a read untaken (12100)
  or carried as `changed` (12101), a build writing and reads paused (12102),
  WRITING gone quiet (12103), paused over an unreadable file (12104), an
  older delivery (12105), a file turned into a password PDF (12106, item P:
  the remedy followed), the tool gone (12107, 12118 the act remedies), a new
  note before the landing (12108), ctrl+z before it (12109), the kept tabs
  (12110: not open, locked, missing, discovery pending; 12111 the tool
  gone, twice), the write-nothing warning (12112), an asleep tab (12113),
  the own save's read (12114), a Discard's undo (12115) and an action's
  reply after a failed reload (12116). ctrl+z is pressed through
  `is_enabled` (`press_undo`). reopen_tool_probe's U12 (a reopen onto
  Poppler) and U13r (no renderer) are its last two rows. Each names its
  one-line revert in its label. Rows 12120-12121 are the quiet ctrl+s
  (his decision 2026-12-09): the save run with {"quiet": True} (the
  argument pinned), no box, the line lasting, the dot kept; a healthy
  save saves; and each refusal a ctrl+s can meet (C-8, C-9, G4 held and
  at the T-child, N9, I1) leaves its lasting line.
  Rows 12122-12131 are the review of 2fcb643's: a kept tab's tool remedy
  ending in Reload (12122), a stuck tab (12123), an own-text remedy off
  ctrl+z (12124), R3a/R3b's outline halves (12125, 12126), item P after
  a later change (12127), ctrl+z in a clone of a kept tab (12128), C-9's
  name across a refresh (12129), known_gone_tool's WSL half (12130) and
  C-9's line never a Save As target's (12131).

  Rows 9201, 9203-9210, 9302-9304 and 9306 are which annotations are
  marks and the locks the file sets (docs/PLAN.md "Which annotations are
  marks"), on generated fixtures (`cells_pdf`, `flags_pdf`, `locks_pdf`,
  `thread_pdf`, `freetext_pdf`, `ATK_CASES`), a raw dictionary dump that
  includes hidden entries (`mark_dump`) and mutool draw's pixels per cell
  (`painted`, the instrument: it could see a hidden cell drawn); mutool
  1.23.10 through the tab, mutool.exe 1.28.5 where named (NOT RUN without
  `PDFPANE_MUTOOL_WIN`). The triage's hidden review state on Alice's note
  is never read, and her icon is hers (9201); the read and the flush's
  walk are exactly the marks, with layers and without (9203, 9306);
  another program's hide after an op orphans it "changed by another
  program", an unsure op too, the mark as they left it (9204), and
  refuses ctrl+z (9205); the read carries the locks (9206); the menu rows
  over a locked mark are greyed with the reason and refuse with the
  exact line (9207); a lock set after an op orphans it "it is locked in
  the file" (9208); a Locked note's edit keeps its author (9209); ctrl+z
  and ctrl+y refuse under a lock set since (9210); an emptied layered
  FreeText leaves the read with no false line, and its unsure retry
  hedges (9302); the panel's Enter after a hide or a lock says the true
  line, and going back to the base still wins (9303); his own hidden note
  is never blamed on PdfPane's own save (9304). Each docstring names the
  reverts that turn it red, and that PLAN entry lists them as measured.

- `reload_probe.py` — **a PDF replaced on disk reloads, whichever way its
  mtime moved.** Through the real `poll()`, reload and MuPDF backend, on a
  buffer that is the tab's: slides.pdf replaced by verify.pdf under an
  OLDER mtime (os.utime, as `cp -p`, `rsync -t`, unzip or Explorer's
  copy-and-replace leave it), then by a newer one, then half written and
  whole; an unchanged file and the file just reloaded are not reloaded
  again. poll() asked for a newer mtime until 2026-10-19 and kept the old
  document on every older copy.

- `shrink_probe.py` — **a reload to a shorter PDF says nothing about the
  pages it lost.** 8 pages (`mutool merge` of verify.pdf) copied over by 5,
  the reader on page 8, the read held until the poll has run during it:
  no "could not render" line, no render asked past the new end, the bar
  never "Page 8 / 5". The editor's order (the worker first at the reads
  edge) is forced; the natural order is run too. Controls: a batch in
  flight across the reload, and pages 65-69 whose last page mutool really
  refuses -- said, with its reason. Until 2026-11-24 the worker took the
  old layout's `wanted`, and the lost pages were said as failures.

- `budget_probe.py` — **the budget holds the prefetch** (S1; rows B1-B19
  of its spec). The real Viewer, worker, delivery, evict and push, a backend
  faking PNGs of S1's measured sizes (pgfmanual, scan500 at zoom 2 in a
  clone, slides), fixed ranges: at budget 0, 1, 2 and 3 MB, 64 and the
  default, no page is rendered once the tab has settled, the kept set fits
  in bytes, a raised budget, a jump and back, a raster drop, a zoom, capped
  hit bands, an en dash in the header and a save's raster drop against the
  worker each hold; B19 sweeps budgets at every boundary of a window across
  two views (its own process, ~130 s). Until 2026-11-25 a window page the
  budget could not hold was rendered, dropped and asked again at every
  delivery for the tab's life.

- `appearance_probe.py` — **the page appearance (hue design rev5.1)**: the
  five values on a light and a dark scheme, and a backend that only draws;
  the selector (five rows and Current, a preview at once with no timer,
  Escape, Enter written once, a list that loses the focus, the activation
  between Enter's confirm and run, tabs in sight keeping their pages up and
  the rest taking the choice at their activation, also with the settings
  callback run inside the set); the key-binding command with no memory (a
  value, a cycle, no argument original <-> scheme, bad arguments said on
  the bar); the bar's one line ("auto" judged on the tab in sight); a
  broken, a BOM and a non-UTF-8 User file; the old keys and an unknown
  value; "auto" following a scheme switch (the rows of the retired
  `invert_auto_probe.py`); and row T, a new scheme under the same
  appearance (only the tint moves) keeping the pages in view on their old
  raster until the new one lands, as a new appearance does (his decision
  2026-12-12: both swap in one step, no blank). The real Viewer, commands and listener behind
  `scheme_fixture.py`; `appearance_fixture.py` sets an appearance through
  the setting for probes that drive a Viewer by hand.

- `indexing_probe.py` — **the text index across a reload, and the menu row
  that says it is building** (design v4.1 10.10, his Q-R; rows M-R1, M-R2,
  M-I1). Through the real reload, index worker and MuPDF backend: a reload
  of a PDF with no SyncTeX and no search re-reads the index to complete
  (it did not until 2026-11-09, and the text entries showed over every
  margin), and on Poppler starts none and says no index line; a reload
  while a chunk is in flight drops the old delivery and reads the new
  chunk 0 once, the old read coming back before the geometry lands and
  after. Then `pdf_pane_index_note` over synthetic presses, verify.pdf's
  second chunk held in flight: shown on an unindexed page, naming it and
  what waits -- Copy ▸ Image where it can show (a clipboard route on
  MuPDF), then the source lookup; not on the blank pages 12 and 13 of the delivered chunk
  (an empty array is indexed), an indexed page, off the paper, after a
  failed index, before one starts, once complete or on Poppler; never
  enabled.

- `index_order_probe.py` — **the text index reads the chunk on screen
  first** (index-order design v2, his decision to Q-E 2026-11-09; rows
  I1-I18, `index_order_probe.py I7 I8` runs those only). The first read is
  the screen's chunk; a jump is followed at the next chunk, and a request
  still queued behind the open's passes follows it at once; a clone on
  screen is read with the tab; every chunk is read once, finds typed
  during a read included; a find step outstanding is served first, also
  while it waits on a candidate's XML. A hit beyond pages not indexed yet
  says how many it passed. Through the real MuPDF backend: nothing is read
  during a reload's geometry read and the first pick after it uses the new
  numbering, a Find All there lists the new document, a failed reload
  holds the index at failed until a good one, a find parked before a
  reload is re-driven; on Poppler no index starts. And Status's SyncTeX
  index line and inverse search's line for a page with no index, in each state.
  I18: a Find All supersedes a parked find step, so a reload after it
  leaves the view where it was, and a Find All again on a held, finished
  list (list_rebind) or a resumed one lands nothing. The 1,300-page PDF it needs is written in
  its own temp folder.

- `disk_probe.py` — **the declined-reload rule, off the save path**
  (changed-on-disk/design.md v9 amended; `disk_probe.py D1 D9` runs those
  only). Through the real readers, poll's tick, reload and the MuPDF
  backend, every read counted and one held in flight on request: the
  declined state reads nothing and keeps the drawn pages (D1), a batch that
  read a moving file is thrown away and pauses (D2), a render in flight at
  ctrl+s is asked again with the mark in it (D3), links and outline arrive
  after a save during their pass (D4), a reader decides nothing (D5),
  A-X-A-X and two deletes (D9), one reload at a time (D10), no %%EOF is
  writing (D12), the explicit actions' dialog and lines (D13), the one
  warning (D15 a-k), Export and Print refused with their true lines (D16),
  the control build (D17), our own save changes no state (D18), one-shots
  end honestly and forward search repeats (D20), Find's stopped line (D21),
  a clone made in the state (D23), the re-asks and rearm (D30). Its save
  path's rows are savenet_probe's 306-340 (row 300 + N is DN).
  The EOF-* rows (docs/PLAN.md, "EOF"; `disk_probe.py EOF-T1` runs one) pin
  the strict %%EOF rule's readers and WRITING's tiers, the tiers' clock moved
  by a skew on `V._mono`: the four tier texts (EOF-TEXTS); a press kept
  silently in every tier, QUIET held at +31 s (EOF-T1, EOF-T1S); STOPPED held
  once the save line stops saying "may be damaged" (EOF-T3, EOF-T3B); the
  quiet clock across a carried claim (EOF-T4); the renderer arm reads no
  tail (EOF-T5); an unreadable moment decides nothing (EOF-N1,
  EOF-DECIDE-NONE); the no-%%EOF line cleared by a save that ends with
  %%EOF, Save As and in place (EOF-N3, EOF-2); OVERWRITTEN's own line
  (EOF-N4, EOF-9); QUIET taken away by an unread change, and Find All's
  "unread" (EOF-F4); the load line across a plugin reload (EOF-CARRY); a
  real build with and without a 31 s pause (EOF-4); every committed complete
  output opens clean and is reloaded by the poll (EOF-11); `_stopped_at`
  kept at a dropped answer (EOF-STOPPED-DROPPED). ANNOTS-QUEUED pins the
  2026-11-09 race: the open's annotation read, still queued at a reload,
  is dropped at the edge into `reloading` and read once after the landing,
  so a note on a page the new file lacks is hidden. R3b alone reddens only the
  drop check; the race itself returns only with the reads gate and
  `_text_kept` reverted too. Each row names its revert.


- `picture_scan_probe.py` — **Copy ▸ Image's scan, scheduled on the text
  worker** (copy-image design v4.1, S4 and its follow-up in 10.1; rows
  4.1-4.16, 4.19-4.24, 4.26, 4.28, 4.31, 4.32, 34 and 35, `picture_scan_probe.py
  22 23` runs those only). Through the real viewer and MuPDF backend on
  copies of pictures.pdf: a zoom is no rescan, a reload is; a far clone's
  pages are scanned; the scan never goes ahead of a find or the open's
  reads, and an idle job never runs beside the index; the chunk on screen
  is scanned right after its own index chunk, its screen job first; an
  on-screen job survives the index, the links, the annotations, the
  outline and a find's background XML, and an interactive find, a reload
  and close() kill it (its mutool gone); a stop or an answer on a file
  that changed during the job is asked again, not booked; a file being
  written starts no scan. Where a row needs a backend that cannot be made
  to fail on demand, a stand-in answers with the real scan's records or a
  real stop. The take rule itself is headless, in tests/test_scan_queue.py.

- `route_default_probe.py` — **row 5.14 of Copy ▸ Image (copy-image design
  v4.1 10.14):** the harness's clipboard route is a fake present one by
  default (`sublime.py`'s `ROUTE`, which never touches a clipboard), so
  scroll, synctex, hits and findui probes still run real scan jobs beside
  their scenarios; it runs the four unchanged and counts their jobs
  (`PDFPANE_COUNT_SCANS`). Rows 5.12 and 5.13 (no route; a route() that
  raises) are `picture_scan_probe.py 512 513`.

- `copy_image_probe.py` — **Copy ▸ Image's gate and its entry**
  (copy-image design v4 S6, rows 6.3-6.11 as v4.1 10.11 and 10.14 amend
  them; `copy_image_probe.py 8 9` runs those only). Through the real
  command, viewer and MuPDF scan on copies of pictures.pdf: Image is shown
  over a picture with or without text in front; hidden on bare paper, on
  a page not yet scanned, on a FAILED page, under an MRC layer, with no
  clipboard route (the clipboard module's own route_status() with the
  display variables cleared), and on Poppler; in a far clone and one whose title
  line wraps, by the clone's own rows; in a locked tab's clone, hidden
  until the password opens it; and over a label the Copy submenu shows
  Word ... Paragraph and Image together, in his order. Where the scan must
  wait or raise, a stand-in does, answering with the real records. Rows
  801-818, 519, 521 and 523 are S8's, **the copy job**: a press of Image
  through the real viewer and its real paint, onto `sublime.FakeRoute`
  (the clipboard stub: every write recorded, answered as the row says) or,
  for 5.21 and 8.3, the real Linux route on the tests' fake xclip -- a file
  swapped during the copy (master's one-shot line, no write), two presses,
  the tab then its clone, document A then B (one write, the last press's),
  Nein on closing the tab mid-copy and a plugin reload mid-copy (killed, no
  write; the heir's line down; K-8), the late line after a write, every
  line from its trigger (the scaled size the PAM's own; a Win32 error in
  the console only), our own save (copied), the line at the click by the
  page's state, the declined state's dialog (master's text, no line of
  ours), a `cp -p` (copied), the macOS baseline on the worker, a slow tool
  never stopped by a newer press, and a reload during the write (no line).
  Rows 1001-1004 and 1010-1011 (review 10's F5 and m10 gap): a plugin
  reload during the write, with the check queued, mid-paint and with the
  copied line queued -- the held line down on the view, never standing
  when K-8 is said -- and a line of the heir's own left standing by the
  copy's erase, after a close and across a reload. Row 1020 (review 10's
  F2, F3) is what `status.clipboard_lines()`
  returns in each state of the route at the start and now -- the module's
  own route_status() on a world the row makes: a platform, the tools
  found, the session's variables, a `which` that raises. Row 12:
  `clipboard_guard.py` is armed in the harness, so a clipboard tool that is
  not one of the tests' fakes is refused before it runs (the real xclip and
  wl-copy reach his Windows clipboard under WSLg); `sublime.py` arms it for
  every probe, and tests/run.py for the suite.

- `extract_probe.py` — **Extract Text on an encrypted document.** Through
  the real command, Viewer and MuPDF backend, on slides.pdf and on an
  aes-128 copy of it on a tab opened with its password: the locked copy's
  text tab, for the page and for the whole document, holds exactly the
  plain file's text. The command dropped the password until 2026-10-19
  and failed on every encrypted document.

- `xml_names_probe.py` — **search through the stext XML mutool does not
  write as XML.** Through the real start(), workers and MuPDF backend, the
  walk and Find All's list: copies of slides.pdf named with &, & and ",
  <page, ', a space and non-ASCII, in a folder named with & (N1-N7),
  verify.pdf named with <page, read in a batch holding the page mutool
  stops at (N8, renderer._join_xml), a font
  named `A&B"C<D` (F1) and one holding mutool's own `" size="9">` and a
  line end (F2), and a glyph mapped to U+FFFF, U+FFFE, a lone
  surrogate and U+0001 U+FFFF (G1-G4) say what the same pages set plainly
  say, with nothing unreadable, the band on "here" where the plain page has
  it, and the line as Copy hands it over finds its own page. Every one of
  those pages was unreadable until 2026-11-14 (pdftext.well_formed). And
  when page 2's XML read fails (a timeout, XML that does not parse, a page
  number that does not pair: X1-X3), the walk's and the list's "no match"
  name the page, where they used to say nothing about it.

- `parse_stall_probe.py` — **the text worker's parses leave the UI thread
  its turn** (parse-stall, 2026-11-16; P1). Headless, the real mutool:
  verify.pdf's stext JSON and XML repeated to ~3 MB and ~4 MB, plain
  `json.loads` and `ET.fromstring` timed on them alone (D), then stext's
  count and the parse run on a thread beside a 10 ms tick (R7i's meter,
  started after a go-event). Each form passes when its worst gap (the
  median of three runs') is under 15 ms + D/2; it refuses to judge if
  either D is under 40 ms. Put `json.loads` back in `parse_json` or in
  `renderer._json_page_count`, or `ET.fromstring` in `parse_xml`, and that
  form's gap is about D + 10 ms.

- `parse_convoy_probe.py` — **a parse steps aside while a UI thread runs
  Python** (parse-stall round 2, 2026-11-16; P2). Headless, the real mutool:
  verify.pdf's stext JSON repeated to ~3 MB; a worker loops stext's count
  and `parse_json` on it while a Python thread registered with
  `pdftext.defer_to` makes 20 `time.sleep(0)` calls every 120 ms, each
  timed. Arm A empties `pdftext._DEFER_TO` (no stepping aside), arm B is as
  built. PASS when A's per-call median is over 3 ms (the convoy formed) and
  B's per-call MEAN under 2.5 ms (B is bimodal, ~0.08 / ~1.1 ms, so not its
  median). Make `pdftext.courtesy` a no-op and B is A's ~5.4 ms.

- `parse_gc_probe.py` — **the worker's parse leaves fewer objects for the
  GC** (parse-stall round 2, 2026-11-16; P3). Headless, the real mutool, the
  same ~3 MB: `gc.callbacks` count the gen-1 and gen-2 collections over ten
  runs of stext's count and `parse_json` (keeping `probes_of` and
  `span_boxes` per page, as the index does), first with the plain hand-over
  hook in place of `pdftext._hollow` and `pdftext._text_block`, then as
  built. PASS when as built makes at most 0.6 times as many (70 -> 34 on
  3.14); it refuses to judge under 20. Put `load_json` back in either
  decode and the ratio is 0.66 (the count's hook alone) or 0.83.

- `listing_probe.py` — **Find All's list driver in the Viewer**
  (find-all design v3.5, build step 2; rows B4, L4-L12b, L18-L24, and L9c,
  `listing_probe.py L5 L9` runs those only). The list's surface is step
  3's, so each row drives the Viewer through a fake subscriber that
  records the rows and statuses it is given: rows only up to the
  frontier, in page order, equal to a cold full read; `waiting` the parked
  step's page, else the frontier; the list's XML below the index; Poppler,
  a failed index, a scanned PDF, a locked tab; each reads state said at
  its edge, nothing read in it, a put-back resuming; a reload of the
  unchanged file re-listing nothing and another claim telling the list;
  the cap's real count; the flags; a new search stopping a list with its
  line while its rows still preview and follow on their own band; the same
  list again reading nothing; an index failing and a page whose XML
  failed, each said; a hand-over carrying the list to the heir; two lists
  under one token; F3 while listing. B4 records master's lines first, on a
  locked tab and on a PDF written here whose page 2 maps a glyph to
  U+FFFF, so its XML fails where its JSON reads. Design v3.7's identity
  rows here: I5 (a hand-over moves the list's identity to the heir), I16
  (the heir keeps the build's time) and I17 (a restart reads it back); and
  R1, master's race: a late second failure of a page sets no find line.
  Design v3.12's P1: while the index builds, the list's line says `waiting
  for the text index: N of M pages indexed`, N the pages indexed when said,
  rising each chunk; the ordinary line after the last; a second list too.

- `matches_probe.py` — **Find All's list in the bottom panel** (find-all
  design v3.5, build step 3; rows L1-L3f, L6, L7, L11, L13-L16, L19,
  L25-L30, S1-S3, S5-S8, S10, T8b, T18 and the panel's half of T19;
  `matches_probe.py L3 S2` runs those only). Through the real
  core/matches.py, findui.py's Find All, pdfpane.py's commands and
  listener and the Viewer's list driver, on a fake backend (L2 on
  verify.pdf with MuPDF), in a Sublime built from what the rig measured on
  4215 and 4213: a second create_output_panel empties the panel and
  collapses its phantoms to 0 (R2); show_panel does not focus, focus_view
  does (R1); every API insert fires one selection event inside the write
  and an API caret move none (RT3); a phantom or region at size() stays
  put while a caret there follows the insert (R5); a status set on the
  panel view is never shown (R3); a sheet covered by another tab of its
  group is not in sight (RT1); and a key reaches the last binding of the
  shipped keymap whose contexts match, else Sublime's own. The routes,
  preview and follow, Escape's put-back, leaving by deactivation and by a
  viewport move, writes that move nothing, the find keys' handoff, the
  links (on screen, one at a time; hostile paths escaped and opened with
  their drive colon; declined, stale and frozen labels), a re-list after
  the PDF changed with the caret kept, and a plugin reload's carry.
  Design v3.6/v3.7's one source for a list's identity: I1-I4, I6, I7,
  I11-I15, I18 (one slot, moved by our save, an unchanged reload, a
  rebind, a plugin reload, resume and a path change; the build's time
  after our save; the same PDF by buffer through a rename, a case adopt,
  a drive letter's case and Save As), S11 (rule R's age hedge against the
  build, on the list and in inverse search), and review 5's N-a and N-b
  (the not-in-front note's poll and stale-branch arms). Design v3.12's
  panel rows: P4/P17/P4b (the not-in-front line and the other refusals as
  the list's own window's status message, no `pdfpane_find` key, taken
  down on `_front`'s set -> None edge), P5 (the reserved column), P7 (every
  Find All says a PdfPane line, the whitespace field too; cleared when the
  list is hidden within 5 s, the line after 5 s kept), P8 (written rows equal
  the subscription's count), P11 (the header keeps the note through a
  re-say), P18 (the transient helper), and the C73 checks in S5, T18 and
  the ID-1 guards I7, I18, B1, B4, B10, G1: `source links: from the build
  of ...` in the header and the foot, a link's text never changing. Each
  fake window keeps its own `status_message`s (`window.messages`). Design
  v3.13's links as text: P5 (a found link a same-length replace), P5w
  (snippets 80 beside a link column), P9 (a double-click on a link opens
  it, elsewhere follows, a single click opens nothing), P15/P15b (the
  middle cut; the syntax dims `no source` and `not looked up`), S7 and
  P14 (a stale panel's regions erased, nothing written at an edge), S8
  (plain text). Design v3.15's lookups: Y1 (run_synctex's rule on fake
  synctex scripts), X1 (what a lookup says), X2/Y12 (the bound, the gap,
  the cap), X5 (no probe on the UI thread), Y2/Y3 (inverse, forward and
  the status command on a failed run), Y4/Y5/Y15 (the probe: three-way,
  one at a time, the distro not cached), Y7-Y10 (the column, the
  cause-true pause, the resets), Y14 (the dim rule). RF1-RF3 (tab_probe's
  RF1t-RF3t the same in the tab form): Find All again after Escape on a
  held, finished list (list_rebind), on a stopped one (resumed), and after
  the reader's own parked F3 step leaves no step to land. A
  `Scene(sidecar=True)` has a link column and its lookups answered on
  demand; a fake press's text point is its event's x.

- `focus_sel_probe.py` — **a hidden tab brought forward keeps his
  side-by-side sheets** (triage item 084; rows FS1-FS8, OF1-OF5, TS1-TS2,
  NV1, CL1-CL2, RJ1; `focus_sel_probe.py
  FS1 FS5` runs those only), on tab_probe's fakes, whose `focus_view`
  collapses a group's selection to an unselected target and keeps it for a
  selected one (rig UI-F). Each route brings forward a tab hidden behind
  .tex | bib: Find All's Enter in the panel (FS1) and a results tab (FS2), a
  find key in the panel (FS3), `keep in a tab` (FS4), open_at's hand-off to
  an open PDF plus a forward search's refocus (FS5), PdfPane: Open on
  Sublime's own view of the PDF (FS6, its plain_view, unlock and
  adopt_loaded faked); FS7 pins what does not change (no select_sheets);
  FS8 the helper's own focus_view (the PDF after the pair in tab order).
  The review's rows on `OpenWindow`, whose open_file follows the dev rig's
  table (rig-L1-L4.md: kept on a selected file, a collapse to a hidden or
  new one, ADD_TO_SELECTION's join and duplicate) and whose set_view_index
  collapses to a hidden tab (round 2's rig): OF1-OF3 inverse search and
  Find All's source link into a hidden or unopened chapter (chapter | PDF,
  the caret on the line), OF4-OF5 what keeps today's open_file; TS1-TS2
  to_sublime; NV1 the on_navigate-only press; CL1-CL2 a clone in sight;
  RJ1 a reopen's join behind one tab.

- `find_line_probe.py` — **the stale find line** (stale-find design,
  Round 2, R2.4's headless rows H-word ... H-subplus; `find_line_probe.py
  H-word H-move` runs those only), on matches_probe's fakes, every row
  three times (`FIND_LINE_RUNS` changes it). The find key says the current
  match with the count, in `listing.count_words`' form ("match K of M (page
  N)", "... of at least M so far", "page N, match i of n on that page; at
  least F in all so far"), derived from the cursor by `_set_cursor`: after
  every step, on every live place, `line_is_true` (the line names the
  cursor's page, and its ordinal and n where its form says them; K, M and
  "at least" true against the fixture's needles, `_count_wrong`; no "this
  page" or "here", a progress line only while a step is pending, a match
  line only with a cursor). H-strict plants false lines and requires
  `line_is_true` to refuse each (its vacuity controls). The
  moves (goto, PageDown, Back/Forward, a link, the outline, a forward
  search's reveal, a scroll), the top-third hit and a clone, Escape and
  the absent transient copy (the prompt's kept only with another view in
  front, RM-away), the toggle's mode line, start_search's early event
  lines, the gen and `_live()` of the event timer with no restore, a
  reload (a parked step re-said, then answered; a failed index's line
  gone with no search), a follow with no skipped-pages note, Find All on
  a new query
  or over a pending step, a preview and its put-back, a non-live follow's
  6 s, and the birth erase (the heir, a carried start, a load).

- `count_probe.py` — **the find line's count** (count design rev 2, PLAN
  "The find line's count"). The real Viewer and MuPDF backend; the active
  window's active sheet is a fake set per row. R1-R19 of the design (totals
  against a brute force over every page's XML, K along the walk, the
  readable-pages total and its note, "so far", a key's kill, reloads, a
  failed page, Find All's total, order and cap, the stall, 20,000 pages,
  only the tab in front, a clone, a paused tab's F3, both forms, the cap
  note) and the attacks' AT1 (a FreeText save mid-count), AT2 (Escape),
  AP1/AP1N/AP2 (a paused tab costs a front test a tick, one queued at a
  time). The [pgf] rows need pgfmanual (`PDFPANE_PGFMANUAL`, else TeX
  Live's Debian doc paths) and print NOT RUN without it.
  `count_probe.py R1 R6` runs those rows only.

- `save_text_probe.py` — **our own save of a mark that draws text reads
  the text again** (the count's attack, truth 1b, 2026-11-30). mupdf draws a
  FreeText from its text and the structured text includes it, so the
  flush's `stat(by_save=True, text_kept=False)` runs the reload's text half
  (`_forget_text`) and reads the index again (`_text_changed`). Fixtures
  made by `mutool run` from verify.pdf (FreeText "zebra" on pages 1-11 and
  60; one removed; one edited to "quagga"). ST1 a new search finds the
  edited word, ST2 F3 never stops on a removed one, ST3 the save itself
  re-reads the index with no search, ST4 a text-kept save reads nothing
  again; ST5/ST6 the same through the REAL path (note_annotation,
  remove_annotation, add_pending, then flush_pending, which decides
  text_kept from the marks' kinds). Every row three times
  (`SAVE_TEXT_RUNS`).

- `idle_probe.py` — **an idle PDF tab stops costing** (#4, the idle-lazy
  design, sections 3 and 5; PLAN "Idle tabs stop costing"). window_probe's
  views, every call PdfPane's code makes on a view, window, sheet, buffer
  or settings object (and sublime.windows / active_window / load_settings)
  counted against the Viewer whose turn of the real `_tick` made it; its
  own windows (FakeWindow: one group, the selected sheets in sight). I1
  nine hidden laid-out tabs make <= 1 call each a tick, I2 the in-sight
  tab's still tick <= 14 (46 each on 6e9c01b, 19 on a6a4c87, 13 since
  round 2), I12 the tick's settings come from a cache the change event
  empties, I13 one viewport extent read a poll, I14 the slow beat asks no
  is_valid; pins I3 a clone in sight
  polls its hidden tab, I4 the leaving tick takes the last scroll, I5/I6
  the slow beat's repair and disk tick within 7 ticks, I7 a hidden tab
  closed with no hook handed over in one tick, I8 a jump into a hidden
  fresh tab lands, I9 the leaving tick withdraws a count read, I10 a move
  of ours inside the poll survives the adoption (AP-1), I11 a regap of a
  hidden tab survives a plugin reload's carry (AP-3).
  `PDFPANE_IDLE_WHERE=1` prints the in-sight tab's call sites.

- `sleep_probe.py` — **a restored tab sleeps until it is seen** (#6, the
  idle-lazy design, sections 4 and 5). matches_probe's fake world (its
  rows left out): rebuild_views over a window whose selected sheets are in
  sight, the real listener's on_activated, the real Find All panel; the
  renderer counts its geometry reads. L1 a hidden clean tab is not read
  at restore (and a buffer holding the file's bytes is emptied, AS-6), L2
  its activation reads it and lands at its page, L3 a clone in sight wakes
  it within a tick, L4 open_at on it runs on_ready once, after the load
  and the focus (also carried), L5 a marked tab loads at restore, L6 a
  plugin reload hands its held carry on unchanged, L7 its close reads
  nothing, L8 a carried Find All list's Enter opens and lands on the row,
  L9 a rename while asleep is followed and a deletion keeps the tab, L10
  the tick runs with only asleep Viewers, L11 an open queued on a load
  that fails is told (V-1), L12 an asleep tab's carried password reaches
  its heir (V-2), L13 a release event passes an asleep tab's ask by
  (V-3). On 6e9c01b every row whose
  setup needs an asleep tab is red at that precondition.

- `rrect_probe.py` — **a mark's record lives in the PDF's own space, the
  same whichever mutool reads or writes it** (R-RECT, 2026-12-04, PLAN "A
  mark's record lives in the PDF's own space"). Tool A reads, tool B
  writes -- mutool 1.23.10 and the mutool.exe 1.28.5 `PDFPANE_MUTOOL_WIN`
  names, both directions -- on 12 fixtures made at the run (every subtype,
  /RD cases, page shapes, a CropBox reaching past the MediaBox, marks
  without /AP, malformed /Rects) and V1's repaired and cut ones (RT1 and
  RT13: both tools refuse to add to them, alike): RT1 K-READ, RT2 K-OPS, RT3 K-BOOK, RT4
  K-AFTER, RT5 K-KEEP and RT6 K-HEAD (guards: green on master), RT7/RT8
  the restore through the mirror, RT9 the instrument, RT10 every mark's
  place from the fixtures' own numbers, RT11 additions made on one tool's
  page and written by the other (Viewer.add_pending, the mirror,
  write_pending; checked by a raw dump of the file), RT12 mirror items
  from before places written on the same tool, RT13 a file neither tool
  adds to refused alike (RepairedFile, "repaired"; T28's last part, the
  Save As switch's gate). Without the exe the
  cross-tool rows print NOT RUN and RT10 and RT11's 1.23.10 pair run; a
  1.28.5 call that fails of WSL's interop makes its rows NOT RUN (interop
  down). `rrect_probe.py nord shapes` runs those fixtures only.
- `dpi_probe.py` — **pages drawn at the display's pixels** (077 step B and
  its rows round, 2026-12-10, PLAN "Pages drawn at the display's pixels").
  The scale is set through `V.read_scale`; the Windows reading runs against
  a fake user32 (H0w: the DPI over 96 times ui_scale, every failure None).
  H1/H1b at 1.0 are master's width, heights, pad and calls (no `dims`);
  H2-H5 the render at each page's exact box, staleness, max_raster_width in
  device px and export (the screen's raster); H6 the width and the pad on
  pixel_step at 1.25 / 1.5 / 1.75 / 2.0; H8 the box is the raster asked for
  400 fits per scale; H9 apply_width keeps the last scale read; H10 fit
  height and fit page never over the room; H11 the torn read; H12 a batch
  of three sizes is three calls and three deliveries; H7 and H5r the real
  poll, worker, export and mutool on verify.pdf: a rescale refits with the
  cooldown, the PNG exactly the box, the export byte for byte the screen's.

## Why this is not in `tests/`

`tests/` is on `sys.path` when the suite runs, so a `tests/sublime.py` would
shadow the real module for every test and quietly defeat the purity check
that makes the pure modules worth having. Keep harnesses here, run them by
hand, and put anything they prove into a pure test in `tests/` where it can
run on every commit.
