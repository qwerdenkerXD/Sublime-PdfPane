# What only you can check

Round three. The history of what each round found lives in `docs/PLAN.md`
under "the first editor pass" and "the second editor pass" — this file is
only what is still to be pressed, so it stays short enough to work through in
one sitting.

Nothing here can be answered headlessly: 360 tests and thirteen probes cannot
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

## 3. Search, after the reversal

You said the bar reads as a terminal inside a GUI, so `ctrl+f` now opens
**Sublime's own find panel**, driven by PdfPane. It looks like the editor
because it is the editor, and its buttons are Sublime's rather than glyphs
of ours.

`findui_probe.py` covers the interception and the coalescing. What it cannot
cover:

- [ ] `ctrl+f` in a PDF opens the normal find panel. Typing searches the
      **PDF** as you stop typing, and the bands appear on the page.
- [ ] `enter`, `shift+enter` and the panel's **two arrow buttons** all walk
      the matches. Typing and pressing enter in one motion searches once.
- [ ] The panel's caret and selection must never land in the page-number
      buffer behind it — if the view jumps to a line of page numbers,
      something is not intercepted and I need to know which button did it.
- [ ] **Find All**, `ctrl+d`, `ctrl+e` and the replace panel each say why
      they cannot rather than doing something. They stay on the panel; there
      is no API that hides or greys one.
- [ ] `escape` closes the panel; the highlights stay until `escape` in the
      tab. `f3` / `shift+f3` keep walking with the panel closed.
- [ ] `ctrl+f` in a **`.tex`** must be completely unaffected.

### The two alternatives, if native still is not right

Both are one setting away, and both are worth a minute so you can compare:

- [ ] `"find_ui": "bar"` — PdfPane's own panel. The controls are **bitmaps
      now, not characters**, so they cannot come out as boxes; they take
      their colour from the scheme. Is it better or worse than native?
- [ ] `"find_ui": "prompt"` — the plain one-line input, which is the widget
      Sublime uses for Go to Line. It searches as you type now, which it
      never did before.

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
