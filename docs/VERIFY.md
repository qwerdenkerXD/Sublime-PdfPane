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

- [ ] Arm `ctrl+shift+j`, scroll a long way, click a line near the **bottom**
      of a page you scrolled onto.
- [ ] Scroll *within* one page, half a page at a time, and click a line each
      time. This is the exact motion that used to lose them.
- [ ] A dense page — a bibliography, a table of contents — still arms without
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

- [ ] Open `Downloads\Sill, Franz-Eric.pdf` as the **first PDF after a
      restart**. It must ask.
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

- [ ] Read to page 40, close the tab, open the PDF again → page 40.
- [ ] Restart Sublime with the tab open → still page 40.
- [ ] Delete the cache file while a tab is open; nothing should break.

### Click test was not in the palette

> *"not in command palette"*

It is now, as **PdfPane: Click test (does the page take a press?)**.

- [ ] It is there, and it draws its four named bands.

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

- [ ] *File > Print* in a PdfPane tab asks about the PDF, by page count, not
      about the buffer.
- [ ] The palette's **Print (whole document)** says it *handed* the file over.

## 2. Search, in German

`Größe`, `Grösse` and `Grosse` already met. `Groesse` now does too, in both
directions — a query typed with the digraph finds a page with the umlaut, and
a query with the umlaut finds a page that spells it out.

It is two comparisons, not one collapsing rule: collapsing every `oe` to `o`
would make *poem* and *pom* the same word and make a search for `que` match
the q of every *quantum*. The second form only ever adds hits on a line that
has an umlaut in it.

- [ ] `Groesse` finds `Größe` in one of your documents, and the highlight
      sits on the right word.
- [ ] `Gaense`, `Muenchen`, `ueber` — whichever your documents contain.
- [ ] An ordinary English search is unchanged: no new spurious matches.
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

- [ ] Follow an outline entry, then run **PdfPane: Back** from the palette.
      If that works and the key does not, it is your keymap: either rebind
      yours, or add
      `"context": [{"key": "setting.pdf_pane", "operand": false}]` to it.
- [ ] Then **PdfPane: Forward**.
- [ ] **Still open from round one:** scrolling does not stack up on that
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

- [ ] Make a copy of a PDF, open it, and fire your own save binding at it.
      Then check the console, and check the file is still a PDF.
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

- [ ] Copy the ones you want out of `Example.sublime-keymap` and check they
      stay confined to PDF tabs.

The find **panel** is a different question: it drives `find_next` and
`find_all` against the buffer, and that buffer is page numbers. Routing it
would mean intercepting those commands and reading the query out of the
panel's own view. Worth trying, not worth trying before release.

## 6. Still unchecked from round one

- [ ] Rebuild the document, then forward-search into it again. The index used
      to stall for the life of the tab after a rebuild.
- [ ] A PDF whose **path contains a folder like `page12`**.

## The self-check's two human questions

Both were answered on 2026-08-18 and you confirmed both: the later of two
overlapping targets takes the press, and forty rows on one page all answer
when they are written top to bottom. They stay in the report because they are
facts about minihtml on one build, not about PdfPane.
