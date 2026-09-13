# PdfPane

Read PDFs inside Sublime Text 4, in an ordinary tab, with native scrolling.

Pages are rasterised by MuPDF or Poppler and shown as block phantoms, one per
line of a read-only buffer. Sublime does the scrolling; the package only
decides which pages need to be resident. Opening a 338-page document is as
fast as opening a 4-page one.

The reason it exists: if you write LaTeX in Sublime, recompiling should update
the PDF you are already looking at, in place, without losing your scroll
position.

## What it does

- Continuous scroll through the whole document, fit to the window width
- Renders on demand around the viewport, so open time does not depend on page
  count
- Re-renders in place when the file changes on disk, holding scroll position
- Zoom — fit the width, a whole page or the height — go to page, PDF
  outline, keyboard scrolling
- Each page is headed by a small title — the page number and the outline
  section at that page — in the strip above it; a long section is cut and
  shown whole on hover
- Back and forward after a jump, and it reopens where you left off — the
  page survives closing the tab, not just restarting the editor
- An optional dark mode that matches your colour scheme: paper becomes the
  editor background and ink its foreground, while figures keep their colours —
  a yellow curve stays yellow rather than turning blue. Decided per page, so a
  slide deck that is already dark stays dark instead of being flipped. Off by
  default: a PDF looks as its author made it unless you ask otherwise
- Text extraction for the current page or the whole document, into a normal
  tab you can select and copy from
- Search the text and highlight the matches on the page itself, from one
  native input line that searches as you type. Enter and shift+enter walk
  the matches without closing it; alt+r, alt+c and alt+w switch on regular
  expressions, case sensitivity and whole word, and the caption says which
  are on. `find_ui` also offers Sublime's own find panel, where Find All
  counts every match in the document. Outside regex mode, typography and
  spelling do not have to match:
  ligatures, curly quotes and dashes fold to what you type, and a German
  document is searchable in every spelling of its own words — `Größe`,
  `Grösse`, `Grosse` and `Groesse` all find each other
- Clickable cross-references: a link in the PDF jumps to its page, an
  external one opens in your browser
- SyncTeX both ways for LaTeX: jump from a `.tex` line to the place it was
  typeset, and click a line of the page to open the source that produced
  it — the right file of a multi-file project, at the right line
- Print, export the current page as a PNG, or hand the file to your system's
  PDF viewer, from the palette (*PdfPane: Print*). *File > Print* from the
  menu still prints the buffer behind the pages, one empty line per page,
  rather than the PDF — a known gap: a
  command chosen from a menu reaches no package, so PdfPane cannot answer it
- Asks for the password an encrypted PDF needs, instead of refusing it
- **Read and make annotations.** A highlight, a note or a shape someone else
  left in the file is drawn by the renderer as part of the page, and PdfPane
  adds what the picture cannot show: rest the pointer on one that carries a
  comment and the comment appears, wrapped, beside the pointer, with who
  wrote it and when. Click it and the note opens in a panel, where the text
  can be selected — escape closes it.

  **A highlight can carry a comment of its own.** That is a PDF feature
  rather than one of ours, and it is easy to have never met: most readers
  show a comment only as a separate sticky-note icon, so a highlighted
  passage with a remark attached looks like plain highlighting until
  something offers to open it. Right-click one and the menu says *Add a note
  to this Highlight*, or *Edit this note* if it already has one — and a
  reviewer's comments arrive that way whether or not the tool they used
  showed them so.

  To make a mark, **right-click a word and choose *Highlight this word***.
  It is *not* in the file yet: the mark is painted green on the page, the
  tab goes modified, and `ctrl+s` is what puts it in the document — at which
  point it is drawn from the file and turns yellow. `ctrl+z` and `ctrl+y`
  walk back and forth through everything you have done, including marks
  saved this session, where undo queues their removal rather than pretending
  the file never changed. Every write is an append, so the document you had
  is still at the head of the document you get.

  Set `annotation_author` and the marks you make carry your name, the way
  every other reader writes it. It ships empty, and empty means the mark
  carries no author at all: a name in a file you hand to someone else should
  be one you typed.

## Requirements

Sublime Text **4107 or newer**, and one PDF renderer on your machine. PdfPane
bundles no binaries.

MuPDF is the fast path — roughly 40 ms per batched page against Poppler's
several hundred — and is what `"backend": "auto"` prefers.

**Install MuPDF if you want anything beyond looking at the page.** Poppler
renders perfectly well and can do nothing else: no searching, no links, no
annotations, no outline, no dark mode, no SyncTeX. A tab drawn that way says
`view only (poppler)` in the status bar and names what is missing in the
console when it opens, because otherwise the right-click menu is one entry
long with nothing to explain why.

| Platform | MuPDF | Poppler |
| --- | --- | --- |
| Linux | `sudo apt install mupdf-tools` | `sudo apt install poppler-utils` |
| macOS | `brew install mupdf-tools` | `brew install poppler` |
| Windows | `winget install ArtifexSoftware.mutool` | `winget install oschwartz10612.Poppler` |

**If you write LaTeX on Debian or Ubuntu, you probably have MuPDF already and
never installed it.** `texlive-binaries` depends on `dvisvgm`, which depends
on `mupdf-tools` — so a TeX Live install brings `mutool` with it, which is
the fast backend arriving for free at exactly the readers this package is
for. Run **PdfPane: Self-check** before installing anything; it says what was
found and where. That chain is a Debian packaging decision and nothing more:
it does not follow on Fedora or Arch, and MacTeX is a separate distribution
that makes no such promise.

Homebrew works on Linux as well as macOS, and is worth knowing about if your
distribution's MuPDF is old — 1.28.3 against Ubuntu's 1.23.10 at the time of
writing. `mupdf` and `mupdf-tools` are the same binaries and conflict with
each other; either will do.

`winget` ships with Windows and needs nothing set up. `scoop install mupdf`
from the `extras` bucket is the same thing without admin rights, and carries
a newer MuPDF. Either puts `mutool.exe` on `PATH`, where PdfPane finds it
with no configuration.

**WSL also works, and is not second-best.** PdfPane finds `wsl.exe mutool` by
itself and translates paths across the boundary in both directions,
including `\\wsl$` and `\\wsl.localhost` paths — so a TeX Live inside WSL
and a PDF on the Windows side need no bridging of yours, which is the case it
was built for. Subprocesses run with `CREATE_NO_WINDOW`, so nothing flashes
on screen.

For SyncTeX you also need the `synctex` binary, which TeX Live and MiKTeX
both ship, and a build that passes `-synctex=1` — without that flag there is
no `.synctex.gz` beside your PDF and nothing to synchronise against.

If a tool is installed somewhere PdfPane does not look, name it with
`"mutool_path"`, `"pdftoppm_path"` or `"synctex_path"`. On macOS this is
worth knowing about in advance: Sublime does not inherit your login shell's
`PATH`.

Run **PdfPane: Self-check** to see what was found and where.

## Usage

Open any `.pdf`, or run **PdfPane: Open PDF**. Sublime ships `*.pdf` in its
default `binary_file_patterns`, so Goto Anything will not find one — use the
side bar's **Open in PdfPane**, the File menu, or the palette.

Inside a PdfPane tab:

| Key | Action |
| --- | --- |
| `ctrl+=` / `ctrl+-` | Zoom in / out |
| `ctrl+0` | Fit to width |
| `ctrl+g` | Go to page |
| `up` / `down` | Scroll |
| `pageup` / `pagedown`, `space` / `shift+space` | Scroll a screen |
| `home` / `end` | Start / end of document |
| `ctrl+f` | Open the find prompt |
| `enter` / `shift+enter` | Next / previous match, without closing it |
| `alt+r` / `alt+c` / `alt+w` | Regex, case sensitivity, whole word |
| `f3` / `shift+f3` | Find next / previous, anywhere |
| `escape` | Close the find prompt, or clear the highlights |
| `alt+left` / `alt+right` | Back / forward, after a jump |

macOS uses `super+` in place of `ctrl+`, except back and forward, which are
`ctrl+super+left` / `ctrl+super+right` there. Every binding is gated on being
inside a PdfPane tab, so `ctrl+0` still focuses the side bar, and `ctrl+s`
still saves, everywhere else.

Fitting a whole page or the height is in the palette — **PdfPane: Fit whole
page**, **PdfPane: Fit to height** — and bound to no key: `ctrl+1` and
`ctrl+2`, which other readers use for them, are Sublime's own `focus_group`.
Bind them yourself with `{"fit": "page"}` or `{"fit": "height"}` on
`pdf_pane_zoom` if you want them under a key.

An encrypted PDF asks for its password as it opens, and asks again if it is
wrong. It is kept in memory for as long as Sublime runs and written nowhere.
Sublime's input panel is the only text prompt a package has and it does not
mask, so the password is visible while you type it.

### From another package

`pdf_pane_open` takes a `path` and a `page`, so a bibliography manager, a
build system or a table-of-contents plugin can put the reader on page 42:

```python
window.run_command("pdf_pane_open",
                   {"path": "/home/you/thesis.pdf", "page": 42})
```

It works whether the tab is already open or not, and the jump goes on the
back stack, so `alt+left` returns to where the reader was. Sublime's own
convention for this is `open_file` with `ENCODED_POSITION`, which encodes
`file:row:col` — a PDF page is neither a row nor a column, hence an
argument. The same works from a key binding of your own:

```json
{ "keys": ["ctrl+alt+t"], "command": "pdf_pane_open",
  "args": {"path": "/home/you/thesis.pdf", "page": 42} }
```

### LaTeX

**PdfPane: Forward search** runs in the `.tex`, not in the PDF: it opens or
focuses the PDF that document builds to, scrolls to the line your caret is
on, and flashes a band there. It finds the PDF from `% !TEX root` and
`% !TEX output_directory` if they are declared, then the root's directory,
then the file's own — so an `\input`-ed chapter and an `-outdir` build both
work. If none of that fits, name it per project: `"pdf_pane_pdf":
"build/thesis.pdf"` in a `.sublime-project`'s `settings` block, relative to
the `.tex`.

**Inverse search** is a right-click on the line you want, then *"PdfPane:
Open the source of this line"*: the `.tex` that produced it opens at that
line, in the right file of a multi-file project. It resolves to the nearest
line of text, so blank paper, margins and figures do nothing.

`Example.sublime-mousemap` has the same thing in one step —
`ctrl`+right-click — ready to copy.

The page itself is paper. The pointer is an arrow over the text, because a
hand is a promise that a click will act and there it would not: nothing in
a PDF is clickable by default, and in this editor the hand and the click
are the same fact, so the one cannot be had without the other. The only
live thing on a page is the document's own **hyperlinks**, which show a
hand and a tooltip saying where they go before you follow them.

In a split window, **right-click the PDF to bring the pane forward** — a
left click on a page does not reach Sublime at all, which is a property of
how a phantom takes the mouse rather than a choice.

Set `"synctex": false` to turn both directions off.

If nothing happens, run **PdfPane: SyncTeX status**. It reports the binary,
the `.synctex.gz`, which PDF a `.tex` resolves to, and the raw answer
`synctex` gave — one of those is always the reason.

If the `.synctex.gz` is older than the PDF, PdfPane says so and jumps
anyway. `synctex` itself compares nothing: paired with a stale file it
answers with the wrong page, exit 0, no warning.

Nothing is bound outside a PdfPane tab, so forward search has no default key
and no default mouse gesture — Sublime already uses `ctrl+shift+click` for
"add to selection and extend", and PdfPane does not take that from you
inside someone else's file type. `Example.sublime-mousemap` has the gesture
ready to paste. Or bind a key:

```json
{ "keys": ["ctrl+alt+j"], "command": "pdf_pane_forward_search",
  "context": [{"key": "selector", "operand": "text.tex.latex"}] }
```

Everything else lives in the command palette under `PdfPane:` — outline,
reload, invert, the other two fits, extract text, export PNG, print, open
externally, SyncTeX status, self-check. Nothing
is bound outside a PdfPane tab, and no bare letters are taken. If you want
`n`/`p`/`o`/`r`, they are in `Example.sublime-keymap`, commented out, ready to
paste into your own key bindings.

Scrolling needs its own command because the buffer holds one line per page:
Sublime's own line motions would jump an entire page at a time.

Clicking a page focuses the tab, which matters in a split window: Sublime
moves focus when a click lands on buffer space, but a page is a phantom and
a click on one would otherwise leave the editor focused while you are
looking at the PDF — so the next key you press would go to the wrong pane.
The page keeps an ordinary
arrow pointer while you do it: focusing a pane by clicking it is what every
tab in the editor already does, and it needs no hint.

A PdfPane tab reports the PDF as its file name, so `${file}` and
`${file_path}` work in your own key bindings and build systems — open the
document in your system viewer, reveal its folder, copy its path. Sublime
therefore believes the buffer *is* your PDF, and the buffer is one empty
line per page:
saving is refused three ways, and the file's bytes are kept across a save so
they can be put back. One consequence worth knowing if you run build systems
from the keyboard: with a PdfPane tab focused, `${file}` is the PDF, not the
`.tex` beside it.

## Settings

Preferences > Package Settings > PdfPane > Settings. Every key is commented
there. The ones worth knowing:

- `backend` — `"auto"`, `"mupdf"` or `"poppler"`
- `cache_budget_mb` — how much a tab keeps of what it has rendered. A byte
  budget, not a page count, because a page of vector text costs about 250 KB
  at a 1400px render width and a scanned page costs several megabytes. It
  counts what PdfPane retains — the inlined page and the phantom quoting it —
  not the pixels Sublime decodes from them, which no plugin can see.
- `invert` — `"off"`, `"on"` or `"auto"` (follow the colour scheme)
- `invert_style` — `"scheme"` remaps the page onto your colour scheme (needs
  MuPDF, ~8% more render time); `"simple"` is the usual per-channel inversion
  and costs nothing
- `auto_open_pdfs` — turn this off if you would rather open PDFs explicitly
- `find_ui` — `"prompt"` (the default) is one native input line: enter and
  shift+enter walk the matches without closing it, alt+r/alt+c/alt+w switch
  the modes. `"native"` is Sublime's find panel, whose keys work and whose
  buttons cannot be made to
- `poll_ms` — Sublime exposes no scroll event, so the viewer polls
- `synctex` / `synctex_path` — LaTeX synchronisation, and where the binary
  is
- `centre_pages` — centre a page narrower than the window. minihtml's
  `text-align:center` does nothing to a block phantom, so this is a computed
  left padding; it drops to zero once the page is wider than the window

## If something does not work

- **Search finds nothing on a PDF that plainly contains the words.** Run
  *PdfPane: Self-check* and say which backend it found: on Poppler there is
  no text at all to search.
- **Forward or inverse search does nothing.** Run *PdfPane: SyncTeX status*
  in either the `.tex` or the PDF. It reports the binary, the `.synctex.gz`
  and whether it is stale, which PDF a `.tex` resolves to, and the raw
  answer `synctex` gave. If a press on the page seems to reach nothing at
  all, *PdfPane: Click test* draws four named bands and prints which one
  answered.
- **One of PdfPane's keys does nothing, but the same command works from the
  palette.** Your own key bindings win: Sublime loads `Packages/User` last,
  and a binding there with no context beats a package's binding that has
  one. `alt+left` and `alt+right` are the usual pair. Either rebind yours or
  add `"context": [{"key": "setting.pdf_pane", "operand": false}]` to it, so
  it stays out of PdfPane tabs.
- **Printing opens your PDF viewer instead of printing.** On Windows,
  printing goes through the handler registered for the `print` verb, and
  several handlers register it and then simply open the document. There is
  nothing here that can tell the two apart — print from the viewer it
  opened.

## What it cannot do

These are limits of Sublime's minihtml engine, not of the implementation, and
they are not going to be fixed:

- **Sublime's find panel has buttons no package can answer.** Find, Find
  Next, Find All and the option toggles dispatch no command at all when
  clicked — nothing prints under `sublime.log_commands` — and nothing in the
  API reaches panel chrome to hide or grey a control. Its *keys* can be
  answered and are, so `"find_ui": "native"` works from the keyboard; its
  buttons cannot, which is why PdfPane ships one input line of its own
  instead — where there are no buttons to be dead.
- **One tab per document, across every window.** Sublime opens a second view
  on a file you open twice, because two views can share one buffer for
  nothing. Two PdfPane tabs cannot: each carries its own render worker, its
  own whole-document text index and its own poll loop over the same file, so
  opening a PDF that is already open focuses the tab that exists — in
  whichever window it lives. Making it a second *view* of one document is a
  real change to how the viewer is put together, not a setting.
- **No text selection by dragging.** The page is an image, and minihtml
  gives a phantom no mouse position and no drag event — only a press, which
  is why a click can open the source of the line under it while sweeping a
  selection across one cannot.

  What a press *can* do is built: right-click and **Copy** takes the word or
  the line under the pointer, a link's address, an annotation's text, or the
  whole page. For a passage longer than that, *PdfPane: Extract text of
  current page* (or *of whole document*) opens the text in an ordinary tab
  you can select in.
- **No forms.** PdfPane is a reader that can mark up what it reads.
- **A regular expression matches the raw text, not the folded form.** The
  literal search folds ligatures, quotes and diacritics, so `Grosse` finds
  `Größe`; a pattern is written against the characters that are on the page,
  so `Grosse` as a pattern does not. Both are right and they are right for
  different reasons. A regex also has no index to filter on, so it reads the
  text of every page rather than of the pages a substring proposes.
- **Search matches within a line.** mutool's lines are visual runs, so a
  phrase broken across a line ending is not found — as in most PDF readers.
  There is also no "match 3 of 47": a total would mean reading the text of
  every page that might match, which for a common word is the whole
  document.
- **Search, links, dark mode and SyncTeX need MuPDF.** poppler-utils ships
  no structured-text output and no way to enumerate link annotations, so on
  the Poppler backend pages render normally and everything built on the
  text — search, clickable cross-references, the scheme-matched dark mode
  and inverse search — is unavailable rather than quietly broken.
- **Zoom is discrete.** Each step re-rasterises; there is no smooth pinch.
- **SyncTeX will answer for a line that produced no output.** `synctex view`
  snaps a comment or preamble line to the nearest thing it knows and reports
  success, so a forward search from one lands somewhere plausible and wrong.
  Nothing in the tool distinguishes the two cases.


## How it works, and why

The design is not a matter of taste. Four measurements on Sublime Text 4200
decided it, and each one rules out the obvious alternative:

1. **Phantom `<img>` loads from `data:` URLs only.** `file://` and `res://`
   are silently ignored — no error, just no image. So every page that is on
   screen is inlined as base64, and only a window of pages can be resident at
   a time. It costs less than it sounds: about 0.4 ms to base64-encode a page.

2. **A declared `width` and `height` reserves the layout box even for an image
   that never decodes.** (`width` alone is ignored; both together scale.) That
   is what makes the rest work: a page that is not resident holds its exact
   height with a 1×1 placeholder, total document height is therefore constant,
   and the scrollbar never jumps as pages come and go under you.

3. **`PhantomSet.update()` preserves the viewport exactly** — measured drift
   0.0 layout units. Pages can stream in underneath your scroll, and a
   recompiled PDF can refresh in place. An html sheet would have to be rebuilt
   wholesale and would lose the position every time.

4. **Image pixels map 1:1 to layout units.** Pages are rasterised to exactly
   `viewport_extent()[0]`, so what you see is pixel-accurate rather than
   resampled.

Two more measurements shaped the plumbing. Rendering costs ~134 ms for the
first page and ~42 ms for each additional page in the same call, so contiguous
runs are batched and rendered off the UI thread. And page geometry comes from
one `mutool run` call using `getBounds()` — 338 pages in 25 ms — rather than
from `mutool pages`, which omits the page box entirely when a page inherits it
from `/Pages`. That is not a performance detail: a viewer that parses `mutool
pages` silently lays out every such document as US Letter.

Phantom chrome adds about 5 layout units on top of the buffer line's height,
so each page occupies its image height plus ~24. The layout module calibrates
that figure against a real `layout_extent()` reading rather than trusting it.

Sublime exposes no scroll event, so the viewer polls every 120 ms (`poll_ms`)
for scrolling, resizing and file changes.

## Developing

`docs/PLAN.md` is the working plan: what is built, what each measurement
settled, and what is left. `docs/TESTING.md` covers the three test layers —
the headless suite, the in-editor self-check, and the stubbed-Sublime harness
in `tools/harness/` that is the only way to exercise `viewer.py` outside the
plugin host.

```sh
python3 tests/run.py
```

## Installing

Through Package Control: **Package Control: Install Package**, then
*PdfPane*.

Manually: clone into your Packages directory
(*Preferences > Browse Packages…*) as `PdfPane`.

## License

MIT. See `LICENSE`.
