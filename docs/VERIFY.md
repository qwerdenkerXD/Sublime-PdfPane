# What only you can check

Round three. The history of what each round found lives in `docs/PLAN.md`
under "the first editor pass" and "the second editor pass" — this file is
only what is still to be pressed, so it stays short enough to work through in
one sitting.

Nothing here can be answered headlessly: 356 tests and thirteen probes cannot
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

## 3. The find bar, built on your three yeses

Section 14 said a panel takes a phantom, gives it room, delivers a press and
stays open under it — so `ctrl+f` now opens a bar of our own instead of a
one-line prompt. It searches as you type, and it carries **only what this
viewer can do**: previous, next, close. No case toggle (`fold()` lowercases
unconditionally), no regex (matching is literal), no Find All (a total means
reading the text of every page that might match).

`findbar_probe.py` covers the wiring — coalescing, the late status, the tab
going away underneath, a pasted newline. What it cannot cover is any of the
following.

- [ ] `ctrl+f` in a PDF opens the bar, with the previous query selected.
- [ ] Type a word: it searches when you stop, not on every keystroke, and the
      bands appear.
- [ ] The **status** beside the controls keeps up — it should say which page
      it is searching, then where it landed.
- [ ] `enter` and `shift+enter` walk the matches. **Typing and pressing enter
      in one motion** must search once, not twice.
- [ ] Press `◀` and `▶` with the mouse: same thing, and **the bar stays
      open** with the caret where it was.
- [ ] `escape` and `✕` both close it and take the highlights off.
- [ ] Close the PDF tab with the bar open: the bar goes too, and nothing is
      left behind.
- [ ] The pointer over a control — is it the arrow, or the hand? (`cursor` is
      honoured on a bare `<a>`; whether that holds in a panel is unmeasured.)
- [ ] Set `"find_bar": false` and check the plain prompt still works. That is
      the way out if any of the above is wrong on your machine.

## 3a. Still to press: how it looks

Nothing measured any of this, and it is the part a screenshot answers fastest:

- [ ] Is one line of panel plus a row of controls the right height, or should
      the controls sit **inline** beside the query?
- [ ] Do the glyphs `◀ ▶ ✕` render on your system font, or come out as
      boxes?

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
