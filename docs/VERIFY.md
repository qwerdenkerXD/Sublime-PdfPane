# What only you can check

**Start here next session.** The history of what each round found lives in
`docs/PLAN.md`; this file is only what is still to be pressed, so it stays
short enough to work through in one sitting. Cross things off as you go and
add a note under any that misbehaves — that is what the last three rounds
ran on and it worked.

Where the project is: M0–M4b and M7 are done, **M6 (one document, several
views) is next**, then M5 (release), which needs you to create the GitHub
repo. `docs/PLAN.md` opens with that order.

Nothing here can be answered headlessly: 366 tests and thirteen probes cannot
open a tab, and every bug in this file so far was found by opening one.

## Settings, before anything else

`report_file_name` ships **false**. Your `${file}` bindings — open with the
default application, reveal the parent directory — need this in
*Preferences > Package Settings > PdfPane > Settings*:

```json
{ "report_file_name": true }
```

## 1. One thing I need from you before I can fix it

**The encrypted PDF still does not prompt on your machine.** `lock_probe.py`
now drives the whole chain headlessly — an encrypted document, renderer
discovery not yet answered, the prompt, a wrong password, the right one —
and it passes. So I would be guessing about your machine, which is worth one
round trip instead of three.

- [ ] Open `Downloads\Sill, Franz-Eric.pdf` again and **paste the console**.

`unlock()` now prints every hop. Exactly one of these four should appear
after *"… looks encrypted -- probing the renderer"*:

| line in the console | what it means |
| --- | --- |
| `asking for the password to …` | the prompt was raised and something ate it |
| `no renderer to probe with, opening anyway` | discovery answered with nothing |
| `the probe failed for another reason (…)` | mutool refused for something else |
| *(none of them at all)* | the open never went through `open_at` — which is itself the answer |

## 2. Fixed since your last pass

**Reopening walked the page backwards, one per open.** It was a ratchet: the
restore parked the viewport on `offsets[i]`, the *boundary* between two
pages, and `chrome` is an estimate until Sublime's first real layout reading
corrects it — at which point every offset moves and a viewport on the
boundary is inside the page before. That page got remembered. Jumps now land
on the top of the page's *image*, a whole page from either edge.

- [ ] Read to page 40, close the tab, reopen — **four times in a row**. Page
      40 every time, not 39, 38, 37.
- [ ] The same across a restart.
- [ ] **Go to page**, the outline and a forward search all still land where
      they say they do.

**PdfPane: Forward was missing from the palette** exactly when it became
useful — `is_visible()` meant `is_enabled()` and the base signature took no
`forward`, so the Forward entry was shown according to the *back* stack,
which going back empties.

- [ ] Back, then Forward, both from the palette, twice around.

**The click test drew one band, not four.** Four bands is the on-a-line
variant, the palette ran the plain one, and the on-a-line variant refused
outright when the page had no text index — which an ordinary PDF has none of
until something searches it.

- [ ] Run it on an ordinary PDF: it says it is reading the text and draws the
      plain band. Run it again: four named bands on real lines.

**The save rescue net compared paths as strings**, and `retarget()` gets an
abspath while `file_name()` gives back whatever Sublime made of it — on
Windows those differ by case. Both sides are normalised now, and it prints
both paths when it declines instead of staying silent.

- [ ] On a **copy**, fire your own save binding at it and paste the console
      either way. Either *"a save reached the PDF tab and was undone"*, or
      the two paths the net could not match.

## 3. Search: one input line

The buttons on Sublime's find panel dispatch no command — your log, clicking
them, is empty — so the find UI is `show_input_panel` and nothing else: the
one-line widget Go to Line uses, native since ST3, with no panel under it.

Three things you found last round are fixed:

- **escape now clears the highlights.** Leaving them up was my reasoning,
  not yours, and escape means put it back.
- **`ctrl+f` in the prompt no longer opens Sublime's find panel.** Our
  `ctrl+f` is gated on `setting.pdf_pane`, a setting of the *tab*, and the
  focused view is the widget — so the binding did not match and Sublime's
  did. It reopens the prompt with the query selected now, which is what
  `ctrl+f` does everywhere else.
- **The caption said `[regex]` whatever the mode.** A fallback under the
  mode state read the flags out of the window's settings; it had never
  answered anything, and then it answered wrong — something on the window
  said `regex`. `alt+r` could not clear it either, because the toggle flips
  the *tracked* value and the tracked value was never the one being read.
  The fallback is gone: the modes are PdfPane's own and nothing else can
  set them.

- [ ] `ctrl+f` in a PDF opens one input line, no taller than one line.
- [ ] Type a word — it searches as you stop typing.
- [ ] **`enter` and `shift+enter` walk the matches and the prompt stays
      open.** This is a binding taken ahead of `show_input_panel`'s own
      enter, so it is the one most likely to lose.
- [ ] `f3` / `shift+f3` do the same. `ctrl+f` reopens with the query
      selected.
- [ ] `escape` dismisses it **and** the bands go.
- [ ] The label reads `Find in PDF  (alt+r/c/w):` — short, one line. A
      multi-line caption was tried and **measured not to work**: the label
      is one line whatever the string holds, so the laid-out legend came
      back as the first words and a great deal of padding. There is no
      multi-line label in this API.
- [ ] `alt+r`: the label becomes `Find in PDF [regex]  (alt+r/c/w):`, the
      query survives, the search re-runs. Try `Gr.+e`.
- [ ] `alt+c` and `alt+w` — check each shows up **on its own**, not as
      regex. If a key does nothing, say which: it means something else in
      your setup has it.
- [ ] A broken pattern — type `(` — says it is not a regular expression.

### Sublime's panel, still there as an option

`"find_ui": "native"` — everything except the buttons works:

- [ ] `enter`, `shift+enter`, `f3`, `shift+f3` walk the matches.
- [ ] `alt+enter`, or **PdfPane: Count every match** — Find All counts every
      match in the document and says how many, on how many pages. It reads
      every candidate page, so it takes a moment and counts up while it
      works.
- [ ] `ctrl+f` and `enter` in an **ordinary text file** must be exactly as
      they were. This is the one that would be worst to get wrong.

## 4. Still open from earlier rounds

- [ ] A **table** on one page: the columns must not be joined into phrases
      that span them. That is the risk the row merge takes.
- [ ] **Rebuild the document**, then forward-search into it again. The index
      used to stall for the life of the tab after a rebuild.
- [ ] A PDF whose **path contains a folder like `page12`**.
- [ ] Delete `places.json` from the cache directory while a tab is open;
      nothing should break.
- [ ] A document over the save-rescue limit says so instead of pretending.
- [ ] Copy the single-key bindings you want out of `Example.sublime-keymap`
      (it follows `less` now: `/`, `n`, `N`, `s`) and check they stay
      confined to PDF tabs.
- [ ] The save guard, again, on a **copy**: fire your own save binding at a
      PdfPane tab and check the console either way. Either *"a save reached
      the PDF tab and was undone"*, or the two paths the net could not
      match.

## Before release (M5), and only then

Not for this pass — listed so they are not forgotten:

- Raise the declared build floor, or drop the `"context"` from
  `Example.sublime-mousemap`: mousemaps did not support one before **4151**
  and the package declares `>=4107`. On an older build that gesture is taken
  in every file, not only in a `.tex`.
- `selfcheck.py` still has no automated coverage.
- "Open PDF" lands at the end of the File menu, because Sublime's own File
  children carry no `id` to anchor against.

## The self-check's standing human answers

Answered on 2026-08-18 and confirmed by you: the later of two overlapping
click targets takes the press, and forty rows on one page all answer when
they are written top to bottom. They stay in the report because they are
facts about minihtml on one build, not about PdfPane. Section 14 is the third
of that kind.
