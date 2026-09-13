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

Nothing here can be answered headlessly. **704 tests and 19 probes cannot
open a window.**

**Where the project is.** M0–M4b, M7 and M8 are done, and so is every one
of the five items in §08 of the UX review of 2026-08-28 — its whole ordered
plan, ending with the page-number line and the two measurements on
2026-09-07.

**Sublime's native find panel came into PdfPane on 2026-09-13**, in steps 1
to 6 of `docs/PLAN.md`, *"Where 2026-09-11 left it"*, item 1, and step 7
wrote its docs. Section 8 gathers every editor check it needs, in the order
of one sitting; it replaces what were sections 8 to 11, whose numbers are
retired. Section 4, the presses in the find prompt, was dropped on
2026-09-12 when the native panel became the only find UI; the numbers of
the other sections are kept, so references to sections 5 to 7 stay right.
Everything else can be done in any order: section 5 checks the failed page
and search on `tests/fixtures/verify.pdf` page 69, and section 6 checks
Sentence over a real list.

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
      nothing of ours. With the find panel open and the focus in the tab,
      the first escape clears the highlights and leaves the panel open, and
      a second closes it; with the focus in the panel, one escape does both.
- [ ] **F3 walks in a PDF tab again** (restored 2026-09-12, lost in the same
      commit). Search, then click the page's margin so the focus is in the
      tab, and press f3 / shift+f3 there: next / previous match. Then escape,
      and f3 once more: it re-finds — the find field's query is searched
      again and its first match highlighted (since the native find panel,
      your choice of 2026-09-12). With the find field emptied, f3 opens find.
      **Log:** in the diagnostics (section 8), `act next` for each f3.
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

## 8. Sublime's find panel over a PDF, and what came with it — new, 2026-09-13

`docs/PLAN.md`, item 1, steps 1 to 6 (design B′), all built on 2026-09-13.
ctrl+f in a PDF tab opens **Sublime's own find panel**, with no setting. Its
buttons dispatch nothing, so PdfPane puts a folded, hidden line of decoys on
the page line of the search, reads which button or toggle you pressed from
where Sublime's find lands on it, and runs its own search. Two things came
with it: the page-number lines are empty and each page has a title instead
(step 1), and every PDF tab wears a colour scheme PdfPane writes from yours,
which hides what Sublime paints on the hidden line (step 4). Every piece was
measured on Windows, build 4200, in the NativeFindProbe rounds; this is the
first time it runs inside PdfPane.

This section gathers what were sections 8 to 11, in the order of one
sitting, grouped by what you have open. **8a** needs an old checkout, so do
it first or last; **8g** sends a tab to the prompt and **8i** needs a
restart, so they come late.

**The console closes the find panel.** Opening it takes the panel's place,
and PdfPane then does what it does for any panel that replaces find: it
disarms rule 1, drops the calibration and parks the selection as for a
closed panel. That changes what the next check measures. So open the
console only between checks, then close it and press ctrl+f again before
the next one. Checks marked **[panel]** are the ones this matters for. The
command palette is an overlay and leaves the panel alone.

**Two instruments.**
- *The diagnostics* is **PdfPane: Find diagnostics** in the palette, run
  after a check. It opens a report in a new
  tab whose trace holds the last 60 events, oldest first. A landing reads
  `landing (a, b): <verb> -- <why> (anomaly=… predicted=… continued=…)`,
  where the verb is `next`, `prev`, `all`, `research` or `stray`.
- *PdfPane: Self-check* now says in its first section, on a line starting
  `find UI`, which find UI the PDF tabs use: `Sublime's find panel`, or
  PdfPane's prompt and why.

Each check says what a working run looks like, then **Log:**, the line that
answers it; *none* means your eye is the answer.

### 8a. The gaps, on the build before the titles

- [ ] **The gaps did not move.** On one real document, with the same window
      size, zoom and editor font, read `window.active_view().layout_extent()`
      in the console on f9626b8 and again on this build. To run f9626b8
      without touching your checkout, export it from the repository with
      `git archive f9626b8 | tar -x -C <an empty folder>`; then, with
      Sublime closed, point the `PdfPane` junction in your Packages folder
      at that folder for the one reading, and back afterwards. **Working:** the
      two readings are identical: a title costs its line no height.
      **Log:** the two printed pairs.

### 8b. One PDF tab, nothing searched: the titles and the scheme

`tests/fixtures/verify.pdf`, which has an outline, and `slides.pdf`, which
has none. Start on Breakers.

- [ ] **Breakers, then Mariana.** **Working:** a PDF tab looks exactly as
      before, the same colour around and between the pages and the same
      title colour. **Log:**
      `window.active_view().settings().get("color_scheme")` names a file
      in `Packages/User/PdfPane/`, and the console has no *"Unable to
      find"*.
- [ ] **The titles sit at the bottom of the strip**, just above the paper,
      and **follow a change of the editor's font size**: `font_size` in
      your Preferences, not ctrl+plus, which zooms the PDF. At a small font
      (line height 13) the title drops to 10 px. **Working:** nothing jumps,
      and no gap between pages changes. **Log:** none.
- [ ] **A dark scheme**, and scheme-matched dark mode. **Working:** the
      title reads as quieter than the page and is still legible. **Log:**
      none.
- [ ] **A document with no outline** (`slides.pdf`). **Working:** every
      title reads `page N of M` alone, with no `·`. **Log:** none.
- [ ] **A very long section title**, or a window narrowed until one is cut.
      **Working:** it ends at a word with `…`, raises no horizontal
      scrollbar at fit-width, and shows whole as a tooltip on hover. The
      tooltip is a `title` on a `div`, which has never been measured (only
      on an `<a>` and a bare `<img>`); if none appears, that is the answer,
      and README's *"shown whole on hover"* (What it does) changes.
      **Log:** none.
- [ ] **A cut keeps the last whole word that fits** (fixed 2026-09-13), in a
      title and in the status bar's section. **Working:** when a word ends
      right where the room runs out, it stays: *"2.1 Estimation of the
      parameters under uncertainty"* on a page with room for exactly *"2.1
      Estimation of the parameters"* reads that, not *"2.1 Estimation of
      the…"*. **Log:** none.
- [ ] **A narrow centred page** (Fit page, or a portrait page in a wide
      window). **Working:** the title starts at the paper's left edge, not
      the window's. **Log:** none.
- [ ] **With `"debug": true`, an ordinary document at fit-width.**
      **Working:** no console line *"a page title ran … px past its page"*.
      One there means the layout measured wider than the paper and its pad
      for a reason that is not a title, and every title is being cut
      shorter than it needs to be. **Log:** that line; send it.
- [ ] **Nothing is printed on every activation.** Move between a PDF tab
      and another tab a few times. **Log:** no PdfPane line for it.
- [ ] **A switch between schemes** with a PDF tab open. **Working:** the tab
      follows about a second after you settle on a scheme, a second and a
      half the first time that scheme is used; in scheme-matched dark mode
      the paper follows in the same moment. **Log:** nothing in the
      console.
- [ ] **UI: Select Color Scheme does not list the generated files** (they
      are `.hidden-color-scheme` since the second build of step 4). The
      first build wrote `.sublime-color-scheme` files into the same folder,
      and those DO show there: delete them by hand, once. **Log:** none.
- [ ] **Hovering schemes in the picker**, then keeping one. **Working:**
      `Packages/User/PdfPane/` gains at most the file of the scheme kept,
      not one per scheme hovered, and none at all after escape. **Log:**
      the folder's listing.
- [ ] **`"auto"` with an OS switch** (`"color_scheme": "auto"` in your
      Preferences). **Working:** the tab follows the OS like any other tab;
      in scheme-matched dark mode the paper follows once the tab is next
      activated. **Log:** the tab's own settings read `"auto"`, with
      `light_color_scheme` and `dark_color_scheme` naming two files in
      `Packages/User/PdfPane/`.
- [ ] **The panel switcher** lists no `pdfpane_scheme` panel: the scheme is
      read through output panels created unlisted and never shown. **Log:**
      none.
- [ ] **`PdfPane: Probe the minimap`** on a PDF tab. **Working:** the four
      sets still show in their four colours. The generated scheme has no
      rule for `region.bluish` and the others, and what Sublime draws then
      has not been looked at. **Log:** none.

### 8c. The find panel over one PDF tab

A long document at fit-width, the panel opened with ctrl+f.

- [ ] [panel] **Opening the panel moves nothing.** ctrl+f with a query already in
      the field. **Working:** no match is stepped to and the view stays
      where it is. **Log:** a `landing …` line ending `[calibration N]`
      right after opening (the one find PdfPane runs to read the toggles),
      and no `act` line after it.
- [ ] [panel] **Typing mid-page.** Scroll to the middle of a page, so that no gap
      between pages is on screen, and type a word, slowly, then fast.
      **Working:** the view does not move, not even for one frame; once you
      stop, the first match from that page on is highlighted and scrolled
      to. **Log:** `landing … right after a keystroke`, then `act
      research`.
- [ ] [panel] **The buttons.** Find and Find Prev. **Working:** each click one match
      forward or back, two quick clicks two matches, in the order clicked;
      the view goes to the match and never visibly to a gap first. **Log:**
      one `landing …: next` or `: prev` per click.
- [ ] [panel] **The toggles.** Case, whole word, and regex on a query with a
      metacharacter: `colou?r` finds nothing literally in ordinary prose,
      and *colour* and *color* as a regex. **Working:** each click searches
      again with the option, from the page you are on. It is also the check
      that Sublime's regex engine agrees with the one PdfPane builds the
      decoys with. **Log:** `landing …: research`; if the regex toggle does
      not change what is found, send the diagnostics.
- [ ] [panel] **Options set elsewhere.** Turn regex on in the find panel of a code
      tab, go back to the PDF, press enter on the same query. **Working:**
      the search is a regex search. **Log:** the `[calibration N]` landing
      when the panel opened.
- [ ] [panel] **Find All**, the button and its key. **Working:** the status bar
      counts every match in the document. **Log:** `landing …: all`, and
      for the key a `pre find_all` line before it.
- [ ] [panel] **enter, shift+enter and F3 in the panel, F3 and shift+F3 in the
      tab.** **Working:** they walk exactly as Find and Find Prev do: the
      same matches, in the same order. **Log:** `pdf_pane_find_step ran`
      for a key in the panel, and `act next` or `act prev` for each.
- Escape, then F3, is section 3's F3 check: do it here.
- [ ] **The Find menu's Find Next and Find Previous**, the panel closed.
      **Working:** each press one match forward or back, like F3 and
      shift+F3, Find Previous too from its first press. **Log:** `landing
      …: next` or `: prev`, with no `pre` line: a menu reaches no hook.
- [ ] [panel] **Find ▸ Find… from the menu**, with nothing searched yet in the tab,
      then a toggle and Find Prev. **Working:** the toggle searches again,
      Find Prev steps back. **Log:** `landing …: research`, then `: prev`.
- [ ] **The console in the find panel's place.** Search, open the console
      (View ▸ Show Console) while the panel is up, close it, then Find ▸
      Find… from the menu. **Working:** the field shows your query, never a
      string of look-alike copies of it. **Log:** none.
- [ ] [panel] **The hidden line stays hidden.** After every kind of press above.
      **Working:** a `…` after the title of the page holding the search,
      on that one line (three faint dots on a dark scheme, grey ones on a
      light one), and nothing else of it: no highlight, no selection, no
      caret. **Log:** none.
- [ ] [panel] **Removing it, watched for a one-frame flash.** With the search's
      page line on screen, empty the find field. **Working:** the `…` goes,
      and the title and the page beside it never blink. **Log:** none.
- [ ] [panel] **Edit ▸ Undo from the menu, the panel open and a search up** (it can
      take back the hidden line). **Working:** the tab repairs itself within
      an eighth of a second, without a visible flash, the `…` is back at
      once, and Find and the toggles still work without typing anything
      first. **Log:** `PdfPane: the buffer of … is not one line per page any
      more -- rebuilding it`, once.
- [ ] [panel] **Nothing steps by itself.** PdfPane's own edits of the hidden line
      also move the selection. **Working:** while typing, and when the
      search moves to another page, no step you did not ask for. **Log:** no
      `act next` or `act prev` you did not press.
- [ ] [panel] **A click far from the search's page line.** With the panel open,
      click in the strip beside a title several pages from the match, and
      press left or right arrow. **Working:** the view does not jump to the
      page holding the search. Then the same with the panel closed, and
      tell me what it does. **Log:** a `stray` landing at most, and no
      `act`.
- [ ] [panel] **The last page.** A match in the lower half of the last page.
      **Working:** the view goes there once and stays. **Log:** the
      diagnostics hold no line *"a view restore lost its retry too"*.
- [ ] [panel] **In selection, on and off.** Turn In Selection on, then press a
      toggle (case, say) and type a letter. **Working:** the status bar
      says *"PdfPane: In selection means nothing in a PDF"*, the search runs
      again, and the options stay as they were; turned off, no message, and
      the toggles work as before. **Log:** a `landing …` line whose reason
      says `the current set`.
- [ ] [panel] **A double-click across the fold**, and a triple-click on the page
      line holding the `…`. **Working:** nothing is searched or stepped, and
      the `…` stays one `…`. **Log:** `stray` landings, and no `act`.
- [ ] **ctrl+c, then ctrl+x, on the host line.** Click beside the title of
      the page holding the `…` so the caret is there. **Working:** the
      status bar says *"PdfPane: Nothing is selected on the page;
      right-click a word to copy a sentence or paragraph"*, and the
      clipboard holds what it held. That needs Sublime to let the command
      hook replace `copy` and `cut`, measured for `undo` and not for these;
      if the decoys land on the clipboard, that is the answer, and README's
      ctrl+c / ctrl+x bullet (The find panel) changes. Edit ▸ Copy from the
      menu is known to copy the hidden line. **Log:**
      `sublime.get_clipboard()` in the console.
- [ ] **The fold keys**, with a search up: ctrl+shift+[ (fold) and
      ctrl+shift+] (unfold), each with the caret on the host line and on
      another page line; ctrl+k ctrl+1 (fold by level), ctrl+k ctrl+j
      (unfold all) and ctrl+k ctrl+t (fold tag attributes). **Working:**
      none of them does anything: the `…` stays folded, nothing else
      folds, and no page moves; if one does, README's fold bullet (The
      find panel) changes. The same hook question as copy. Edit ▸ Code
      Folding from the menu reaches no hook and is not part of this.
      **Log:** none.
- [ ] **ctrl+h** in a PDF tab. **Working:** the find panel opens, not the
      replace panel, and the status bar says *"PdfPane is a reader; nothing
      to replace"*. The same hook question, for `show_panel`; if the
      replace panel opens, README's ctrl+h bullet changes. **Log:** the
      status bar.
- [ ] **ctrl+i and shift+ctrl+i** in a PDF tab. **Working:** they open the
      find panel, as ctrl+f does. With the focus in the find field they are
      Sublime's own and open its incremental find over the PDF: tell me
      what that does. **Log:** none.
- [ ] [panel] **alt+f3 (Find All Under)**, once with the focus in the tab and once
      in the find field, with the panel open and closed. **Working:** the
      field's query is searched from the FIRST page and its first match
      shown (your decision of 2026-09-13); with the field empty, find opens,
      as F3 does. The press in the field reaches PdfPane only if Sublime
      lets the hook replace `find_all_under`, the same hook question as
      copy. Find All, the count, stays on the panel's button and in the
      palette. **Log:** `act first`; from the field, `find_all_under: answered
      with a replacement` before it.
- [ ] **Find ▸ Quick Find All from the menu** in a PDF tab. It reaches no
      hook: Sublime runs its own Find All Under over the hidden line, and
      if that selects several matches, PdfPane counts them as Find All.
      Tell me what it does. **Log:** `landing …: all`, or a `stray`.
- [ ] **ctrl+d (Quick Add).** **Working:** the status bar says *"PdfPane:
      Quick Add Next, which needs a text selection"* and nothing is
      selected; if Sublime's Quick Add runs instead, README's Find Under /
      Quick Add bullet changes. **Log:** `find_under_expand: answered with a replacement`.

### 8d. Measurements with the panel open: send me the lines

None of these has a right look; each is a question about Sublime that
decides whether a fallback signal can fire, or fires when it should not.

- [ ] [panel] **Where does typing search from?** ctrl+f on an EMPTY field, type a
      word slowly, one letter at a time, and send the `landing … right after
      a keystroke` lines. The first letter never lands. On the second,
      `predicted=True` means it searched from the caret PdfPane put down
      when the panel opened (rule 1's origin); `predicted=False` there sends
      the tab to the prompt, which is the signal working or the model being
      wrong. On later letters `predicted=False` is only recorded: Sublime
      then searches somewhere the plan did not predict. Opened with a
      query, no letter is a signal. If a tab falls back while you type
      normally, send the diagnostics. **Log:** the `landing … right after a
      keystroke` lines, one per letter after the first.
- [ ] [panel] **When does Sublime report a selection change?** Run
      `sublime.log_commands(True)` in the console first, close it, then
      ctrl+f and search; then send the diagnostics. Its `landing
      …` lines show whether an event of PdfPane's own edits and parks ever
      reached the handler (it should not), and whether the calibration's
      landing arrived at all (a `[calibration N]` line right after opening
      the panel). **Log:** the `landing …` lines, and the `[calibration N]`
      one.
- [ ] [panel] **A find that never reports its landing.** Press Find five times.
      **Log:** five `landing …: next` lines; fewer means Sublime sometimes
      applies a find without telling the plugin.
- [ ] [panel] **In Selection and Find Prev.** Turn In Selection on and press Find
      Prev. **Log:** the `landing …` line should end in `anomaly=True`; `:
      prev --` with `anomaly=False` means the closed-panel reading took it.
- [ ] [panel] **Has Sublime scrolled already when PdfPane hears the landing?**
      Mid-page, press Find. PdfPane records `view.viewport_position()`
      inside the landing's event as where Sublime's find put the view; if
      Sublime centres the found line only after the event, that reading is
      your own position and the restore signal can never fire. **Log:** the
      `landing …` line.
- [ ] [panel] **When a set of ours is lost, what does Sublime show?** Only if you
      ever see the view jump back to the page holding the `…` after a Find:
      is it Sublime's own landing again, or the selection where PdfPane
      parked it since (which moves to the page of the match)? PdfPane counts
      both as Sublime undoing it. **Log:** the diagnostics, right after.
- [ ] [panel] **Does `on_modified` fire once per change?** A select-all then one
      typed letter, a paste, ctrl+z in the field, an IME commit if you use
      one, and the history arrows ↑/↓. **Log:** for each, how many `buffer
      modified in` lines it made, and whether a history recall shows a
      `landing …` line.
- [ ] [panel] **After the field is emptied, does the next letter never land?** Type
      a letter, delete it, type another. **Log:** no `landing …` right
      after the second letter means it behaves like the very first
      keystroke, which the typed signal's count assumes.
- [ ] [panel] **A keystroke between the field activating and the next tick.** Open
      Find ▸ Find… from the menu and type at once, as fast as you can.
      **Working:** the query comes out as typed. PdfPane shows the panel
      again a tick after the field activates, which selects the field's
      text; a keystroke landing before that would be overwritten. **Log:**
      none.
- [ ] **Folding what is folded already.** With a search up, run
      `v = window.active_view(); r = v.folded_regions()[0]; s = list(v.sel()); v.fold(r); print(s, list(v.sel()))`
      and send the line: do the two selections differ? PdfPane no longer
      folds a region that is folded already, in case they do. Opening the
      console parks the selection first, which does not matter here: both
      selections are read after it. **Log:** the printed line.
- [ ] [panel] **Can a PDF tab scroll horizontally?** Zoom in (ctrl+=) until the page
      is wider than the tab, then scroll sideways. If it can, press Find and
      scroll sideways at once: the tab must stay on Sublime's panel, since a
      view left at the x Sublime's find scrolled to counts as its undoing,
      and your own sideways scroll as nothing. And zoomed past fit-width:
      does the view keep its x after a Find, or jump sideways? PdfPane puts
      x back like y. **Log:** no `fallback to the prompt` line.
- [ ] **The real bottom**, at fit-width and zoomed in (with a horizontal
      scrollbar):
      `v = window.active_view(); v.set_viewport_position((0, 1e9), False); print(v.viewport_position()[1], v.layout_extent()[1] - v.viewport_extent()[1])`
      Are the two numbers equal, and within how many px? Then zoom (ctrl+=)
      and run it again at once: has `layout_extent` moved yet? **Log:** the
      printed numbers.
- [ ] **Is a View a new object every time?**
      `window.views()[0] is window.views()[0]` should print `False`, and
      `==` should print `True`. PdfPane compares tabs by id because of it.
      **Log:** the two printed values.
- [ ] [panel] **Does typing in a reversed find panel search backward?** Only if you
      have a binding with `"reverse": true` for the find panel: type a word
      into it over a PDF. PdfPane arms no typed signal for such a panel.
      **Log:** the `landing …` lines.

### 8e. Two PDF tabs

- [ ] [panel] **Two PDF tabs, the panel open.** Search in one, then click into the
      other and press a toggle (case, say). **Working:** the second tab is
      searched again with it, not stepped; the focus stays in the tab, so
      space scrolls and the query in the field stays; back in the first, F3
      finds there again; no `…` is left on the tab you left. PdfPane shows
      the panel again for the new tab, and whether rule 1's origin survives
      that is unmeasured: a step instead of a new search means it does not.
      **Log:** `activated: … -> target is this tab`, then `landing …:
      research` for the toggle, not `next`.
- [ ] [panel] **Two PDFs side by side**, the panel open. **Working:** every click
      between them leaves the focus in the tab clicked, never in the find
      field. **Log:** none.
- [ ] [panel] **Does PdfPane's own show_panel reach the command hooks?** With the
      panel open, click into the other PDF tab, then send the diagnostics.
      **Log:** is there an `on_window_command saw show_panel` line right
      after the tab switch? PdfPane no longer depends on it, but a "no"
      means the diagnostics miss those.
- [ ] [panel] **A tab closed in front of others.** With the panel open and three
      PDF tabs, close the one in front so Sublime moves to another.
      **Working:** the panel ends on the tab in front, once, the focus in
      it, with no flicker of the find field. (Its restart half is in 8i.)
      **Log:** an `activated: … -> target is this tab` line for the tab in
      front, and none after it for another tab.

### 8f. A second window

- [ ] **A project with a scheme of its own** in one window, and a PDF tab
      in a second window without it. **Working:** each PDF tab wears its
      own window's scheme, and moving between the windows repaints
      neither: the reason the files are named by colour rather than one
      `Pages` file. **Log:** each tab's `settings().get("color_scheme")`
      names a different file.

### 8g. The fallback to the prompt, forced

A tab sent to PdfPane's find prompt stays there until it is reopened,
Sublime restarts, or *PdfPane: Try the native find panel again* is run.

- [ ] [panel] **The fallback.** No real one has ever been seen, so start it
      by hand. The console would close the panel, so the call waits five
      seconds: with a search up in the PDF tab, run
      `import PdfPane.findui as F; v = window.active_view(); sublime.set_timeout(lambda: F.fall_back(v, "a test"), 5000)`
      in the console, close it, and press ctrl+f within the five seconds.
      **Working:** the status bar says *"PdfPane: Sublime's
      find panel behaved in a way build 4200 on Windows was not measured
      for; this tab uses PdfPane's find prompt"*, the `…` goes, and the
      find panel over that tab closes at once with the highlights still up
      (your decision of 2026-09-13). Then ctrl+f and ctrl+i open the prompt,
      F3 walks the search that was up, and alt+f3 walks the prompt's search
      from the first page. **Log:** the console prints the
      same sentence, *"The evidence: a test"*, and the trace before it.
- [ ] **The self-check names it.** Run *PdfPane: Self-check* now.
      **Working:** its first section has a line starting `find UI` and
      ending `Sublime's find panel`, then one with `uses PdfPane's find
      prompt:` and the reason, then `its evidence: a test` under it. The
      pasteable line at the top carries `find=panel,1-on-prompt`.
      **Log:** the self-check tab.
- [ ] **And back.** *PdfPane: Try the native find panel again*. **Working:**
      the panel comes back on the next ctrl+f; in a tab that never fell back
      the entry is greyed; a new self-check's `find UI` line ends
      `Sublime's find panel`, with nothing under it. **Log:** the status bar says *"PdfPane:
      this tab uses Sublime's find panel again"*.

### 8h. A vim mode

- [ ] **Vintage** (your check): take `"Vintage"` out of `ignored_packages`.
      **Working:** ctrl+f in a PDF tab opens the prompt and says *"PdfPane:
      Vintage is on, whose n, N and / search the buffer themselves; this
      tab uses PdfPane's find prompt"*, and *PdfPane: Self-check* reads
      a `find UI` line with `PdfPane's find prompt, in every PDF tab: Vintage
      is on`.
      With Vintage ignored again, ctrl+f in a tab opened after that opens
      Sublime's panel. PdfPane tells them apart by `ignored_packages` and by
      the package having plugin files in `find_resources("*.py")`; if
      Vintage is enabled and the native panel still opens, that is the
      answer. **Log:** the status bar and the self-check.
- [ ] **Can the vim check be felt?** Switching into a PDF tab asks Sublime
      for every plugin file (`find_resources("*.py")`), once per switch.
      **Working:** with many packages installed, a switch into a PDF tab
      never hesitates. **Log:** none.

### 8i. A restart, and clones

Before restarting: search in a PDF tab, keep two other PDF tabs open (8e's
restart half), and make a clone of the searched one with File ▸ New View
into File.

- [ ] **A clone, before any restart** — a measurement. What does the clone
      show? PdfPane attaches its viewer to a tab only when it opens a PDF
      and when the plugin loads, so a clone made during a session is
      expected to show the empty page lines and no pages until the next
      restart. And with the clone in front, in the console,
      `view.settings().get("pdf_pane"), view.settings().get("color_scheme")`:
      both should come back as the first tab's; if not, the clone is no
      PdfPane tab even after a restart. **Log:** that line's answer; the
      look answers the rest.
- [ ] **The restart.** **Working:** every tab comes back with its pages, its
      titles and its scheme, no `…` left from the last session, and the
      panel, if open, ends on the tab in front once, the focus in it, with
      no flicker of the find field. **Log:** no *"Unable to find"*, and no
      console line but PdfPane's usual ones.
- [ ] [panel] **Two views of one PDF**, now that both are PdfPane tabs. Search in
      one. **Working:** the other does not rewrite the buffer; with the
      panel open, click into the other and press a toggle: it searches
      there; close one, and the other keeps working. **Log:** no console
      line *"is not one line per page any more"*.
- [ ] **Are folds per view or per buffer?** — a measurement. Clones side by
      side, a search up in one. **Working:** the other's page line shows
      nothing: no horizontal scrollbar, no caret that can wander right.
      PdfPane folds the hidden line in every view of the buffer, which
      covers both answers; tell me which it is all the same. **Log:**
      click into each clone in turn and run, in the console (one per
      window),
      `v = window.active_view(); print(v.id(), v.folded_regions(), v.buffer().views())`;
      the list of views should hold both clones.
- [ ] [panel] **Clicking into the other clone: which event comes first?** — a
      measurement. With the panel open, click into the other clone, then
      send the diagnostics. **Log:** is the `activated:` line before or
      after the `selection moved in` line for that click?
- [ ] **Undo in the other clone.** With a search up in one, Edit ▸ Undo from
      the menu in the other. **Working:** both tabs repair once, with no
      flicker loop. **Log:** the *"… is not one line per page any more --
      rebuilding it"* line, not repeated.
- [ ] **Clones in two windows** (drag one to a second window), each with
      its own find panel and query. **Working:** the window that searched
      last owns the hidden line; in the other, F3, enter or a keystroke in
      its field takes it back, and only its buttons do nothing until then.
      Tell me whether that ever matters to you. **Log:** none.

### 8j. The generated scheme files, deleted

PdfPane never deletes a file in `Packages/User/PdfPane/`, and writes each
one it needs when a session first needs it.

- [ ] **Deleted with Sublime closed.** Delete the folder, then start Sublime
      with a PDF tab restored. **Working:** the tab comes back in the
      scheme and the folder is written again. The restored tab points at a
      file PdfPane writes only once the plugin has loaded: tell me whether
      *"Unable to find"* appears first. If it does, or the tab comes back
      without its scheme, README's *"harmless while Sublime is closed"*
      changes. **Log:** the console.
- [ ] **Deleted while Sublime runs** — a question. Delete the folder, then
      open a PDF. PdfPane checks each file once a session, so it does not
      write it again until the next one. What does the tab look like, and
      does the console say *"Unable to find"*? **Log:** that console line,
      if any; the look answers the rest.

### 8k. Only on a Mac

- [ ] **Is Find All Under ctrl+cmd+g?** PdfPane binds that key in a PDF
      tab, from memory of Sublime's default keymap; if yours says
      otherwise, that key needs moving. **Log:** none; Preferences ▸ Key
      Bindings shows Sublime's default keymap, which answers.

## 7. Before release (M5), and only then

- [ ] `selfcheck.py` still has no automated coverage beyond its find UI
      line, which `findui_probe.py` runs.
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
