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

Nothing here can be answered headlessly. **473 tests and 17 probes cannot
open a window.**

**Where the project is.** M0–M4b, M7 and M8 are done, and so is every one
of the five items in §08 of the UX review of 2026-08-28 — its whole ordered
plan, ending with the page-number line and the two measurements on
2026-09-07.

**Start with section 5.** §08's own two measurements are answered — both are
in *Answered* — but the second raised two new questions about phantoms in
the prompt, and **§04's note editor should not be planned until they are
answered**. One of them may make the chips design better than what is
already recorded, so it is not a formality. Everything below section 5 can
be done in any order. `docs/PLAN.md` opens with the itemised version under
*"Where 2026-09-08 left it"*.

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

## 2. Copy: sentence and paragraph — new, 2026-08-29

Sentence, paragraph, the abbreviations and the hyphen rule are confirmed
against a real thesis. What is left is where a stext block is least like a
paragraph, plus the gate that was wrong when the units first shipped.

- [ ] **Right-click BLANK paper: Word, Line, Sentence, Paragraph AND
      "Highlight this word" must all be gone**, leaving Copy with only
      "All text on this page" and the page menu with the note and the
      outline. They showed everywhere before — reported 2026-08-29 —
      because the gate asked whether a PAGE was under the pointer, never
      whether text was. **"Open the source of this line" too**, on a
      LaTeX document — its own refusal already said *"no text there —
      inverse search needs a line"*. A sticky note is still offered on
      bare paper, which is where one goes.
- [ ] **And the entries come back in the GAP between two rows.** The gate
      uses the same snap the press does, so a right-click between two
      lines should still offer them — that gap is live to a point even
      though nothing is drawn there.
- [ ] **On an ORDINARY PDF, not only your thesis.** The gate reads the
      text index, and until 2026-08-29 only a document with a SyncTeX
      sidecar ever built one — so on any other PDF the entries showed
      everywhere and the gate looked broken. Every document indexes on
      open now. A Save As copy on the Desktop is a good test: no sidecar.
- [ ] **And on a page whose index has NOT arrived yet** (right-click within
      a second of opening a big document): the entries should still be
      shown. Hiding them and restoring them a second later looks broken;
      Copy reports an empty answer if there is nothing there.
- [ ] **Both over a figure or a table.** These are the places a block is
      least like a paragraph.
- [ ] **Sentence on a LIST WHOSE ITEMS HAVE NO FULL STOPS.** The one known
      way it can go wrong: with no terminator anywhere in the block,
      Sentence gives the whole block, and a long list is then a lot of text
      under an entry that says "Sentence". Every terminator-free block on
      the fixtures is a heading or a short clause, where that is right — so
      this needs a real document. If it hands you a dozen bullets, say so
      and bullets become boundaries.

## 3. Annotations — one design problem left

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

Genuinely unverified:

- [ ] **`ctrl+z` on a mark you saved this session.** It should queue the
      removal rather than doing nothing; `ctrl+z` again calls it off.
- [ ] **A long note** ends with *"click to read the rest"* in the tooltip
      and opens in full in the panel.
- [ ] **A PDF with no annotations** is exactly as it was — no extra hands,
      no tooltips, nothing read.
- [ ] **Mark a word, then edit a package file** so Sublime reloads the
      plugin. The mark must survive: it is mirrored onto the view's settings
      for exactly this, because `rebuild_views()` builds a new Viewer and
      re-applies `set_scratch(True)`.

## 4. Reading, navigation and the odd cases

- [ ] **File ▸ Save on a copy**, once more: the tab stays on the pages *and
      on the page you were reading*; the spacing after scrolling is what it
      was before the save; **PdfPane: Reload** keeps both.
- [ ] **The save guard on a copy**, with your own save binding: the console
      says either *"a save reached the PDF tab and was undone"* or names the
      two paths the net could not match.
- [ ] Open the prompt, click into another tab, press `escape` there: the
      prompt must not eat it.
- [ ] A **table** on one page: the columns must not be joined into phrases
      that span them. That is the risk the row merge takes.
- [ ] **Rebuild the document**, then forward-search into it again. The index
      used to stall for the life of the tab after a rebuild.
- [ ] A PDF whose **path contains a folder like `page12`**.
- [ ] Delete `places.json` from the cache directory while a tab is open.
- [ ] A document over the save-rescue limit says so instead of pretending.
- [ ] Copy the single-key bindings out of `Example.sublime-keymap` (it
      follows `less`: `/`, `n`, `N`, `s`) and check they stay confined to
      PDF tabs.
- [ ] **Does right-click-to-focus become reflex?** Live with it a few days.
      A left click reaches us only through an anchor, so the alternatives
      are the margin strip (one block to put back) or a wider page gap —
      and the gap was rejected: *"we want a pdf view, not a gap view"*.

## 5. Phantoms in the prompt — new, 2026-09-08

**Every probe here now defaults to PdfPane's OWN prompt**, which is what
ships (`find_ui: "prompt"`) and what we develop for. It used to prefer
Sublime's panel — `findui.find_widget` only ever returns that one, and its
`_WIDGETS` cache is sticky, so a probe could measure a panel that was not on
screen. `element` in the report says which surface answered: `'input:input'`
is ours, `'find:input'` is Sublime's.

**One of the two questions is answered:** a phantom on the LEFT holds at
`Region(0, 0)` under typing — confirmed 2026-09-08, so a left-anchored chip
row never needs re-placing, which is better than the design already
recorded. What is left below is the RIGHT-hand half, the click offset, and
the label. **Nothing about §04's note editor should be planned until they
are done.**

- [ ] **Re-run the column-width probe on OUR prompt.** The 2026-09-08
  measurement said *"surface: Sublime's find panel"* — the probe preferred
  that one and `_WIDGETS` is sticky, so it may not even have been on screen.
  The fact almost certainly transfers (both are widget views, and minihtml
  layout should not care which), but the surface that ships is ours and it
  is one press now that the default is fixed. Check `element` reads
  `'input:input'`, not `'find:input'`.
- [ ] **`PdfPane: Probe a control on BOTH sides of the find input`** — light
  band left, **orange** right, query typed between. Is the query drawn
  between them on one line? Then type and run the recheck: the left is known
  to hold at `(0, 0)`; does the right one **follow** the end of the text, or
  stay put and end up sitting *inside* the query? And — the question that
  actually decides it — **does it slide visibly as you type?** A control
  that moves while you type is worse than one that sits still, whatever the
  API allows.
- [ ] **Click each one.** The console should print
  `CLICK pdfpane:probe/left` and `.../right`.
- [ ] Then **click between two characters** to the right of the control and
  run the recheck once more. Does `selection` report the offset you aimed
  at, or is it off by the width of the phantom?
- [ ] **And the label question, which any of those runs answers:** the report
  prints `buffer size` and `buffer text`. With a long caption on screen and
  an empty buffer, the caption is drawn by the panel *container*, so nothing
  can anchor a phantom in it. Confirm it reads that way rather than trusting
  the arithmetic that already implied it.

## 6. The page-number line and the failed page — new, 2026-09-07

- [ ] **The console is silent when a PDF tab opens.** This is first because
  its failure is nearly invisible: a `.sublime-syntax` Sublime cannot parse
  makes it print one line and leave the tab on its previous syntax, which
  looks exactly like *"the dimming did not work"*. Nothing headless can
  check this — the repo has no YAML parser and the suite has no third-party
  dependencies.
- [ ] **The page numbers are dim**, on a light scheme and on a dark one,
  without touching a setting. Then switch scheme with a PDF open: they follow
  immediately, because it is the scheme's own comment colour and nothing of
  ours recomputes.
- [ ] **On a scheme whose comments are loud**, or italic. It should still read
  as quieter than the page, not as a second kind of emphasis.
- [ ] **A left click in the strip between two pages still focuses the pane.**
  This is the dependent that a syntax cannot break and would be silent if it
  did.
- [ ] **`Layout.chrome` is intact**, which is what the whole item was written
  around: scroll a long document, `ctrl+=` twice, right-click a word. Pages
  land where they did and the press hits the word it is over.
- [ ] **`PdfPane: Reload`, and a deliberate buffer clobber**, still repair —
  `buffer_is_ours` compares the exact text and the syntax does not touch it.
- [ ] **A document with a page the backend cannot draw.** The page must look
  different from one still loading, and the bar must say *"this page could not
  be drawn"* while you are on it and stop saying it when you scroll off. A
  truncated PDF is the easiest way to make one.
- [ ] And the failed sheet in **all three modes** — plain, `invert: "on"`, and
  scheme-matched dark. It is derived from the paper, so it should be visible
  against each of them and never look like a hole in the document.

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
