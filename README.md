# PdfPane

Read PDFs inside Sublime Text 4, in an ordinary tab, with native scrolling.

Pages are rasterised by MuPDF or Poppler and shown as phantoms, one per line
of a read-only buffer. Sublime does the scrolling; the package only
decides which pages need to be resident. Opening a 338-page document is as
fast as opening a 4-page one.

The reason it exists: if you write LaTeX in Sublime, recompiling should update
the PDF you are already looking at, in place, without losing your scroll
position.

![A PDF in a PdfPane tab, with Sublime's dark Mariana scheme](docs/images/overview.png)

## What it does

- Continuous scroll through the whole document, fit to the window width
- Renders on demand around the viewport, so open time does not depend on page
  count
- Reloads in place when the PDF changes on disk, holding scroll position,
  unless the tab has unsaved marks, or `always_prompt_for_file_reload` is
  on, or PdfPane's `reload_on_change` is off. Then the tab keeps showing the version it read: the status bar says
  the file changed, nothing more is read from it, and a save, a copy or a
  print asks whether to reload first. During a reload the pages in sight
  keep the previous build's picture until each new page is drawn; nothing
  of PdfPane's is drawn on it, and its right-click menu says *Redrawing …
  page N* (*Waiting … page N: the PDF on disk is not complete* while the
  file on disk is not a whole PDF)
- Zoom — fit the width, a whole page or the height — go to page, PDF
  outline, keyboard scrolling

  ![The outline (ctrl+r): moving through its entries previews each page behind it](docs/images/outline.gif)

  ![Go to page (ctrl+g)](docs/images/goto.png)
- Each page is headed by a small title — the page number and the outline
  section at that page — in the strip above it; a long section is cut and
  shown whole on hover. The status bar names the section too, and a
  recompile keeps it there while the new PDF is read: the new outline comes
  with the new pages, in the same read. Where a PDF's outline shows its
  damage -- it breaks off, or an entry points nowhere -- no section is shown
  there, and the outline panel says what it could read
- Back and forward after a jump, and it reopens where you left off — the
  page survives closing the tab, not just restarting the editor
- A page appearance that can match your colour scheme, picked with a
  preview by *PdfPane: Select Page Appearance* (`page_appearance`):
  **original**, the default — a PDF looks as its author made it unless you
  ask otherwise; **scheme** — paper becomes the editor background and ink its
  foreground, on a dark scheme or a light one, and every page's dominant tone
  lands on the scheme's paper (a dark slide is lightened on a light scheme);
  **readable** — the same colours, but a page whose text would read poorly
  on the scheme's side takes the other side when its text reads clearly
  better there (only the text is judged; a page without text stays as
  scheme puts it);
  **invert** — every colour inverted, as most PDF readers do; **auto** —
  readable on a dark colour scheme, original on a light one. Figures keep
  their hue on most schemes (a yellow curve turns darker or lighter, never
  blue); a strongly coloured paper such as Solarized Dark pulls dark figure
  colours toward its own. A page with no dominant tone, as most photographs,
  is left as it is

  ![Select Page Appearance previewing original, scheme, readable and invert](docs/images/appearance.gif)
- Text extraction for the current page or the whole document, into a normal
  tab you can select and copy from

  ![Right-click a word: Copy ▸ Word, Line, Sentence, Paragraph, All text on this page](docs/images/copy-word.png)
- Search the text and highlight the matches on the page itself, with
  Sublime's own find panel. It searches as you type, and its buttons and
  toggles work -- Find, Find Prev, Find All, regular expressions, case and
  whole word -- as do enter, shift+enter and f3. Find All lists every match
  in the document, a row of text each, with the `.tex` line it came from in a
  LaTeX build — see [Find All](#find-all). Outside regex mode, typography and
  spelling do not have to match:
  ligatures, curly quotes and dashes fold to what you type, and a German
  document is searchable in every spelling of its own words — `Größe`,
  `Grösse`, `Grosse` and `Groesse` all find each other

  ![Searching as you type in Sublime's own find panel; Enter steps through the matches](docs/images/search.gif)
- Copy a picture off the page: right-click it and choose *Copy ▸ Image* —
  see [Copy ▸ Image](#copy--image)

  ![Copy ▸ Image on a photograph](docs/images/copy-image.png)
- Clickable cross-references: a link in the PDF jumps to its page, an
  external one shows its address on hover and asks before it opens in
  your browser
- SyncTeX both ways for LaTeX: jump from a `.tex` line to the place it was
  typeset, and click a line of the page to open the source that produced
  it — the right file of a multi-file project, at the right line

  ![Forward search from the .tex context menu, then a right-click on the page opens the source](docs/images/synctex.gif)
- Print the pages: *File ▸ Print…* in a PDF tab opens them in your browser,
  whose print dialog does the rest, as Sublime prints any other file — see
  [Printing](#printing). Export the current page as a PNG, in the
  document's own colours whatever the tab shows and at the pixels it has
  on your screen, or hand the file to your system's PDF viewer, from the
  palette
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
  walk ONE history of what you did to the marks: each highlight, note,
  removal, note edit and Discard is a step, saved or not, and a save does not
  end it. Undo past a save and the next save takes that change back out of
  the file exactly: a removed mark is put back as the very object it was, an
  edited note gets its earlier text and look back -- never a look-alike, and
  never over a change another program made since (then the step says so and
  moves nothing, and the steps behind it wait). Every step brings its mark
  into sight and flashes it; a note's step shows the text it now has beside
  the note. *Discard … unsaved changes* is one step too: `ctrl+z` brings back
  what still fits the file. The tab shows the dot whenever it is not where it
  was last saved -- even with nothing to write, when a save writes nothing and
  clears it. A mark that has replies in the file is never taken out by Remove
  or by a step. A password-protected PDF keeps its earlier note texts in
  memory only: after a restart such an edit cannot be undone, and ctrl+z says
  so. Every write is an append, so the document you had is still at the head
  of the document you get.

  ![A highlight not yet saved, and a note on hover](docs/images/marks.png)

  A mark is named by its object in the file, never by its text or its
  place, so a save changes exactly the marks you changed. **If another
  program changes the file** while you have unsaved changes to its marks, a
  change that no longer fits the file is held back, never applied to
  another mark: the status bar says *N of your change(s) do not fit
  thesis.pdf as it reads now*, and the next save tries them against the
  file and lists any that no longer fit in the console, with any text you
  typed. If another program changes a note while its panel is open -- its
  text, its author or its date -- enter writes nothing: PdfPane cannot tell
  an edit from another note put under its number, so it says the note was
  changed or replaced, and the console holds what it reads now (and its
  author, when it has one) and your text; open the note again to edit it.
  One another program moved or recoloured, or replaced by a different mark,
  is left alone too, and so is one that is gone. After a save that could
  not confirm what it wrote, the panel says the change may be PdfPane's
  own when the note holds what that save wrote, keeps your text, and enter
  writes it over the note as it is now. An annotation the file keeps
  inside its page's list rather than as an object of its own (some tools
  write them) is shown with its comment, but cannot be removed or edited
  here. A tab left modified across an update from a
  PdfPane older than this one keeps its unsaved new marks; its unsaved edits
  and removals, which that version named by their text, are dropped when it
  opens, each listed in the console with any text you typed.

  **What the page does not show is left alone.** An annotation the page
  does not draw -- hidden, meant only for paper, or in a layer that is
  switched off -- gets no pointer text, no click and no menu row, and a
  save never writes into it. **A file can also lock a note**: read-only
  (nothing may change), locked (it stays, but its text may be edited, and
  your edit keeps its author), or its text locked (it may be removed, not
  edited). A locked note reads like any other, but the menu rows that would
  change it are greyed, with the reason, and the lock is honoured by
  `ctrl+z`, `ctrl+y` and the note panel's enter too.

  Set `annotation_author` and the marks you make carry your name, the way
  every other reader writes it. It ships empty, and empty means the mark
  carries no author at all: a name in a file you hand to someone else should
  be one you typed.

## Requirements

Sublime Text **4213 or newer**, and one PDF renderer on your machine. PdfPane
bundles no binaries.

MuPDF is the fast path — roughly 40 ms per batched page against Poppler's
several hundred — and is what `"backend": "auto"` prefers.

**Install MuPDF if you want anything beyond looking at the page.** Poppler
renders perfectly well and can do nothing else: no searching, no links, no
annotations, no outline, no page appearance but the original, no SyncTeX.
A tab drawn that way says
`view only (Poppler)` in the status bar and names what is missing in the
console when it opens, because otherwise the right-click menu is one entry
long with nothing to explain why. When no mutool was found the bar also names
why (`a.pdf: view only (Poppler) -- no mutool on the PATH Sublime started
with; ...` on Windows, `-- no mutool found` elsewhere), and a small box says
what PdfPane looked for and what to do, when the PDF's first page shows: once
per place and Poppler, or once per session when a tool or a place could not be
asked or did not answer.
With `"backend": "poppler"` the bar says `view only (poppler)` and there is no
box.

| Platform | MuPDF | Poppler |
| --- | --- | --- |
| Linux | `sudo apt install mupdf-tools` | `sudo apt install poppler-utils` |
| macOS | `brew install mupdf-tools` | `brew install poppler` |
| Windows | `winget install ArtifexSoftware.mutool` | `winget install oschwartz10612.Poppler` |

**If you write LaTeX on Debian or Ubuntu, you probably have MuPDF already and
never installed it.** `texlive-binaries` depends on `dvisvgm`, which depends
on `mupdf-tools` — so a TeX Live install brings `mutool` with it, which is
the fast backend arriving for free at exactly the readers this package is
for. Run **PdfPane: Status** before installing anything; its *Tools* part says
what was found and where. That chain is a Debian packaging decision and nothing more:
it does not follow on Fedora or Arch, and MacTeX is a separate distribution
that makes no such promise.

Homebrew works on Linux as well as macOS, and is worth knowing about if your
distribution's MuPDF is old — 1.28.3 against Ubuntu's 1.23.10 at the time of
writing. PdfPane finds a Homebrew on Linux or `~/.local/bin` mutool with no
setting when no other mutool comes first in its search (the PATH Sublime
started with, then /usr/local/bin, /usr/bin and /bin); to use it over one
there, set `"mutool_path"` to it, which PdfPane always prefers. `mupdf` and `mupdf-tools` are the same binaries and conflict with
each other; either will do.

`winget` ships with Windows and needs nothing set up. `scoop install mupdf`
from the `extras` bucket is the same thing without admin rights, and carries
a newer MuPDF. Either puts `mutool.exe` on `PATH`, where PdfPane finds it
with no configuration.

**WSL also works, and is not second-best.** On Windows each PDF uses the
tools of the place it lies in: a PDF inside a WSL distribution
(`\\wsl.localhost\<name>\…`) uses that distribution's, run with
`wsl.exe -d <name>`, and with none there the Windows ones; a PDF on Windows
uses a Windows mutool, and with none the one in WSL's default distribution,
which PdfPane finds by itself. When a PDF opens with the other side's mutool,
or with Poppler because no mutool was found, a small box with an OK says so --
with what it costs and what to install -- and the tab's status bar says it from
then on (`a.pdf: Windows mutool (no mutool in Debian; slower saves of large
PDFs)`). PdfPane notes which boxes it has shown in Sublime's cache folder,
never in your settings, and shows one again when the tool or what PdfPane
found changes: another mutool or mutool version for a box about the other
side's mutool, another Poppler install for a box about Poppler (an upgrade in
place is the same Poppler), another setting that does not work. A box
about a place that could not be asked -- WSL, or a mutool that did not answer
in time -- is not noted: it shows once per session, until a restart asks again. Paths are translated across the boundary in
both directions, so a TeX Live inside WSL and a PDF on the Windows side need
no bridging of yours. Subprocesses run with `CREATE_NO_WINDOW`, so nothing
flashes on screen.

For SyncTeX you also need the `synctex` binary, which TeX Live and MiKTeX
both ship, and a build that passes `-synctex=1` — without that flag there is
no `.synctex.gz` beside your PDF and nothing to synchronise against.

On Linux PdfPane looks on the PATH Sublime started with, then in
/usr/local/bin, /usr/bin, /bin, Homebrew's /home/linuxbrew/.linuxbrew/bin and
~/.local/bin. A tool anywhere else is chosen with **PdfPane: Choose the
tools…**. A folder you add to PATH in ~/.profile is seen only if your desktop
session read ~/.profile when you logged in.

On macOS PdfPane looks on the PATH Sublime started with, then in
/opt/homebrew/bin, /usr/local/bin, /opt/local/bin and /usr/bin, and for
synctex also in MacTeX's /Library/TeX/texbin. Sublime reads your login
shell's environment when it starts, so a folder your login profile adds to
PATH is on the PATH Sublime started with. If the profile takes longer than
Sublime allows, that PATH is missing and PdfPane looks only in the folders
above: choose the tool with **PdfPane: Choose the tools…**.

If a tool is installed somewhere PdfPane does not look, name it with
`"mutool_path"`, `"pdftoppm_path"` or `"synctex_path"`. On Windows these are
for PDFs on Windows, and a path inside WSL
names its distribution -- `\\wsl.localhost\Debian\usr\bin\mutool` -- and
the tool runs there; the tools for the PDFs inside a WSL distribution are
`"wsl_mutool_paths"`, `"wsl_pdftoppm_paths"` and `"wsl_synctex_paths"`, each
keyed by the distribution's name (`{"Debian": "/opt/mupdf/bin/mutool"}`).
`pdftoppm_path`'s `pdfinfo` and `pdftotext` are looked for beside it, on the
same side. A path that does not run is said in the console, in
**PdfPane: Status**, and wherever the missing tool is reported. Off Windows PdfPane does not fall back to another copy of
the tool; on Windows one that does not run counts as none there, and the
other side's is used. When PdfPane says a Windows tool ended with "a
missing DLL", running that tool by its full path with `-v` in a Command
Prompt shows Windows' own box naming the DLL. PdfPane looks for mutool and Poppler again when
`"backend"` or a tool path it reads changes, and for synctex at its next use
after `"synctex"` or a synctex path changes; a restart looks again for all.
A tab keeps the tool it opened with. Once another is set or found for its
place, the tab's status bar says so, and **PdfPane: Reopen with the tool now
set** switches it: the tab closes and opens again with that tool, its
unwritten marks, page, zoom and password kept, its other views (Split View
clones) closed, its back history and undo not kept. **PdfPane: Choose the
tools…** picks a mutool or a synctex for the place of the PDF in front --
Browse…, a typed path, or back to the search -- and then offers to reopen
the tabs whose tool it changed. A tab whose mutool vanished mid-session (an
upgrade that replaced a versioned folder, an uninstall) refuses its saves,
keeps its marks, and says how they reach the new one.

Run **PdfPane: Status** to see what was found and where.

### Installing mutool

PdfPane uses MuPDF's `mutool` for everything; Poppler alone gives view-only
pages. A PDF uses the mutool on its own side: a PDF on Windows uses a Windows
mutool, a PDF inside a WSL distribution uses that distribution's. Without one,
PdfPane uses the other side's and tells you once (slower saves of large PDFs).
A Save As from a tab whose mutool runs in WSL writes its copy with the Windows
mutool when PdfPane found one (faster for large PDFs); the tab keeps its own.

Each command below is to be checked against that system's own documentation
(the last column) before it is relied on.

| System | Command | To be checked against |
| --- | --- | --- |
| Windows | `winget install ArtifexSoftware.mutool`, then restart Sublime | winget's package list (`winget show ArtifexSoftware.mutool`) |
| Debian, Ubuntu (and their WSL distributions) | `sudo apt install mupdf-tools` | packages.debian.org, packages.ubuntu.com |
| Fedora | `sudo dnf install mupdf` | packages.fedoraproject.org |
| RHEL, AlmaLinux, Rocky, Oracle Linux | from EPEL: `sudo dnf install epel-release`, then `sudo dnf install mupdf` | EPEL's package list |
| Arch | `pacman -S mupdf-tools` (as root, or with sudo) | archlinux.org/packages |
| openSUSE | `sudo zypper install mupdf` | software.opensuse.org |
| Alpine | `apk add mupdf-tools` (as root) | pkgs.alpinelinux.org |
| NixOS | add `pkgs.mupdf` to `environment.systemPackages`, then `sudo nixos-rebuild switch` | search.nixos.org, the NixOS manual |
| macOS | `brew install mupdf-tools` | formulae.brew.sh |

With no PDF tool at all, the first PDF you open says what PdfPane looked for
and where, in a list that also offers to turn auto-open off; once a tool is
there, **PdfPane: Open PDF** opens it.

After installing, restart Sublime — on a Mac, quit it (⌘Q) and open it again.
A mutool PdfPane does not find on its own:
**PdfPane: Choose the tools…**; then **PdfPane: Reopen with the tool now set**
switches an open tab.

## Usage

Open any `.pdf`, or run **PdfPane: Open PDF**. Sublime ships `*.pdf` in its
default `binary_file_patterns`, so Goto Anything will not find one — use the
side bar (a click opens it; with auto-open off, or with a Sublime view of it
open, it also has **Open in PdfPane**), the File menu, or the palette.

**Open as Text** (the side bar, or *PdfPane: Open as Text* in the palette)
gives back Sublime's own text view of the PDF. Do not save that view: a save,
even with no edit, rewrites the PDF from the text and can break it, which is
what Sublime does to any binary file it shows as text, with or without PdfPane.

A PDF you open from the side bar (a click, a right click, or one file of a shift
or ctrl selection) opens as a tab: Sublime cannot keep a PDF as a preview,
because showing its pages changes the tab. A file named `.pdf` that PdfPane
cannot open stays Sublime's own view, in the same place.

Inside a PdfPane tab:

| Key | Action |
| --- | --- |
| `ctrl+=` / `ctrl+-` | Zoom in / out |
| `ctrl+0` | Fit to width |
| `ctrl+g` | Go to page |
| `up` / `down` | Scroll |
| `left` / `right` | Scroll sideways, when the page is wider than the window |
| `pageup` / `pagedown` | The page above / the next page, at its top; from the middle of a page, `pageup` goes to that page's top first, and on the last page `pagedown` goes to the bottom |
| `space` / `shift+space` | Scroll a screen |
| `home` / `end` | The first page / the last page, at its top |
| `ctrl+f`, `ctrl+i`, `ctrl+shift+i` | Open the find panel |
| `enter` / `shift+enter` | Next / previous match, with the focus in the find field |
| `alt+r` / `alt+c` / `alt+w` | Regex, case sensitivity, whole word, with the focus in the find field — the panel's own toggles |
| `f3` / `shift+f3` | Find next / previous, anywhere; after escape, the query is found again |
| `alt+f3` | Find the query from the first page |
| `escape` | Clear the highlights; in the find panel, also close it. With Find All's list, PdfPane: Status or an annotation's text (opened by clicking it) in the bottom panel, the first `escape` closes that panel and a second clears |
| `alt+left` / `alt+right` | Back / forward, after a jump |
| `ctrl+z` / `ctrl+y`, `ctrl+shift+z` | Undo / redo one step of the marks' history, saved or not (`ctrl+u` / `ctrl+shift+u` too) |

macOS uses `super+` in place of `ctrl+`, except back and forward, which are
`ctrl+super+left` / `ctrl+super+right` there, and finding from the first
page, which is `ctrl+super+g`, Sublime's Find All Under key on a Mac, and
`ctrl+h`, which is `super+alt+f` there. The
panel's toggles are Sublime's own keys there, `super+alt+r` / `c` / `w`,
and so are the prompt's (below). `super+g`, Sublime's Find Next on a Mac, is
Go to page in a PDF tab; `f3` and `shift+f3` walk the matches there too.
Every binding is gated on being
inside a PdfPane tab, or a Split View of one (the `setting.pdf_pane_view`
context), so `ctrl+0` still focuses the side bar, and `ctrl+s` still saves,
everywhere else. A binding of your own written for `setting.pdf_pane`, as
they were before November 2026, keeps working in the tabs; change it to
`setting.pdf_pane_view` to have it in their Split Views too.

A click beside a page in a PDF tab — in the gap or right of the paper — only
gives the tab the focus: it never moves a caret or the view, and neither does
a double or triple click, a drag, or any other click Sublime's own mouse map
uses to select: with shift, ctrl or alt (cmd on macOS), and the column drags.
The right button's menu stays Sublime's, and so does Linux's middle-click
paste, which pastes nothing into a read-only PDF tab. A click on a page
itself is the page's and takes no focus. That is a mouse map of PdfPane's,
for PDF tabs only — Find All's list keeps its own clicks — and one of your
own in `Packages/User` wins over it.

Fitting a whole page or the height is in the palette — **PdfPane: Fit whole
page**, **PdfPane: Fit to height** — and bound to no key: `ctrl+1` and
`ctrl+2`, which other readers use for them, are Sublime's own `focus_group`.
Bind them yourself with `{"fit": "page"}` or `{"fit": "height"}` on
`pdf_pane_zoom` if you want them under a key.

A Split View of a PDF tab shows the tab's own pages, so a zoom in either is a
zoom in both. `ctrl+0` in a Split View fits the pages to that view, and they
are that much narrower or wider in the tab; in a Split View narrower than the
tab they have the tab's margins.
A page that fits a Split View narrower than the tab is centred in it -- after a
fit, a zoom out, a resize of the tab or a restart -- and a page wider than the
view keeps the point you were reading across it. *Fit whole page* in a Split
View wider than the tab stops at the tab's own fit, so the tab is never cut.

An encrypted PDF asks for its password as it opens, and asks again if it is
wrong. A tab of one that is already open — after a restart, say — asks only
when you bring it to the front, so you enter a password only for the tab you
want to read, one prompt at a time. Escape keeps the tab open and says it
needs a password; *PdfPane: Reload* or *PdfPane: Open PDF* asks again, and so does
coming back to it from another tab. A search key on such a tab or on a clone of
it — `ctrl+f`, F3, shift+F3, alt+F3, *Find All* — says that line too, as it does on any
tab whose document is not loaded (a missing file says it is not there, a tab
still opening says *loading x.pdf...*). When a tab that could not open is opened
again -- *PdfPane: Reload* after the file was fixed, the file back on disk, a
renderer found at last -- the old failure goes as the load starts, and so does an old *changed on disk*
or *no longer on disk* line: the bar says only *loading x.pdf...*, and a load
that fails again says its fresh failure. While mutool reads a big document
the line counts the pages read, a few times a second, on every view of it --
*loading x.pdf -- 3,200 of 10,368 pages read* -- then, while the pages are
laid out, *10,368 of 10,368 pages read; laying them out...* until the first
page shows; and so it does while a rebuild reads the document again (Poppler reads its
pages in one go, so with it the line stays *loading x.pdf...*). A tab whose save was cut off by a
PdfPane reload keeps its own line through it; if that save still holds the PDF
(a PdfPane reload inside it leaves the hold until Sublime exits), the line says
to restart Sublime. Beside that line such a tab shows only what is still true:
its page line, an earlier act's line, a find answer, a *changed on disk* line
and the save line go; a copy an earlier Save As kept stays named (*your
annotated PDF from an earlier Save As is still kept in …*) while it is there
-- unless the cut-off save was itself a Save As, whose newer copy the line
names -- and *overwritten with this tab's page text* stays until the PDF is
whole again, both checked again when you come back to the tab.
While the password you typed is being
checked — seconds on a big PDF — the tab and those keys say *checking the
password for x.pdf...*; then *loading x.pdf...*, or *Wrong password* with the
prompt again. *PdfPane: Reload* on a tab whose prompt you escaped says
*checking x.pdf...* while it looks at the file again, then asks. With a panel such as Find or the console
open, the prompt waits until you close it; *PdfPane: Reload* then says so. The
password is kept in memory for as long as Sublime runs and written nowhere.
Sublime's input panel is the only text prompt a package has and it does not
mask, so the password is visible while you type it.

### The gap between pages and the PDF tabs' font

Two settings, in Preferences ▸ Package Settings ▸ PdfPane, shape the space
between pages:

- `page_gap` (22 by default) — the whole gap between two pages in pixels,
  the page's title included, from 2 to 100. On a display scaled to 125 %,
  150 % or 175 % it is drawn at the nearest multiple of 4, 2 and 4 pixels
  (ties up: 22 is drawn 24 at 125 % and 175 %), so every page lands on
  whole screen pixels; the title keeps its size and its place above the
  page. A font, size or line padding of your own for PDF tabs, or a
  `ui_scale` that changes the line height, moves the pages after the
  first off those pixels, and they are soft at a scale;
- `page_title_size` (11 by default) — the title's font size in pixels, up to
  24; 0 for no titles.

The title sits at the bottom of the gap, right above its page. In a gap too
small for it the title is drawn smaller to fit, and below 4 px of gap it is
not drawn at all. A change applies to open PDFs at once, keeping your page
on screen; a very large document stalls once, for a few seconds, while
Sublime lays it out again.

PDF tabs use their own font, Consolas at size 11, so a change of your
editor's font — its `font_size`, a project's, ctrl+= in another file —
neither reaches nor stalls them. To give them another, set it in
`Packages/User/PdfPane Pages.sublime-settings`, for example
`{ "font_size": 14 }`; on macOS and Linux, where Consolas is usually
missing, set a face there too, for example `{ "font_face": "Menlo" }` or
`{ "font_face": "Monospace" }`. At fit width the page is centred with room on both
sides for the find panel's mark, so the mark stays on screen; while a query
is in the find panel, Sublime may show a horizontal scrollbar under the pages.

### The find panel

`ctrl+f` opens Sublime's own find panel over the PDF. The panel is how you
ask and PdfPane does the searching: typing searches from the page you are
reading, the matches are highlighted on the page, and the view goes to each
one in turn. `f3` with the panel closed walks the same matches, and after
`escape` has cleared them it finds the query in the panel's field again.
After each step the status bar names the match, for example page 15, match
2 of 5 on that page; while the find field holds that search, `f3` goes on
from it, also after the PDF is reloaded: past the match if its page is
unchanged, from that page's first match if it changed (`shift+f3`: its last),
and from the first page if the page is gone (`shift+f3`: the last). On a long
document, until its text is indexed again after the reload, `f3` may answer
out of order — from behind the match, or past pages not indexed yet — and
the status bar says so.
A page's search highlights, links and note hovers come with its picture:
they appear when the page is drawn, and while the PDF is being rewritten by
a build or a reload was declined, a page not yet drawn shows them only once
it can be read again. A page that cannot be drawn shows them on its blank
sheet all the same.
Find All, the panel's button and its key, lists every match (below), and so
does *PdfPane: List every match (Find All)* in the palette.

PdfPane switches Sublime's **Wrap** option on whenever the find panel opens
or comes back over a PDF tab, even if you had switched it off. PdfPane's own
search always goes round the whole document. With Wrap off, PdfPane would
miss an option button you press after the search went back to an earlier
page. Wrap belongs to the window, so this switches it on for that window's
other tabs too, and for windows opened from it, and it can still be on after
a restart.

What the panel offers that means nothing over a page of pixels says so
rather than doing nothing:

- **In selection** — PdfPane cannot see the option (its button dispatches
  nothing). With it on, Sublime's own Find, Find Prev and toggles find
  nothing in a PDF tab and say so themselves (*"Unable to find … in
  selection"*); enter and shift+enter still step PdfPane's search, which is
  its own. Turn the option off to use the buttons again.
- **`ctrl+h`** opens the find panel, not the replace panel: *"this is a
  reader; nothing to replace"*.
- **A replace or incremental find panel left open** over another tab is
  swapped for the find panel when you click into a PDF tab, for the same
  reason: *"that panel cannot search a PDF page; the find panel took its
  place"*. Opened from the *Find* menu while the PDF tab is already in
  front, it stays — the tab is read-only, so its buttons change nothing.
- ***Find in Files* is never taken away.** It is aimed at files on disk and
  writes its own results tab, so it is not this tab's panel in the way the
  two above are: open it from a PDF tab, look at a code tab and click back,
  and it is still there with what you typed in it. Over the *open* files it
  can match the hidden line the find panel uses (*What it cannot do*,
  below) — a hit on a line you are not reading, and the tab is read-only,
  so a replace there changes nothing either.
- **Find Under, Quick Add** (`ctrl+d`) and **Use Selection for Find** say
  that they need a text selection, and select nothing.
- **`ctrl+c` and `ctrl+x`** leave the clipboard alone: *"Nothing is selected
  on the page; right-click a word to copy a sentence or paragraph"*.
- **Folding and unfolding** from the keys do nothing in a PDF tab.

**PdfPane's own find prompt** takes the panel's place in three cases: on a
build before 4149, while Vintage or NeoVintageous is enabled (their `n`, `N`
and `/` search the buffer themselves), and in a tab whose panel stopped
behaving the way it was measured. That last one is noticed, not guessed:
the status bar names the build and the OS, the console gets the evidence,
the panel closes and the highlights stay. Such a tab keeps the prompt until
it is reopened or Sublime restarts, or until **PdfPane: Try the native find
panel again**. The prompt is one line: `enter` and `shift+enter` walk the
matches, `alt+r` / `alt+c` / `alt+w` (`super+alt+` on a Mac) toggle the
modes, and its caption says
which are on. **PdfPane: Status** says which of the two every tab uses,
and why.

### Find All

Find All, the find panel's button or `alt+enter`, lists every match in the
document: a header naming the search, then one row per match — its page and
the line of text around it, the match outlined — and, in a LaTeX build with
SyncTeX data, the `.tex` line it came from, in a column of its own between
the page and the text.

![Find All: every match with its page, the .tex line it came from, and the text](docs/images/find-all.png)

```
Find All  "anchor"  in pgfmanual.pdf  — reading  keep in a tab

p. 12:    shapes.tex:88             …the node's anchor is placed at the given coordinate…
p. 126:   trees.tex:12              [parent anchor=east,child anchor=west,grow=east,
p. 131:                             the anchor of a node is where it is placed…
reading -- listed pages 1–131 of 1,321, 3 matches so far
```

The list fills in while the document is read, in page order, and the line
under the last row says how far it has got — on a long PDF opened a moment
ago, first `waiting for the text index: 640 of 1,321 pages indexed`, counting
up; reading goes on in the background while you scroll, read or walk the
matches with `f3`. The status bar says where the list is (`-- the list is in
the panel below`, or `in its tab`), and Find All with nothing to list says
`search first, then Find All lists them`. It stops at 10,000 matches and
says so, with the real count. Searching for something else stops the
reading; the rows stay and keep working, and Find All for the first search
again goes on from where it stopped.

| Key | In the list |
| --- | --- |
| `up` / `down`, `pageup` / `pagedown`, a click on a row | Show that match on the page, marked once the page is drawn; with the search still live, `f3` in the PDF (or in the panel) goes on from it |
| `enter`, keypad `enter`, a double-click | Go there: the PDF gets the keyboard, and back (`alt+left`, `ctrl+super+left` on a Mac) returns to where you were before you moved in the list |
| `escape` | Put the page back where it was before you moved in the list |

Going on reading instead — the wheel, a click on the page, another tab —
keeps the match you looked at, and back returns to where you were before.

A source link like `trees.tex:12`, underlined, opens that file at that
line with a **double-click**, the right file of a multi-file project — a
chapter brought in by `\include`, one in a subfolder too — as inverse
search does. A single click on it only moves to its row, and a
double-click anywhere else on the row goes to the match. A long
name is cut in the middle so the line number stays. The links are text:
you can copy them and find them. They fill in for the rows you can see. A
row SyncTeX has no answer for, or whose `.tex` is not on this machine, says
`no source`. A lookup that failed -- `synctex` timed out, exited with an
error, or could not be started -- says `lookup failed` and is tried once
more (two attempts a row in all, 10 s apart); after three failures in a row,
or ten in all, the list stops looking, and its header says why and that
Find All again retries. A link whose file is no longer there says so
instead of opening an empty tab. If the SyncTeX data is older than the
PDF's build, the header says so and the links are underlined dim. When
`synctex` itself cannot be used, the header says why. With SyncTeX data,
`synctex_path` unset and no `synctex` found, it says `source links: synctex
was not found -- install it (TeX Live or MiKTeX) and restart Sublime, or set
"synctex_path"`. With `synctex_path` set to a path that does not work, it
says `synctex_path does not work -- see "PdfPane: Status"`, or
`synctex_path could not be started -- see "PdfPane: Status"` for a
folder or a file inside WSL that cannot be run, and `synctex_path could not
be started -- see "PdfPane: Status", then Find All again` for one on
this machine, which is asked again. With
`synctex_path` unset and a probe for `synctex` that did not answer -- it
timed out, could not be started, or WSL reported an error -- it says
`synctex did not answer (…) -- Find All again to look again`. When WSL
itself could not be asked for it, it says `synctex could not be run (…) --
install it or set "synctex_path", then Find All again`. With `synctex_path`
set and its probe failing, it says `synctex_path did not answer (…) -- see
"PdfPane: Status", then Find All again`, or `WSL could not be asked
for synctex_path (…) -- see "PdfPane: Status", then Find All again`
when WSL itself said why.

**In the bottom panel**, the default. It opens where the find panel was,
one per window, and comes back with Find All or Sublime's panel switcher.
`escape` also closes it, and in the PDF tab the first `escape` closes it
before a second clears the highlights. The find keys pressed in the list go
to the PDF: `ctrl+f` there searches the document, not the list. When another
tab covers the PDF, moving in the list says so on the status bar and in the
list's header, and `enter` brings the PDF forward. When the PDF changes on
disk, the panel lists it again, keeping your place, at once if it is showing
or else when you show it — while its search is still the one in the find
panel. Otherwise (you searched something else, or cleared the search with
`escape`) its rows stop moving the page, its header says the PDF changed,
and its last line says to search the word and Find All again; its source
links still open the lines they were found at, and the header and last line
begin `source links: from the build of …`, the build those lines come from.
The panel closes when the PDF's last view in its window does. **keep in a tab**, a link in
its header, moves the list into a tab of its own, without reading anything
again.

**In a tab of its own**, with `"find_all_results": "tab"`. It opens beside
the PDF, in the same group, both showing; one tab per Find All, and each
new one takes the place beside the PDF of the results tab PdfPane put there
last, which stays open behind it — a results tab you put beside the PDF
yourself stays where you put it. Which tab PdfPane put there is kept in
memory only: after reloading PdfPane or a restart, the next Find All adds a
pane. The same search again brings its tab back. Moving in the list shows
the match while the PDF is showing; when the tab covers it, the status bar
says so, and `enter` still goes there.
`escape` puts the page back while you are looking through the list, and
never closes the tab. Sublime's own find works in the tab: `ctrl+f` searches
the list itself. Every row's source is looked up in the background, the
ones you can see first, so the links are kept with the tab.

**A tab freezes** when PdfPane reads a changed PDF in, or the PDF is
closed: its name and every row say `(old)`, its header says why, when, and
how far it had read, and the rows no longer move the page (but for a PDF you
closed, below). Its links still
open; its header's state and the line under its rows begin `source links:
from the build of 14 Nov 14:02`, the build their line numbers come from,
apart from the time it froze. A row never looked up says so. Find All lists
the new version in a new tab. Reloading PdfPane, or closing the PDF's tab
while a Split View of it stays open, keeps the list as it is; one still
being read stops there, and Find All goes on with it. After a restart a
results tab comes back only when Sublime's `hot_exit` is on; then it comes
back frozen, with the source links that were found. Saving a results tab
makes it an ordinary file.

A row's page label (`p. 126`) is underlined like a link in every list, a
frozen one too: `enter`, or a double-click on the page, goes to the PDF;
where it cannot, it says why. In a tab frozen because you closed its PDF,
`enter` or a double-click on a row opens the PDF again beside the tab and
goes to that match, as long as the file is still the version the list was
made from; otherwise the status bar says why and nothing opens. After a
restart, reloading PdfPane, or closing and reopening its project, a frozen
list's rows no longer open the PDF: run Find All again.

While a PDF has changed on disk and its tab still shows the version it read
(see the first list above), a list's rows still go to their page and its
found links still open, the list's header and last line saying `source
links: from the build of …; new ones after a Reload`; nothing more is read
until the PDF is.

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

**Forward search** runs in the `.tex`, not in the PDF. Right-click a line of
the `.tex` and choose *"Show this line in main.pdf"* (the row names the PDF
it will use: `main.pdf`, `build/main.pdf`, `../main.pdf`, or its whole path
when it lies elsewhere): the PDF scrolls to that line and flashes a band
there. If the PDF is not open it opens beside the `.tex`; if it is open but
hidden behind the `.tex` in the same pane group, it joins it side by side.
The keyboard stays in the `.tex` -- except while a PDF is still loading: it
keeps the keyboard until it lands, then gives it back. A PDF with no
SyncTeX data beside it shows the row greyed, *"… -- it has no SyncTeX
data"*, and a missing `synctex` greys it with *"… -- synctex was not
found"* -- or, where a path you set for it does not work, with what the
forward search itself would say, such as *"… -- synctex_path does not
work"*. In a file that is not `.tex`, `.ltx`, `.latex` or `.dtx` the row is
not there. The palette's
**PdfPane: Forward search (LaTeX) — show this line in the PDF** does the
same for the line your caret is on, also in an `.Rnw`, and brings the PDF
beside the `.tex` the same way.

**Which PDF.** PdfPane takes, in this order: `"pdf_pane_pdf"` if you set it;
`% !TEX root` and `% !TEX output_directory` if the file declares them (the
root's output directory, then its own directory, then the file's own); a
PDF you chose for this file before (below); the PDF beside the `.tex` with
its name; and otherwise looks nearby -- the `.tex`'s folder and up to three
above it (stopping at the project's top, such as a folder with `.git`), their
`build`, `out`, `output`, `_build`, `.build`, `pdf` and `dist` folders, and
every PDF open in PdfPane. When exactly one PDF there has SyncTeX data that
lists this very file, it is used: an `\include`d chapter finds its thesis
with nothing set. A main file (a `\documentclass` near its top) then takes
the PDF of its own name in its own folder or one of those output folders,
never one in a folder above it. Otherwise the row reads *"Show this line in a PDF…"*, and
its click (or the key, or the palette) opens a list: first the PDFs whose
SyncTeX data lists this file, then the other PDFs nearby, each with its
whole path and, where it cannot be used as it is, why ("no SyncTeX data",
"its SyncTeX data does not name this file's path"), and last *Browse…*. The
PDF you pick is shown, and remembered in PdfPane's own cache folder --
never in your files -- so the row names it from then on. PdfPane asks again
when that PDF is gone, when its SyncTeX data stops listing the file, or when
the main file it was built from is gone (you renamed `main.tex` to
`thesis.tex` and rebuilt). **PdfPane: Choose the PDF for this file…** in the
palette changes or forgets that choice; where `pdf_pane_pdf` or a `% !TEX`
line decides, it says which one. A PDF with no SyncTeX data is not
remembered (*"that PDF has no SyncTeX data -- build with -synctex=1"*). A
main file (a `\documentclass` near its top) that has no PDF yet shows the row
greyed, *"Show this line in main.pdf -- not built yet"*, and a `pdf_pane_pdf`
or a `% !TEX root` that names a file which is not there greys it with
exactly that. While PdfPane looks, the `.tex`'s status bar says *"looking
for the PDF of ch1.tex…"*; it never waits more than five seconds.

To name the PDF per project, put `"pdf_pane_pdf": "build/thesis.pdf"` in a
`.sublime-project`'s `settings` block: a relative path there is taken from
the project file's folder, so it names one PDF from every chapter. Set
anywhere else (your User settings, a syntax's settings), a relative path is
taken from the `.tex`'s folder. Forward search's answer, the page it found
or why it found none, shows on the `.tex`'s status bar for a few seconds,
as well as on the PDF's, and when it found none, the console keeps the line
too.

**Inverse search** is a right-click on the line you want, then *"Open the
source of this line"*: the `.tex` that produced it opens at that
line, in the right file of a multi-file project. It resolves to the nearest
line of text, so blank paper, margins and figures do nothing. The PDF never
leaves the screen: with a `.tex` and the PDF side by side, a source in
another file takes the `.tex`'s place beside the PDF, the `.tex` staying
open behind them; in any other arrangement (the PDF alone, or beside
several files) the source opens as one more pane just left of the PDF.
Find All's results tabs beside the PDF stay. A double-click on a source
link in Find All's list does the same.

`Example.sublime-mousemap` has the same thing in one step —
`ctrl`+right-click — ready to copy.

The page itself is paper. The pointer is an arrow over the text, because a
hand is a promise that a click will act and there it would not: nothing in
a PDF is clickable by default, and in this editor the hand and the click
are the same fact, so the one cannot be had without the other. The only
live thing on a page is the document's own **hyperlinks**, which, once the
page is drawn, show a hand and a tooltip saying where they go before you
follow them. A link acts
on the first click in whichever pane shows it, also when that pane is not
the focused one: a PDF side by side with a text file or another PDF in one
group, or either half of a *File ▸ Split View*. The pane you clicked
follows the link and gets the keyboard, the other one stays where it is,
and the tabs stay side by side.

In a split window, **right-click the PDF to bring the pane forward** — a
left click on a page does not reach Sublime at all, which is a property of
how a phantom takes the mouse rather than a choice.

Set `"synctex": false` to turn both directions off.

If nothing happens, run **PdfPane: Status** in the `.tex` or the PDF. Its
*Tools* part says each place's synctex, and its *SyncTeX* part whether
inverse search is usable in the tab and why. When forward search goes wrong,
its line on the status bar says why for 6 s; the console keeps every failure.

If the `.synctex.gz` is another build's, PdfPane says so and jumps
anyway. `synctex` itself compares nothing: paired with a stale file it
answers with the wrong page, exit 0, no warning. What the files contain
decides, and a timestamp only ever adds a doubt:

- *SyncTeX data is from another build: 969 pages, this PDF has 961* — the
  data describes a different number of pages. This also shows while a DVI
  route's rebuild is still converting, and then it is true too.
- *SyncTeX data was made for a DVI build; pdfTeX wrote this PDF* — the data
  is for a `.dvi`/`.xdv`, but the PDF's own header says pdfTeX or LuaTeX
  wrote it.
- *SyncTeX data may not belong to this PDF* — TeX's log beside it says how
  many bytes of the PDF it wrote, and the PDF's first bytes are not the PDF
  TeX wrote (another program adding to the end of that PDF is fine).
- *SyncTeX data may be from an earlier build: 7 seconds older than the PDF*
  — only when TeX's log gives no byte count (no log, xelatex, a DVI
  route): more than 5 s for a PDF TeX wrote itself, more than a minute for
  a DVI route's converter.

Measured on TeX Live 2023; MiKTeX's log and its sidecar handling are not
measured yet.

Nothing is bound outside a PdfPane tab, so forward search has no default key
and no default mouse gesture: the right-click row above is the default way.
Sublime already uses `ctrl+shift+click` for "add to selection and extend",
and PdfPane does not take that from you inside someone else's file type.
`Example.sublime-mousemap` has the gesture ready to paste; it runs when you
let go of the button and searches the line under the pointer then (a drag
searches where it ends). It does not focus the pane it clicks: in a `.tex`
whose group is not the focused one, the PDF opens in the focused group,
in front of its file, rather than beside the `.tex`. Or bind a key, which
searches the caret's line:

```json
{ "keys": ["ctrl+alt+j"], "command": "pdf_pane_forward_search",
  "context": [{"key": "selector", "operand": "text.tex.latex"}] }
```

Everything else lives in the command palette under `PdfPane:` — outline,
reload, the page appearance, the other two fits, extract text, export PNG, print, open
externally, Status, Report a bug. Nothing
is bound outside a PdfPane tab, and no bare letters are taken. If you want
`n`/`N`/`o`/`r`, they are in `Example.sublime-keymap`, commented out, ready to
paste into your own key bindings.

Scrolling needs its own command because the buffer holds one line per page:
Sublime's own line motions would jump an entire page at a time.

In a split window, right-click a PDF to give its tab the focus, or click
right of the paper or below the last page: a page is a phantom, and a left
click on one — the gap between pages included — leaves the focus where it
was, so the next key you press would go to the other pane. The page keeps an
ordinary arrow pointer.

A PdfPane tab reports the PDF as its file name, so `${file}` and
`${file_path}` work in your own key bindings and build systems — open the
document in your system viewer, reveal its folder, copy its path. Sublime
therefore believes the buffer *is* your PDF, and the buffer is one empty
line per page. So no save writes that buffer to your PDF: `ctrl+s` writes
your marks and nothing else, and every other save that reaches the tab —
*File ▸ Save*, *Save All*, a build that saves — is pointed at a throwaway
file while it runs, with the PDF's bytes kept as a second net up to
256 MB. A PDF renamed under its tab (*File: Rename File*, the side bar's
*Rename…*) is followed, after a restart too, and closing the original of a
Split View hands the document and your unsaved marks to the other view --
by any route, *Close Selected Tabs* included, which tells PdfPane nothing. A
Split View of a PDF tab stays open through every save. If another program
replaces the PDF while Sublime reads it back after a save, a new mark waits
(*being read back -- mark again in a moment*) until the file holds still.

**When your marks cannot be written** — the PDF is read-only, another
program has it open, it was deleted or moved, the tab is still loading —
the save is refused, the tab stays modified with your marks, and the status
bar says why. A close, *Close Window*, *Exit* or a project switch waiting on
that save stays open, whichever way it was started — `ctrl+w`, the tab's ✕,
a middle click, the window's buttons.

**A save that takes too long.** mutool gets 120 s for a save; one still
writing its append then gets up to 30 s more. When it ends without saying
it saved, the save is refused and the status bar says what the file shows:
*the last save attempt timed out (the save took longer than 120 s); a save
of this file may time out again -- your marks are kept* when the file is as
it was; *cannot tell whether this save wrote your marks -- they stay
unsaved here; Reload shows what thesis.pdf holds* when it changed -- then,
if Reload shows the file already has them, the context menu's *Discard …
unsaved changes* keeps the file's; a save before that adds a new mark a
second time, and writes no edit or removal: it lists those in the console
as no longer fitting; *the save was
stopped while writing thesis.pdf -- it may be damaged* when its end is cut.
Sublime waits for the save the whole time: past a few seconds Windows may
offer to close it -- wait instead. Saving a mark into a very large PDF holds
Sublime for a moment even when all goes well: about 2.4-2.8 s at 384 MiB
with the WSL mutool, 1.1-1.9 s with the Windows mutool.exe, nearly all of it
mutool's own save.

On Windows the save fails at the PDF itself, as a read-only text file's
does: PdfPane holds the file against writes while the save runs, and the
status bar keeps the reason until the marks are written; the tab stays
modified. **ctrl+s** shows no box for it (a quiet save). *File ▸ Save*,
*Save All* and a close's *Save changes?* → Yes still get Sublime's own
*Unable to save* box naming the document -- Sublime gives PdfPane no way to
make those quiet. Unless the PDF is read-only, the box's error text says the
file is in use by another process: that process is PdfPane's own hold. For a
read-only PDF Sublime first asks in its *write-protected* box: *Overwrite* there makes the file writable but writes
nothing, and the status bar then says *thesis.pdf is writable now -- save
again to write your marks*. For this, PdfPane sets `atomic_save` to false in
the views of a PDF (only there: your setting for every other file is
untouched), since a save that replaces the file cannot be held. With
`save_on_focus_lost` on, a view of the PDF that PdfPane has not met yet (not
seen in practice) may get Sublime's own box asking whether to save it once
at a close, and then at most one *Save As* dialog.

A program that holds the PDF open and lets no one else write to it — a
writer, or a viewer that locks the file as Acrobat does — makes the save fail
at the PDF in the same way, with no hold of PdfPane's.

Where the PDF cannot be held — on Linux and macOS, and on Windows when the
PDF was deleted or moved, another program is writing it and lets others
write too, or its drive has no file locking — the save is pointed at a path
that cannot be written instead. Sublime's *Unable to save* box then names
the document on a plain save, and on a *Save As* from the dialog the name you
chose; its error, "path not found" (*Das System kann den angegebenen Pfad
nicht finden* on a German Windows), is Sublime's wording for a refused write,
and the status bar line beside it says the real reason. A save of
a deleted PDF fails the same way, whatever box Sublime shows for it, and the
marks stay in the tab until the file is back.
With `save_on_focus_lost` on, a close there can also bring up a *Save As*
dialog for each save Sublime had queued; cancel them.

*File ▸ Save As…* writes a copy with your marks to the file you name, and
the tab moves onto the copy. A Save As onto the PDF's own name in another
letter case (*Thesis.pdf* for *thesis.pdf*) in a folder that ignores case is
a save of the PDF: your marks go into it. A Save As onto the PDF under any
other name — a hard link, a short 8.3 name, a substituted or mapped drive,
`\\localhost\c$`, `\\wsl$` for `\\wsl.localhost`, `C:\` for its
`\\wsl.localhost\…\mnt\c` spelling — is a Save As like any other: Sublime
writes there, and PdfPane puts the copy (the PDF as it was plus your marks)
over that write, so the PDF ends holding your marks. The status bar's line
says the original *is unchanged* only where PdfPane can tell the file you
named is another file. Onto an existing file, Sublime may show its *Unable
to save* box although PdfPane's copy then lands there: the status bar's line
is the true one. Where Sublime did not
leave its own write at that path — another program holds the file, the
folder refuses it — PdfPane leaves the file as it is and says so: *the Save
As did not create X -- nothing was written there*, or what it read in each
file, by its own path -- *held.pdf could not be read; b.pdf still holds your
PDF -- PdfPane did not write it*, *ro.pdf holds a PDF that PdfPane did not
write*, *rw.pdf holds something else*; your marks stay unsaved. The status bar's save line then says what the Save As found: *your 1
mark is not in copy.pdf yet -- the Save As left no file there; Save As again*
when the file you named did not exist before and still does not (Sublime never
made it, or PdfPane removed what Sublime made when its copy could not go over
it); *… found it deleted or moved* only when a file was there and is gone;
*PdfPane could not make its copy for the Save As (see the console)* when
PdfPane's own copy in TEMP failed and your file was never touched; what stops
the file you named being written, when something does: *… found it open in
another program; close it there, then Save As again* (a PDF open in Acrobat or
Reader), *… found it read-only; clear that, then Save As again*; *PdfPane left it
as it is (see the console)* when it held something else, was empty, or the Save
As was cut short, with nothing stopping a write; *PdfPane could not read it to
check the Save As* when it could not be read. Every line about the file you
named ends *Save As again*, for a save writes your PDF, never that file. A Save As refused because of your PDF itself --
deleted, still loading, not open, or changed on disk -- names your PDF, not the
file you named; so does a Save As whose copy reached the file you named while
the tab had no document open (*thesis.pdf is not open in this tab*), and one
whose copy went over but whose tab could not be updated (*PdfPane could not
finish updating the tab after the Save As (see the console); save again*).
Where your PDF itself got the page text -- a Save As onto it under another
name, a hard link, whose copy could not go over -- the save line says the one
remedy: *nd.pdf holds this tab's page text -- your annotated PDF is in <the
copy>: close this tab without saving, copy that file over nd.pdf, then reopen
it*. After a Save As onto a read-only file, a save of the tab that follows --
yours, or the one Sublime's write-protected box starts -- goes into your own
PDF, not into that file (PdfPane had already put the tab back on your PDF);
the Save As line then says both: *the last Save As did not write ro2.pdf
(read-only) -- this save wrote your marks into c2.pdf; to put them in ro2.pdf,
clear that, then Save As again* -- unless that file was your PDF under another
name, which then holds them, and nothing is said of it.
Whenever PdfPane's copy — your PDF with your marks — does not go
over the file you named, PdfPane keeps it in your TEMP folder as
`pdfpane-saveas-….pdf` and names it in the line -- on Windows, when that
folder is the one `%TEMP%` names, the status bar writes it
`%TEMP%\pdfpane-saveas-….pdf`, which opens as typed in Explorer's address
bar, and the console has the full path; PdfPane never deletes such
a copy, so delete it yourself once you no longer need it. The line stays in
the tab's status bar until its next save; while that copy is still there,
the status bar keeps pointing to it. If Sublime reloads PdfPane, or
crashes, in the instant between writing a Save As and PdfPane putting your
annotated PDF over it, the file you chose holds the tab's page lines instead;
if that file was your PDF under another name, your PDF holds them. Nothing is
lost: PdfPane's copy holds your PDF with all your marks. After a reload the
tab tells you where that copy is: close the tab without saving, copy the file
over, then reopen it. After a crash nothing can tell you, and the copy is in
your TEMP folder as `pdfpane-saveas-….pdf`. A tab holding unsaved marks whose PDF cannot be opened —
caught mid-compile, missing or encrypted after a restart — stays open with
them and reads as modified: *PdfPane: Reload* opens it again, and it reopens
by itself when you come back to it once its file has changed and is
complete. An encrypted one asks for its password in that tab, when it is
in front. One
consequence worth knowing if you run build systems from the keyboard: with a
PdfPane tab focused, `${file}` is the PDF, not the `.tex` beside it.

**A PDF mutool had to repair** -- every `pdfunite` output, some merged or
cut-short files; the page line says *mutool had to repair it to read it* --
cannot take your marks in place: mutool refuses to add to a repaired file,
and ctrl+s says *your 1 mark is not in x.pdf yet -- mutool refused to write
it; Save As writes it into a new file*. *File ▸ Save As…* to a new name then
writes a whole new file: mutool's repaired reading of x.pdf with your marks in
it, as editable annotations. x.pdf itself is never written, and the tab moves
onto the new file, which opens without a repair. The line says so: *wrote
y.pdf with 1 mark(s), whole from mutool's repaired reading of x.pdf -- this
tab now shows it, and x.pdf is unchanged*. A repair can miss parts of a
file's later updates (another program's notes added since), so when x.pdf has
any, the line adds *x.pdf has objects after its first %%EOF (later updates a
repair can miss) -- check y.pdf*; x.pdf keeps whatever it has. A Save As whose
target may be x.pdf itself -- x.pdf under another name, or a file with
exactly its bytes -- is refused instead, with the same line. With no marks, a
Save As is a plain copy. For a tab whose mutool runs in WSL with no Windows
mutool, the whole file is written in WSL's own temp folder and checked as it
comes back; where that folder cannot be used, it is written across WSL's link
to Windows, which is slow (16 to 19 s at 200 MB, with Sublime held all that
time), and the console says so.

**A large PDF on a drive letter, with MuPDF in WSL**, is saved through a
working copy on WSL's own disk, where mutool is fast, and only the new marks
are appended to your PDF: about 1 s at 50 MB where writing it over WSL's
link to Windows took about 2 minutes. While that runs, PdfPane holds the PDF
so that nothing else can write it, and checks that what comes back is
exactly an append, made on a copy of exactly the bytes it holds, before a
byte of it is written. If WSL cannot make its
copy (no room on its disk, or a read error), the save goes the slow way, and
the status bar says *WSL could not make the save's working copy -- saved in
place (slow); the console says why*. What stays true of every save that
appends: a power loss or a crash in the middle of its final write can leave
a PDF that opens as it was but that PdfPane cannot save again until another
program re-saves it (`mutool clean` does). Around 200 MB a save can hold
Sublime for several seconds, and a save that takes more than 120 s — about
2–4 GB — is refused with nothing written.

**If another program writes or replaces the PDF while PdfPane is saving into
it** (a save takes a few dozen milliseconds, longer for large files or
through WSL), PdfPane does not notice. Your marks may go into the other
program's version, that version may be overwritten by the old one plus your
marks, or your marks may be lost although the save said it wrote them. The
tab may then show pages of two versions until you reload. This applies on
every platform and file location.

**A tool's own message on the status bar** is one line: PdfPane's sentence,
then the tool's text in brackets when it is short, else *-- see the console*,
where the tool's whole text always is. A tab whose PDF could not be opened
says *could not open k.pdf -- see the console; PdfPane: Reload tries again* --
or, where PdfPane itself knows why, its own words and remedy: *could not open
k.pdf -- cannot use the UNC path … from WSL: map it to a drive letter, or copy
the PDF somewhere local.* On Windows a file another program holds -- a PDF open
in Acrobat or Reader -- is named so: *… found it open in another program;
close it there, then save again*.

**If another plugin's save points the tab back at your PDF** — a save
handler that runs after PdfPane's and puts the tab's old name back, after
PdfPane had sent the save elsewhere — Sublime writes the tab's page text over
the PDF: a few bytes of line breaks (69 for 70 pages), and the marks that
save had just written go with the document. During a *Save As* the same handler can
send that write onto the original instead of the file you named. PdfPane
cannot stop it and does not undo it; it tells you. The status bar then shows
*PdfPane: thesis.pdf was overwritten with this
tab's page text (3 annotation changes lost) -- probably another plugin's save;
this save kept no copy: rebuild it or restore a backup* (*thesis.pdf is now
empty* on a tab Sublime loaded as Hexadecimal, whose page text it writes as
nothing). The console has the whole account: the file's path, how many bytes
it now holds, and what to do. Undo in the tab cannot bring the PDF back — the
tab never holds its bytes — so build it again if it is a build product, or
restore it from a backup. After a *Save As* the line says your annotated copy
is kept, and the console names it in your TEMP folder with the steps to put it
back: close the tab without saving, copy that file over the original, reopen
it. The line goes by itself once the file is a complete PDF again, and the tab
then follows it as it follows any change on disk. While the line is up, a
later save that overwrites the file again leaves the line as it is; the console
reports each one. While it is up, no mark can go into the file: a highlight,
or (while Sublime still reads the file back after the save) a note, a removal
or an undo or redo of a mark, says *PdfPane: thesis.pdf was overwritten -- a
mark needs the PDF back (rebuild it or restore a backup)* -- after a *Save As*,
*… a mark needs the PDF back; your annotated copy is kept (see the console)*.
Once the PDF is back, marks
work as before. Not caught: a write PdfPane
never sees the end of (PdfPane disabled, Sublime crashing), a PDF of one page
left empty (it looks like a build truncating it), a file that could not be
read when the save began, and a save made while the tab is reading the PDF
back or is not showing its pages yet.

### When PdfPane is off, upgraded or reloaded

While PdfPane is turned off — disabled, being upgraded, or stopped by an error in its own code — every PdfPane tab
is taken off its PDF and shows *thesis.pdf (PdfPane is off)* in plain text: a Save All then has nothing it could
write over your document. When PdfPane is back, each tab gets its name and its pages back. An upgrade, or turning
PdfPane off and on, keeps each tab's place and its undo; an encrypted PDF asks for its password again when its tab
is in front, because PdfPane never holds a password while it is off.

A tab whose save was still running at that moment can never finish that save, so the tab gets no pages and
refuses its saves until Sublime restarts. Its status line says what to do: with marks not yet written, restart
Sublime (with hot exit on, they come back); with none, close the tab and open the PDF again. Its title stays
whatever Sublime shows for it.

### Large PDFs

With auto-open on, a PDF you open as Sublime opens any file becomes PdfPane's in that tab. Sublime reads the whole file
first, which is what costs the time and the peak. As measured on one 4-page PDF padded to size: at 50 MB the first page
comes after 4 to 5 s, and the peak is about 790 MB for a moment; at 200 MB, after 14 to 16 s, and about 3 GB. Once open that
tab holds much less: about 62 MB and about 121 MB. A PDF of thousands of real pages holds more, by how much is not measured.
Closing the tab gives it back. A tab *PdfPane: Open PDF* makes itself, with no Sublime tab to take over, holds more on the same
PDF: about 400 MB and 1.5 GB.

Sublime also lays a heavy PDF out over a while after it opens, and until then it knows only the first pages' height.
Measured: 1 to 5.6 s on PDFs of 3 to 19 MB; 17 s on a 141 MB scan and up to 40 s on a 282 MB one; a 10,368-page,
27 MB PDF was laid out by the time it opened. A jump into it in that time — a forward search, a page
asked for, the page you left it on, a Find All row — waits for that layout: the view stays at the top, the status bar
says where it is going, and names no page on screen while it cannot be certain which one is there: `Page – / 71
(laying out; going to 56)`, the dash claiming no page (`Home` there reads `Page – / 71 (laying out; going to 1)`).
The pages
there are drawn first; then the view goes there once, and a forward
search's band and line come with it. PdfPane's own keys in that time move where it is going (PgDn goes to page 57); a
mouse wheel moves the top a little and is overridden by the jump. Nothing is recorded as your reading place until the
jump has happened.

### Copy ▸ Image

Right-click a picture on a page and choose **Copy ▸ Image**. It goes on the
clipboard as the file stores it: its own pixels at its own size, with its
cut-out shape and its transparency. It is not a screenshot of the page, so
text printed over the picture is not in the copy. On Windows it goes on as a
PNG, and as a bitmap on white for programs that do not read PNG; on macOS as
a PNG and a TIFF, both with the transparency; on Linux as a PNG only. A
picture larger than 40 megapixels is scaled down, and the status bar says
from what.

The entry is there once PdfPane has looked at the page's pictures, a moment
after the page appears; until then the menu's first line says the page is
being indexed and Image follows. It needs the MuPDF backend. Some
pages offer no Image yet: a scan built of layers (a photo with its text
laid over it as a separate black-and-white layer). A picture repeated as a
pattern offers Image on one tile at most.

Tested on Windows. On macOS and Linux it is untested so far: if a copy fails
or pastes wrongly there, please report it with *PdfPane: Report a bug*, and
paste the PdfPane lines from the console (ctrl+`) into its Console slot. On
Linux it uses xclip or wl-clipboard, whichever your session has; that program
keeps running in the background until the next copy takes the clipboard.
*PdfPane: Status* says which one it found, or why there is none.

### Printing

*File ▸ Print…* — or *File: Print* in the palette, or *PdfPane: Print* — in
a PDF tab opens the document's pages in your browser, the way Sublime prints
any other file, and the browser's print dialog does the rest: the printer,
the range, the copies, the preview. Each page is drawn at 300 dpi on a sheet
of its own size and orientation, with no margin and no scaling. The tab
opens as soon as the print's copy of the PDF is made and fills in under
*Preparing page k of N…*; the dialog comes up when the last page is in. If
the PDF turns out not to allow printing, or your unsaved marks cannot be
added, the tab says so instead and never prints.

What is on the paper is the document as a printer would have it:

- **Its print rules, not the screen's.** An annotation without the Print
  flag stays off the paper; one marked "print but do not show" goes on it;
  layers switch to their print state (MuPDF only).
- **Your unsaved marks print as saved**: a pending highlight is there, a
  pending removal is gone, an edited note says what you changed. Nothing is
  written to your file to do it — the marks go into the print's own copy.
- **Its own colours.** The page appearance never reaches the paper, and
  neither do PdfPane's bands, page titles or search highlights.
- **Hairlines are solid.** A line thinner than the paper's pixel prints as
  one solid pixel rather than as a grey dotted trace.

A long document — more than 30 pages on MuPDF, 15 on Poppler — asks which
pages first (`3`, `5-7`, `-5`, `7-`, `1,3,7-9`, or `all`; Enter on an empty
answer is all, and a page outside the document asks again), and says about
how much disk the print takes (a page of text takes less, a photograph more). *PdfPane: Cancel printing* stops the preparation, and
while one runs *File ▸ Cancel Printing* does too. The pages are written to
your temp folder (`~/Downloads` on Linux when it exists, as Sublime does).
No timer: the next print removes every earlier one's pages but the last
finished print's, closing Sublime does the same, and the next start removes
them all, as a removal of PdfPane does — so at most one finished print's pages stay on disk until the next
start, the decrypted pages of a protected PDF included. A browser tab or
dialog still open on an older print loses its pages when a newer one starts.
Two Sublimes sharing the temp folder never remove each other's prints while
both run; once one has quit, the other's next print or start removes what
it left. Each running Sublime keeps a small `pdfpane-instance-….lock` file
there that says so, made at its first print — a session that never prints
makes none.

With the focus in a panel — the console, a build's output, a note — Print
from the menu or a key prints that panel, as Sublime does. From the palette
it prints the PDF, because the palette returns the focus to the tab first.
With the focus in the find or replace field over a PDF, it prints the PDF.
With an input panel open (a password, a page range, Rename…) Print says to
close it first.

What it does not do, and where it can differ:

- **Sublime without its own Print in PdfPane's plugin host** (Default loaded
  in another host): *File ▸ Print* then prints the tab's empty page lines;
  *PdfPane: Print* prints the pages. *PdfPane: Status* says which.
- **Another package's Print.** One whose `html_print` loads or reloads after
  PdfPane's takes Print over on every tab until PdfPane reloads;
  *PdfPane: Status* names whichever is current. One that rewrites `html_print` in
  an `on_text_command` listener can bypass PdfPane from the menu and keys.
  PdfPane hands every other tab to the `html_print` that would have run
  without it, but that package's own `is_enabled`, `is_visible` and
  `input` are not consulted: Sublime asks PdfPane's, which has none.
- **Poppler** prints without layer print states and without `/UserUnit`;
  a CropBox larger than the MediaBox comes out differently from MuPDF; a
  printable link with a border and no appearance prints its border. It is
  slower (PNG pages), so it asks for a range from 15 pages, and it needs
  `pdftocairo`, which comes with Poppler.
- **Black** may print as four-colour black or as K only, depending on how
  your renderer was built.
- **Browsers**: measured in Chromium only. Turn off the dialog's *Headers and
  footers*, or the date, the title and the file's address print over the
  sheet. A printer that cannot print to the edge may cut what lies there.
  Firefox and Safari are untested. If `.html` files open in an editor
  rather than a browser, see `print_using_browser` below.
- **A protected PDF**'s decrypted page images stay in the temp folder while
  that print is the last one finished, until the next start at the latest;
  in `~/Downloads` on Linux a file manager may make thumbnails of them.
- **Cancel stops the drawing at once, but not the two short steps before
  it**: writing your unsaved marks into the print's copy, and reading the
  copy's page sizes. They finish in their own time, usually a second or two;
  a file one of them still holds stays behind, and the next print or start
  removes it.
- **A cancelled or failed print keeps its `print.html`, `state.js` and
  marker** (no pages) until the next print or start, so its browser tab can
  say what happened.
- **On Linux, a deleted or replaced `pdfpane-instance-….lock`** makes that
  running Sublime's finished prints look abandoned to the others, which then
  remove them; its running print stays safe (its own lock is in its folder).
- **Print folders written by a PdfPane build from before 2026-10-16** carry no
  instance in their marker and are removed as an abandoned Sublime's.
- **A cancel in the instant MuPDF-in-WSL makes its WSL-side folder** can
  leave an empty `/tmp/pdfpane-print-…` there; WSL clears `/tmp` when it
  restarts.
- **A PDF that does not allow printing is refused**, even when it was opened
  with its owner password. A "print at low resolution only" permission is
  not honoured either — it refuses.
- **A `.pdf` tab that is not a PdfPane view** (auto-open off, or a file
  PdfPane gave up on) says to print from one, instead of printing its bytes.
- **A document that does not allow printing and is longer than the range
  threshold** asks for the pages before it says no.
- **On Windows with MuPDF in WSL**, the whole print runs on WSL's side, in a
  folder of the print's own under WSL's `/tmp`: its own copy of the document,
  your unsaved marks written into it, its print rules and the large
  intermediate images, and only the finished pages cross to Windows (a 50 MB
  PDF's print rules took 96 s over WSL's link and 0.28 s there). *Cancel
  printing* stops the marks' write too. If WSL's `/tmp` cannot take it, the
  print runs in the temp folder, which is several times slower, and the
  console says so. Poppler's pages are the finished images and always cross.

## Settings

Preferences > Package Settings > PdfPane > Settings. Every key is commented
there. The ones worth knowing:

- `backend` — `"auto"`, `"mupdf"` or `"poppler"`
- `cache_budget_mb` (128 by default) — how much a tab keeps of what it has
  rendered, in megabytes. A page on screen in any view is always kept,
  whatever it says. Beyond those, pages are kept nearest the screen first
  while they fit, and a page that would not fit is not rendered ahead at all.
  0 keeps only the pages on screen and renders nothing ahead. It is a
  ceiling, not an allocation: a document whose pages are light uses far
  less. A byte budget, not a page count, because a page of vector text costs
  about 250 KB at a 1400px render width and a scanned page costs several
  megabytes. It counts what PdfPane retains — the inlined page and the
  phantom quoting it, in bytes as Python stores them — not the pixels
  Sublime decodes from them, which no plugin can see.
- `max_raster_width` (4000 by default) — the widest a page is drawn, in
  device pixels: your screen's own pixels, so on a display scaled to 150 %
  a zoomed page stops growing at 4000 / 1.5 of Sublime's pixels wide. It
  bounds the time a page takes to draw.
- `prefetch_pages` (2 by default) — pages rendered ahead on each side of the
  screen, so scrolling does not wait on a render, as far as
  `cache_budget_mb` holds them.
- `page_appearance` — `"original"` (the default), `"scheme"` (remapped onto
  your colour scheme; needs MuPDF, and a page takes 15-170 % longer to draw, the most at small widths), `"readable"`
  (the same colours, the side chosen for the legibility of the page's text), `"invert"` (the usual
  per-channel inversion; needs MuPDF) or `"auto"` (readable on a dark colour
  scheme, original on a light one). *PdfPane: Select Page Appearance* picks
  it with a preview. For a key, `pdf_pane_page_appearance` with
  `{"appearance": "readable"}` sets one value, `{"cycle": ["original",
  "readable", "invert"]}` steps through a list, and with no argument it
  switches original <-> scheme (`Example.sublime-keymap`'s `i`). The old
  `invert` and `invert_style` are not read.
- `auto_open_pdfs` — turn this off if you would rather open PDFs explicitly;
  a PDF you then open the usual way is Sublime's own text view, so do not save
  it (see **Open as Text** above)
- `poll_ms` — Sublime exposes no scroll event, so the viewer polls
- `synctex` / `synctex_path` — LaTeX synchronisation, and where the binary
  is (`wsl_synctex_paths` for the PDFs inside WSL, on Windows)
- `find_all_results` — `"panel"` (the default) lists Find All's matches in
  the bottom panel, `"tab"` in a tab of its own beside the PDF
- `centre_pages` — centre a page narrower than the window. minihtml's
  `text-align:center` does nothing to a block phantom, so this is a computed
  left padding; it drops to zero once the page is wider than the window

## If something does not work

- **Reporting a bug.** *PdfPane: Report a bug* opens a tab with what an issue
  needs: Sublime's build, the OS, PdfPane's version, the display scale, the
  status and the find log, and a slot for the console lines you paste
  yourself. Read it before you paste it: it carries the names of your open
  PDFs, your user name inside file paths, the full path of every file you
  switched to lately, the search you have up in each PDF (its tab line), and
  the section titles of your open PDFs; the console can quote your note
  texts.
- **Search finds nothing on a PDF that plainly contains the words.** Run
  *PdfPane: Status*: its *Tools* part says the backend each place's PDFs open
  with, and a view-only tab's line says `view only (poppler …)`; on Poppler
  there is no text at all to search.
- **Forward or inverse search does nothing.** Run *PdfPane: Status* in
  either the `.tex` or the PDF. Its *Tools* part says each place's synctex,
  and its *SyncTeX* part whether inverse search is usable in the tab and
  why. When forward search goes wrong, its line on the status bar says why
  for 6 s; the console keeps every failure.
- **What PdfPane keeps between sessions.** Files in Sublime's cache
  folder, under `PdfPane/`: `places.json`, the page each PDF was left at;
  `own-saves.json`, which file states are PdfPane's own saves of your
  marks and the build each was saved over, so a reopened PDF's SyncTeX
  data is not called stale because of a save; and on Windows
  `notices.json`, the boxes about a PDF's tool already shown. Deleting any
  costs only that (a box may show once more). That record is this machine's: a PDF marked on another machine and
  synced here may show the SyncTeX warning until it is rebuilt.
- **One of PdfPane's keys does nothing, but the same command works from the
  palette.** Your own key bindings win: Sublime loads `Packages/User` last,
  and a binding there with no context beats a package's binding that has
  one. `alt+left` and `alt+right` are the usual pair. Either rebind yours or
  add `"context": [{"key": "setting.pdf_pane_view", "operand": false}]` to
  it, so it stays out of PdfPane tabs and their Split Views.
- **A tab says it uses PdfPane's find prompt.** Sublime's find panel over
  that tab did something it was not measured doing, and the console has
  the evidence. *PdfPane: Try the native find panel again* brings the panel
  back. Run *PdfPane: Report a bug* and send what it opens: it names the find
  UI every tab uses and why, with the find log.
- **Print opens the pages in an editor, or not at all.** Print uses your
  default browser, as Sublime's own *File ▸ Print* does. Set
  `print_using_browser` in your Preferences to the browser to use —
  `"chrome"`, `"firefox"`, `"windows-default"` or another name Python's
  `webbrowser` knows; it is Sublime's own setting and fixes its Print too.
  *"no browser opened the pages"* means that browser did not start; the
  console has why.

## What it cannot do

These are limits of Sublime's minihtml engine, not of the implementation, and
they are not going to be fixed:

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
  the line under the pointer, a link's address, an annotation's text, the
  picture under it, or the whole page. For a passage longer than that, *PdfPane: Extract text of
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
  Walking the matches says which match of its page you are on, not "match 3
  of 47": a total means reading the text of every page that might match,
  which for a common word is the whole document. Find All does that, and its
  list gives the total.
- **Search, links, the scheme, readable and invert appearances and SyncTeX need
  MuPDF.** poppler-utils ships no structured-text output and no way to
  enumerate link annotations, so on the Poppler backend pages render
  normally and everything built on the text — search, clickable
  cross-references and inverse search — is unavailable rather than quietly
  broken; the page is always drawn in its original colours there.
- **Sublime's find panel over a PDF was measured on one platform**:
  Windows, build 4200. It should behave the same on macOS, Linux and other
  builds, and nobody has watched it there. A tab where it does not falls
  back to PdfPane's find prompt and says so, with its evidence (*The find
  panel*, above).
- **The find panel leaves a trace.** It works by reading where Sublime's
  own find lands on a hidden line of the buffer (*How it works*, below).
  While a search is up, the page line holding it shows a `…` after its
  title: three faint dots on a dark colour scheme, grey ones on a light
  one. *Edit ▸ Copy* from the menu copies that line, where `ctrl+c` does
  not, and *Find in Files* over open files can match it. A regular
  expression anchored with `^` or `$` never lands there, so the panel's
  buttons and toggles do nothing for one; typing still searches.
- **Find All's list has no filter**, and stops at 10,000 matches; a longer
  query narrows it. Two matches on one line are two rows of the same text,
  told apart by their outlines.
- **Find All's button and `alt+enter` do nothing with *In selection* on**:
  Sublime keeps them inside the selection and says it found nothing there,
  before PdfPane hears of it.
- **A link names only the file**, so two `intro.tex` in different folders
  read the same until you open one. A *no source* is SyncTeX's own answer
  for that row and stays for that list's life.
- **A results tab looks up every row's source one at a time**: the rows on
  screen first, the rest after everything else the document needs. On a
  big list that can take a long time. It stops when the tab freezes or
  closes.
- **A results tab restored after a restart is frozen** even if the PDF did
  not change, and its matches are no longer outlined.
- **"Showing" cannot see a minimised or covered window**: a results tab
  dragged to another window moves the page in the PDF's window even when
  that window is behind it.
- **The list's clicks and focus were measured on Windows**; macOS and Linux
  should behave the same, and nobody has watched them.
- **Zoom is discrete.** Each step re-rasterises; there is no smooth pinch.
- **The display's scale is read on Windows only.** Elsewhere PdfPane knows
  only Sublime's own `ui_scale`, so on a Mac's Retina display the pages are
  probably drawn at half the screen's pixels and soft (nobody has looked).
  On Linux a `ui_scale` of 0 ("auto") is read as no scaling. A Split View
  clone on a monitor of another scale than the tab's window shows the
  tab's pages, stretched. A display scale that needs more than 8 of
  Sublime's pixels to land on a whole screen pixel (a custom 115 %, or
  125 % with a `ui_scale` of 1.25) leaves the pages soft.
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
   jumps follow that.

Two more measurements shaped the plumbing. Rendering costs ~134 ms for the
first page and ~42 ms for each additional page in the same call, so contiguous
runs are batched and rendered off the UI thread. And page geometry comes from
one `mutool run` call using `getBounds()` — 338 pages in 25 ms — rather than
from `mutool pages`, which omits the page box entirely when a page inherits it
from `/Pages`. That is not a performance detail: a viewer that parses `mutool
pages` silently lays out every such document as US Letter.

Each page is one inline phantom on its own buffer line, and the line grows
to exactly its content: the page's header — the gap, exactly `page_gap`
pixels, its title at the bottom — and then the page. So each page occupies
its image height plus the gap. The layout module calibrates that figure
against a real `layout_extent()` reading rather than trusting it.

Sublime exposes no scroll event, so the viewer polls every 120 ms (`poll_ms`)
for scrolling, resizing and file changes.

Sublime's find panel is heard, not called. Its buttons and toggles dispatch
no command a package can see — measured three times — so PdfPane listens to
what they do, which is move the selection. While a search is up, the page
line holding it carries one space and a folded line of decoys built from the
query: copies of it changed in case, glued to a letter, or with a regular
expression's metacharacter replaced. Where Sublime's own find lands among
them says which button or toggle was pressed and with which options;
PdfPane puts the view back at once and runs its own search. Each of those
rules was measured in the editor first, with a separate probe package, and
`docs/PLAN.md` (item 1) records the rounds.

**What PdfPane writes into your User folder.** Every PDF tab wears a colour
scheme made from yours, which paints everything Sublime would draw on that
hidden line — the match highlight, the selection, the caret, the text — in
your background. The files are in `Packages/User/PdfPane/`, one per pair of
background and foreground colours and named by them: `Pages 303841
d8dee9.hidden-color-scheme` is Mariana's. *UI: Select Color Scheme* does not
list them. When PdfPane is removed while it runs (by Package Control, or, on
Windows, by deleting the package Package Control installed), PdfPane deletes
them, after taking them off every open tab. Disabled first, installed with git or by hand,
running from a folder or link of yours in `Packages`, or removed while Sublime
is closed, they stay: delete the folder yourself. A PDF tab that a session or a
project still remembers then shows *"Error loading colour scheme … Unable to
find …"* boxes once when it comes back. If you delete them while PdfPane is
installed and Sublime is closed, the next start shows three such boxes, and
then PdfPane writes the folder again. Deleted while Sublime runs, they are not
written again until the next start: until then opening a PDF brings three such
boxes and every later switch to a PDF tab one more, and the pages sit on a
white background.

## Developing

`docs/PLAN.md` is the working plan: what is built, what each measurement
settled, and what is left. `docs/TESTING.md` covers the test layers — the
headless suite and the stubbed-Sublime harness in `tools/harness/` that is the
only way to exercise `viewer.py` outside the plugin host.

```sh
python3 tests/run.py
```

After editing PdfPane's code, save `boot.py` or restart Sublime.

## Installing

Through Package Control: **Package Control: Install Package**, then
*PdfPane*.

Manually: clone into your Packages directory
(*Preferences > Browse Packages…*) as `PdfPane`.

## Removing PdfPane

Remove it with **Package Control: Remove Package** while PdfPane is enabled.
PdfPane then:

- closes its PDF tabs;
- deletes the colour-scheme files it wrote in `Packages/User/PdfPane/`, and its
  records in Sublime's cache folder (`PdfPane/`: your remembered pages and
  choices).

Package Control deletes the package.

A tab with marks you have not saved stays open, showing what it holds: install
PdfPane again and they come back, or close the tab to discard them. A PDF tab
in a project that was not open when you removed PdfPane comes back as plain
text named at its PDF: close it without saving.

Your own settings stay, so a reinstall finds them:
`Packages/User/PdfPane.sublime-settings`, `Packages/User/PdfPane
Pages.sublime-settings`, and any PdfPane keys you copied into your key
bindings. Delete them yourself for a complete removal. Annotated copies
PdfPane kept in your TEMP folder (`pdfpane-saveas-….pdf`) are yours, and stay.

On Windows, if you delete `PdfPane.sublime-package` from `Installed Packages`
while Sublime runs, PdfPane notices. It closes its tabs and deletes its
colour-scheme files as above, but keeps its records (your remembered pages and
choices). Package Control installs PdfPane again when Sublime next starts,
unless you also take it out of `installed_packages` in `Package
Control.sublime-settings`.

Disabled first, installed with git or by hand, or running from a folder or
link of yours in `Packages`: PdfPane does not run its removal, so none of the
above happens. Its tabs stay as *"(PdfPane is off)"*, which a reinstall gives
back with their marks. Delete `Packages/User/PdfPane/` and the cache folder's
`PdfPane/` yourself. Removed while Sublime is closed: the same, and a PDF tab
your session remembers comes back as plain text named at its PDF — close it
without saving.

## License

MIT. See `LICENSE`.
