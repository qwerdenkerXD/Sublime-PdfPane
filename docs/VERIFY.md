# What only you can check

Round three. The history of what each round found lives in `docs/PLAN.md`
under "the first editor pass" and "the second editor pass" — this file is
only what is still to be pressed, so it stays short enough to work through in
one sitting.

Nothing here can be answered headlessly: 370 tests and thirteen probes cannot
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

## 2. The four fixed since your last pass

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

**The buttons on Sublime's find panel dispatch no command.** Your log,
clicking them, is empty: `ctrl+f`, `show_panel`, and then nothing at all.
No package can answer a button that never reaches the command dispatcher,
and nothing in the API reaches panel chrome to hide or grey one either — so
they cannot even be taken away.

So the find UI is `show_input_panel` and nothing else: the same one-line
widget Go to Line uses, native since ST3, with no panel under it and nothing
of ours in it to look wrong.

- [ ] `ctrl+f` in a PDF opens one input line. Is it one line, and does it
      look like it belongs?
- [ ] Type a word — it searches as you stop typing and the bands appear.
- [ ] **`enter` and `shift+enter` walk the matches and the prompt STAYS
      OPEN.** This is a key binding on a setting the widget carries, taken
      before `show_input_panel`'s own enter, so it is the one to watch: if
      the prompt closes instead, the binding lost and I need to know.
- [ ] `f3` / `shift+f3` do the same.
- [ ] `escape` dismisses it and **leaves the highlights up**; `escape` in the
      tab clears them.
- [ ] `alt+r` turns regular expressions on — the caption becomes
      *Find in PDF [regex]:*, the query survives, and the search re-runs.
      Try `Gr.+e`, and `\bKapitel\s+\d+`.
- [ ] `alt+c` (case) and `alt+w` (whole word), same thing.
- [ ] A broken pattern — type `(` — says it is not a regular expression
      rather than finding nothing.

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

## The self-check's standing human answers

Answered on 2026-08-18 and confirmed by you: the later of two overlapping
click targets takes the press, and forty rows on one page all answer when
they are written top to bottom. They stay in the report because they are
facts about minihtml on one build, not about PdfPane. Section 14 is the third
of that kind.
