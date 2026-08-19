# What only you can check

Round two. Your notes from round one are kept below each item, because they
are the record of what the editor actually did — the headless suite and the
twelve probes cannot open a tab, and everything here was found by opening
one.

Ordered by what costs most if it is wrong.

## Before anything else

**`report_file_name` still defaults to `false`.** Your `${file}` key bindings
— open with the default application, reveal the parent directory — need this
in *Preferences > Package Settings > PdfPane > Settings*:

```json
{ "report_file_name": true }
```

## 1. The five things you found

### Inverse search loses lines as you scroll

> *"not reliably when scrolling through it then. In that case it happens that
> many lines are not highlighted"* — and, in §4, *"many lines missing. The
> dynamic addition of targets is not reliable, currently"*

One cause, and it was mine. A page's click targets were built only for the
part of that page **on screen at the moment the phantom was made**, and the
html is memoised per page. Scrolling *within* a page changes neither the
first nor the last visible page, so nothing dropped the memo — and the slice
frozen in when the page appeared stayed the only clickable part of it for
the life of the tab. Half a page of dead lines.

Targets are now built for the whole of every page that is on screen. That is
still bounded by the viewport, not by the document: an off-screen page has
never reached this code.

- [x] Arm `ctrl+shift+j`, scroll a long way, click a line near the **bottom**
      of a page you scrolled onto.
- [x] Scroll *within* one page, half a page at a time, and click a line each
      time. This is the exact motion that used to lose them.
- [x] A dense page — a bibliography, a table of contents — still arms without
      a visible stall.

`scroll_probe.py` now fails if a page carries fewer targets than the index
knows spans for it, and fails again if scrolling inside a page shrinks the
count.

### The encrypted PDF that never asked

> *"doesn't ask, just this in the console: … is encrypted and needs a
> password"*

`unlock()` read the renderer straight out of the module, and renderer
discovery is lazy and asynchronous — so for the first second of a session it
was `None`, the probe was skipped, and the tab opened with no password and
failed in the Viewer, where the only report is a console line. The first PDF
of a session is exactly when someone opens one.

Two changes: `unlock()` waits for discovery, and a document that reaches the
Viewer locked anyway — a tab restored with the session, for instance — now
asks instead of printing.

- [x] Open `Downloads\Sill, Franz-Eric.pdf` as the **first PDF after a
      restart**. It must ask.
      - doesn't, same behavior as before
      - **`lock_probe.py` now drives this whole chain headlessly** — an
        encrypted document, discovery not yet answered, the prompt, a wrong
        password, the right one — and it passes. So the code path is not
        the problem and I am guessing about your machine, which is worth
        one round trip instead of three.
      - **Please reproduce it once more and paste the console.** `unlock()`
        now prints every hop: *"… looks encrypted -- probing the
        renderer"*, then either *"asking for the password to …"*, *"no
        renderer to probe with, opening anyway"*, or *"the probe failed for
        another reason (…)"*. Whichever of those four lines is missing says
        which hop dropped it. If none of them appears at all, the open took
        a route that does not go through `open_at`, and knowing that is the
        answer.
- [ ] Type the wrong password: it says so and asks again. Escape leaves it
      closed.
- [ ] The right password opens it **and renders the pages** — the password is
      held per tab and passed to every later call, so a document that opens
      and then shows nothing is a different bug.
- [ ] With that tab open, restart Sublime. The restored tab must ask again
      rather than closing itself.

### Reopening landed on page 1

> *"it is page 1"*

Correct, and the checklist was wrong to claim otherwise: the remembered page
lived in the view's settings, which Sublime persists with the *session*. It
survived a restart with the tab open and died with the tab.

There is now a small `places.json` in Sublime's cache directory, keyed by
path, holding the last 250 documents. The session value still wins where it
exists.

- [x] ~~Read to page 40, close the tab, open the PDF again → page 40.~~
      - off-by-one, it is the page before. I re-opened multiple times and it decrements by one each time
- [x] ~~Restart Sublime with the tab open → still page 40.~~
      - off-by-one, it is the page before. I restarted multiple times and it decrements by one each time
      - **Found, and it was a ratchet.** Restoring scrolled to `offsets[i]`,
        which is the *boundary* between page i-1 and page i. `chrome` is an
        estimate until the first real `layout_extent()` reading corrects it,
        and when it does every offset after page 0 moves — so a viewport
        parked exactly on the boundary is then inside the page before. That
        page got remembered, and the next open started one lower. Jumps now
        land on `page_top(i)`, the top of the page's *image*, a whole page
        away from either edge. `nav_probe.py` reproduces the countdown
        (3 → 2 with the old line, 3 → 3 with the new one) and four tests in
        `tests/test_layout.py` pin it.
- [ ] Read to page 40, close the tab, open it again, **repeat four times**.
      It must be page 40 every time, not 39, 38, 37.
- [ ] The same across a restart.
- [ ] **Go to page** and the outline still land where they say.
- [ ] Delete the cache file while a tab is open; nothing should break.

### Click test was not in the palette

> *"not in command palette"*

It is now, as **PdfPane: Click test (does the page take a press?)**.

- [x] ~~It is there, and it draws its four named bands.~~
      - NO, only the green one in the center
      - **The checklist was wrong and so was the entry.** Four bands is the
        `on_a_line` variant, and the palette entry ran the plain one; worse,
        `on_a_line` *refused* when the page had no text index, and an
        ordinary PDF has none until something searches it. The entry now
        asks for the four bands, starts the index when there is none, and
        falls back to the single band with a message saying so instead of
        drawing nothing.
- [ ] Run it once on an ordinary PDF: it says it is reading the text and
      draws the plain band. Run it again: four named bands on real lines.

### Print only opened your viewer

> *"both options only open my default app. Anyway, this feature should rather
> be bound to sublime's print feature, which is currently only printing the
> text"*

The second half is done: *File > Print* in a PdfPane tab now prints the PDF
instead of the buffer behind it, which held one line per page.

The first half cannot be fixed from here. `os.startfile(path, "print")` hands
the file to whatever registered the Windows `print` verb, and several
handlers register it and then simply open the document — indistinguishable
from having printed. The status line no longer claims it printed.

- [x] *File > Print* in a PdfPane tab asks about the PDF, by page count, not
      about the buffer.
- [x] The palette's **Print (whole document)** says it *handed* the file over.
      - I don't understand its difference to range. Both just hand it over
      - Fair — on your machine they look identical, because your `print`
        verb handler opens the document instead of printing it. They are
        different things: the first asks the system to print, the second
        never claims to and exists only because a page range cannot be
        passed through either route. The captions say that now: *"Print
        (whole document, via the system handler)"* and *"Open in your PDF
        viewer to print a page range"*.

## 2. Search, in German

`Größe`, `Grösse` and `Grosse` already met. `Groesse` now does too, in both
directions — a query typed with the digraph finds a page with the umlaut, and
a query with the umlaut finds a page that spells it out.

It is two comparisons, not one collapsing rule: collapsing every `oe` to `o`
would make *poem* and *pom* the same word and make a search for `que` match
the q of every *quantum*. The second form only ever adds hits on a line that
has an umlaut in it.

- [x] `Groesse` finds `Größe` in one of your documents, and the highlight
      sits on the right word.
- [x] `Gaense`, `Muenchen`, `ueber` — whichever your documents contain.
- [x] An ordinary English search is unchanged: no new spurious matches.
- [ ] **Still open from round one:** a **table** on one page — the columns
      must not be joined into phrases that span them.

## 3. `alt+left` — almost certainly yours, not ours

> *"not working"*

The stack itself is exercised by `nav_probe.py`: a jump remembers where it
came from, back returns there, forward returns again, and scrolling does not
stack up. All four pass.

Sublime loads `Packages/User` **last**, and a binding there with no context
beats a package's binding that has one. `alt+left`/`alt+right` are the usual
pair to have taken.

- [x] Follow an outline entry, then run **PdfPane: Back** from the palette.
      If that works and the key does not, it is your keymap: either rebind
      yours, or add
      `"context": [{"key": "setting.pdf_pane", "operand": false}]` to it.
- [x] ~~Then **PdfPane: Forward**.~~
      - not in palette
      - **Real bug.** `PdfPaneBase` makes `is_visible()` mean `is_enabled()`,
        and the base signature takes no `forward` — so Sublime called it
        without one and the *Forward* entry was shown or hidden according to
        the *back* stack. Going back empties that stack, so the entry
        disappeared from the palette in the same keystroke that filled the
        forward one. It is listed whenever a PdfPane tab is focused now.
- [ ] Back, then Forward, both from the palette, twice around.
- [x] **Still open from round one:** scrolling does not stack up on that
      history.

## 4. The save guard

> *"works, but custom bindings allow it"*

The key binding is the veto, and a binding of yours that reaches `save`
first will get past it — Sublime does not dispatch a built-in save through
anything a package can refuse.

Behind it there is a second net you may not have noticed: `on_pre_save`
snapshots the PDF and `on_post_save` writes it back if the file stopped
starting with `%PDF`. If a save of yours does reach a PDF tab, the console
says *"a save reached the PDF tab and was undone"*.

- [x] Make a copy of a PDF, open it, and fire your own save binding at it.
      Then check the console, and check the file is still a PDF.
      - still breaking
      - One candidate found and fixed: the net recognised its own tab by
        `view.file_name() != pdf_pane_path`, a **string** comparison, and
        `retarget()` is given an abspath while `file_name()` gives back
        whatever Sublime made of it — on Windows those differ by case often
        enough. Both sides go through `normcase(abspath(...))` now.
      - And it is no longer silent about declining: if a save reaches a tab
        carrying `pdf_pane_path` that the net does not cover, it prints both
        paths so the mismatch is visible.
- [ ] Repeat on a **copy**, and paste the console either way. If the rescue
      held you will see *"a save reached the PDF tab and was undone"*; if the
      net declined you will see the two paths it could not match.
- [ ] Documents over the rescue limit say so instead of pretending.

## 5. Two things I did not change

**Opening a PDF from a second window focuses the tab that exists.**

> *"inconsistent with usual behavior. New windows re-open files. Maybe you
> can mirror the tab without rendering new"*

You are right about the inconsistency, and mirroring is the right answer —
but it is not a setting. A `Viewer` today owns both the document (rasters,
text index, links, SyncTeX) and the view (phantoms, viewport, zoom), and one
tab per document is what keeps a second tab from starting a second render
worker, a second whole-document index and a second poll loop over the same
file. Mirroring means splitting `Viewer` into a `Document` shared by several
`View`s. That is a milestone, not a patch, and it should come after release —
noted in `docs/PLAN.md`.

**Single-key bindings.**

> *"inside a pdf view it is not intended to write. We could block any text
> input and use it for our own bindings instead"*

Already true: the view is read-only, so nothing you type reaches it. That is
why `Example.sublime-keymap` can offer bare letters at all. It now follows
`less` — `/` searches, `n` and `N` walk the matches, `j`/`k` scroll, `s` arms
jump-to-source — and `space`/`shift+space` already page in the default
keymap.

- [x] Copy the ones you want out of `Example.sublime-keymap` and check they
      stay confined to PDF tabs.

The find **panel** is answered in `docs/PLAN.md` under M7: its buttons cannot
be disabled — nothing in the API reaches panel chrome — but the panel can be
adopted, because every one of its controls funnels through `find_next`,
`find_prev` and `find_all`, and those are commands this package already knows
how to intercept.

## 6. Still unchecked from round one

- [ ] Rebuild the document, then forward-search into it again. The index used
      to stall for the life of the tab after a rebuild.
- [ ] A PDF whose **path contains a folder like `page12`**.

## The self-check's two human questions

Both were answered on 2026-08-18 and you confirmed both: the later of two
overlapping targets takes the press, and forty rows on one page all answer
when they are written top to bottom. They stay in the report because they are
facts about minihtml on one build, not about PdfPane.
