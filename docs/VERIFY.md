# What only you can check

**This file is the open list, and nothing else.** What each round found is in
`docs/PLAN.md`, which is the record; keeping the findings here too is what
grew this file to 800 lines of mostly-answered history.

**Keeping it that way is a rule, not an occasional tidy-up.** When a box is
ticked it leaves the list that same turn and becomes one row in *Answered*
at the bottom — the question and its answer, one line. The reasoning and the
code it changed go to `PLAN.md`, never to both files. A check that is
withdrawn is deleted outright rather than left unticked, because a dead item
inflates the count and makes the list unusable. Sections are grouped by what
they are about and by what blocks what, never appended in the order the
questions arose.

Cross things off as you go and add a note under any that misbehaves. That is
what the last four rounds ran on and it worked — every bug in this file was
found by opening a tab, and several had a green probe standing over them.

Nothing here can be answered headlessly. **699 tests and 19 probes cannot
open a window.**

**Where the project is.** M0–M4b, M7 and M8 are done, and so is every one
of the five items in §08 of the UX review of 2026-08-28 — its whole ordered
plan, ending with the page-number line and the two measurements on
2026-09-07.

**Planning Sublime's native find panel into PdfPane began 2026-09-12** — `docs/PLAN.md`,
*"Where 2026-09-11 left it"*, item 1, has the plan; its measurements run in your editor
through the NativeFindProbe package and are recorded there. Section 4, the presses in the
find prompt, was dropped on 2026-09-12 when the native panel became the only find UI; the
numbers of the other sections are kept, so references to sections 5 to 7 stay right.
Everything else can be done in any order: section 5 checks the failed page and search on
`tests/fixtures/verify.pdf` page 69, section 6 checks Sentence over a real list,
section 8 checks the page titles that replaced the page-number lines on 2026-09-13,
section 9 the colour scheme every PDF tab wears since the same day, section 10
Sublime's own find panel, which is the find UI on every PDF tab since then too, and
section 11 its edge cases: the fallback to the prompt, In selection, the keys and
commands that do not fit a PDF, and a restart.

---

# Open

## 1. The correctness pass — new, 2026-08-28

`report_file_name` was deleted, so every tab now reports the PDF as its file
name. That was the shipped default's one untested configuration, and it had
been disabling the annotation write, the mark undo and the listener-level
save refusal. Two consequences reach ordinary reading:

- [ ] **A buffer repair lands on page one.** `restore_anchor`'s anchor is
      single-use (`viewer.py:3631`) and is consumed before the repair runs,
      so a tab that repairs itself jumps to the top of the document. Always
      true, nearly unreachable while tabs were unnamed, universal now.
      Does it bite in ordinary reading, and how often?
- [ ] **`${file}` is the PDF.** Run a build system with a PdfPane tab
      focused. Nothing guards this and nothing in the docs had discussed it.

## 2. Annotations — one design problem left

- [ ] **An annotation lying on a link cannot own the tooltip.** The press
      is fixed and confirmed: `click()` asks `annot_at` before `_link_at`,
      so pointing at a comment no longer opens a browser. The tooltip is
      still the link's, and it is not a constant: bands sort by
      `(top, rank, area)`, so **top dominates and rank breaks only an exact
      tie** — swapping `BAND_RANK_ANNOT` and `BAND_RANK_LINK` produced
      byte-identical html, measured. Owning the tooltip needs the band
      emitted after any link it overlaps *regardless of vertical order*,
      and top-to-bottom is the rule that ordering exists to keep. Design
      work: decide it before writing it.

## 3. Reading, navigation and the odd cases

- [ ] Delete `places.json` from the cache directory while a tab is open.
- [ ] A document over the save-rescue limit says so instead of pretending.
- [ ] Copy the single-key bindings out of `Example.sublime-keymap` (it
      follows `less`: `/`, `n`, `N`, `s`) and check they stay confined to
      PDF tabs.
- [ ] **Escape clears the highlights again** (restored 2026-09-12; lost in
      0182fa3). Search, then click into the page's margin so the focus is in
      the PDF tab, and press escape: the highlights go. With nothing
      highlighted, escape in a PdfPane tab does whatever it did before —
      nothing of ours. Known and left for the native-panel plan: with a panel
      visible, the first escape clears the highlights rather than closing
      the panel, exactly as before 0182fa3.
- [ ] **F3 walks in a PDF tab again** (restored 2026-09-12, lost in the same
      commit). Search, then click the page's margin so the focus is in the
      tab, and press f3 / shift+f3 there: next / previous match. Then escape,
      and f3 once more: it re-finds — the find field's query is searched
      again and its first match highlighted (changed with section 10, his
      choice of 2026-09-12). With the find field emptied, f3 opens find.
- [ ] **Does right-click-to-focus become reflex?** Live with it a few days.
      A left click reaches us only through an anchor, so the alternatives
      are the margin strip (one block to put back) or a wider page gap —
      and the gap was rejected: *"we want a pdf view, not a gap view"*.

## 5. The failed page — new, 2026-09-07

- [ ] **A page the backend cannot draw — `tests/fixtures/verify.pdf`, page
  69** (`ctrl+r` → *Failed page*). It must look different from a page still
  loading, and the bar must say *"this page could not be drawn"* while you
  are on it and stop saying it when you scroll off. The fixture exists since
  2026-09-11: 65 unused `/Separation` colour spaces, one more than MuPDF
  keeps, so `mutool draw` refuses page 69 and draws 68 and 70.
- [ ] And the failed sheet in **plain and in `invert: "on"`**, which both go
  through `mutool draw`. NOT in scheme-matched dark mode: that renderer never
  counts separations and simply draws page 69 — right, and it means there is
  no failed sheet to see there. The sheet is derived from the paper, so it
  should be visible in both and never look like a hole.
- [ ] **And search still works in that document** (new, 2026-09-11). Search
  a phrase from page 70, *"After the failed page"*: it must be found. Then
  search for nonsense: the bar must say *no match* and add *"(page 69's text
  could not be read)"* — once, and short. Extract text over the whole
  document must show page 70's text, and page 69 empty.

## 6. Copy over a list — new, 2026-09-11

- [ ] **Copy ▸ Sentence on a list without full stops gives ONE item**, on the
  document where it handed over several. The bullet should be gone from the
  copied text and a number (`2.`) should stay; a wrapped item should come
  back with both of its rows.
- [ ] **And prose is not broken by it:** a paragraph in which a row happens
  to start with a spaced dash (`– und dann`) must still come back as one
  sentence. Once `tests/fixtures/verify.pdf` exists it has pages built for
  exactly these, a symbol-font bullet included.

## 8. The page titles — new, 2026-09-13

The `  3 / 338` text left the buffer: every page line is empty now, and a
small title — `page 3 of 338 · 2.1 Methods` — is drawn on it by an inline
phantom (`docs/PLAN.md`, item 1, step 1). Numbered 8 but placed here, because
section 7 waits for the release.

- [ ] **The gaps did not move.** On one real document, with the same window
      size, zoom and editor font, read `window.active_view().layout_extent()`
      in the console on f9626b8 and again on this change. The two readings
      must be identical: that is the numeric proof that a title costs its
      line no height.
- [ ] **The titles sit at the bottom of the strip**, just above the paper,
      and **follow a change of the editor's font size** — `font_size` in your
      Preferences, not ctrl+plus, which zooms the PDF in a PdfPane tab. At a
      small font (line height 13) the title drops to 10 px. Nothing should
      jump, and no gap between pages should change.
- [ ] **A document with no outline** (`tests/fixtures/slides.pdf`): every
      title reads `page N of M` alone, with no `·`.
- [ ] **A very long section title** — or narrow the window until one is
      cut — ends at a word with `…`, **raises no horizontal scrollbar** at
      fit-width, and **shows whole as a tooltip** on hover. The tooltip is a
      `title` on a `div`, which has never been measured (only on an `<a>` and
      a bare `<img>`); if none appears, that is the answer.
- [ ] **A cut keeps the last whole word that fits** (fixed 2026-09-13). A
      title, or the status bar's section, cut with `…` never ends one word
      early: when a word ends right where the room runs out, it stays. Before
      the fix, *"2.1 Estimation of the parameters under uncertainty"* on a
      page with room for exactly *"2.1 Estimation of the parameters"* read
      *"2.1 Estimation of the…"*.
- [ ] **With `"debug": true`, no console line saying *"a page title ran … px
      past its page"*** on an ordinary document at fit-width. One there means
      the layout measured wider than the paper and its pad for some reason
      that is not a title, and every title is being cut shorter than it
      needs to be — send me the line.
- [ ] **A narrow centred page** (Fit page, or a portrait page in a wide
      window): the title starts at the paper's left edge, not the window's.
- [ ] **A dark scheme**, and scheme-matched dark mode: the title reads as
      quieter than the page, and is still legible.

## 9. The colour scheme — new, 2026-09-13

Every PDF tab now wears a colour scheme PdfPane writes from yours
(`docs/PLAN.md`, item 1, step 4): your background and foreground, and
everything Sublime could paint on the find panel's hidden line — the match
highlight, the selection, the caret, the fold marker — in the background.
The files are in `Packages/User/PdfPane/`, one per scheme, named by its two
colours: `Pages 303841 d8dee9.hidden-color-scheme` is Mariana. Like section
8 it waits until every step is built. What the scheme hides only appears
once the find panel is used (section 10, which checks it); these check that
nothing else changed.

- [ ] **Breakers, then Mariana.** A PDF tab looks exactly as it did before:
      the same colour around and between the pages, the same title colour.
      `window.active_view().settings().get("color_scheme")` in the console
      names a file in `Packages/User/PdfPane/`, and the console shows no
      *"Unable to find"*.
- [ ] **A switch between them** with a PDF tab open: the tab follows about
      a second after you settle on a scheme, and a second and a half the
      first time that scheme is used. In scheme-matched dark mode the paper
      follows with it, in the same moment. Nothing in the console.
- [ ] **UI: Select Color Scheme does not list the generated files** (they
      are `.hidden-color-scheme` since the second build of this step). The
      first build wrote `.sublime-color-scheme` files into the same folder,
      and those DO show there: delete them by hand, once.
- [ ] **Hovering schemes in the picker** with a PDF tab open, then keeping
      one: `Packages/User/PdfPane/` gains at most the file of the scheme
      kept, not one per scheme hovered — and none at all after escape.
- [ ] **Nothing is printed on every activation.** Move between a PDF tab
      and another tab a few times with the console open: no PdfPane line
      appears for it.
- [ ] **`"auto"` with an OS switch** (`"color_scheme": "auto"` in your
      Preferences): the tab follows the OS like any other tab. Its own
      settings read `"auto"`, with `light_color_scheme` and
      `dark_color_scheme` naming two files in `Packages/User/PdfPane/`. In
      scheme-matched dark mode the paper follows once the tab is next
      activated, as before.
- [ ] **A project with a scheme of its own** in one window, and a PDF tab
      in a second window without it. Each PDF tab wears its own window's
      scheme, and moving between the windows repaints neither — the reason
      the files are named by colour rather than one `Pages` file.
- [ ] **A restart with a PDF tab open**: it comes back in the scheme, with
      no *"Unable to find"*.
- [ ] **`PdfPane: Probe the minimap`** on a PDF tab: do the four sets still
      show in their four colours? The generated scheme has no rule for
      `region.bluish` and the others, and what Sublime draws then has not
      been looked at.
- [ ] **The panel switcher** lists no `pdfpane_scheme` panel: the scheme is
      read through an output panel that is created unlisted and never
      shown.

## 10. Sublime's find panel over a PDF — new, 2026-09-13

ctrl+f in a PDF tab opens **Sublime's own find panel** now, with no setting
(`docs/PLAN.md`, item 1, step 5, design B′). Its buttons dispatch nothing,
so PdfPane puts a folded, hidden line of decoys on the page line of the
search and reads which button or toggle you pressed from where Sublime's
find lands on it; PdfPane's own search does the searching. Every piece of
it was measured on Windows, build 4200, in the NativeFindProbe rounds; this
is the first time it runs inside PdfPane. Like sections 8 and 9 it waits
until every step is built. Keep the console open: *PdfPane: Find
diagnostics* lists every landing with the verb it was read as and why.

- [ ] **Typing mid-page.** At fit-width scroll to the middle of a page, so
      that no gap between pages is on screen, and type a word into the
      panel — slowly, then fast. The view must not move, not even for one
      frame; once you stop, the first match from that page on is
      highlighted and scrolled to.
- [ ] **The buttons.** Find and Find Prev: each click one match forward or
      back, two quick clicks two matches, in the order clicked. The view goes
      to the match and never visibly to a gap between pages first.
- [ ] **The toggles.** Case, whole word, and regex on a query with a
      metacharacter (`colou?r`: literal finds nothing in ordinary prose, the
      regex finds *colour* and *color*). Each click searches again with the
      option, from the page you are on. This is also the check that
      Sublime's own regex engine agrees with the one PdfPane builds the
      decoys with: if the regex toggle does not change what is found, send
      the diagnostics.
- [ ] **Options set elsewhere.** Turn regex on in the find panel of a code
      tab, go back to the PDF, press enter on the same query: the search is
      a regex search. (Opening the panel reads the toggles with one find of
      its own.)
- [ ] **Opening the panel moves nothing.** ctrl+f with a query already in
      the field: no match is stepped to and the view stays where it is.
- [ ] **Find All**, the button and its key: the status bar counts every
      match in the document.
- [ ] **enter, shift+enter and F3 in the panel, F3 and shift+F3 in the tab**
      walk exactly as Find and Find Prev do: the same matches, in the same
      order.
- [ ] **Escape, then F3.** Escape closes the panel and clears the
      highlights; F3 finds the query again. With the field emptied, F3 opens
      find (the same as section 3's check).
- [ ] **The Find menu's Find Next and Find Previous** with the panel
      closed: each press one match forward or back, like F3 and shift+F3 —
      Find Previous too, from its first press.
- [ ] **Two PDF tabs.** Search in one, then click into the other with the
      panel open: the panel searches that one now. Back in the first, F3
      finds there again. No `…` is left behind on the tab you left.
- [ ] **The hidden line stays hidden.** After every kind of press: a faint
      `…` after the title of the page holding the search, on that one line,
      and nothing else of it — no highlight, no selection, no caret.
- [ ] **Removing it, watched for a one-frame flash** (carried from step 2,
      since unfold and delete are two calls into the editor). With the page
      line of the search on screen, empty the find field: the `…` goes, and
      the title and the page beside it never blink. Then, with a search up,
      Edit ▸ Undo from the menu (it can take back the hidden line): the tab
      repairs itself within an eighth of a second — watch for a flash there
      too.
- [ ] **The typed start, a measurement** (handed on from step 3, never
      measured). Type a word into the panel letter by letter, then open *PdfPane:
      Find diagnostics* and send me the `landing … right after a keystroke`
      lines. Each ends in `predicted=True` or `predicted=False`: False on the
      second and later letters means Sublime starts its search-as-you-type
      somewhere the plan did not predict. False on the FIRST letter into a
      panel opened on an empty field, before any Find, sends the tab to
      PdfPane's find prompt since step 6 (section 11): if that happens to
      you while typing normally, send the diagnostics. Opened with a
      query, PdfPane's own find runs first, and where the first letter's
      search starts after it is unmeasured, so no letter there is a
      signal.
- [ ] **Nothing steps by itself.** PdfPane's own edits of the hidden line
      also move the selection. While typing, and when the search moves to
      another page, no extra step may happen.
- [ ] **When Sublime reports a selection change** — a measurement, for the
      two checks above and the one below it. Search with the console open
      and `sublime.log_commands(True)`, then send me *PdfPane: Find
      diagnostics*: its `landing …` lines show whether an event of PdfPane's
      own edits and parks ever reached the handler (it should not), and
      whether the calibration's landing arrived at all (a `[calibration N]`
      line right after opening the panel).
- [ ] **A click far from the search's page line.** With a search up and the
      panel open, click in the strip beside a page's title several pages
      away from the match, and press left or right arrow: the view must not
      jump to the page holding the search. Then the same with the panel
      closed, and tell me what it does.
- [ ] **Another PDF tab with the panel open.** Search in one PDF tab, click
      into a second one with the panel still open, and press a toggle (case,
      say): the second tab is searched again with it, not stepped. PdfPane
      shows the panel again for that tab and gives the focus back to it, and
      whether rule 1's origin survives that refocus is unmeasured: a step
      instead of a new search means it does not. The focus must stay in the
      tab — press space: it scrolls, and the query in the field stays.
- [ ] **Two PDFs side by side**, the panel open: every click between them
      leaves the focus in the tab clicked, never in the find field.
- [ ] **Find ▸ Find… from the menu**, in a PDF tab with nothing searched
      yet, then a toggle and Find Prev: the toggle searches again, Find Prev
      steps back.
- [ ] **The console in the find panel's place.** Search, open the console
      (View ▸ Show Console) while the panel is up, close it, then Find ▸
      Find… from the menu: the field shows your query, never a string of
      look-alike copies of it.
- [ ] **The last page.** A match in the lower half of the last page: the
      view goes there once and stays, and the diagnostics show no line
      saying *"a view restore lost its retry too"*.
- [ ] **Is a View a new object every time?** — a measurement, in the
      console: `window.views()[0] is window.views()[0]` should print
      `False` (and `==` should print `True`). PdfPane compares tabs by id
      because of it.
- [ ] **A keystroke between the field activating and the next tick** — a
      measurement. Open Find ▸ Find… from the menu and type at once, as
      fast as you can: does the query come out as typed? PdfPane shows the
      panel again a tick after the field activates, which selects the
      field's text; a keystroke landing before that would be overwritten.
- [ ] **Does PdfPane's own show_panel reach the command hooks?** — a
      measurement. With the panel open, click into a second PDF tab, then
      run *PdfPane: Find diagnostics*: is there an `on_window_command saw
      show_panel` line right after the tab switch? PdfPane no longer
      depends on it, but a "no" means the diagnostics miss those.
- [ ] **In Selection and Find Prev, the panel open** — a measurement. Turn
      In Selection on, press Find Prev, and send the `landing …` line from
      the diagnostics. It should end in `anomaly=True`; `: prev --` with
      `anomaly=False` means the closed-panel reading took it.
- [ ] **Two PDF tabs activated at once.** With the panel open and three
      PDF tabs, close the one in front so Sublime moves to another, and
      restart with two PDF tabs open: the panel ends on the tab in front,
      once, the focus in it, with no flicker of the find field.
- [ ] **The real bottom** — a measurement, at fit-width and zoomed in (with a
      horizontal scrollbar). In the console:
      `v = window.active_view(); v.set_viewport_position((0, 1e9), False); print(v.viewport_position()[1], v.layout_extent()[1] - v.viewport_extent()[1])`
      Are the two numbers equal, and within how many px? Then zoom
      (ctrl+=) and run it again at once: has `layout_extent` moved yet?
- [ ] **A find that never reports its landing.** Press Find five times
      with the panel open, then count the `landing …` lines in the
      diagnostics for them: fewer than five means Sublime sometimes applies
      a find without telling the plugin.
- [ ] **Clones: two views of one PDF** (File ▸ New View into File, and a
      restart with both open). Search in one: the other must not rewrite
      the buffer — no console line *"is not one line per page any more"*.
      Then click into the other with the panel open and press a toggle: it
      searches there. Close one: the other keeps working.
- [ ] **Clones: are folds per view or per buffer?** — a measurement. With
      clones side by side and a search up in one, look at the other: its
      page line must show nothing — no horizontal scrollbar, no caret that
      can wander right. PdfPane folds the hidden line in every view of the
      buffer, which covers both answers; tell me which it is all the same
      (`v.folded_regions()` in each clone's console). And
      `window.active_view().buffer().views()` should list both clones.
- [ ] **Does New View into File copy the view's settings?** — a
      measurement. In the new clone's console:
      `view.settings().get("pdf_pane"), view.settings().get("color_scheme")`.
      Both should come back as the first tab's; if not, the clone is no
      PdfPane tab until a restart.
- [ ] **Clicking into the other clone: which event comes first?** — a
      measurement. With the panel open, click into the other clone, then
      run *PdfPane: Find diagnostics*: is the `activated:` line before or
      after the `selection moved in` line for that click?
- [ ] **Clones: undo in the other one.** With a search up in one clone,
      Edit ▸ Undo from the menu in the other: both tabs repair once, with
      no flicker loop.
- [ ] **Clones in two windows** (drag one to a second window), each with
      its own find panel and query: the window that searched last owns the
      hidden line; in the other window F3, enter or a keystroke in its find
      field takes it back, and only its buttons do nothing until then. Tell
      me whether that ever matters to you.
- [ ] **Folding what is folded already** — a measurement. With a search up
      and the panel open, run in the console
      `v = window.active_view(); r = v.folded_regions()[0]; s = list(v.sel()); v.fold(r); print(s, list(v.sel()))`
      and send me the line: do the two selections differ? PdfPane no longer
      folds a region that is folded already, in case they do.

## 11. The find panel's edge cases — new, 2026-09-13

`docs/PLAN.md`, item 1, step 6. Like sections 8 to 10 it waits until every
step is built. A tab sent to PdfPane's find prompt stays there until it is
reopened or *PdfPane: Try the native find panel again* is run from the
palette.

- [ ] **The fallback, forced.** No real one has ever been seen, so start
      it by hand: with a search up in a PDF tab and the panel open, run
      `import PdfPane.findui as F; F.fall_back(window.active_view(), "a test")`
      in the console. The status bar must say *"PdfPane: Sublime's find
      panel behaved in a way build 4200 on Windows was not measured for;
      this tab uses PdfPane's find prompt"*, the console must show the
      evidence and the trace before it, the `…` must go, and the find
      panel over that tab must close at once with the highlights still up
      (your decision of 2026-09-13). Then: ctrl+f and ctrl+i open the
      prompt; F3 walks the search that was up. *Try the native find panel again* brings the
      panel back on the next ctrl+f; in a tab that never fell back the
      entry is greyed.
- [ ] **In selection, on and off.** Turn In Selection on in the panel, then
      press a toggle (case, say) and type a letter: the status bar says
      *"PdfPane: In selection means nothing in a PDF"*, the search runs
      again, and the options stay as they were (*PdfPane: Find diagnostics*
      shows the `landing …` line with `the current set`). Turn it off: no
      message, and the toggles work as before.
- [ ] **A double-click across the fold**, and a triple-click on the page
      line holding the `…`: nothing is searched or stepped, and the `…`
      stays one faint `…`.
- [ ] **ctrl+c on the host line.** Click beside the title of the page
      holding the `…` so the caret is there, and press ctrl+c, then
      ctrl+x: the status bar says *"PdfPane: Nothing is selected on the
      page; right-click a word to copy a sentence or paragraph"*, and the
      clipboard still holds what it held. That depends on Sublime letting
      the command hook replace `copy` and `cut`, which has been measured for
      `undo` and not for these; if the decoys land on the clipboard, that is
      the answer. Edit ▸ Copy from the menu is known to copy the hidden
      line.
- [ ] **The fold keys do nothing**: ctrl+k ctrl+j (unfold all), ctrl+k
      ctrl+1 (fold by level) and ctrl+shift+] (unfold) with a search up.
      The `…` stays folded and no page moves. The same hook question as
      copy.
- [ ] **ctrl+h** in a PDF tab opens the find panel, not the replace panel,
      and says *"PdfPane is a reader; nothing to replace"*. The same hook
      question, for `show_panel`.
- [ ] **ctrl+i and shift+ctrl+i** in a PDF tab open the find panel, as
      ctrl+f does. With the focus in the find field they are Sublime's own
      and open its incremental find over the PDF: tell me what that does.
- [ ] **alt+f3 (Find All Under) in a PDF tab** searches the find field's
      query from the FIRST page and goes to its first match, with the panel
      open or closed (your decision of 2026-09-13); with the field empty it
      opens find, as F3 does. Press it once with the focus in the tab and
      once with the focus in the find field: the second reaches PdfPane only
      if Sublime lets the command hook replace `find_all_under`, the same
      hook question as ctrl+c. On a tab sent to the prompt it walks the
      prompt's search from the first page. Find All, the count, stays on
      the panel's button and in the palette.
- [ ] **Find ▸ Quick Find All from the menu** in a PDF tab reaches no hook:
      Sublime runs its own Find All Under over the hidden line. If it
      selects several matches there, PdfPane counts them as Find All; tell
      me what it does.
- [ ] **On macOS, is Find All Under ctrl+cmd+g?** PdfPane binds that key in
      a PDF tab, from memory of Sublime's default keymap; if yours says
      otherwise, that key needs moving.
- [ ] **ctrl+d (Quick Add)** in a PDF tab says what it needs (*"… which
      needs a text selection"*) and selects nothing.
- [ ] **A vim mode** (your check): with Vintage enabled — `"Vintage"` taken
      out of `ignored_packages` — ctrl+f in a PDF tab opens the prompt and
      says *"PdfPane: Vintage is on, whose n, N and / search the buffer
      themselves; this tab uses PdfPane's find prompt"*. With Vintage
      ignored again, ctrl+f in a tab opened after that opens Sublime's
      panel. PdfPane tells them apart by `ignored_packages` and by the
      package having plugin files in `find_resources("*.py")`; if Vintage
      is enabled and the native panel still opens, that is the answer.
- [ ] **Edit ▸ Undo from the menu with the panel open** and a search up:
      the tab repairs itself and the `…` is back at once, and Find and the
      toggles still work without typing anything first.
- [ ] **A restart with a PDF tab open** after a search: it comes back with
      its pages and every title, no `…` left from the last session, and no
      console line but PdfPane's usual ones.

The two fallback signals rest on five things nobody has measured. Each is
a console line or a look, and each decides whether a signal can fire at
all, or fires when it should not:

- [ ] **Has Sublime scrolled already when PdfPane hears the landing?** —
      a measurement. With the panel open mid-page, press Find and send the
      `landing …` line from *PdfPane: Find diagnostics*. PdfPane records
      `view.viewport_position()` inside the landing's event as where
      Sublime's find put the view. If Sublime centres the found line only
      after the event, that reading is the reader's own position, and the
      restore signal can never fire.
- [ ] **When a set of ours is lost, what does Sublime show?** — a
      measurement, only if you ever see the view jump back to the page
      holding the `…` after a Find: its own landing again, or the
      selection where PdfPane parked it since (which moves to the page of
      the match)? PdfPane counts both as Sublime's undoing.
- [ ] **Where does the second letter search from?** — a measurement.
      ctrl+f on an EMPTY field, type two letters slowly, and send the two
      `landing … right after a keystroke` lines: `predicted=True` on the
      second means it starts from the caret PdfPane put down when the panel
      opened (rule 1's origin); `predicted=False` there sends the tab to
      the prompt, which is the signal working or the model being wrong.
- [ ] **Does typing in a reversed find panel search backward?** Only if
      you have a binding with `"reverse": true` for the find panel: type a
      word into it over a PDF. PdfPane arms no typed signal for such a
      panel.
- [ ] **Can a PDF tab scroll horizontally?** Zoom in (ctrl+=) until the
      page is wider than the tab, then scroll sideways. If it can, press
      Find and scroll sideways at once: the tab must stay on Sublime's
      panel. PdfPane counts a view left at the x Sublime's find scrolled to
      as its undoing, and the reader's own sideways scroll as nothing.
      While zoomed past fit-width: does the view keep its x after a Find,
      or does it jump sideways? PdfPane puts x back like y.

Four more, for the typed signal's count of the field's changes and the
vim check (review of step 6, round 3):

- [ ] **Does `on_modified` fire once per change?** — a measurement, with
      the panel open and *PdfPane: Find diagnostics*: a select-all then one
      typed letter, a paste, ctrl+z in the field, an IME commit (if you use
      one), and the history arrows ↑/↓. For each, send how many `buffer
      modified in` lines it made, and whether a history recall shows a
      `landing …` line.
- [ ] **After the field is emptied, does the next letter never land?** —
      a measurement. Type a letter, delete it, type another, and send the
      `landing …` lines: none right after the second letter means it
      behaves like the very first keystroke (step 0, item 6), which the
      count now assumes.
- [ ] **Can the vim check be felt?** Switching into a PDF tab asks Sublime
      for every plugin file (`find_resources("*.py")`), once per switch.
      With many packages installed, does a switch into a PDF tab ever
      hesitate?

## 7. Before release (M5), and only then

- [ ] `selfcheck.py` still has no automated coverage.
- [ ] "Open PDF" lands at the end of the File menu, because Sublime's own
      File children carry no `id` to anchor against.

---

# Answered

One line each. The reasoning, the measurements and the code they changed are
in `docs/PLAN.md`; this is only an index so nothing looks unasked.

| asked | answer |
| --- | --- |
| Does the right-click menu drop the text entries over BLANK paper? | **Yes** — confirmed 2026-09-11. Word, Line, Sentence, Paragraph, Highlight and *Open the source* are all gone there; Copy keeps *All text on this page* and the note is still offered. |
| …and bring them back in the gap between two rows? | **Yes** — the gate uses the same snap as the press. |
| Does that gate work on an ordinary PDF, not only a SyncTeX one? | **Yes** — every document has indexed on open since 2026-08-29. |
| And before a page's index has arrived? | **The entries are shown**, as designed: not indexed yet is not "no text". |
| What does the menu offer over a figure, and over a table? | **A figure: only *All text on this page*. A table: the text entries**, which is right — a table is text. His follow-up ideas, Copy ▸ Table and Copy ▸ Image, are recorded in `PLAN.md`. |
| Does Sentence on a list without full stops hand over several items? | **Yes, it bites** — confirmed 2026-09-11 on a real document: several items, bullets included. The 2026-08-29 decision to leave it was waiting for exactly this evidence. A finding, not fixed; `PLAN.md` has it. |
| Does `ctrl+z` on a mark saved this session queue its removal, and a second `ctrl+z` call it off? | **Yes.** His follow-up: the undo/redo system could become better — to explore, recorded in `PLAN.md`. |
| Does a long note's tooltip end with *click to read the rest*, and open in full in the panel? | **Yes.** |
| Is a PDF with no annotations untouched — no hands, no tooltips, nothing read? | **Yes.** |
| Does a pending mark survive a plugin reload? | **Yes** — it is mirrored onto the view's settings for exactly this. |
| File ▸ Save on a copy: same pages, same page, same spacing, and does Reload keep both? | **Yes.** |
| Does the save net catch a save from his own binding, on a copy? | **Yes.** The mark was written (152 annotations, one more), the save *"reached this tab and the refusal did not take it"*, the file was snapshotted, and the save was diverted — 279 bytes to a temp file, the PDF never opened for writing. The watcher's `reloading` and the buffer rebuild after it are the known tail, accepted 2026-08-29. |
| Does an escape pressed in another tab reach that tab rather than the prompt? | **Yes.** |
| Does the row merge keep a table's columns apart? | **Yes** — *"tables look normal"*. |
| After a rebuild, does forward search still work? | **Yes** — the index no longer stalls. |
| A path containing a folder like `page12`? | **Fine.** |
| Does `width` apply in a phantom on OUR prompt too? | **Yes, to the pixel** — `element 'input:input'`, a 40 → 160 px cell moved `layout_extent` 136 → 256. And the wide run's height stayed **80**: it replaced the narrow row instead of stacking, so the PhantomSet fix holds in the editor. |
| Can two controls in the prompt each be clicked? | **Yes** — `CLICK pdfpane:probe/left` and `.../right`, each with its own href. |
| Is the console silent when a PDF opens, i.e. does the page syntax parse? | **Yes** — only *"PdfPane: outline: 4 entries"*. |
| Are the page numbers dim, and do they follow a scheme change? | **Yes** — the applied scopes read `text.pdfpane comment.line.page-number.pdfpane`. |
| Does a left click in the strip between pages still focus the pane? | **Yes.** |
| Is `Layout.chrome` intact after the syntax change — zoom, scroll, and a right-click lands on its word? | **Yes.** |
| Do Reload and a deliberate buffer clobber still repair with the syntax assigned? | **Yes.** |
| Can a phantom sit on the LEFT of the find prompt, with typing to its right? | **Yes, and it does not move** — confirmed in the editor 2026-09-08 on PdfPane's own prompt. `Region(0, 0)` holds under typing, so a control there never needs re-placing. That removes the one complaint the M7 design note had about controls in the prompt (*"has to be re-placed as the query changes"*), and makes a left-anchored chip row **better** than the end-anchored design already recorded, not a fallback. |
| Does the input panel's box grow on shift+enter? | **No — measured 2026-09-08, and the two halves disagree, which is the finding.** The CONTENT grows exactly 18 px per line (`layout_extent` 19 → 37 → 55 → 73), and shift+enter really does reach the widget. The BOX does not: *"no matter how many lines I add, the panel does not grow. I also don't get a scroll bar, I need to use my arrow keys or mouse+text_select."* So a multi-line note is typed and edited **blind**, one line visible at a time. The console alone would have said yes. |
| Does anything of PdfPane's leak into a plain input panel? | **No.** The probe's panel sets no `pdf_pane_find_prompt`, and shift+enter inserted a line break rather than being taken by the find prompt's binding — the three-layer mark discipline holds. |
| Does an explicit `width` apply to an inline-block in a PANEL phantom? | **Yes, exactly — measured 2026-09-08 on Sublime's find panel.** A 40px cell and a 160px cell differ by 120 declared px and the panel's `layout_extent` differed by **120.0**, pixel for pixel. The eye agrees: three rows of the same cell form one continuous column and every second column starts at one x. So the find prompt's mode chips get a real fixed-width column, and the padding-only fallback is not needed. |
| What are the page-number line's "two dependents"? | **Its rendered HEIGHT and its position, not its legibility.** The height IS `Layout.chrome`, from which every page offset, scroll target, anchor and click-to-page mapping is derived; the strip it occupies is the only real buffer space in the tab, and the one place a left click reaches Sublime. So it can be recoloured and nothing else — a `comment` scope in a package-local syntax, which every colour scheme dims for free. |
| Is the page number still the fallback for a page that fails to render? | **No, and it had not been for weeks.** `page_html` falls back to the placeholder, and `self.failed` was read in one place — to stop re-requesting the page — so a page that would never arrive was pixel-identical to one arriving in a moment, forever. It has its own sheet and its own status line now. |
| Should Back and Forward be in the right-click menu? | **Yes, and gated** — confirmed 2026-08-29, both show and hide correctly. The principle he named settles the whole menu: *"it is a 'Context' menu, not the command palette."* The palette is searched by name and lists everything; the menu is read in place and shows only what applies here. The palette entries are unchanged. |
| Does indexing every document on open cost anything a reader notices? | **No** — checked on a 782-page file, with the call disabled and enabled. "Speed feels same because the initial load takes some seconds in both cases." The index runs on the text worker in chunks of 64 pages and disappears into a load that was already seconds long. The fallback if a bigger one ever stutters is to sweep outward from the viewport rather than front to back. |
| Does Copy ▸ Sentence come back whole across rows? | **Yes, confirmed against a real thesis 2026-08-29** — row breaks gone and a typesetter's hyphen rejoined. |
| Does it survive `z. B.`, `Abb. 3`, `Dr. Müller`, `3. Kapitel`? | **Yes.** A terminator ends a sentence only before a CAPITAL, and never after a digit, a single letter or one of fifteen abbreviations. Tell me any that still cut short and the list grows. |
| Does a real hyphen survive a row break? | **Yes** — `E-Mail` keeps it. Only a break followed by lower case is rejoined, which in German is close to exact both ways. |
| Is a stext block close enough to a paragraph? | **Confirmed on a two-column page and on headings.** A heading comes back alone; a column can come back whole. Figures and tables are still open, above. |
| Does Save As write an annotated copy? | **Yes, confirmed end to end 2026-08-29.** The dialog opens first time, the copy carries the mark, the original reads clean, a second Save As offers the COPY's name, `ctrl+s` on the copy commits in place, and a read-only target is refused by Sublime before it reaches us. |
| Does `set_name` clear `file_name()`? | **Yes, measured in the console** — `before '...nametest.txt' ''` / `after None 'zzz'`, the same on an ordinary opened file and on a PdfPane tab. So naming a tab detaches it from its file and every caller must retarget after. It is what broke SublimeLinter's `on_post_save_async` on `open(None)`. |
| Why did a keystroke within a second of a save do nothing? | Sublime **watches the file a view is pointed at**, and the marks were written into the document while the tab still named it — so the watcher reloaded a second later and took the command with it. Diverting before the write fixes it; the reload still comes and no longer swallows anything. |
| Do a retarget's load and the watcher's look the same? | No, and the difference is the whole diagnosis: a retarget's load **does not report as a reload** (`on_reload` never fires) while the watcher's prints `reloading <path>`. |
| Do the 2026-08-28 correctness fixes hold on a fresh profile? | Yes, three of three. `ctrl+s` over a mark writes with **no Save As dialog** and `ctrl+z` brings it back; `ctrl+shift+s` named the count and wrote nothing — superseded 2026-08-29, when Save As learned to write a copy and the key was unbound so Sublime's own runs; an edited note survives the first keystroke. |
| Does refusing File ▸ Save As work? | **No, and it never could.** `prompt_save_as` is dispatched as a command and still reaches neither hook, exactly as `save` does. Refusing was the wrong goal anyway: both File entries should use our own save logic — `PLAN.md` item 2. |
| Does Sublime rename the view before or after `on_pre_save`? | **Before** — measured with `log_commands`, the hook saw `pdf_pane_path` and `file_name()` pointing at two different files. So a Save As **can** be told from a Save, by the comparison `_pdf_of` already makes, and the *save a copy* feature is unblocked. |
| What did a Save As do before that? | Nothing, and then damage. `_pdf_of` returned `None`, so no flush, no snapshot and no diversion — and Sublime wrote **223 bytes of ` 1 / 28`** into a file called `.pdf`, over whatever was at that path. The original was untouched. |
| Does a note on top of a link steal the press? | It did, and no longer does — `click()` asks `annot_at` first. Only annotations carrying text get that far, so a bare highlight over linked text still follows the link. The tooltip half is open, above. |
| Does PdfPane show who made a mark, and when? | It does now. `/T` and `/M` were never read — the script asked for kind, rects, contents and colour and stopped. Both surfaces carry a byline, the panel spelled out with the time of day, and an edit still changes the annotation in place. Confirmed in the editor 2026-08-28. |
| Why was the note's first line easy to miss? | The heading ran on after a colon, so with a byline the note began mid-caption. The heading takes its own line now, byline or not. |
| Do regions draw on the minimap? | **Yes, measured** — the claim had only ever been inferred from `HIDE_ON_MINIMAP` existing as an opt-out. Four sets, one carrying that flag as a control: the three ordinary sets appeared, the flagged one did not. `DRAW_NO_FILL` leaves an outline; a second scope is a different colour. |
| Is a minimap mark worth having at all? | **No, and the idea is closed.** The minimap renders the BUFFER; a phantom is drawn between lines and never appears there. So a mark can only land on the `xx / xx` line — nine characters wide, one line out of hundreds. Built, looked at, reverted the same day. |
| Can a minimap mark be clicked to reach it? | **No.** The minimap is a slider: a click steps the view in that direction, a drag scrolls. So a mark is an indicator the reader scrolls to, never a target — and they are small. That decides what a document map can be, not whether it is possible. |
| Do annotations made elsewhere read correctly? | Yes, all five checks, 2026-08-28: the tooltip wraps near the pointer, a click opens the panel and reuses it, a removal strikes through and commits on `ctrl+s`, an edit changes the text in place, and a note's own line breaks survive into tooltip, panel and prompt. |
| Why did the note panel look highlighted? | Sublime's `replace` leaves the selection over what it wrote. Cleared now — a reading surface selects nothing until the reader does. Same shape as the note prompt arriving fully selected. |
| Does the interim Save As guard hold? | Yes, confirmed in the editor 2026-08-28. Nothing is written to the chosen path, the status bar says why, the tab comes back on the original document at the page you were reading, and `ctrl+s` afterwards still commits marks normally. |
| Does an encrypted PDF prompt for its password? | Yes — after a fix. `except PasswordRequired` failed to catch one, because Sublime reloads modules singly and `importlib.reload` makes new class objects: the imported name was the *previous* class. Every renderer exception is named through the module now, and `test_wiring.py` fails the build if any module catches another's by a bare name. |
| Why has that document no working hyperlinks? | It has none. Zero `/Link` annotations — not the encryption, not the permissions, both measured. Printing to PDF flattens them. `mutool show … grep \| grep -c "/Subtype */Link"` counts them without PdfPane. |
| Does reopening walk the page backwards? | It did — a ratchet: the restore parked on the boundary between two pages, and `chrome` is an estimate until Sublime's first real layout reading moves every offset. Jumps land on the top of the page's *image* now. |
| Why did Go to page never hear its `enter`? | Sublime keeps **one** input-panel view per window and hands it to every `show_input_panel`. Our prompt's mark was left on it. Three holders now: the mark comes off every close route, commands ask the live prompt whether it owns the widget, and a stray mark is erased when the widget takes focus. |
| Does File ▸ Save reach `on_text_command`? | **No** — measured with `log_commands`. A menu dispatch never reaches the hook, so the refusal is a blacklist of command names and the guarantee lives in `on_pre_save`/`on_post_save`. The write is now *diverted* to a throwaway file rather than undone. |
| Does putting the tab's name back clobber the buffer? | Yes, and Sublime does not call it a reload. Three holders: the diversion repairs after the retarget, `PdfPane: Reload` rebuilds whenever the shape is wrong, and a tab repairs itself on activation. The shape check is on `poll()`'s tick, **before** any measurement is read off it — `calibrate()` was being handed a clobbered buffer's height. |
| Did the find entries ever work on a find input? | **No, and the old "it works" line here was wrong** — carried forward unchecked into this index on 2026-08-28 and caught the same day from the editor, which showed only Sublime's cut/copy/paste. Sublime merges menu files by NAME, and a widget uses `Widget Context.sublime-menu`; ours were in `Context.sublime-menu`, which a widget never reads. They are in the right file now, and `Context.sublime-menu` is deleted: a PdfPane tab names its own, a widget names Sublime's, and an ordinary file should see nothing of ours. |
| Does every menu entry appear only where it applies? | Yes, confirmed over a word, a link, a highlight, a note, blank paper and the grey margin. The gate is `is_visible()` and nothing else — a menu item has no context key — and it holds down to the Poppler case, where all that survives is `Copy ▸ All text on this page`. |
| Do the find entries reach a find input, with ticks? | Yes, once they were moved to `Widget Context.sublime-menu`. And **`"checkbox": true` does render in a context menu** — the open unknown when they were built. The three modes carry a tick when on; the three actions carry none. |
| What does a Poppler tab offer? | One entry, and that is correct: no searching, links, annotations, outline, dark mode or SyncTeX, so every other entry would have refused. It was indistinguishable from broken until the tab started saying `view only (poppler)` in the status bar and naming the six in the console. |
| Can a package-local file replace the whole context menu? | Yes. Setting `context_menu` to `PdfPane Context.sublime-menu` on the view replaced Sublime's menu outright — no Cut/Copy/Paste, no Goto Definition, no Sublime Merge. It was undocumented for a package-local file. That is what lets a PDF page carry only entries that mean something over an image. |
| Does the click event survive a submenu? | Yes — a command nested in `"children"` gets the same `{x, y, text_point}` as one at the top level, so `Copy ▸` can know what it is over. |
| Does an empty submenu hide itself? | **No.** A parent carries a caption and no command, so nothing can gate it, and it is drawn with every child hidden. Children ARE dynamic — each is a real command with `is_visible()`; the parent is the exception. Hence `All text on this page`, keyed to the page being read rather than the one pressed, so it is right even over the grey margin. |
| Do the find panel's buttons dispatch anything? | Nothing at all — the log is empty when you click them. They cannot be repaired, which is why the find UI is `show_input_panel` and why the actions moved to the right-click menu. |
| Can a find input carry a phantom? | Yes. `LAYOUT_INLINE` renders on the same line and the input stays one line tall; `LAYOUT_BLOCK` grows it. A click reaches us, typing is unaffected, `enter` still walks. So controls in the prompt are a decision, not a question. |
| Does a `title` with a newline render one label per line? | Yes — it is what lets a tooltip hold a whole note, and the tooltip is the only text this package can place near the pointer. |
| Does a press on a phantom report where it landed? | Yes: `{button, modifier_keys, x, y}`, shift included. That is what unlocked M8 and deleted the arming machine. |
| Does a **menu** invocation carry coordinates? | Yes — and an undocumented `text_point`, whose row is the page. So a menu item can act on the word that was right-clicked. |
| Does a `button1` mousemap fire over a page? | No, anchor or not. Button **2** does, with coordinates, and a `press_command` on it pre-empts the menu — so the plain gesture must stay Sublime's. |
| Does a right-click focus the tab? | From any pixel, page or grey margin. That is why the left-margin focus strip was deleted: *"nobody will notice it anyway"*. |
| Can a popup be the table of contents? | **Withdrawn, not measured.** `update_popup` takes content only, so a popup can never be re-aimed; the only focus-loss preservation in the API is auto-complete's; and the placement fix is build 4121, above our 4107 floor. The three probe commands stay in the self-check as platform measurements, but nothing waits on them. |
| Does a written annotation show in other readers? | Yes — confirmed in another reader 2026-08-27, so what PdfPane writes carries a usable appearance stream and nothing has to build `/AP` by hand. |
| Is the build floor high enough for the mousemap `"context"` key? | Not needed. `Example.sublime-mousemap` is a file to copy, not shipped behaviour, and it carries the caveat: the key needs build 4151, and a reader on 4107–4150 is told to bind an unused gesture. |

## Standing platform facts

Not checks — facts about minihtml on one build, which is why they stay:

- The later of two overlapping click targets takes the press. Since M8 a
  press carries its own coordinates, so this no longer decides *what is
  clicked* — it still decides which **tooltip** shows, because a `title`
  belongs to an element rather than to a point.
- Forty rows on one page all answer, when they are written top to bottom.
- The gap between two pages is real buffer space, and the only place in the
  tab where button 1 reaches Sublime. A click there focuses natively.
- **A declared `width` on an inline-block inside a `LAYOUT_BLOCK` phantom in
  a PANEL is honoured to the pixel** — 120 px declared, 120.0 px measured.
  So a fixed-width column is a real layout tool there, not an approximation.
- **`color(var(--foreground) a(0.12))` renders in a panel phantom.** The
  colour-scheme variables and the `color()` adjusters the review found in
  §02 do reach a phantom attached to a widget — this is the first use of any
  of them in the package, and it means a control can take the reader's own
  accent instead of a literal computed in Python.
- **Phantom text is not selectable.** In a find panel carrying one, only the
  query selects; the phantom's own rows do not. So a phantom can never be a
  place to copy text out of.
- **An input panel's BOX is sized to one line, whatever its content.** Typed
  or inserted newlines grow `layout_extent` by a line height each and the
  widget shows none of it: no growth, **no scrollbar**, and the only way to
  reach the other lines is the arrow keys or a mouse selection. But a
  `LAYOUT_BLOCK` **phantom** in the same panel DOES make it taller — the
  width probe's two phantom rows were both visible under the query. So the
  box follows phantoms and not text, which is the asymmetry any multi-line
  prompt has to be designed around.
- **A new `PhantomSet` with an existing key does NOT erase the old one's
  phantoms.** A set only owns what it put up itself, so a second one stacks
  rather than replaces — and if something holds the first alive it will
  never collect and never erase either. Keep and reuse ONE per view.
