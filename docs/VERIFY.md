# What only you can check

**Start here next session.** The history of what each round found lives in
`docs/PLAN.md`; this file is only what is still to be pressed, so it stays
short enough to work through in one sitting. Cross things off as you go and
add a note under any that misbehaves — that is what the last three rounds
ran on and it worked.

Where the project is: M0–M4b and M7 are done, **M6 (one document, several
views) is next**, then M5 (release), which needs you to create the GitHub
repo. `docs/PLAN.md` opens with that order.

Nothing here can be answered headlessly: 369 tests and fourteen probes cannot
open a tab, and every bug in this file so far was found by opening one.
Both bugs your last pass found had a green probe standing over them — one
because the stub handed out a fresh input widget per call where Sublime
reuses one, the other because nothing headless ever reloads a module. Both
stubs now do what Sublime does, and both probes fail without the fix.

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

- [ ] Open `Downloads\Sill, Franz-Eric.pdf` once more. It should ask for
      the password. If it does not, the console now names the class it
      caught -- paste it.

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

- [ ] `ctrl+f` in a PDF, type something, **escape**. Then **Go to page**,
      type a number, `enter`. It must go there.
- [ ] The same for **Go to Line** (`ctrl+g`) in an ordinary text file,
      after having used the PDF prompt in that window.
- [ ] And the prompt itself must be unharmed: `ctrl+f`, `enter` and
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

- [ ] `sublime.log_commands(True)`, then **File > Save** on a PdfPane tab
      (use a copy). Paste the console. Exactly one of these appears:
      | line | what it means |
      | --- | --- |
      | `save was refused on this tab` | the hook was reached; the gate was the bug and it is fixed |
      | `a save reached this tab and the refusal did not take it` | the menu route does not reach `on_text_command`; the net is the only guard on it |
      | `a save reached the PDF tab and was undone` | it landed and was put back — the net worked, and you should have your PDF |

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

- [ ] `ctrl+f` in a PDF opens one input line, no taller than one line.
- [ ] Type a word — it searches as you stop typing.
- [ ] **`enter` and `shift+enter` walk the matches and the prompt stays
      open.** This is a binding taken ahead of `show_input_panel`'s own
      enter, so it is the one most likely to lose.
- [ ] `f3` / `shift+f3` do the same. `ctrl+f` reopens with the query
      selected.
- [ ] `escape` dismisses it **and** the bands go.
- [ ] The label reads `Find in PDF  (alt+r/c/w):` — short, one line. A
      multi-line caption was tried and **measured not to work**: the label
      is one line whatever the string holds, so the laid-out legend came
      back as the first words and a great deal of padding. There is no
      multi-line label in this API.
- [ ] `alt+r`: the label becomes `Find in PDF [regex]  (alt+r/c/w):`, the
      query survives, the search re-runs. Try `Gr.+e`.
- [ ] `alt+c` and `alt+w` — check each shows up **on its own**, not as
      regex. If a key does nothing, say which: it means something else in
      your setup has it.
- [ ] A broken pattern — type `(` — says it is not a regular expression.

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
- [ ] The save guard, again, on a **copy**: fire your own save binding at a
      PdfPane tab and check the console either way. Either *"a save reached
      the PDF tab and was undone"*, or the two paths the net could not
      match.

## Before release (M5), and only then

Not for this pass — listed so they are not forgotten:

- Raise the declared build floor, or drop the `"context"` from
  `Example.sublime-mousemap`: mousemaps did not support one before **4151**
  and the package declares `>=4107`. On an older build that gesture is taken
  in every file, not only in a `.tex`.
- `selfcheck.py` still has no automated coverage.
- "Open PDF" lands at the end of the File menu, because Sublime's own File
  children carry no `id` to anchor against.

## The self-check's standing human answers

Answered on 2026-08-18 and confirmed by you: the later of two overlapping
click targets takes the press, and forty rows on one page all answer when
they are written top to bottom. They stay in the report because they are
facts about minihtml on one build, not about PdfPane. Section 14 is the third
of that kind.
