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

## 3. Search, and the panel that could not be used

**The buttons on Sublime's find panel dispatch no command.** Your log,
clicking them, is empty: `ctrl+f`, `show_panel`, and then nothing at all.
No package can answer a button that never reaches the command dispatcher,
and nothing in the API reaches panel chrome to hide or grey one either — so
they cannot even be taken away. Its *keys* can be answered and are.

A panel of buttons that do nothing is worse than no panel, so **`find_ui`
now ships `"bar"`** and native is the opt-in.

### The bar, rebuilt on two things the sources gave up

- It wears the settings Sublime applies to its own widget views, from
  `Default.sublime-package → Widget.sublime-settings`. **`is_widget: true`
  is how a theme knows to draw an input field rather than a slab of
  editor** — and drawing a slab of editor is exactly what made the first
  version read as a terminal.
- On build 4200 it uses `create_io_panel`, which returns an output panel
  **with a real input box** and hands back both views. The query goes in
  the input, the controls on the output, and **enter arrives through the
  callback that call was given** — an API contract, not a binding competing
  with Sublime's.

- [ ] `ctrl+f` in a PDF: does it look like it belongs in the window now, or
      still like a buffer with a caret in it? This is the whole question and
      only you can answer it.
- [ ] Type a word — it searches as you stop typing.
- [ ] `enter` / `shift+enter`, and the `◀ ▶` controls with the mouse. The
      bar must stay open under a click, with the caret where it was.
- [ ] `escape` and `✕` close it and clear the highlights.
- [ ] The controls are bitmaps now, tinted from your scheme — no font, so no
      boxes. Do they read as arrows at that size?

### And if you would rather have the native panel anyway

`"find_ui": "native"` — everything except the buttons works there:

- [ ] `enter`, `shift+enter`, `f3`, `shift+f3` walk the matches. Watch the
      page: they must scroll and land on the right one.
- [ ] `alt+enter` or **PdfPane: Count every match** — Find All now counts
      every match in the document and says how many, on how many pages. It
      reads every candidate page, so it takes a moment and counts up while
      it works.
- [ ] Toggle regex with `alt+r`, case with `alt+c`, whole word with `alt+w`
      — by **key**, since the buttons do nothing. Each says what PdfPane now
      believes, and re-runs the search.
- [ ] `ctrl+f` and `enter` in an **ordinary text file** must be exactly as
      they were.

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
