# PdfPane

Read PDFs in Sublime Text 4, in an ordinary tab with native scrolling.

PdfPane is made for writing LaTeX: when you rebuild, the PDF you are reading
updates in place and keeps your position, and SyncTeX takes you from a line of
the `.tex` to the place it was typeset, and back.

![A PDF in a PdfPane tab, with Sublime's dark Mariana scheme](docs/images/overview.png)

## <a name="what-it-does"></a>What it does

- **Reading** — continuous scrolling, zoom and fit, the outline, go to page,
  back and forward, Split View; a PDF reopens where you left it.
  [More](#reading)
- **Live reload** — when the PDF changes on disk, the tab shows the new
  version in place, at the same spot. [More](#when-the-pdf-changes-on-disk)
- **Page appearance** — the author's colours, your colour scheme's paper and
  ink, or inverted. [More](#page-appearance)
- **Search** — with Sublime's own find panel, the matches highlighted on the
  page; Find All lists every match, with its `.tex` line in a LaTeX build.
  [More](#searching)
- **Copy** — a word, line, sentence, paragraph, a page's text or a picture,
  from the right-click menu; or a page's text in a tab of its own.
  [More](#copying)
- **LaTeX** — SyncTeX both ways: show a line of the `.tex` in the PDF, or
  open the source of a line on the page. [More](#latex-and-synctex)
- **Highlights and notes** — read the comments others left in a PDF, add
  your own, and save them into the PDF with `ctrl+s`.
  [More](#highlights-and-notes)
- **And** [clickable links](#the-mouse), [encrypted PDFs](#encrypted-pdfs),
  [printing through your browser, a page exported as
  PNG](#printing-and-exporting).
- **Windows, macOS and Linux** — on Windows with tools installed in Windows,
  in WSL, or both. [More](#windows-and-wsl)

## <a name="getting-started"></a>Getting started

### <a name="installing"></a>1. Install PdfPane

With Package Control: **Package Control: Install Package**, then *PdfPane*.
Or clone the repository into your Packages folder (*Preferences ▸ Browse
Packages…*) as `PdfPane`.

PdfPane needs Sublime Text **4213 or newer**.

### <a name="install-a-renderer"></a>2. Install a PDF renderer

PdfPane bundles no PDF engine: it drives MuPDF or Poppler on your machine.
**Install MuPDF.** It is the fast one, and everything beyond looking at the
page needs it — search, links, notes, the outline, page appearances, SyncTeX.
With Poppler, PdfPane is view only.

| System | MuPDF (recommended) | Poppler (view only) |
| --- | --- | --- |
| Windows | `winget install ArtifexSoftware.mutool` | `winget install oschwartz10612.Poppler` |
| macOS | `brew install mupdf-tools` | `brew install poppler` |
| Debian, Ubuntu (and their WSL distributions) | `sudo apt install mupdf-tools` | `sudo apt install poppler-utils` |
| Fedora | `sudo dnf install mupdf` | |
| RHEL, AlmaLinux, Rocky, Oracle Linux | from EPEL: `sudo dnf install epel-release`, then `sudo dnf install mupdf` | |
| Arch | `pacman -S mupdf-tools` (as root, or with sudo) | |
| openSUSE | `sudo zypper install mupdf` | |
| Alpine | `apk add mupdf-tools` (as root) | |
| NixOS | add `pkgs.mupdf` to `environment.systemPackages`, then `sudo nixos-rebuild switch` | |

Package names change: if a command fails, look MuPDF up in your system's
package list. On Windows, `scoop install mupdf` from the `extras` bucket
works too, without admin rights.

**Writing LaTeX on Debian or Ubuntu?** You probably have MuPDF already: TeX
Live's `texlive-binaries` brings in `dvisvgm`, which brings in `mupdf-tools`
(as recommended packages). Run **PdfPane: Status** before installing anything;
its *Tools* part says what was found.

Then **restart Sublime** (on a Mac, quit it with ⌘Q and open it again):
PdfPane looks for the tools when it starts.

### <a name="open-a-pdf"></a>3. Open a PDF

Open it as any file: click it in the side bar, or use *File ▸ Open File…*.
**PdfPane: Open PDF** (also *File ▸ Open PDF…*) takes a typed path. Goto
Anything does not list PDFs: Sublime's default `binary_file_patterns` leaves
them out.

If the status bar says `view only (Poppler)`, no mutool was found; with no
renderer at all, the first PDF you open says what PdfPane looked for and
where, and offers to turn `auto_open_pdfs` off.
[Troubleshooting](#troubleshooting) has the usual causes; **PdfPane: Status**
says what PdfPane found and uses.

## <a name="reading"></a>Reading

### <a name="opening-pdfs"></a>Opening PDFs

With `auto_open_pdfs` on (the default), every `.pdf` you open shows its pages.
A PDF opened from the side bar opens as a tab, not as a preview. A file named
`.pdf` that PdfPane cannot open stays Sublime's own view of it.

Each document has one tab, across all windows: opening a PDF that is already
open brings its tab to the front. For a second view of it, use *File ▸ Split
View*.

**Open as Text** (the side bar, or **PdfPane: Open as Text**) shows the PDF as
Sublime's own text view. **Never save that view**: a save, even with no edit,
rewrites the PDF from the text and can break it — Sublime does that to any
binary file it shows as text. The same holds for a PDF opened with
`auto_open_pdfs` off. **Open in PdfPane** in the side bar or the tab's
right-click menu turns such a view back into pages.

### <a name="keys"></a>Keys

Inside a PdfPane tab:

| Key | Action |
| --- | --- |
| `ctrl+=` / `ctrl+-` | Zoom in / out |
| `ctrl+0` | Fit to width |
| `ctrl+g` | Go to page |
| `ctrl+r` | Outline |
| `up` / `down` | Scroll |
| `left` / `right` | Scroll sideways, when the page is wider than the window |
| `pageup` / `pagedown` | The page above / the next page, at its top (`pageup` from the middle of a page goes to its top first; `pagedown` on the last page goes to its bottom) |
| `space` / `shift+space` | Scroll a screen |
| `home` / `end` | The first page / the last page |
| `alt+left` / `alt+right` | Back / forward, after a jump |
| `ctrl+f`, `ctrl+i`, `ctrl+shift+i` | Open the find panel |
| `enter` / `shift+enter` | Next / previous match, with the focus in the find field |
| `alt+r` / `alt+c` / `alt+w` | Regex, case sensitivity, whole word, with the focus in the find field |
| `f3` / `shift+f3` | Next / previous match, anywhere; after `escape`, the query is found again |
| `alt+f3` | Find the query from the first page |
| `escape` | Clear the highlights; in the find panel, also close it. With Find All's list, Status or a note open in the bottom panel, the first `escape` closes that panel |
| `ctrl+s` | Save your highlights and notes into the PDF |
| `ctrl+z` / `ctrl+y`, `ctrl+shift+z` | Undo / redo a change to your highlights and notes (`ctrl+u` / `ctrl+shift+u` too) |

On macOS, `super+` replaces `ctrl+`, except: back and forward are
`ctrl+super+left` / `ctrl+super+right`, finding from the first page is
`ctrl+super+g`, the find field's and the find prompt's toggles are
`super+alt+r` / `c` / `w`, and Sublime's replace key, `ctrl+h` elsewhere, is
`super+alt+f`.
`super+g`, Sublime's Find Next on a Mac, is Go to page in a PDF tab; `f3` and
`shift+f3` walk the matches.

These keys work only inside PDF tabs and their Split Views, so `ctrl+0`,
`ctrl+s` and the rest keep their usual meaning everywhere else. PdfPane binds
no single letters; `Example.sublime-keymap` has a `less`-style set to copy
([Key bindings](#key-bindings-and-mouse-bindings)). Everything else is in the
command palette under `PdfPane:`.

### <a name="the-mouse"></a>The mouse

- **Links** in the PDF show a hand and a tooltip with their target. A link
  inside the document jumps to its page; a web link asks before it opens in
  your browser. A link works on the first click, even in a pane that does not
  have the focus.
- **Right-click** a page for PdfPane's menu: copy, highlight, notes, back and
  forward, *Contents* (the outline) and, in a LaTeX build, *Open the source of
  this line*.
- **Elsewhere on the page** a click does nothing: a page is a picture
  ([copy](#copying) from the right-click menu). A left click on a page also
  does not take the focus. In a split window, give the PDF the focus by
  right-clicking it, or by clicking right of the paper or below the last page.

### <a name="zoom-and-split-view"></a>Zoom, fit and Split View

`ctrl+=` and `ctrl+-` zoom in steps; `ctrl+0` fits the width. **PdfPane: Fit
whole page** and **PdfPane: Fit to height** are in the palette, bound to no
key, because `ctrl+1` and `ctrl+2` are Sublime's own; bind them yourself with
`pdf_pane_zoom` and `{"fit": "page"}` or `{"fit": "height"}`
([Commands](#commands)).

A Split View of a PDF tab shows the same pages, so a zoom in one is a zoom in
both. `ctrl+0` in a Split View fits the pages to that view; a page narrower
than the view is centred in it.

### <a name="outline-and-pages"></a>Outline, pages and going back

![The outline (ctrl+r): moving through its entries previews each page behind it](docs/images/outline.gif)

`ctrl+r` opens the outline (the PDF's table of contents); moving through its
entries previews each page. `ctrl+g` goes to a page.

![Go to page (ctrl+g)](docs/images/goto.png)

Above each page, a small title gives its number and the outline section it
belongs to; a long one is cut and shown whole on hover. The status bar names
the section too. Where a damaged outline breaks off or points nowhere, no
section is shown there, and the outline says what it could read.

`alt+left` and `alt+right` go back and forward after a jump — a link, the
outline, a search, go to page. A PDF reopens at the page you left it on,
even after you closed its tab.

### <a name="when-the-pdf-changes-on-disk"></a>When the PDF changes on disk

When the PDF changes on disk — a LaTeX rebuild, say — the tab reads it again
and redraws in place, at the same spot. Until a page is redrawn it keeps the
previous picture, and the right-click menu says *Redrawing … page N* (or
*Waiting … page N: the PDF on disk is not complete* while the build is still
writing it).

It does that unless the tab has unsaved marks, or Sublime's
`always_prompt_for_file_reload` is on, or PdfPane's `reload_on_change` is off.
Then the tab keeps showing the version it read, the status bar says the file
changed, and a save, a copy or a print asks whether to reload first.
**PdfPane: Reload** reads the PDF again at any time.

While a big document is read, the status bar counts the pages:
*loading x.pdf -- 3,200 of 10,368 pages read*.

### <a name="encrypted-pdfs"></a>Encrypted PDFs

An encrypted PDF asks for its password when it opens, and again if it was
wrong. A tab restored after a restart asks only when you bring it to the
front. Escape keeps the tab open without its pages; **PdfPane: Reload** asks
again. While a panel such as Find or the console is open, the prompt waits
until you close it.

The password is kept in memory while Sublime runs and is never written
anywhere. Sublime's input panel cannot hide what you type, so the password is
visible while you type it.

### <a name="large-pdfs"></a>Large PDFs

Opening a big file costs time and memory for a moment, because Sublime reads
the whole file first: a 50 MB PDF shows its first page after about 5 s and
needs about 800 MB at its peak; a 200 MB one about 15 s and 3 GB. Once open,
the tab holds far less: about 62 MB and 121 MB. A PDF opened by typing its
path into **PdfPane: Open PDF** holds several times more while it is open,
about 400 MB and 1.5 GB: open a big PDF from the side bar or *File ▸ Open
File…* instead.

Sublime also lays out a heavy PDF for a while after it opens — seconds, up to
about 40 s for a scan of several hundred megabytes. A jump in that time (a
forward search, go to page, the page you left it on) waits for the layout,
and the status bar says where it is going: `Page – / 71 (laying out; going to
56)`.

How much of the rendered pages a tab keeps is `cache_budget_mb`
([Settings](#settings)).

## <a name="page-appearance"></a>Page appearance

![Select Page Appearance previewing original, scheme, readable and invert](docs/images/appearance.gif)

**PdfPane: Select Page Appearance** picks how the pages look, with a preview
(the setting `page_appearance`):

| Appearance | What the page looks like |
| --- | --- |
| `original` | As its author made it (the default) |
| `scheme` | The paper becomes your colour scheme's background and the ink its foreground, on a dark scheme or a light one |
| `readable` | As `scheme`, but a page whose text would read poorly on the scheme's side takes the other side, when its text reads clearly better there |
| `invert` | Every colour inverted, as most PDF readers do |
| `auto` | `readable` on a dark colour scheme, `original` on a light one |

With `scheme` and `readable`, figures keep their hue on most schemes (a
yellow curve turns darker or lighter, never blue); a strongly coloured paper,
such as Solarized Dark's, pulls dark figure colours toward its own. A page
with no dominant tone, as most photographs, is left as it is. Every
appearance but `original` needs MuPDF, and `scheme` and `readable` draw a page
somewhat more slowly. The appearance never reaches a print or an exported
PNG.

For a key: `pdf_pane_page_appearance` with `{"appearance": "readable"}` sets
one, `{"cycle": ["original", "readable", "invert"]}` steps through a list,
and with no argument it switches between original and scheme.

## <a name="searching"></a>Searching

Search needs MuPDF.

### <a name="the-find-panel"></a>The find panel

![Searching as you type in Sublime's own find panel; Enter steps through the matches](docs/images/search.gif)

`ctrl+f` opens Sublime's own find panel over the PDF. Typing searches from
the page you are reading, and the matches are highlighted on the page. Find,
Find Prev, Find All and the regex, case and whole-word toggles work, as do
`enter`, `shift+enter` and `f3`. The status bar names each match, as page 15,
match 2 of 5 on that page; for the total, use [Find All](#find-all).

Outside regex mode, typography and spelling do not have to match: ligatures,
curly quotes and dashes fold to what you type, and a German document is
searchable in every spelling of its words — `Größe`, `Grösse`, `Grosse` and
`Groesse` all find each other. A regular expression matches the characters
as they are on the page.

`f3` and `shift+f3` walk the matches with the panel closed too, also after
the PDF was rebuilt; after `escape` cleared them, `f3` finds the query again.
`alt+f3` finds it from the first page.

PdfPane switches Sublime's **Wrap** option on whenever the find panel opens
over a PDF tab, because its search always goes round the whole document.
Wrap belongs to the window, so it stays on for that window's other tabs too.

<details>
<summary><b>What the rest of the find panel does over a page</b></summary>

What the panel offers that means nothing over a page of pixels says so
rather than doing nothing:

- **In selection** — PdfPane cannot see this option. With it on, the panel's
  Find, Find Prev, Find All and toggles find nothing in a PDF tab (Sublime
  says *"Unable to find … in selection"*); `enter` and `shift+enter` still
  search. Turn it off to use the buttons again.
- **`ctrl+h`** (`super+alt+f` on a Mac) opens the find panel, not the replace
  panel: *"this is a reader; nothing to replace"*.
- **A replace or incremental find panel** left open over another tab
  is swapped for the find panel when you click into a PDF tab: *"that panel
  cannot search a PDF page; the find panel took its place"*.
- **Find in Files is never taken away**: it searches files on disk and
  writes its own results, so it stays open with what you typed.
- **Find Under, Quick Add** (`ctrl+d`) and **Use Selection for Find** say
  that they need a text selection.
- **`ctrl+c` and `ctrl+x`** leave the clipboard alone: *"Nothing is selected
  on the page; right-click a word to copy a sentence or paragraph"*.

</details>

**PdfPane's own find prompt** replaces the panel while Vintage or
NeoVintageous is enabled (their `n`, `N` and `/` search the buffer
themselves), and in a tab where the panel stopped behaving as PdfPane
expects — then the status bar says so, and **PdfPane: Try the native find
panel again** brings the panel back. The prompt is one line: `enter` and
`shift+enter` walk the matches, and `alt+r`, `alt+c` and `alt+w` (on a Mac
`super+alt+r` / `c` / `w`) toggle the modes. **PdfPane: Status** says which
of the two each tab uses.

### <a name="find-all"></a>Find All

![Find All: every match with its page, the .tex line it came from, and the text](docs/images/find-all.png)

Find All — the find panel's button, `alt+enter`, or **PdfPane: List every
match (Find All)** — lists every match in the document: its page, the line of
text around it, and, in a LaTeX build with SyncTeX data, the `.tex` line it
came from. The list fills in while the document is read, in the background;
you can read and walk the matches meanwhile. It stops at 10,000 matches and
says the real count.

| Key | In the list |
| --- | --- |
| `up` / `down`, `pageup` / `pagedown`, a click on a row | Show that match on the page; `f3` in the PDF then goes on from it |
| `enter`, a double-click | Go there, with the keyboard in the PDF; back (`alt+left`) returns to where you were |
| `escape` | Put the page back where it was before you moved in the list |

A source link such as `trees.tex:12` opens that file at that line with a
**double-click** — the right file of a multi-file project. A row SyncTeX has
no answer for says `no source`. When the SyncTeX data is older than the PDF,
the links are dimmed and the header says so; when `synctex` cannot be used,
the header says why and what to do.

**Where the list goes** is the setting `find_all_results`:

- **`"panel"`** (the default): the bottom panel, one per window. When the PDF
  is rebuilt, the panel lists the new version, keeping your place, as long as
  the search in the find panel is still the same. *keep in a tab*, a link in
  its header, moves the list into a tab of its own.
- **`"tab"`**: a tab of its own beside the PDF, one per search. A results tab
  **freezes** when the PDF is rebuilt or closed: its rows say `(old)`, they no
  longer move the page, and its source links still open the lines of that
  build. A tab frozen because you closed its PDF opens it again from a row, as
  long as the file has not changed. A results tab looks up its rows' sources
  one at a time, the rows on screen first; on a big list that takes a while.
  After a restart, a results tab comes back (frozen) only when Sublime's
  `hot_exit` is on.

## <a name="copying"></a>Copying

![Right-click a word: Copy ▸ Word, Line, Sentence, Paragraph, All text on this page](docs/images/copy-word.png)

There is no selecting text by dragging over a page. Instead, right-click and
choose **Copy ▸ Word**, *Line*, *Sentence* or *Paragraph* — the one under the
pointer — or *Note*, *Image*, *Link address* or *All text on this page*. For
a longer passage, **PdfPane: Extract text of current page** (or **PdfPane:
Extract text of whole document**) opens the text in an ordinary tab, where
you can select and copy it.

### <a name="copy-image"></a>Copy ▸ Image

![Copy ▸ Image on a photograph](docs/images/copy-image.png)

Right-click a picture on a page and choose **Copy ▸ Image**. It goes on the
clipboard as the file stores it: its own pixels at its own size, with its
cut-out shape and its transparency. It is not a screenshot of the page, so
text printed over the picture is not in the copy. On Windows it goes on as a
PNG, and as a bitmap on white for programs that do not read PNG; on macOS as
a PNG and a TIFF, both with the transparency; on Linux as a PNG only. A
picture larger than 40 megapixels is scaled down, and the status bar says
from what.

It needs MuPDF. The entry appears a moment after the page does, once PdfPane
has looked at the page's pictures. A scan built of layers (a photo with its
text laid over it as a separate black-and-white layer) offers no Image yet. A
picture repeated as a pattern offers Image on one tile at most.

Tested on Windows. On macOS and Linux it is untested so far: if a copy fails
or pastes wrongly there, please report it with *PdfPane: Report a bug*, and
paste the PdfPane lines from the console (ctrl+`) into its Console slot. On
Linux it uses xclip or wl-clipboard, whichever your session has; that program
keeps running in the background until the next copy takes the clipboard.
*PdfPane: Status* says which one it found, or why there is none.

## <a name="latex-and-synctex"></a>LaTeX and SyncTeX

![Forward search from the .tex context menu, then a right-click on the page opens the source](docs/images/synctex.gif)

SyncTeX needs the `synctex` program, which TeX Live and MiKTeX ship, and a
build with `-synctex=1`: without it there is no `.synctex.gz` beside your PDF
to synchronise with. `"synctex": false` turns both directions off.

### <a name="forward-search"></a>From the `.tex` to the PDF

Right-click a line of the `.tex` and choose *Show this line in main.pdf* (the
row names the PDF it will use). The PDF scrolls to that line and flashes a
band there; if it is not open, it opens beside the `.tex`, and if it is
hidden behind the `.tex` in the same group, it moves beside it. The keyboard
stays in the `.tex`. In the palette,
**PdfPane: Forward search (LaTeX) — show this line in the PDF**
does the same for the line the caret is on, also in an `.Rnw`.

The row is there in `.tex`, `.ltx`, `.latex` and `.dtx` files. A greyed row
says what is missing: *-- it has no SyncTeX data*, *-- synctex was not
found*, *-- not built yet*, or that a path you set does not work.

**Which PDF.** PdfPane takes, in this order: `pdf_pane_pdf` if you set it;
`% !TEX root` and `% !TEX output_directory` if the file declares them; a PDF
you chose for this file before; the PDF beside the `.tex` with its name; and
otherwise the one PDF nearby (the `.tex`'s folder and up to three above it,
their `build`, `out`, `output`, `_build`, `.build`, `pdf` and `dist` folders,
and every open PDF) whose SyncTeX data lists this file — so an `\include`d
chapter finds its thesis with nothing set. If that leaves no single answer,
the row reads *Show this line in a PDF…* and offers a list. The PDF you pick
is remembered, and **PdfPane: Choose the PDF for this file…** changes or
forgets it.

To name the PDF for a whole project, put it in the `settings` block of your
`.sublime-project`, where a relative path is taken from the project file's
folder, so it names one PDF from every chapter:

```json
"settings": { "pdf_pane_pdf": "build/thesis.pdf" }
```

Set anywhere else (your User settings, a syntax's settings), a relative
`pdf_pane_pdf` is taken from each `.tex`'s own folder.

### <a name="inverse-search"></a>From the PDF to the `.tex`

Right-click a line on the page and choose *Open the source of this line*: the
`.tex` that produced it opens at that line, the right file of a multi-file
project. It answers for the nearest line of text, so on blank paper, a margin
or a figure it does nothing. The PDF stays on screen: with a `.tex` beside the
PDF, a source in another file takes the `.tex`'s place there (the `.tex` stays
open behind it); otherwise the source opens as a new pane left of the PDF. A
double-click on a source link in [Find All](#find-all) does the same.

### <a name="synctex-keys"></a>Keys and gestures

Nothing is bound in your `.tex` files. `Example.sublime-mousemap` has
`ctrl+shift+click` in a `.tex` for forward search and `ctrl`+right-click on a
page for inverse search, ready to paste
([Key bindings](#key-bindings-and-mouse-bindings)). Or bind a key, which
searches the caret's line:

```json
{ "keys": ["ctrl+alt+j"], "command": "pdf_pane_forward_search",
  "context": [{"key": "selector", "operand": "text.tex.latex"}] }
```

### <a name="when-the-synctex-data-does-not-match"></a>When the SyncTeX data does not match

`synctex` itself cannot tell a stale `.synctex.gz` from a current one, and
answers with the wrong page. PdfPane checks, warns, and jumps anyway:

- *SyncTeX data is from another build: 969 pages, this PDF has 961*
- *SyncTeX data was made for a DVI build; pdfTeX wrote this PDF*
- *SyncTeX data may not belong to this PDF*
- *SyncTeX data may be from an earlier build: 7 seconds older than the PDF*

Rebuild to make them go. If forward or inverse search does nothing, run
**PdfPane: Status** in the `.tex` or the PDF: its *Tools* part names the
`synctex` found, its *SyncTeX* part says whether inverse search works in the
tab and why; the console keeps every failure.

## <a name="highlights-and-notes"></a>Highlights and notes

![A highlight not yet saved, and a note on hover](docs/images/marks.png)

### <a name="reading-annotations"></a>Reading the annotations in a PDF

Highlights, notes and shapes in the file are drawn as part of the page. Rest
the pointer on one that carries a comment and the comment appears, with who
wrote it and when; click it and it opens in a panel where you can select the
text (`escape` closes it).

A highlight can carry a comment of its own, which most readers show only as
plain highlighting. Right-click one: the menu says *Add a note to this
highlight*, or *Edit this note* when it has one.

An annotation the page does not draw — hidden, meant only for print, or in a
layer that is switched off — is left alone: no comment, no menu row, and a
save never touches it. A note the file locks reads like any other, but the
menu rows that would change it are greyed, with the reason. Some tools write
annotations in a form PdfPane can show but not change: they show with their
comment, but cannot be removed or edited here.

### <a name="making-marks"></a>Making marks

Right-click a word and choose **Highlight this word**, or **Add a note here**.
A new mark is painted green and is *not* in the file yet: the tab shows it
has unsaved changes, and **`ctrl+s` writes your marks into the PDF**, where
they turn yellow. Right-click a mark to edit its note or remove it.

`ctrl+z` and `ctrl+y` walk one history of what you did to the marks — each
highlight, note, removal, edit and discard — saved or not. Undo a change you
already saved, save again, and that change is taken back out of the file
exactly. *Discard … unsaved changes* in the right-click menu drops what is
not saved yet; it is a step of the history too. A mark that has replies in
the file is never removed.

Set `annotation_author` and your marks carry your name, as other readers
write it. It is empty by default, and then your marks carry no author.
`annotation_edit` decides what editing somebody else's note does: `"keep"`
(the default) keeps their name and date and adds a line *Edited by: you On:
date* (it needs `annotation_author`); `"claim"` makes the note yours.

### <a name="saving-your-marks"></a>Saving your marks

**`ctrl+s` writes your marks and nothing else, as an addition at the end of
the file**: the document you had is unchanged at its head. A save that
another way reaches the tab — *File ▸ Save*, *Save All*, a build that saves —
never writes the tab over your PDF.

Unsaved marks stay with the tab. Close it and Sublime asks whether to save. A
tab with unsaved marks whose PDF cannot be opened (missing, half-written by a
build, encrypted after a restart) stays open with its marks; **PdfPane:
Reload** opens it again, and it reopens by itself when you come back to it
once its file is complete again.

**Do not let another program write the PDF while PdfPane saves into it** (a
save takes a fraction of a second, longer for large files or through WSL).
PdfPane cannot notice it: your marks may go into the other program's
version, that version may be lost, or your marks may be lost although the
save said it wrote them. The tab may then show pages of two versions until
you reload.

**File ▸ Save As…** writes a copy with your marks to the file you name, and
the tab moves to the copy; your PDF is unchanged.

**A PDF mutool had to repair** to read it (the page line says so; every
`pdfunite` output is one) cannot take marks in place: `ctrl+s` says so, and
*Save As* writes a whole new, repaired file with your marks, leaving the
original untouched.

<details>
<summary><b>Saving: other programs, large files, power loss</b></summary>

A save changes exactly the marks you changed. **If another program changes the
PDF** while you have unsaved changes, a change that no longer fits the file is
held back, never applied to another mark: the status bar says *N of your
change(s) do not fit thesis.pdf as it reads now*, and the next save lists in
the console any that still do not fit, with any text you typed. A note changed
by another program while its panel is open is not overwritten either: `enter`
writes nothing, and your text goes to the console. A new mark made just as
another program replaces the file waits: *being read back -- mark again in a
moment*.

**A large PDF on a Windows drive, saved with MuPDF in WSL**: the save works on
a copy on WSL's own disk, where mutool is fast, and appends only the new marks
to your PDF. If WSL cannot make that copy, the save is slow and says *WSL
could not make the save's working copy -- saved in place (slow); the console
says why*. Saving into a very large PDF holds Sublime for a moment: a few
seconds at 200 MB. mutool gets 120 s for a save, enough below a few gigabytes
([what a longer one says](#when-a-save-cannot-write)).

A power loss or crash in the middle of a save's final write can leave a PDF
that opens as it was but that PdfPane cannot save into again until another
program re-saves it (`mutool clean` does).

</details>

<a name="when-a-save-cannot-write"></a>
<details>
<summary><b>When a save cannot write, and what the messages mean</b></summary>

When your marks cannot be written — the PDF is read-only, another program
has it open, it was deleted or moved, the tab is still loading — the save is
refused, the tab keeps your marks and stays modified, and the status bar says
why. A close, *Close Window* or *Exit* waiting on that save stays open.

**On Windows** PdfPane holds the PDF against other writers during a save.
`ctrl+s` fails quietly, with the reason on the status bar. *File ▸ Save*,
*Save All* and *Save changes? ▸ Yes* also show Sublime's *Unable to save* box,
whose error text says the file is in use by another process: that process is
PdfPane's own hold. For a read-only PDF Sublime first shows its
*write-protected* box: *Overwrite* there makes the file writable but writes
nothing, and the status bar then says *thesis.pdf is writable now -- save
again to write your marks*. A program that locks the file — a writer, or a
viewer such as Acrobat — makes the save fail the same way, and the status
bar says *… found it open in another program; close it there, then save
again*.

**On Linux and macOS** (and on Windows where the PDF cannot be held) a
refused save shows Sublime's *Unable to save* box with "path not found"; the
status bar says the real reason. A save of a deleted PDF fails the same way,
whatever box Sublime shows for it, and the marks stay in the tab until the
file is back. With `save_on_focus_lost` on, a close can bring up *Save As*
dialogs for saves Sublime had queued: cancel them.

**A save that takes too long.** mutool gets 120 s, and Sublime waits the whole
time: past a few seconds Windows may offer to close it — wait instead. When it
ends without saying it saved, the status bar says what the file shows: the
file is as it was and your marks are kept; or *cannot tell whether this save
wrote your marks -- they stay unsaved here; Reload shows what thesis.pdf
holds* — if Reload shows the file has them, *Discard … unsaved changes* keeps
the file's, since a new save would add a new mark a second time; or *the save
was stopped while writing thesis.pdf -- it may be damaged*.

**Save As.** When the copy cannot be put where you asked, your marks stay
unsaved and the status bar says what PdfPane found there — for example *the
Save As did not create X -- nothing was written there*, *… found it open in
another program; close it there, then Save As again*, or *… found it
read-only; clear that, then Save As again*. Whenever the copy (your PDF with
your marks) does not reach the file you named, PdfPane keeps it in your TEMP
folder as `pdfpane-saveas-….pdf` and names it on the status bar and in the
console. PdfPane never deletes such a copy: delete it yourself once you no
longer need it. Onto an existing file, Sublime may show its *Unable to save*
box although PdfPane's copy then lands there: the status bar's line is the
true one.

A Save As onto your own PDF's name in another letter case is a save of that
PDF. Onto your PDF under any other name (a mapped drive, a link), Sublime
writes there and PdfPane puts its copy over that write. Either way your PDF
ends up holding your marks; the status bar says the original *is unchanged*
only where PdfPane can tell the file you named is another file.

**Another plugin's save.** If another package's save handler points the tab
back at your PDF after PdfPane sent the save elsewhere, Sublime writes the
tab's page text over the PDF. PdfPane cannot stop it, and in all but a few
rare cases (PdfPane off or Sublime crashing during the write, a save while the
tab is still reading the PDF back) says so: *thesis.pdf was overwritten with
this tab's page text (3 annotation changes lost) -- probably another plugin's
save; this save kept no copy: rebuild it or restore a backup*. Undo cannot
bring the PDF back; rebuild it or restore it. After a *Save As*, your
annotated copy is kept in TEMP and the console says how to put it back: close
the tab without saving, copy that file over the original, reopen it. Until the
PDF is back, no mark can be added.

</details>

## <a name="printing-and-exporting"></a>Printing and exporting

*File ▸ Print…* (or **PdfPane: Print**) in a PDF tab opens the pages in your
browser, as Sublime prints any other file, and the browser's print dialog
does the rest: printer, range, copies, preview. Each page is drawn at 300 dpi
on a sheet of its own size, with no margin and no scaling. Turn off the
dialog's *Headers and footers*, or the date, title and address print over the
sheet.

What is on the paper is the document as a printer would have it: its own
colours (no page appearance, no search highlights), its print rules (an
annotation not meant for print stays off), and your unsaved marks as if they
were saved — without writing anything to your file.

A document of more than 30 pages (15 with Poppler) first asks which pages
(`3`, `5-7`, `-5`, `7-`, `1,3,7-9` or `all`) and says roughly how much disk
the print takes. **PdfPane: Cancel printing** stops a print being prepared. A
PDF that does not allow printing is refused, even when opened with its owner
password.

The pages are written to your temp folder (on Linux to `~/Downloads` when it
exists, as Sublime does). The next print removes every earlier print except
the last finished one, so a browser tab still open on an older print loses
its pages; the next start removes them all. So the last print's pages — a
protected PDF's too, as plain images — stay on disk until the next start (on
Linux a file manager may also have made thumbnails of them).

**PdfPane: Export page as PNG** saves the current page as a PNG, in the
document's own colours and at the size it has on your screen. **PdfPane: Open
in external viewer** hands the file to your system's PDF viewer.

<details>
<summary><b>Printing: what else to know</b></summary>

- With the focus in a panel (the console, a build's output, a note), Print
  from the menu or a key prints that panel, as Sublime does; from the palette
  it prints the PDF. With an input panel open (a password, a page range),
  Print asks you to close it first.
- Tested in Chromium-based browsers; Firefox and Safari are untested. A
  printer that cannot print to the edge may cut what lies there.
- **Poppler** prints too, more slowly, and needs `pdftocairo`, which comes
  with it. It ignores the print state of layers and `/UserUnit`, and can
  place an oversized CropBox differently.
- Black may print as four-colour black or as black only, depending on how
  your renderer was built.
- Another package that defines its own `html_print` after PdfPane takes Print
  over on every tab until PdfPane reloads; **PdfPane: Print** still prints the
  pages. **PdfPane: Status** says which Print is in charge.
- On Windows with MuPDF in WSL, the print is prepared on WSL's side and only
  the finished pages cross to Windows; if WSL's `/tmp` cannot take it, it is
  prepared in the temp folder, several times slower.
- A cancelled or failed print keeps its small `print.html` until the next
  print or start, so its browser tab can say what happened.

</details>

## <a name="requirements"></a>Requirements

- **Sublime Text 4213** or newer.
- **MuPDF** (`mutool`) — or Poppler (`pdftoppm`, `pdfinfo`, `pdftotext`) for
  viewing only. [Installing](#install-a-renderer).
- **`synctex`**, for LaTeX: TeX Live and MiKTeX ship it.
- **xclip or wl-clipboard**, on Linux, for *Copy ▸ Image*.

### <a name="mupdf-or-poppler"></a>MuPDF or Poppler

| | MuPDF | Poppler |
| --- | --- | --- |
| Pages, zoom, reload, extracting text, printing, PNG export | yes | yes |
| Search and Find All, links, the outline | yes | — |
| Highlights and notes | yes | — |
| Page appearances other than original | yes | — |
| SyncTeX, Copy ▸ Image | yes | — |

`"backend": "auto"` (the default) uses MuPDF and falls back to Poppler. A tab
drawn with Poppler says `view only` on the status bar, and the console names
what is missing. When no mutool was found, the bar says `view only (Poppler)
-- no mutool found` (on Windows `-- no mutool on the PATH Sublime started
with`), and a box says once what PdfPane looked for and what to do. With
`"backend": "poppler"` set, the bar says `view only (poppler)`, and there is
no box.

### <a name="where-pdfpane-looks-for-the-tools"></a>Where PdfPane looks for the tools

| System | Where |
| --- | --- |
| Linux | The PATH Sublime started with, then `/usr/local/bin`, `/usr/bin`, `/bin`, `/home/linuxbrew/.linuxbrew/bin`, `~/.local/bin` |
| macOS | The PATH Sublime started with (your login shell's), then `/opt/homebrew/bin`, `/usr/local/bin`, `/opt/local/bin`, `/usr/bin`; for synctex also `/Library/TeX/texbin` |
| Windows | The PATH Sublime started with; for a PDF inside WSL, that distribution's PATH ([below](#windows-and-wsl)) |

On Linux, a folder you add to PATH in `~/.profile` is seen only if your
desktop session read `~/.profile` at login. On macOS, if your login profile
is slower than Sublime allows, its PATH is missing.

For a tool anywhere else, run **PdfPane: Choose the tools…** (Browse…, or a
typed path), or set `mutool_path`, `pdftoppm_path` or `synctex_path`. A set
path always wins. With `pdftoppm_path`, `pdfinfo` and `pdftotext` are looked
for beside it. A path that does not run is said in the console, in
**PdfPane: Status**, and wherever the missing tool is reported.

PdfPane looks for mutool and Poppler again when `backend` or a tool path
changes, and for synctex at its next use after `synctex` or a synctex path
changes; a restart looks again for all. An open tab keeps the tool it opened
with: **PdfPane: Reopen with the tool now set** switches it, keeping its
unsaved marks, page and zoom, but not its undo or back history.

### <a name="windows-and-wsl"></a>Windows and WSL

On Windows, each PDF uses the tools of the place it lies in: a PDF inside a
WSL distribution (`\\wsl.localhost\<name>\…`) uses that distribution's, a
PDF on Windows uses Windows'. When its own place has none, PdfPane finds the
other side's by itself: the Windows tools for a PDF inside a distribution,
the tools in WSL's *default* distribution for a PDF on Windows (for a mutool
in another distribution, set `mutool_path`, as below). That works well; the
cost is slower saves of large PDFs, and a box says so once, with what to
install, while the status bar keeps saying it (`a.pdf: Windows mutool (no
mutool in Debian; slower saves of large PDFs)`).

Paths are translated both ways, so a TeX Live inside WSL and a PDF on the
Windows side need no setup. On Windows, `mutool_path`, `pdftoppm_path` and
`synctex_path` are for PDFs on Windows (a path inside WSL names its
distribution: `\\wsl.localhost\Debian\usr\bin\mutool`); the tools for PDFs
inside a distribution are `wsl_mutool_paths`, `wsl_pdftoppm_paths` and
`wsl_synctex_paths`, keyed by its name: `{"Debian": "/opt/mupdf/bin/mutool"}`.

## <a name="customizing"></a>Customizing

Everything here goes in files of your own, in `Packages/User` (*Preferences ▸
Browse Packages…*, then `User`) or in a project — never in PdfPane's. They
stay when PdfPane is removed.

### <a name="settings"></a>Settings

*Preferences ▸ Package Settings ▸ PdfPane ▸ Settings* (or **Preferences:
PdfPane Settings** in the palette) opens PdfPane's settings beside your own
`Packages/User/PdfPane.sublime-settings`. Every key is explained in the file
on the left; your changes go on the right.

| Setting | Default | What it does |
| --- | --- | --- |
| `auto_open_pdfs` | `true` | Open every `.pdf` in PdfPane. Off: PDFs open as text unless you use **PdfPane: Open PDF** or *Open in PdfPane* (do not save the text view) |
| `backend` | `"auto"` | `"auto"`, `"mupdf"` or `"poppler"` |
| `mutool_path`, `pdftoppm_path`, `synctex_path` | `""` | A tool's path, when PdfPane does not find it ([Where PdfPane looks](#where-pdfpane-looks-for-the-tools)) |
| `wsl_mutool_paths`, `wsl_pdftoppm_paths`, `wsl_synctex_paths` | `{}` | Windows: the tools for PDFs inside each WSL distribution ([Windows and WSL](#windows-and-wsl)) |
| `reload_on_change` | `true` | Redraw in place when the PDF changes on disk |
| `page_appearance` | `"original"` | `"original"`, `"scheme"`, `"readable"`, `"invert"` or `"auto"` ([Page appearance](#page-appearance)) |
| `find_all_results` | `"panel"` | Where Find All lists: `"panel"` or `"tab"` ([Find All](#find-all)) |
| `synctex` | `true` | SyncTeX in both directions |
| `annotation_author` | `""` | Your name on your marks; empty writes none |
| `annotation_edit` | `"keep"` | Editing another's note: `"keep"` their name and date, or `"claim"` it |
| `horizontal_margin` | `28` | Space beside the page, in pixels |
| `centre_pages` | `true` | Centre a page narrower than the window |
| `page_gap`, `page_title_size` | `22`, `11` | The gap between pages and its title ([below](#page-gap-and-font)) |
| `prefetch_pages` | `2` | Pages drawn ahead on each side of the screen, so scrolling does not wait |
| `cache_budget_mb` | `128` | Memory for drawn pages ([below](#memory)) |
| `max_raster_width` | `4000` | The widest a page is drawn, in screen pixels; bounds the time a zoomed page takes |
| `poll_ms` | `120` | How often PdfPane checks for scrolling and file changes; lower costs more idle CPU |
| `debug` | `false` | Narrate in the console what PdfPane does |

Settings PdfPane reads from other places:

- `pdf_pane_pdf` — the PDF a `.tex` builds to, best in a project's
  `settings` block ([Which PDF](#forward-search)).
- `Packages/User/PdfPane Pages.sublime-settings` — the PDF tabs' font
  ([below](#page-gap-and-font)).
- Sublime's own `always_prompt_for_file_reload` (stops the reload in place)
  and `print_using_browser` ([Troubleshooting](#troubleshooting)).

#### <a name="memory"></a>Memory

`cache_budget_mb` (128 by default) is how much a tab keeps of the pages it
has drawn, in megabytes. A page on screen is always kept; beyond those, pages
nearest the screen are kept while they fit, and a page that would not fit is
not drawn ahead. 0 keeps only the pages on screen. It is a ceiling, not an
allocation: a page of text costs about 250 KB, a scanned page several
megabytes. Sublime's own decoded pixels are not counted, so a document of big
scans uses more.

#### <a name="page-gap-and-font"></a>The gap between pages, and the PDF tabs' font

- `page_gap` (22 by default) — the whole gap between two pages in pixels, the
  page's title included, from 2 to 100. On a display scaled to 125 %, 150 % or
  175 % it is rounded to the nearest multiple of 4, 2 and 4 pixels, so every
  page lands on whole screen pixels and stays sharp.
- `page_title_size` (11 by default) — the title's font size in pixels, up to
  24; 0 for no titles. In a gap too small for it, the title is drawn smaller,
  and below 4 px not at all.

PDF tabs use their own font, Consolas at size 11, so a change of your
editor's font neither reaches them nor makes them lay out again. To change
it, set it in `Packages/User/PdfPane Pages.sublime-settings`, for example
`{ "font_size": 14 }`; on macOS and Linux, where Consolas is usually missing,
set a face too, such as `{ "font_face": "Menlo" }` or
`{ "font_face": "Monospace" }`. A font or size of your own there can make the
pages after the first slightly soft on a scaled display.

### <a name="key-bindings-and-mouse-bindings"></a>Key bindings and mouse bindings

*Preferences ▸ Package Settings ▸ PdfPane ▸ Key Bindings* (or
**Preferences: PdfPane Key Bindings**) shows PdfPane's bindings beside your
own `Default (<platform>).sublime-keymap`. Copy a binding to the right and
change it there; yours win.

To keep a binding inside PDF tabs and their Split Views, as PdfPane's tab
keys are, give it the context
`{"key": "setting.pdf_pane_view", "operand": true}`. The keys PdfPane binds
for the find field, its find prompt and Find All's list have contexts of
their own: copy one of those with its context as it stands.

Two files are shipped ready to copy, and are loaded by nothing:

- **`Example.sublime-keymap`** (*Preferences ▸ Package Settings ▸ PdfPane ▸
  Example Key Bindings*): single letters in the manner of `less` — `/`
  searches, `n` / `N` walk the matches, `j` / `k` scroll, `g` goes to a page,
  `o` opens the outline, `r` reloads, `i`, `I` and `alt+i` set the page
  appearance, `+` / `-` zoom. Paste the ones you want into your own key
  bindings and uncomment them. A shifted letter is written as the capital,
  `"N"` and `"I"`.
- **`Example.sublime-mousemap`**: `ctrl+shift+click` in a `.tex` for forward
  search, and `ctrl`+right-click on a page to open the source of that line.
  Paste them into your own `Default (<platform>).sublime-mousemap`; the
  file's comments say what to change on macOS.

*Tools ▸ Developer ▸ View Package File…* opens either file.

### <a name="commands"></a>Commands

Every palette entry under `PdfPane:` is a command you can bind or call. To
see which command an entry or a menu row runs, type
`sublime.log_commands(True)` in the console and use it.

<details>
<summary><b>The commands that take arguments</b></summary>

| Command | Arguments | What it does |
| --- | --- | --- |
| `pdf_pane_open` | `path`, `page` | Opens the PDF, or goes to its tab, at that page |
| `pdf_pane_goto_page` | `page` | Goes to that page; with none it asks, as `ctrl+g` does |
| `pdf_pane_step_page` | `by` | Moves that many pages: `1` the next, `-1` the previous |
| `pdf_pane_scroll` | `{"by": "viewport", "amount": f}`, `{"by": "page", "amount": n}`, `{"to": "start"}`, `{"to": "end"}`, `"across": true` | Scrolls by f screen heights, or n pages to a page's top, or to the first or the last page's top; `across` scrolls f screen widths sideways |
| `pdf_pane_zoom` | `factor`, `fit`, `absolute` | Zooms by a factor (`1.25` in, `0.8` out), fits (`"width"`, `"page"` or `"height"`), or sets a scale (`1.0` is the tab's fit to width) |
| `pdf_pane_page_appearance` | `appearance`, `cycle` | Sets one page appearance, or steps through a list of them; with neither, switches original <-> scheme. For keys only: it has no palette entry |
| `pdf_pane_select_appearance` | `appearance` | The palette's *Select Page Appearance*: with no `appearance` it asks, in its list with a preview; with one, it sets that one |
| `pdf_pane_find` | `query` | With none, opens the find panel; with a `query`, searches the PDF for that text, with the find panel's options, and the next `enter` or `f3` searches the find field's query again |
| `pdf_pane_export_png` | `path` | Exports the current page as a PNG; with none it asks where, with a `path` it writes there without asking |
| `pdf_pane_go_back` | `forward` | Back; with `true`, forward |
| `pdf_pane_find_next` | `forward` | The next match; with `false`, the previous |
| `pdf_pane_extract_text` | `whole` | The current page's text; with `true`, the whole document's |
| `pdf_pane_forward_search` | `line`, `pdf`, `keep_focus` | In a `.tex`: shows the caret's line in the PDF, or line `line` (counted from 1); `pdf` names the PDF instead of the one PdfPane would find; `keep_focus` (`true` by default) gives the keyboard back to the `.tex` afterwards, `false` leaves it in the PDF |
| `pdf_pane_page_click` | `action` | For a mouse map's `press_command` on a page, with `press_args`: `"source"` opens the source of the line, `"focus"` gives the tab the focus, `"auto"` reads the modifiers |

</details>

`pdf_pane_open` is also how another package — a bibliography manager, a
build system — puts the reader on a page. It works whether the tab is open or
not, and `alt+left` returns to where the reader was:

```python
window.run_command("pdf_pane_open",
                   {"path": "/home/you/thesis.pdf", "page": 42})
```

In a PDF tab, `${file}` and `${file_path}` are the PDF's, so your own build
systems and bindings can open it elsewhere or reveal its folder. With a PDF
tab focused, `${file}` is therefore the PDF, not the `.tex` beside it.

### <a name="the-pages-right-click-menu"></a>The page's right-click menu

Right-click a page and the menu is PdfPane's own,
`PdfPane Context.sublime-menu`, which Sublime draws over a page *instead of*
its own `Context.sublime-menu`. Cut, Paste, Select All, Goto Definition and
the other entries for text have nothing to act on in a page, and are not drawn
there.

<!-- MENU: PENDING RIG CHECK -->
<!-- For the coordinator: the placement sentence below is RQ3's, measured
for a same-named Context.sublime-menu (4215 + 4213; this repo's
Context.sublime-menu header, docs/PLAN.md): no id lands at the TOP, a new
id at the very end below a separator. Measure it for PdfPane
Context.sublime-menu too, and whether an entry beside a separator id
(pdfpane_nav, pdfpane_source ...) lands there; then say how, or drop the
table's separator rows. -->
The menu's places carry ids, for entries of your own:

| Id | Where |
| --- | --- |
| `pdfpane_discard` | The separator before *Discard … unsaved changes* |
| `pdfpane_copy` | The separator before *Copy* |
| `pdfpane_copy_menu` | The *Copy* submenu itself |
| `pdfpane_copy_units` | The separator inside *Copy*, between the text and *Image* |
| `pdfpane_nav` | The separator before *Back* and *Forward* |
| `pdfpane_contents` | The separator before *Contents* |
| `pdfpane_source` | The separator before *Open the source of this line* |

To add entries, make a file of the same name,
`Packages/User/PdfPane Context.sublime-menu`. Sublime merges it into
PdfPane's, as it merges every package's file of one name: an entry with
`"id": "pdfpane_copy_menu"` and `"children"` adds those children to the
*Copy* submenu; an entry with no id goes at the top of the menu, and one
with an id of its own at the end, below a separator. This one brings back two
entries of Sublime's own menu, one at the end and one in *Copy*:

```json
[
    { "id": "open_containing_folder", "caption": "Open Containing Folder…",
      "command": "open_dir",
      "args": {"dir": "$file_path", "file": "$file_name"} },
    { "id": "pdfpane_copy_menu", "children": [
        { "caption": "File Path", "command": "copy_path" }
    ] }
]
```

Another package can ship a `PdfPane Context.sublime-menu` the same way.
A menu entry has no `"context"` key: where it shows is up to its command's
`is_visible`, so an entry whose command is always visible shows on every
page. Entries that you or another package add to Sublime's
`Context.sublime-menu` are not drawn over a page, since that is the menu
PdfPane's replaces there.
<!-- /MENU -->

## <a name="troubleshooting"></a>Troubleshooting

**PdfPane: Status** shows what PdfPane knows now: the tools found for each
place, every open PDF tab's state, the find UI each uses, print and copy,
and SyncTeX for the file in front.

**PdfPane: Report a bug** opens a tab with what an issue needs, and the link
to open a new issue on GitHub: Sublime's build, the OS, PdfPane's version, the
display scale, the status and the find log, and a slot for console lines you
paste yourself. **Read it before you send it**: it carries the names of your
open PDFs, your user name inside file paths, the full path of every file you
switched to lately, the search in each PDF, and the section titles of your
open PDFs; console lines can quote your note texts.

- **A PDF opens as lines of binary text instead of pages.** `auto_open_pdfs`
  is off, the tab was opened with **PdfPane: Open as Text**, or PdfPane could
  not open the file. Do not save that view; **PdfPane: Open PDF** or *Open in
  PdfPane* in the side bar shows the pages.
- **The pages show, but search finds nothing and the right-click menu is one
  entry long.** The status bar says `view only (Poppler) -- no mutool found`:
  [install MuPDF](#install-a-renderer) and restart Sublime, or point PdfPane
  to it with **PdfPane: Choose the tools…**. If it says `view only
  (poppler)`, the setting `"backend": "poppler"` is the cause.
- **A Windows tool "ended with a missing DLL".** Run that tool by its full
  path with `-v` in a Command Prompt: Windows' own box names the DLL.
- **Forward or inverse search does nothing.** Run **PdfPane: Status** in the
  `.tex` or the PDF ([SyncTeX](#when-the-synctex-data-does-not-match)).
- **One of PdfPane's keys does nothing, but the palette entry works.** A
  binding of your own wins: one in `Packages/User` with no context beats
  PdfPane's (`alt+left` and `alt+right` are the usual pair). Rebind yours, or
  add `"context": [{"key": "setting.pdf_pane_view", "operand": false}]` to it
  so it stays out of PDF tabs.
- **A tab uses PdfPane's find prompt instead of the find panel.** Sublime's
  panel over that tab did something PdfPane did not expect; **PdfPane: Try
  the native find panel again** brings it back. Please send what **PdfPane:
  Report a bug** opens.
- **Print opens the pages in an editor, or not at all.** Print uses your
  default browser, as Sublime's own Print does. Set Sublime's
  `print_using_browser` in your Preferences to `"chrome"`, `"firefox"`,
  `"windows-default"` or another name Python's `webbrowser` knows.
- **Boxes saying "Error loading colour scheme … Unable to find …"** appear
  when `Packages/User/PdfPane/` was deleted while PdfPane is installed
  ([Files PdfPane writes](#files-pdfpane-writes)). After a restart PdfPane
  writes the folder again.

### <a name="when-pdfpane-is-off"></a>When PdfPane is off, upgraded or reloaded

While PdfPane is disabled, being upgraded, or stopped by an error, its tabs
show *thesis.pdf (PdfPane is off)* in plain text, so a *Save All* has nothing
to write over your PDF. When PdfPane is back, each tab gets its pages back,
with its place and its undo; an encrypted PDF asks for its password again. A
tab whose save was running at that moment refuses its saves until Sublime
restarts; its status line says what to do.

## <a name="files-pdfpane-writes"></a>Files PdfPane writes

- **Sublime's cache folder, `PdfPane/`**: `places.json` (the page each PDF
  was left at), `pdf-choices.json` (the PDF you chose for a `.tex`),
  `own-saves.json` (PdfPane's own saves, so a saved PDF's SyncTeX data is not
  called stale), and on Windows `notices.json` (the tool boxes already
  shown). Deleting them costs only what they remember. They are this
  machine's: a PDF marked elsewhere and synced here may show the SyncTeX
  warning until it is rebuilt.
- **`Packages/User/PdfPane/`**: one colour scheme per pair of background and
  foreground colours, made from yours (`Pages 303841
  d8dee9.hidden-color-scheme` is Mariana's), which every PDF tab wears. *UI:
  Select Color Scheme* does not list them. If you delete the folder while
  Sublime is closed, the next start shows three *"Error loading colour scheme
  … Unable to find …"* boxes, and then PdfPane writes it again; deleted while
  Sublime runs, every switch to a PDF tab brings such a box and the pages sit
  on white until the next start.
- **Your temp folder**: prints (the next print removes all but the last
  finished one, the next start removes them all), and a small
  `pdfpane-instance-….lock` per running Sublime that has printed; and
  `pdfpane-saveas-….pdf`, an annotated copy a Save As could not deliver, which
  is yours and never deleted.

## <a name="limitations"></a>Limitations

- **No text selection by dragging, and no forms.** A page is a picture, and
  Sublime gives a package no drag over it. Copy from the right-click menu, or
  extract the text into a tab.
- **Search matches within a line.** A phrase broken across a line ending is
  not found, as in most PDF readers. Stepping through matches counts per
  page; Find All gives the total. Find All's list has no filter.
- **The find panel leaves a trace.** While a search is up, the page title
  holding it shows a faint `…`. *Edit ▸ Copy* from the menu copies that hidden
  line, where `ctrl+c` does not, and *Find in Files* over open files can match
  it. A regular expression anchored with `^` or `$` makes the panel's buttons
  and toggles do nothing; typing still searches.
- **A source link names only the file**, so two `intro.tex` in different
  folders look the same until you open one.
- **SyncTeX answers for lines that produced no output**: a forward search
  from a comment or a preamble line lands somewhere plausible and wrong.
  The checks for [stale SyncTeX data](#when-the-synctex-data-does-not-match)
  are tested with TeX Live; with MiKTeX they are untested.
- **Zoom is in steps**; there is no smooth pinch.
- **The display's scale is read on Windows only.** On a Mac's Retina display
  the pages are probably drawn at half the screen's pixels and look soft; on
  Linux a `ui_scale` of 0 is read as no scaling. A Split View on a monitor of
  another scale than the tab's window shows the tab's pages, stretched. A
  scale that needs more than 8 of Sublime's pixels to land on a whole screen
  pixel (a custom 115 %, or 125 % with a `ui_scale` of 1.25) leaves the pages
  soft.
- **Tested on Windows.** The find panel and Find All's clicks should behave
  the same on macOS and Linux, and are untested there. A tab where the find
  panel misbehaves falls back to PdfPane's find prompt and says so.

## <a name="removing-pdfpane"></a>Removing PdfPane

Remove it with **Package Control: Remove Package** while PdfPane is enabled.
PdfPane then closes its PDF tabs and deletes its colour schemes in
`Packages/User/PdfPane/` and its records in the cache folder's `PdfPane/`.

A tab with unsaved marks stays open, showing what it holds: install PdfPane
again and they come back, or close the tab to discard them. A PDF tab in a
project that was not open at the removal comes back as plain text named after
its PDF: close it without saving.

Your own settings stay: `Packages/User/PdfPane.sublime-settings`,
`Packages/User/PdfPane Pages.sublime-settings`, and any PdfPane keys in your
key bindings. Delete them yourself for a complete removal. Annotated copies
in your TEMP folder (`pdfpane-saveas-….pdf`) are yours, and stay.

<details>
<summary><b>Removing it any other way</b></summary>

On Windows, if you delete `PdfPane.sublime-package` from `Installed Packages`
while Sublime runs, PdfPane notices: it closes its tabs and deletes its
colour schemes, but keeps its records. Package Control installs it again at
the next start, unless you also take it out of `installed_packages` in
`Package Control.sublime-settings`.

Disabled first, installed with git or by hand, or removed while Sublime is
closed, PdfPane cannot clean up: its tabs stay as *"(PdfPane is off)"*, which
a reinstall gives back with their marks. Delete `Packages/User/PdfPane/` and
the cache folder's `PdfPane/` yourself, and close any PDF tab that comes back
as plain text without saving it.

</details>

## <a name="how-it-works"></a>How it works, and contributing

How PdfPane works inside, and why it is built that way, is in
[docs/HOW-IT-WORKS.md](https://github.com/qwerdenkerXD/sublime-pdfpane/blob/master/docs/HOW-IT-WORKS.md).
Report bugs with **PdfPane: Report a bug**
([Troubleshooting](#troubleshooting)).

## <a name="license"></a>License

MIT. See `LICENSE`.
