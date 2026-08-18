# What only you can check

Everything below is built, tested headlessly and driven through the harness,
and **none of it has been seen in the editor**. The headless suite cannot
open a tab, and twelve probes with `sublime` stubbed cannot tell you whether
a page looks right.

Ordered by what costs most if it is wrong.

## Before anything else

**`report_file_name` now defaults to `false`.** Your `${file}` key bindings —
open with the default application, reveal the parent directory — will stop
working until you add this to *Preferences > Package Settings > PdfPane >
Settings*:

```json
{ "report_file_name": true }
```

It was defaulted off because it is one line of feature and the sole reason
for four guard mechanisms, and a stranger reading a datasheet gets all of the
risk. It is still exactly what you asked for; it now has to be asked for.

## 1. The four commands that were dead

Commit `30d2dd0` deleted 291 lines while claiming to delete one command.
Between then and `d0ffd58`, these did nothing at all:

- [ ] `ctrl+shift+j` in a PDF arms inverse search — the lines highlight
- [ ] `escape` while armed cancels it — the highlights go
- [ ] **PdfPane: SyncTeX status** opens its report
- [ ] **PdfPane: Click test** draws its bands

`tests/test_wiring.py` now fails if a command named by a keymap, menu or
palette entry does not exist, so this class of hole cannot reopen quietly.

## 2. Search, which changed twice

- [ ] Search a **numbered heading** — `1 Introduction`, `2.3 Methods`. This
      never worked before: mutool splits a heading's number from its title,
      and a phrase across the split was unfindable.
- [ ] Search an **accented word** in your German documents, in all its
      spellings: `Größe`, `Grösse`, `Grosse`. All three should find the same
      places, and the highlight should sit on the right word.
- [ ] Check a **table** on the same page: the columns must *not* be joined
      into phrases that span them. That is the risk the merge takes.

## 3. Navigation

- [ ] Follow a link or an outline entry, then `alt+left` — back where you
      were. `alt+right` returns.
- [ ] Scrolling does **not** stack up on that history.
- [ ] Close a document and reopen it: it lands where you left off, not on
      page 1.

## 4. SyncTeX, end to end

- [ ] Forward search from a `.tex` — the PDF scrolls and flashes the line.
- [ ] `ctrl+shift+j`, then click a highlighted line — the source opens.
- [ ] **Scroll first, then click.** This is the regression the critic found:
      targets used to die on the pages you scrolled onto.
- [ ] Rebuild the document and do it again. The index used to stall for the
      life of the tab after a rebuild.

## 5. Documents that used to fail

- [ ] An **encrypted PDF**: it asks for a password, retries on a wrong one,
      escape leaves it closed, and the right password opens *and renders*.
- [ ] A **scanned PDF** (no text layer): search says the document has no text
      rather than "no match".
- [ ] A PDF with a **photograph** in dark mode (`"invert": "on"`): the
      photograph must look like itself, not like a negative. This was wrong
      until today.
- [ ] A PDF whose **path contains a folder like `page12`**: search worked
      nowhere on those.

## 6. The dangerous ones

- [ ] With `report_file_name` on, press `ctrl+s` in a PdfPane tab: it must
      say there is nothing to save, and the file must be **byte-identical**
      afterwards. Check it on a copy first.
- [ ] **PdfPane: Print** asks before spooling, and names the page count.
- [ ] Click a **web link** in a PDF: it shows the address and asks before
      opening a browser.

## 7. Odds and ends

- [ ] The side bar's **Open in PdfPane** does not appear on folders.
- [ ] **Preferences: PdfPane Settings** is in the command palette.
- [ ] Open the same PDF from a second window: it focuses the tab that
      exists instead of opening a second one.
- [ ] **Fit whole page** and **Fit to height** in the palette.

## Two questions the self-check still asks a human

Run **PdfPane: Self-check** (it takes about a minute) and answer:

- section 12 — which of two overlapping click targets takes the press
- section 13 — do forty rows on one page each answer their own press, and
  does the order they are written in matter

Both were answered on 2026-08-18 and both answers are load-bearing: the later
row wins, and rows must be written top to bottom. They stay in the report
because they are facts about minihtml on one build, not about PdfPane.
