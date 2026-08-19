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

## 3. Search: enter and the arrows

**Round three on this, so it is instrumented now.** The binding no longer
depends on anything I could not establish: its context is Sublime's own two
keys (`panel == "find"`, `panel_has_focus`) and nothing else, and the command
decides at run time whether the press is ours — handing it straight back to
`find_next` when it is not, so nothing is taken from an ordinary file.

- [ ] `enter` and `shift+enter` in the find panel walk the PDF's matches,
      and say where they landed rather than "could not find".
- [ ] The panel's **two arrow buttons** do the same.
- [ ] `f3` / `shift+f3` with the panel focused, and with it closed.
- [ ] Watch the tab while you do it: the caret must never jump to a line of
      page numbers. If it does, tell me which control you pressed.
- [ ] `ctrl+f` and `enter` in an **ordinary text file** must be exactly as
      they were. This is the one that would be worst to get wrong.

### Confirmed 2026-08-19

`enter`, `shift+enter`, `f3` and `shift+f3` all dispatch
`pdf_pane_find_step` with the right argument, and nothing falls through to
Sublime's `find_next`. The cause was `is_enabled`, not precedence: it
answered False over the find panel, and a disabled command is a binding
Sublime skips.

Two things that log did **not** cover, so they are still open:

- [ ] Type a word that is in the document, then press `f3` a few times and
      **watch the page**. The command runs — what is unproven is that it
      walks, scrolls and lands on the right match.
- [ ] Click the panel's **next and previous arrows**. A button cannot be
      reached by a key binding at all, so this is a different mechanism from
      the keys, and the sweep found that the arrows are reachable only if
      they dispatch `find_next` by name — which no file states. If they do
      nothing, run **PdfPane: Find diagnostics** and the trace will say
      whether the command hooks saw anything at all.

**The toggles are honoured now** — regex, case sensitivity, whole word all
change what PdfPane matches, and they re-run the search when you flip one.

- [ ] **Case sensitive**: `Grosse` finds `Größe` but not `grosse`. Folding is
      typography, not case, so the umlaut still matches.
- [ ] **Whole word**: `grosse` stops finding it inside `grossest`.
- [ ] **Regex**: `Gr.+?e` works. `\bKapitel\s+\d+` on one of your documents.
- [ ] A **broken pattern** — type `(` — says it is not a regular expression
      rather than finding nothing.
- [ ] Regex on a **long** document is slower, and is meant to be: there is no
      substring to filter candidate pages with, so it reads every page.
- [ ] **In Selection** and **Preserve Case** say they are ignored.

### If a toggle seems to do nothing

There is no API that reports the panel's toggles — nothing in `sublime.py`
returns them — so PdfPane reads them out of the settings objects they could
plausibly live on. If I guessed wrong, they read as off, which is exactly the
old behaviour and is why it would look like nothing happened.

- [ ] Turn **regex** and **case sensitive** on, then run **PdfPane: Find
      options** and paste the console. It prints where PdfPane looked and
      what it found. If both lists are empty, the flags live somewhere else
      and that report is what tells me where to look next.

### The two alternatives, still one setting away

- [ ] `"find_ui": "bar"` — PdfPane's own panel. Its controls are **bitmaps
      now, not characters**, so they cannot come out as boxes.
- [ ] `"find_ui": "prompt"` — the plain one-line input, which searches as you
      type now.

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
