# How PdfPane works, and why

For the curious and for developers. The user's documentation is the
[README](../README.md); the working plan, with every measurement and decision,
is [PLAN.md](PLAN.md); the tests are described in [TESTING.md](TESTING.md).

Most of this text stood in the README until 2026-12-16, when the README was
rewritten for users; it moved here lightly edited.

## The idea

Pages are rasterised by MuPDF or Poppler and shown as phantoms, one per line
of a read-only buffer. Sublime does the scrolling; the package only decides
which pages need to be resident. Opening a 338-page document is as fast as
opening a 4-page one, because pages are rendered on demand around the
viewport.

The reason it exists: if you write LaTeX in Sublime, recompiling should update
the PDF you are already looking at, in place, without losing your scroll
position.

## Four measurements decided the design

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

4. **Image pixels map 1:1 to layout units — on a scaled display, to the
   screen's pixels.** Pages are rasterised to the width they are laid at, so
   what you see is pixel-accurate rather than resampled. Sublime's layout
   units are scaled with the display (Windows at 125 % or 150 %, or
   Sublime's `ui_scale`), and so is an image's declared size; there a page
   is declared on whole screen pixels — its width, its height and the
   padding left of it — and drawn at exactly that many, so minihtml shows
   it pixel for pixel at any width (half a pixel off blurs it again,
   measured at 125 % and 150 %). To land on whole pixels the page is drawn
   a little taller or shorter than its shape — at most 2 DIP at its foot
   at 125 %: about 0.1 % for an A4 page 1424 DIP wide, 0.25 % for a 16:9
   slide at that width, under 1 % at 400 DIP — and highlights, links and
   jumps follow that. The same is why `page_gap` is rounded to a multiple of
   4, 2 and 4 pixels at 125 %, 150 % and 175 % (ties up: 22 is drawn 24 at
   125 % and 175 %); a font, size or line padding of the user's own for PDF
   tabs, or a `ui_scale` that changes the line height, moves the pages after
   the first off those pixels, and they are soft at a scale.

## The plumbing

Rendering costs ~134 ms for the first page and ~42 ms for each additional page
in the same call (Poppler several times that), so contiguous runs are batched
and rendered off the UI thread. Page geometry comes from one `mutool run` call
using `getBounds()` — 338 pages in 25 ms — rather than from `mutool pages`,
which omits the page box entirely when a page inherits it from `/Pages`. That
is not a performance detail: a viewer that parses `mutool pages` silently lays
out every such document as US Letter.

Each page is one inline phantom on its own buffer line, and the line grows
to exactly its content: the page's header — the gap, exactly `page_gap`
pixels, its title at the bottom — and then the page. So each page occupies
its image height plus the gap. The layout module calibrates that figure
against a real `layout_extent()` reading rather than trusting it.

Scrolling needs its own command because the buffer holds one line per page:
Sublime's own line motions would jump an entire page at a time.

Sublime exposes no scroll event, so the viewer polls every 120 ms (`poll_ms`)
for scrolling, resizing and file changes.

`centre_pages` is a computed left padding: minihtml's `text-align:center`
does nothing to a block phantom. It drops to zero once the page is wider than
the window, so it never fights horizontal scrolling.

`cache_budget_mb` counts what PdfPane retains — the inlined page and the
phantom quoting it, in bytes as Python stores them — not the pixels Sublime
decodes from them, which no plugin can see. It is a byte budget, not a page
count, because a page of vector text costs about 250 KB at a 1400 px render
width and a scanned page several megabytes.

PDF tabs carry their own font (Consolas 11, `PdfPane Pages.sublime-settings`)
so that a change of the editor's font neither re-lays out every page of every
open PDF nor changes the line metrics the gap is measured with.

On Windows, subprocesses run with `CREATE_NO_WINDOW`, so nothing flashes on
screen.

## One tab per document

Sublime opens a second view on a file you open twice, because two views can
share one buffer for nothing. Two PdfPane tabs cannot: each carries its own
render worker, its own whole-document text index and its own poll loop over
the same file, so opening a PDF that is already open focuses the tab that
exists — in whichever window it lives. Making it a second *view* of one
document is a real change to how the viewer is put together, not a setting.
A Split View of a PDF tab is a clone of the same buffer, and shows the tab's
own pages.

## The mouse

minihtml gives a phantom no mouse position and no drag event — only a press,
which is why a click can open the source of the line under it while sweeping
a selection across one cannot. And minihtml takes button 1 over a phantom:
a left click on a page does not reach Sublime at all, so it cannot give the
tab the focus. Button 2 is not taken, which is why a right-click focuses the
pane and why the inverse-search gesture is `ctrl`+right-click.

The pointer is an arrow over the text, because a hand is a promise that a
click will act and there it would not: nothing in a PDF is clickable by
default, and in this editor the hand and the click are the same fact, so the
one cannot be had without the other. The only live things on a page are the
document's own hyperlinks.

## The find panel

Sublime's find panel is heard, not called. Its buttons and toggles dispatch
no command a package can see — measured three times — so PdfPane listens to
what they do, which is move the selection. While a search is up, the page
line holding it carries one space and a folded line of decoys built from the
query: copies of it changed in case, glued to a letter, or with a regular
expression's metacharacter replaced. Where Sublime's own find lands among
them says which button or toggle was pressed and with which options;
PdfPane puts the view back at once and runs its own search. Each of those
rules was measured in the editor first, with a separate probe package, and
`docs/PLAN.md` (item 1) records the rounds. The panel's behaviour was
measured on Windows, build 4200; a tab where it does something else is
noticed, not guessed — the console gets the evidence — and falls back to
PdfPane's own find prompt.

That hidden line is why every PDF tab wears a colour scheme made from the
user's, written to `Packages/User/PdfPane/`, one per pair of background and
foreground colours: it paints everything Sublime would draw on that line —
the match highlight, the selection, the caret, the text — in the background
colour.

PdfPane switches the window's **Wrap** option on because its own search
always goes round the whole document: with Wrap off, PdfPane would miss an
option button pressed after the search went back to an earlier page.

A literal search folds ligatures, quotes and diacritics; a regular expression
is written against the characters on the page and has no index to filter on,
so it reads the text of every page rather than of the pages a substring
proposes. Walking the matches says which match of its page you are on, not
"match 3 of 47": a total means reading the text of every page that might
match, which for a common word is the whole document. Find All does that.

## Saving

A PdfPane tab reports the PDF as its file name, so `${file}` works in the
user's own bindings and build systems. Sublime therefore believes the buffer
*is* the PDF, and the buffer is one empty line per page. So no save writes
that buffer to the PDF: `ctrl+s` writes the marks and nothing else (an
incremental append by mutool), and every other save that reaches the tab is
pointed at a throwaway file while it runs, with the PDF's bytes kept as a
second net up to 256 MB. On Windows the PDF is held against writes while a
save runs; for that, PdfPane sets `atomic_save` to false in the views of a PDF
only, since a save that replaces the file cannot be held. Where the PDF cannot
be held, the save is pointed at a path that cannot be written instead, which
is why Sublime's box then says "path not found".

A mark is named by its object number in the file, never by its text or its
place, so a save changes exactly the marks the user changed, and a change that
no longer fits the file (another program changed it) is held back rather than
applied to another mark. Undo past a save writes the earlier state back as the
very object it was.

A large PDF on a drive letter with MuPDF in WSL is saved through a working
copy on WSL's own disk (about 1 s at 50 MB, where writing over WSL's link to
Windows took about 2 minutes); PdfPane holds the PDF meanwhile and checks that
what comes back is exactly an append, made on a copy of exactly the bytes it
holds, before a byte of it is written. A repaired file's Save As in that setup
is written in WSL's own temp folder, or across WSL's link (16 to 19 s at
200 MB) where that folder cannot be used.

## SyncTeX checks

`synctex` itself compares nothing: paired with a stale file it answers with
the wrong page, exit 0, no warning. What the files contain decides, and a
timestamp only ever adds a doubt: the page count in the data against the
PDF's; a DVI route's data against a PDF whose header says pdfTeX or LuaTeX
wrote it; TeX's log's byte count of the PDF against the PDF's first bytes
(another program appending to that PDF is fine); and only when the log gives
no byte count (no log, xelatex, a DVI route), the age — more than 5 s for a
PDF TeX wrote itself, more than a minute for a DVI route's converter. Measured
on TeX Live 2023; MiKTeX's log and its sidecar handling are not measured yet.

## Printing

Print renders each page at 300 dpi into the temp folder and opens an HTML page
of them in the browser, the way Sublime prints any other file (`html_print`).
PdfPane hands every other tab to the `html_print` that would have run without
it, but that package's own `is_enabled`, `is_visible` and `input` are not
consulted: Sublime asks PdfPane's, which has none. One that rewrites
`html_print` in an `on_text_command` listener can bypass PdfPane from the menu
and keys. A Sublime that loads Default in another plugin host than PdfPane's
has no PdfPane Print under *File ▸ Print*, which then prints the tab's empty
page lines; *PdfPane: Print* still prints the pages.

There is no timer: the next print removes every earlier one's pages but the
last finished print's, closing Sublime does the same, and the next start
removes them all. Two Sublimes sharing the temp folder never remove each
other's prints while both run: each running Sublime that has printed keeps a
`pdfpane-instance-….lock` file there. On Linux a deleted or replaced lock makes
that Sublime's finished prints look abandoned to the others, which then remove
them (its running print stays safe). Print folders written by a build from
before 2026-10-16 carry no instance in their marker and are removed as an
abandoned Sublime's. Cancel stops the drawing at once, but not the two short
steps before it (writing unsaved marks into the print's copy, reading its page
sizes); a file one of them still holds stays behind until the next print or
start. A cancel in the instant MuPDF-in-WSL makes its WSL-side folder can leave
an empty `/tmp/pdfpane-print-…` there, which WSL clears when it restarts. On
Windows with MuPDF in WSL the whole print runs on WSL's side (a 50 MB PDF's
print rules took 96 s over WSL's link and 0.28 s there). Poppler prints
without layer print states and without `/UserUnit`, a CropBox larger than the
MediaBox comes out differently from MuPDF's, and a printable link with a
border and no appearance prints its border. A "print at low resolution only"
permission is not honoured: mutool's `hasPermission("print")`, which decides
the refusal, is true for it (mutool 1.23.10, measured 2026-12-16), so such a
PDF prints like any other (read from the code; no print of one was run).

## Opening from other packages

`pdf_pane_open` takes a `path` and a `page`. Sublime's own convention for
this is `open_file` with `ENCODED_POSITION`, which encodes `file:row:col` — a
PDF page is neither a row nor a column, hence an argument.

## Developing

`docs/PLAN.md` is the working plan: what is built, what each measurement
settled, and what is left. `docs/TESTING.md` covers the test layers — the
headless suite and the stubbed-Sublime harness in `tools/harness/` that is the
only way to exercise `viewer.py` outside the plugin host.

```sh
python3 tests/run.py
```

After editing PdfPane's code, save `boot.py` or restart Sublime.
