# What only you can check

**Start here next session.** The history of what each round found lives in
`docs/PLAN.md`; this file is only what is still to be pressed, so it stays
short enough to work through in one sitting. Cross things off as you go and
add a note under any that misbehaves — that is what the last three rounds
ran on and it worked.

Where the project is, after 2026-08-26: M0–M4b and M7 are done and the save
guard is closed. What is next is **not M6 any more** — a click on a phantom
turned out to be able to report its own position, button and modifiers, and
that unlocked annotations. The plan is **M8** in `docs/PLAN.md`, with the
deletion list and the measurements behind it:

1. **Phase 1** — one content-shaped set of anchors (text rows and link
   rects, no page-sized band, so the pointer means something), a click
   command that turns a press into a page and a point, then the deletion of
   the arming machine and the per-span target grid. **Started**:
   `Layout.point_at()` is in, tested against its inverse.
2. **Phase 2** — show the annotations a file already has. PdfPane shows
   none of them today.
3. **Phase 3** — create them: click a word to highlight, the tab goes
   modified, `ctrl+s` appends to the PDF.
4. **A table-of-contents pane**, after annotations, planned carefully.

M6 and M5 (release) follow.

Nothing here can be answered headlessly: 397 tests and fifteen probes cannot
open a tab, and every bug in this file so far was found by opening one.
Both bugs your last pass found had a green probe standing over them — one
because the stub handed out a fresh input widget per call where Sublime
reuses one, the other because nothing headless ever reloads a module. Both
stubs now do what Sublime does, and both probes fail without the fix.

## 0. Answered: the page after the deletions

**All eight passed, 2026-08-27.** The menu item opens the source and does
not leak into other files, `ctrl`+right-click works in one step while a
plain right-click still raises the menu, a press between two lines of an
equation resolves to the nearer one, blank paper says so, and the pointer
is an arrow over the whole page.

**And the focus strip is gone**, on your objection to it: *"why the left
margin strip for focussing? nobody will notice it anyway"*. Correct — an
affordance nobody can find does not deliver what it is justified by, and it
cost a hand where the pointer had just been made honest. A right-click
focuses the tab from any pixel of it, so the affordance exists; only the
left button cannot reach us, which is how a phantom takes the mouse rather
than a choice of ours.

So **a page draws the document's own links and nothing else.** One thing
worth a press, because it is the cost of that decision:

- [x] **Where a left click still lands: the gap between two pages.** That
      band is the buffer line each phantom hangs off — real buffer space,
      and the only place in the tab where button 1 reaches Sublime. A click
      there focuses the pane natively, with no anchor and no hand.

      It takes aiming, and widening it was considered and **rejected**:
      *"we want a pdf view, not a gap view"*. So the answer to focus in a
      split window is the right-click, which works from any pixel.

- [ ] Live with it for a few days. If the right-click does not become
      reflex, the options are all still open and none of them is expensive:
      the margin strip is one block to put back, and the page gap is one
      view setting.

## 0e. Withdrawn: the popup probe is no longer decisive

**Do not spend time on this.** It was written to decide whether a full-size
popup could be the table of contents. The answer stopped mattering on
2026-08-27, when three things were verified in the API rather than guessed:

- `update_popup(content)` takes **content only** — no location, no size
  (`sublime.py:3651`). So the first jump moves the anchor and a popup can
  never be re-aimed.
- The only focus-loss preservation in the whole API is
  `preserve_auto_complete_on_focus_lost()` (`sublime.py:3675`), which is
  auto-complete-only. The first click into the `.tex` takes the TOC away.
- The placement fix — *"Fixed plugin popups sometimes having the wrong
  placement"* — is `changelog.txt:580`, under **Build 4121**. This package
  declares `>=4107`, so a measurement on 4200 would not transfer anyway.

Even a perfect "yes" on clamping leaves a mouse-only, unfilterable,
one-shot menu — which `PdfPane: Outline` already is, and better. The three
probe commands stay in the self-check because they measure a platform
behaviour nobody has recorded, but nothing waits on them.

## 0e (was). The measurement the TOC design waited on

**Can a popup be placed usefully in a PdfPane tab?** It decides how the
table of contents is built, and it is one press.

A popup is placed at a TEXT POINT, and in this tab the buffer and the
picture are decoupled — one line per page, the picture made of phantoms —
so every anchor available sits at a PAGE TOP. That is exactly what is off
screen when you are in the middle of a long page, and it is why the
annotation note popup was invisible. What is *not* known is whether a
**large** popup behaves differently: Sublime may clamp one into the window
rather than placing it off the edge.

If it clamps, a full-size popup is the cheapest TOC available — no changes
to the layout model, no extra buffer line, no group rearrangement. If it
does not, the TOC has to live in the document as a phantom, which costs
`Layout` a `prologue` field and a line of its own.

**Scroll well INTO a page first** — not to a page boundary. That is the
case that fails.

- [ ] **PdfPane: Probe a popup (anchored where Sublime thinks you are)** —
      `visible_region().begin()`.
- [ ] **PdfPane: Probe a popup (anchored at the page top)** — what the note
      popup used, and the one expected to fail.
- [ ] **PdfPane: Probe a popup (anchored at the caret)**.

For each: did it appear at all, was it cut off, and where on the screen?
Sixty entries are drawn, so "how much of it fits" is part of the answer.
The console line records the anchor, the viewport and the size asked for.

## 0c. Annotations a file already has  *(new, M8 phase 2)*

Open a PDF someone has annotated — a review copy, anything out of Acrobat
or Okular. PdfPane showed nothing of these until now: mutool draws them
into the page image, so a highlight was visible and its comment was not.

- [ ] **Hover a highlight or a note that carries a comment.** The comment
      appears beside the pointer, wrapped. The pointer is a hand there, and
      an arrow over an annotation with no comment — one of those is fully
      drawn already and there is nothing to open.
- [ ] **Click it.** The note opens in a **panel** at the bottom; escape
      closes it. Read a second one: it must reuse the same panel rather
      than stacking.
      - A popup was tried first and cannot be aimed (it is anchored to a
        text point, and this buffer has one line per page). A tab was tried
        second and leaves one per note. Say if the panel is wrong too.
- [ ] **A long note** should end with *"click to read the rest"* in the
      tooltip and open in full in the panel.
- [ ] **A PDF with no annotations** must be exactly as it was — no extra
      hands, no tooltips, nothing read.

## 0d. Making a highlight  *(M8 phase 3 — mostly answered)*

**Confirmed in the editor, 2026-08-27: it works, undo and redo included.**
What is left below is the one check that could still change the design, and
it is the one only another program can answer.

The write is incremental, so the original stays byte-for-byte at the head of
the file and the suite asserts that on every run.

- [x] **Right-click a word → *PdfPane: Highlight this word*.** A yellow band
      appears over **that word**, not over the line it is in.
- [x] **The tab goes modified**: the dot appears, and closing it now asks.
- [x] **Hover the new mark.** It says it is not saved yet, and the pointer
      stays an **arrow** over it — a press does nothing there, so there is
      no hand.
- [x] **`ctrl+s`.** The console says what was written, the mark stays where
      it was, the dot goes. The page is re-rendered, so what you see now is
      mutool drawing the annotation out of the file rather than our band.
- [x] **Close the tab and reopen it.** The highlight is in the document, and
      hovering it goes through phase 2's reader.
- [x] **Open the file in another reader** — confirmed 2026-08-27, the
      highlight is there. So what PdfPane writes carries a usable
      appearance stream and nothing has to build `/AP` by hand.
- [ ] **Removing one.** Right-click a saved annotation → *Remove this
      highlight*. It should be struck through in red, the tab modified, and
      the annotation still in the file until `ctrl+s`. Then it goes — and
      the file grows, because a removal is an append like everything else
      here.
- [ ] **`ctrl+z` on a mark you saved this session.** It should queue the
      removal rather than doing nothing; `ctrl+z` again calls it off.
- [ ] **Notes.** Right-click bare page → *Add a note here*, type something,
      `ctrl+s`. A sticky note should appear where you clicked, in PdfPane
      and in another reader.
- [ ] **Right-click a highlight you made** → *Add a note to this highlight*.
      The caption should say that rather than "Edit this note", because it
      has none yet. After saving, hovering the highlight shows the comment.
- [ ] **Edit it again.** The caption is *Edit this note* now, the field is
      prefilled, and saving changes the text **in place** — the annotation
      should not be replaced by a new one, so anything else it carries
      (author, date) survives.
- [ ] **Clear a note** by emptying the field: the annotation stays, with
      nothing to say. That is an edit, not a removal.
- [ ] **A note with line breaks**, on a document somebody else annotated —
      your thesis has 69 of them. Hovering shows the paragraphs as written,
      the panel too, and *Edit this note* opens the prompt with the breaks
      in it. **shift+enter** adds one.
      - Removing or editing one of those was silently a no-op until
        2026-08-27: the reader flattened the breaks, so the text being
        matched was not the text in the file. Worth trying both on a note
        that has several.
- [x] **Mark a word, then *Discard unsaved marks***. The band goes, the dot
      goes, the file is untouched.
- [ ] **Mark a word, then edit a package file** so Sublime reloads the
      plugin. The mark must survive: it is mirrored onto the view's settings
      for exactly this, because `rebuild_views()` builds a new Viewer and
      re-applies `set_scratch(True)`.
- [x] **`ctrl+z` and `ctrl+y`.** Mark two words, undo twice, redo twice:
      the marks come and go in order, and the dot follows them — gone when
      nothing is pending, back when something is.
      - `ctrl+z` with nothing pending must say so rather than doing
        nothing, and it must never touch the page-number buffer behind the
        phantoms.
      - *Discard unsaved marks* is undoable too. It is one menu click away
        from making one.
      - **Edit > Undo is Sublime's own** and does not come through here: a
        menu dispatch does not reach `on_text_command`, which was measured
        for File > Save. If it damages the buffer, `poll()` repairs it —
        but say so, because that is the only route that can.
- [ ] **A PDF on Poppler**: the menu entry must not be there at all.

## 0b. Answered: a mousemap never sees button 1, and right-click focuses

**Both halves settled, 2026-08-27.**

- **A `button1` mousemap does not fire over the page, even where there is no
  anchor.** So the M4 reading was right and the anchor was never the reason:
  minihtml takes button 1 over a phantom whether or not there is a link
  under the pointer. This is now closed — an anchor is the only way a left
  click reaches us, which is why the **focus strip stays**.
- **A right-click focuses this tab from anywhere**, including the grey space
  beside the paper, which is not phantom at all. Focus is therefore already
  solved for anyone who right-clicks; the strip is what makes a *left* click
  work, and left-clicking is the reflex.

So the two gestures cover the tab between them and nothing needs building:

| | focuses the pane |
| --- | --- |
| left click | on a link, on an armed line, or on the 8 pt strip at the left margin |
| right click | anywhere at all, page or margin — and it opens the menu, which is where the actions will live |

**One press still worth making**, and only because it decides whether we can
*own* the right-click later — for a menu that focuses first, or a gesture
that focuses without raising a menu:

- [x] **Answered: it fires, with coordinates, and the menu does NOT open** —
      not even once the tab is already focused. So mousemaps see button 2
      over a phantom, and a `press_command` on it pre-empts the menu:
      Sublime binds button 2 as a `command`, which runs later. **That is a
      second click route needing no anchor at all** — see J in
      `docs/PLAN.md`. The plain gesture has to stay Sublime's, because the
      menu is where the actions are going; anything of ours takes a
      modifier, and `ctrl+button2` / `alt+button2` are free.

```json
	{
		"button": "button2", "count": 1,
		"press_command": "pdf_pane_mouse_probe",
		"press_args": {"label": "button2"},
		"context": [{"key": "setting.pdf_pane", "operand": true}]
	}
```

- [x] **Delete the probe entries again** afterwards. They override ordinary
      clicking inside PdfPane tabs while they are there.

**And the gesture it made possible, ready to try.**
`Example.sublime-mousemap` now carries a second entry:
`ctrl`+right-click a line of the PDF and its source opens — one step, no
arming, and nothing drawn on the page, because button 2 needs no anchor.

- [x] Paste that entry into your own mouse map and `ctrl`+right-click a
      line. Does the source open at it? And does a **plain** right-click
      still raise the menu — it must, since a `press_command` on plain
      button 2 would take the gesture before the menu ran.
- [x] Try it on a page where nothing is armed and the pointer is an arrow
      throughout. That is the point: the gesture reaches a place the page
      draws nothing for.

## Settings, before anything else

`report_file_name` ships **false**. Your `${file}` bindings — open with the
default application, reveal the parent directory — need this in
*Preferences > Package Settings > PdfPane > Settings*:

```json
{ "report_file_name": true }
```

## 1. Answered: the encrypted PDF

Your console said it, and it named the bug outright:

```
PdfPane: ... the probe failed for another reason
         (Sill, Franz-Eric.pdf is encrypted and needs a password)
```

That message comes from `except Exception`, which sits *after*
`except PasswordRequired` -- and the thing it caught **is** a
`PasswordRequired`, quoting a sentence only `PasswordRequired` ever
produces. An exception got past a clause naming its own class, which
happens for exactly one reason: two class objects for one source.

Sublime reloads plugin modules one at a time, and `importlib.reload`
re-executes a module in its existing namespace with brand-new class
objects. So `from .renderer import PasswordRequired`, bound when
`pdfpane.py` was first read, is the *previous* class the moment
`renderer.py` is reloaded on its own -- while the backend, which looks the
name up in the reloaded module, raises the new one. Neither is wrong;
they are just not the same object, and `except` compares objects.

It needs no editing to reach a user: Package Control replaces a package's
files on upgrade and Sublime reloads them in an order nobody controls.

Fixed by naming every renderer exception through the module --
`R.PasswordRequired` -- because the module object survives a reload and its
attributes do not go stale. `tests/test_renderer.py` reproduces the
mechanism, `lock_probe.py` reproduces your console line word for word
(reload the module under the probe and it prints exactly what you pasted),
and `tests/test_wiring.py` now fails the build if any module catches
another module's exception by a bare name.

- [x] Open `Downloads\Sill, Franz-Eric.pdf` once more. **It asks.**
      - your note: *hyperlinks aren't working there*

**The links, in that document: there are none.** `ready 0 True` — the pass
ran and came back, the Viewer holds the password, and the document reports
**zero link annotations**. Not the encryption and not the permissions,
both measured: a linked fixture encrypted with `aes-128` returns its 22
link rectangles with the password, and encrypting it again with the
extract permission cleared changes nothing.

So there is nothing to fix here — a PDF's clickable regions are `/Link`
annotations, and plenty of documents draw cross-references as coloured
underlined text and stop there. **Printing to PDF flattens them**, which is
the usual way a CV loses its links.

If you want it confirmed without PdfPane in the picture, this counts the
same thing straight out of the file and agreed exactly with us on the
fixtures (22 and 0):

```sh
mutool show -p 'the-password' "/mnt/c/Users/Franz-Eric Sill/Downloads/Sill, Franz-Eric.pdf" grep \
  | grep -c "/Subtype */Link"
```

## 2. Fixed since your last pass

**Reopening walked the page backwards, one per open.** It was a ratchet: the
restore parked the viewport on `offsets[i]`, the *boundary* between two
pages, and `chrome` is an estimate until Sublime's first real layout reading
corrects it — at which point every offset moves and a viewport on the
boundary is inside the page before. That page got remembered. Jumps now land
on the top of the page's *image*, a whole page from either edge.

- [x] Read to page 40, close the tab, reopen — four times in a row, and
      across a restart. **Confirmed**, and the outline, forward search,
      back and forward all land where they say they do.

**Go to page asked for a number and never heard its enter.** Your note,
and it is the find prompt's fault: Sublime keeps **one** input-panel view
per window and hands the same one to every `show_input_panel` — ours, Go
to page, Go to line, the side bar's New Name. The prompt's keys hang on a
*setting* of that view, and a prompt that closed without clearing it left
the next panel wearing the mark. So `enter` matched the prompt's binding,
walked a search in a PDF tab that was not even in front, and Go to page
never saw its own key. Escape was enough to arm it: the mark went on at
`ctrl+f` and nothing ever took it off.

Three things now, because one of them is a setting and a setting cannot
say *right now*: the mark comes off every way the prompt can close; every
one of the prompt's commands asks the live prompt whether it owns *this*
widget before acting; and a mark found on a widget nobody owns is erased
the moment that widget takes focus — before its first keypress.

- [x] `ctrl+f` in a PDF, type something, **escape**. Then **Go to page**,
      type a number, `enter`. It must go there.
- [x] The same for **Go to Line** (`ctrl+g`) in an ordinary text file,
      after having used the PDF prompt in that window.
- [x] And the prompt itself must be unharmed: `ctrl+f`, `enter` and
      `shift+enter` still walk without closing it.

**PdfPane: Forward was missing from the palette** exactly when it became
useful — `is_visible()` meant `is_enabled()` and the base signature took no
`forward`, so the Forward entry was shown according to the *back* stack,
which going back empties.

- [x] Back, then Forward, both from the palette, twice around.
      **Confirmed.**

**The click test drew one band, not four.** Four bands is the on-a-line
variant, the palette ran the plain one, and the on-a-line variant refused
outright when the page had no text index — which an ordinary PDF has none of
until something searches it.

- [x] Run it on an ordinary PDF: it says it is reading the text and draws the
      plain band. Run it again: four named bands on real lines.
      **Confirmed.**

**The save rescue net compared paths as strings**, and `retarget()` gets an
abspath while `file_name()` gives back whatever Sublime made of it — on
Windows those differ by case. Both sides are normalised now, and it prints
both paths when it declines instead of staying silent.

- [x] On a **copy**, fire your own save binding at it.
      - **File > Save bypasses the refusal.** Your note, and I overwrote it
        rewriting this file — it is restored here.

**Why the menu gets past the refusal, and what changed.** Two things, and
only one of them is settled.

*Settled, and fixed.* The refusal asked `V.for_view(view)` — the **runtime**
Viewer — while the rescue net asks the `pdf_pane_path` **setting**. `VIEWERS`
is a dict in `viewer.py` and a plugin reload empties it, so between a Package
Control upgrade (or a restart, or any of my edits landing in your junctioned
copy) and `rebuild_views()` finishing — which waits on renderer discovery,
seconds — every PdfPane tab looked like an ordinary file to the refusal while
still reporting the PDF as its name. That is also exactly the window in which
Sublime is restoring a session and a *Save All* is most likely. The refusal
is keyed off the setting now, the same as the net, and `save_probe.py` fails
if it ever goes back.

*Not settled.* Whether a menu dispatch reaches `on_text_command` at all. File
> Save is `save` with `{"async": true}`; `ctrl+s` is `save` with no args. If
the menu route never reaches the hook, no gate fixes it and the answer is the
one below. Both layers now say what they did, so one more attempt settles it:

- [x] `sublime.log_commands(True)`, then **File > Save** on a PdfPane tab
      (use a copy). Paste the console. Exactly one of these appears:
      | line | what it means |
      | --- | --- |
      | `save was refused on this tab` | the hook was reached; the gate was the bug and it is fixed |
      | `a save reached this tab and the refusal did not take it` | the menu route does not reach `on_text_command`; the net is the only guard on it |
      | `a save reached the PDF tab and was undone` | it landed and was put back — the net worked, and you should have your PDF |
      - output:
            >>> sublime.log_commands(True)
            command: save {"async": true}
            PdfPane: a save reached this tab and the refusal did not take it -- Fortran_Coding_Guides.pdf is snapshotted (338629 bytes) and will be put back if the save lands on it
            PdfPane: a save reached the PDF tab and was undone -- Fortran_Coding_Guides.pdf is back as it was. Please report this.
            reloading /C/Users/Franz-Eric Sill/Documents/Git Repos/TensorOmicsGH/misc/Fortran_Coding_Guides.pdf
            unable to auto detect encoding for C:\Users\Franz-Eric Sill\Documents\Git Repos\TensorOmicsGH\misc\Fortran_Coding_Guides.pdf, using fallback encoding Western (Windows 1252)
            command: exec {"update_annotations_only": true}

**That log answers it, and the answer is that the refusal can never cover
this.** `save {"async": true}` was dispatched and `on_text_command` was
never consulted — the refusal prints when it fires, and it did not. A menu
dispatch does not reach the command hooks, so no gate fixes it: **the
refusal is a blacklist of command names, and the guarantee has to live in
`on_pre_save`/`on_post_save`, which every route runs through whatever
started it.**

Your log also shows what "restore afterwards" costs: the document really
was overwritten, Sublime saw its own write and *reloaded the file into the
tab* — that is the `reloading …` and the encoding-fallback line, i.e. the
raw PDF text briefly became the buffer. And a document over 256 MB has no
snapshot at all.

So the write is now moved instead of undone: `on_pre_save` retargets the
tab to a throwaway file, `on_post_save` puts the name back. Whether Sublime
resolves the destination before or after that hook is undocumented, so the
snapshot still stands behind it and the console says which happened.

- [x] File > Save on a **copy**: **the save diverts** — the document is
      never opened for writing.
      - your note: *the PDF view vanishes, it becomes the original text.
        And on pdfpane reload the pages embed into the original text.*

**Putting the name back reads the file into the buffer, and Sublime does
not call that a reload.** `on_reload` is where `rebuild_buffer()` has always
been wired, so nothing put the one-line-per-page shape back and the
phantoms ended up laid over the document's own bytes. Worse, **`PdfPane:
Reload` could not repair it**: it rewrote the buffer only when the page
*count* had changed, which a clobbered buffer does not change — so the
reader's escape hatch came back with the pages embedded in the PDF source.
That second half is the older bug; the diversion only made it reachable.

The shape is an invariant now, and three places hold it: the diversion
repairs the buffer when the name comes back (now, next tick, and once more
a moment later, because the load's timing is not knowable from here);
`PdfPane: Reload` rebuilds whenever the shape is wrong, not only when the
page count moved; and a tab repairs itself when you next look at it. The
check is a line count and one line's text, so it costs nothing when
nothing is wrong. `nav_probe.py` covers all of it — and its stub grew a
real buffer to do so, because `size() -> 0` cannot tell a good buffer from
a clobbered one.

**Round two of the same thing, from your second pass:** *"on save I see
source … it takes a second, then the view becomes source"* — with tab
switch and Reload both fixing it. So the repair was right and its *timing*
was wrong: I had it firing immediately and 300 ms later, and Sublime reads
the file in about a **second** after the retarget, with no event to hang a
repair on. Guessing at delays is what that was.

It is on the tick now: `poll()` already runs eight times a second, and it
checks the buffer's shape **before** it reads any measurement off it. That
second part matters — a buffer holding the document's own bytes has a
layout height with nothing to do with the pages, and `calibrate()` was
being handed that height, which poisons the per-page chrome for the rest of
the session. That is what *"scrolling then through it, it loads pages into
the source"* was.

- [x] The tab stays on the pages now.
      - your note: *the view is positioned at first page — on save. Reload
        works perfectly.*

**And that pair of facts is the diagnosis.** `PdfPane: Reload` takes its
anchor *before* it drops anything, so it comes back exactly where it was.
The repair could not: by the time it runs the buffer has already been
replaced, and an anchor taken from that viewport is `(0, 0.0)` — page one.
Worse, it was not even reading a stale anchor of its own: between the
clobber and the repair, anything that takes an anchor for its own reasons
— a refit, a calibration — computed one from a viewport sitting over
somebody else's lines and left `(0, 0.0)` behind for the repair to find.

So `poll()` records where the reader is on every tick at which the buffer
still describes pages, and the repair restores *that*, overriding whatever
has been written since. The tick before a clobber is at most an eighth of
a second old.

- [ ] File > Save on a copy once more: the tab stays on the pages **and on
      the page you were reading**.
- [ ] Then scroll it — the spacing must be what it was before the save.
- [ ] **PdfPane: Reload**: still pages, still your page.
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

- [x] `ctrl+f` in a PDF opens one input line.
      - your note: *still the same size as before. Is it even possible to
        resize it?* **No.** The widget is one line by construction and its
        height is the panel's own chrome; nothing in the API sets a panel's
        height, and the settings that shrink a view (`line_padding_top`,
        `line_padding_bottom`) act on the text inside it, not on the box
        around it. What can still change is the FONT, which does move the
        line height — `font_size` on the widget. Say the word and it becomes
        a setting; it is not one now because a find field smaller than the
        editor's text is a strange thing to ship by default.
- [x] Type a word — it searches as you stop typing.
- [x] **`enter` and `shift+enter` walk the matches and the prompt stays
      open.** This is a binding taken ahead of `show_input_panel`'s own
      enter, so it is the one most likely to lose.
- [x] `f3` / `shift+f3` do the same. `ctrl+f` reopens with the query
      selected.
- [x] `escape` dismisses it **and** the bands go.
      - your note: *it switches to the pdf tab if I do it in a different
        tab.* Fixed. The prompt hands the focus back because the thing that
        has it is normally the widget — and a widget is not in
        `window.views()`, which is exactly what tells "the panel has the
        focus" from "the reader went somewhere else". It checks now.
- [ ] Open the prompt, click into another tab, press `escape` there: the
      bands go and you stay where you are.
- [x] The label reads `Find in PDF  (alt+r/c/w):` — short, one line. A
      multi-line caption was tried and **measured not to work**: the label
      is one line whatever the string holds, so the laid-out legend came
      back as the first words and a great deal of padding. There is no
      multi-line label in this API.
- [x] `alt+r`: the label becomes `Find in PDF [regex]  (alt+r/c/w):`, the
      query survives, the search re-runs. Try `Gr.+e`.
- [x] `alt+c` and `alt+w` — check each shows up **on its own**, not as
      regex. If a key does nothing, say which: it means something else in
      your setup has it.
- [x] A broken pattern — type `(` — says it is not a regular expression.

### The buttons, asked again with more observers

The recorded conclusion — *the find panel's buttons dispatch no command, so
no package can ever answer them* — rests on **one** observer: nothing
appeared under `sublime.log_commands` when you clicked them. That inference
assumes the console log and a listener see the same thing, and today those
two were measured **not** to: File > Save printed `command: save
{"async": true}` in the log and never reached `on_text_command` at all.

Two observers that disagree in one direction are worth asking in the other.
So the trace ring now takes **four** command hooks instead of two
(`on_post_text_command` and `on_post_window_command` were never asked), plus
two *effects* — a selection that moved, a buffer that changed — because the
question never put to those buttons was not "what did this dispatch" but
"what changed when it was pressed". All of it stays gated on a find panel
being open over a PdfPane tab, so it is silent otherwise.

- [x] Four clicks on the buttons, then the diagnostics. **Nothing fired.**
      Between the find widget taking focus and the palette opening, the
      trace is empty.

**The conclusion stands, now on six observers instead of one.** Find, Find
Next, Find All and the option toggles reach neither `on_text_command`,
`on_window_command`, `on_post_text_command` nor `on_post_window_command`,
and move neither a selection nor a buffer. They are native UI whose action
never becomes anything a package can see. `find_ui: "native"` therefore
ships with buttons that cannot be made to work, and that is a fact about
Sublime rather than a gap in this package.

**The first run of this check reported YES, and it was my detector's
fault.** It counted anything arriving in those six channels, and what
arrived was the *command palette's own typing* — from opening the
diagnostics report — plus `show_panel` (which is `ctrl+f`) and
`pdf_pane_find` (which is ours). None of it a button. The gate it lacked:
a button press does **not** move the focus, so only what arrives while the
find widget is the most recently activated view can be evidence. That gate
is in now, our own commands are excluded by name, and effects in other
widgets are not traced at all.

A detector that answers YES for the wrong reason is worse than no detector,
because it is read as a discovery rather than as noise.

**And closed for good, 2026-08-26.** Right-clicking a find-panel button
raises **nothing but a tooltip** — not Sublime's context menu, not ours.
A `Context.sublime-menu` applies to views, so a surface that refuses one is
not a view, and that is the whole explanation: those buttons are panel
chrome. No event route can exist to something that is not a view, and no
coordinate would identify them anyway, since nothing in the API reports
panel chrome geometry.

Seven observations now: four command hooks, two effects, and the absence of
a context menu. The reason the native panel stays half-dead is worth
stating precisely, because it is *not* "the API hides the buttons": **we
have no model of that surface and no event about it.** Where PdfPane owns
the model — a page, whose layout it computes — a coordinate is enough to
say which line and which word was pressed. Where it owns nothing, a
coordinate is just a number.

### Sublime's panel, still there as an option

`"find_ui": "native"` — everything except the buttons works:

- [x] `enter`, `shift+enter`, `f3`, `shift+f3` walk the matches.
- [x] `alt+enter`, or **PdfPane: Count every match** — Find All counts every
      match in the document and says how many, on how many pages. It reads
      every candidate page, so it takes a moment and counts up while it
      works.
- [x] `ctrl+f` and `enter` in an **ordinary text file** must be exactly as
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

- ~~Raise the declared build floor for the mousemap `"context"` key.~~
  **Not needed** — checked against `changelog.txt` on 2026-08-26.
  `Example.sublime-mousemap` is a file to copy, not shipped behaviour, and
  it already carries the caveat in a comment: the `"context"` key needs
  build **4151**, and a reader on 4107–4150 is told to bind an unused
  gesture instead. Nothing in the package depends on it.
- `selfcheck.py` still has no automated coverage.
- "Open PDF" lands at the end of the File menu, because Sublime's own File
  children carry no `id` to anchor against.

## The one measurement that decides the annotation input design

**Run `PdfPane: Self-check` and scroll to section 15, the event probe.**
Everything else about annotations is settled — `mutool` creates all sixteen
PDF annotation kinds, an incremental save leaves the original bytes
untouched at the head of the file, and annotated pages render for free. The
open question is how a click says *what* to annotate.

Two lines in `changelog.txt`, both at build **4107** and so inside our floor:
minihtml processes `subl:` links by running them as commands, and *"the
event parameter passed to commands when a minihtml link is clicked changed
from a two-element list to a dict with the keys x and y"*. If that is true
here, a page needs **one** hotspot instead of several hundred word-sized
ones — a dense page has 356 to 443 words, about 114 KB of html per page —
and a click can be located to the pixel.

`modifier_keys` is the second half. The changelog adds it to the event dicts
of the quick panel, of input handlers and of *menu* invocations, and says
nothing about minihtml links. If a held shift does come through, then
click-a-word-to-highlight and shift-click-for-the-whole-line are one gesture
apart. If it does not, the granularity has to come from somewhere else — a
click-cycle (word, then line, then block, then clear) is the obvious
fallback and needs no modifier at all.

- [x] Section 15: click the grid three times. **Answered — the best of the
      four outcomes.** A dict came back with `button`, `x`, `y` **and**
      `modifier_keys`, shift included, so a press reports where it landed
      and how it was held. The three lines and what follows from them are
      under "Annotations" in `docs/PLAN.md`; the design they produced is M8.
      What is still open there is Phase 0's first question — which space
      `x`/`y` are in. Section 15 prints the conversion, the scroll offset
      and the layout extent beside the event, so **click the same spot at
      two different scroll positions** and whichever number does not move is
      the answer.

## What a right-click carries

Section 16F found that **button 2 passes straight through a phantom** — the
context menu opens over a page, where a left click is swallowed. That makes
the right-click menu a real UI surface over a PDF, and it is where the
annotation commands belong: discoverable, unlike a modifier gesture, and
Sublime's own Cut/Copy/Paste is three dead items there.

Two things about that route are still unknown, and one command answers both.
`Context.sublime-menu` now carries a single probe entry, hidden outside a
PdfPane tab.

- [x] **Right-click a page.** **Answered:** the menu invocation carried
      `{'modifier_keys': {}, 'text_point': 104, 'x': 563.5, 'y': 333.5}` —
      coordinates *and* an undocumented `text_point`, cross-checked to name
      the same page as the layout y. So a menu item can act on the word that
      was right-clicked, which is where the annotation commands go. Still
      untried: whether a **mousemap** sees button 2 over a phantom, which
      would be a second click route.

- [ ] While you are there: does the entry appear **only** in a PDF tab? A
      menu item has no context key — `is_visible()` is its only gate, and
      an entry leaking into every right-click in the editor would be worse
      than no entry.

## Open for you, next time

Nothing here blocks the work; these are the questions only the editor can
answer, smallest first.

- [x] **The find panel's input field, right-clicked.** It works — the input
      is a real view, where the buttons are chrome. So the find actions now
      live on its right-click menu: find next, find previous, count every
      match, and the three modes, on Sublime's panel **and** on our own
      prompt. It does not repair the buttons; it means a mouse user is not
      stranded.
      - [ ] Check the entries appear on a find input over a PDF and
            **nowhere else** — not in an ordinary file, not in a PDF tab
            with no panel open. `is_visible()` is the only gate a menu entry
            has.

- [x] **Can a find input carry a phantom?** Your idea, and the better half
      of it: never mind Sublime's panel — **our own prompt is a view too**,
      and the `Prompt` docstring records exactly what the one-line input
      cost: *"what is lost with the panel is the clickable previous/next,
      and there is nowhere left to put them."* A view is a surface.
      Open a find input, then run **PdfPane: Probe the find input with a
      phantom** from the palette. It puts an INLINE control and a BLOCK one
      into whichever input is up, prints the layout extent before and after,
      and asks four things: is anything drawn, did the panel grow, does a
      click reach us, and can you still type and walk matches.
      **ANSWERED, all of it.** Inline is inline and the input stays one line;
      block grows it. The click reaches us, typing is unaffected, and
      `enter` still walks. So a one-line prompt with working controls is
      buildable — it is now a decision, not a question.
      Caveat for Sublime's own panel: its dead buttons cannot be hidden, so
      controls of ours would sit next to three inert ones. Our prompt has no
      such problem.
- [x] **A `title` with a newline renders one label per line.** Confirmed
      2026-08-27 by the annotation tooltips, which are wrapped at 68
      columns and arrive wrapped. It stopped being minor: it is what lets a
      tooltip hold a whole note, and the tooltip is the only text this
      package can place near the pointer.
- [ ] **The five from earlier rounds**: a table on one page, rebuild then
      forward-search, a path containing `page12`, deleting `places.json`
      while a tab is open, and a document over the save-rescue limit.

## The self-check's standing human answers

Answered on 2026-08-18 and confirmed by you: the later of two overlapping
click targets takes the press, and forty rows on one page all answer when
they are written top to bottom. They stay in the report because they are
facts about minihtml on one build, not about PdfPane. Section 14 is the third
of that kind.

*(What PdfPane does with the first of those changed in M8: a press carries
its own coordinates, so which target it hits no longer decides anything.
The rule still decides which TOOLTIP is shown, because a title belongs to an
element rather than to a point — and it is still a fact about the platform,
which is why it stays here.)*
