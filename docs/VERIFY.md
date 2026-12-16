# What only you can check

**This file is the open list, and nothing else.** What each round found is in
`docs/PLAN.md`, which is the record; keeping the findings here too is what
grew this file to 800 lines of mostly-answered history.

**Keeping it that way is a rule, not an occasional tidy-up.** When a box is
ticked it leaves the list that same turn and becomes one row in *Answered*
at the bottom — the question and its answer, one line. The reasoning and the
code it changed go to `PLAN.md`, never to both files. A check that is
withdrawn is deleted outright rather than left unticked, because a dead item
inflates the count and makes the list unusable. Sections are grouped by what
they are about and by what blocks what, never appended in the order the
questions arose.

Cross things off as you go and add a note under any that misbehaves. That is
what the last four rounds ran on and it worked — every bug in this file was
found by opening a tab, and several had a green probe standing over them.
The §8 sitting made it five rounds: four notes of yours, and the round they
started found six more in the find wiring — with 361 green checks standing
over them.

Nothing here can be answered headlessly: **the suite and the probes cannot
open a window.** The dev rig (`../PdfPane-DevRig`) can: it drives its own
Sublime copies (4213 and 4215) on this machine, presses real keys, clicks
and panel buttons, reads the status bar from its frames, and records the
screen. What it can *not* answer is yours: a judgement by your eye (it
records the frames, you look at them), your own keyboard, hardware, settings,
packages and files, a decision, and what the rig must never do — open a
browser (print opens one), a file or print dialog, change your Windows
settings, put another program in front, or run on another platform.

**111 boxes are open. The 4 marked [dev rig] are the dev rig's, not yours.** The
old `[rig]` tag (the frozen `../PdfPane-Rig`, retired 2026-12-01) is gone:
its boxes, and every box of yours whose measurable half a run can answer,
went to the dev rig on 2026-12-11. Where a box has a
visual half, the rig's part is a `[dev rig]` box and your part is a short
eye box beside it naming the frames to look at once the rig has run. Skip
the `[dev rig]` boxes in a sitting; a run that settles one moves it to
*Answered* like any tick. **Yours: 107 boxes** — 44 for your eye (or feel),
11 for your hands or your own setup, 9 decisions, 21 on another platform
(marked *(macOS)* or *(Linux)*) and 22 the rig cannot do (each says why).
Section 2 is gone from this list: it was a design decision, not a check,
and is in `docs/PLAN.md`, item 3.

**Where the project is.** M0–M4b, M7 and M8 are done, and so is every one
of the five items in §08 of the UX review of 2026-08-28 — its whole ordered
plan, ending with the page-number line and the two measurements on
2026-09-07.

**Sublime's native find panel came into PdfPane on 2026-09-13**, in steps 1
to 6 of `docs/PLAN.md`, *"Where 2026-09-11 left it"*, item 1, and step 7
wrote its docs. Section 8 gathers every editor check it needs, in the order
of one sitting; it replaces what were sections 8 to 11, whose numbers are
retired. Section 4, the presses in the find prompt, was dropped on
2026-09-12 when the native panel became the only find UI; the numbers of
the other sections are kept, so references to section 7 stay right.
**You worked through §8b and §8c**, and what that found is in `PLAN.md`,
*"§8 in the editor, and the round it started"*. Section 5 is gone with it —
the failed page, its sheet and its search are all confirmed — and so are
section 6's two list checks; its last box, the one the `¨a` you found put
there, was answered on the dev rig on 2026-12-11, so section 6 is gone too.
So is section 1, the correctness pass: its last box, a buffer repair keeping
its page, was answered on the dev rig on 2026-12-11.

---

# Open

## 3. Reading, navigation and the odd cases

- [ ] **Space, on your own keyboard.** The rig sends the key through
      AutoHotkey; only your keyboard says it holds there. In a PDF tab press
      space, then shift+space, then type a space in the find panel. **Working:**
      space scrolls a screen down, shift+space comes back, and the find panel
      takes the blank as text. **Log:** none.
- [ ] **ctrl+g, on your own keyboard.** On a page with two digits or more,
      press ctrl+g and type 150. **Working:** the number shows selected when
      the panel opens, the field reads 150, and enter lands on page 150.
      **Log:** none.
- [ ] **How do you give a PDF tab the focus, after a few days?** A left press
      beside the paper focuses the tab (the shipped mousemap's
      `pdf_pane_press`: no caret, no scroll); a press on a page is the
      page's own (a link, a note), so on the page the focus comes with a
      right click. Live with it a few days and tell me whether that has
      become reflex or still trips you. A wider page gap to click into was
      rejected: *"we want a pdf view, not a gap view"*.

## 8. Sublime's find panel over a PDF, and what came with it — new, 2026-09-13

`docs/PLAN.md`, item 1, steps 1 to 6 (design B′), all built on 2026-09-13.
ctrl+f in a PDF tab opens **Sublime's own find panel**, with no setting. Its
buttons dispatch nothing, so PdfPane puts a folded, hidden line of decoys on
the page line of the search, reads which button or toggle you pressed from
where Sublime's find lands on it, and runs its own search. Two things came
with it: the page-number lines are empty and each page has a title instead
(step 1), and every PDF tab wears a colour scheme PdfPane writes from yours,
which hides what Sublime paints on the hidden line (step 4). Every piece was
measured on Windows, build 4200, in the NativeFindProbe rounds; this is the
first time it runs inside PdfPane.

**Your sitting, and what is left of it.** §8b and §8c are worked through but
for the boxes still open in them; every tick and every note of yours is in
`docs/PLAN.md`, *"§8 in the editor, and the round it started"*. Four of your
notes were defects, all four are fixed, and three of them needed one press
each — the §8c boxes, the dev rig's now (ctrl+h's is answered). **A condition your sitting carries:** the
fallback line you pasted reads *build 4200*, and PdfPane builds that string
from `sublime.version()` as it prints it (`findui.fall_back`), so those notes
are 4200's behaviour, while every number the rig took is 4213's. Where the two
disagree, the build is the reason and neither is wrong.

This section gathers what were sections 8 to 11, in the order of one
sitting, grouped by what you have open. (8a, its one box on an old
checkout, is retired by the fold, 2026-11-20; 8g, the fallback to the
prompt forced, and 8j, the generated scheme files deleted, were answered on
the dev rig on 2026-12-11, and so was 8i's restart.) **8i**'s clones in two
windows come last.

**The console closes the find panel.** Opening it takes the panel's place,
and PdfPane then does what it does for any panel that replaces find: it
disarms rule 1, drops the calibration and parks the selection as for a
closed panel. That changes what the next check measures. So open the
console only between checks, then close it and press ctrl+f again before
the next one. Checks marked **[panel]** are the ones this matters for. The
command palette is an overlay and leaves the panel alone.

**Two instruments.**
- *The Report's Find log* is the **Find log** section of **PdfPane: Report a
  bug** in the palette, run after a check. It opens a new tab whose find
  log's trace holds the last 60 events, oldest first. A landing reads
  `landing (a, b): <verb> -- <why> (anomaly=… predicted=… continued=…)`,
  where the verb is `next`, `prev`, `all`, `research` or `stray`.
- *PdfPane: Status* says, on a line starting `find UI`, which find UI the
  PDF tabs use: `Sublime's find panel`, or
  PdfPane's prompt and why.

Each check says what a working run looks like, then **Log:**, the line that
answers it; *none* means your eye is the answer.

### 8b. One PDF tab, nothing searched: the titles and the scheme

`tests/fixtures/verify.pdf`, which has an outline, and `truncated.pdf`, which
has none — your correction of the sitting: `slides.pdf` HAS one (four
entries, *"Folie 1: Techniques"* and its three siblings).

- [ ] **`"auto"` with an OS switch** (`"color_scheme": "auto"` in your
      Preferences; the rig cannot: it would switch your Windows' appearance;
      the settings half is answered on the dev rig, *Answered*).
      Switch Windows between light and dark. **Working:** the tab follows the
      OS like any other tab; in the scheme appearance the paper follows once
      the tab is next activated. **Log:** none.

### 8c. The find panel over one PDF tab

Worked through in the §8 sitting. What is left is what the three panel fixes of
2026-09-23 needed — the fourth, the accents, was section 6 — plus the doors that
round opened. The dev rig answered its part on 2026-12-11 (*Answered*); what is left
is yours: two of its shots to look at, and two checks in your own editor. A long
document at fit-width, the panel opened with ctrl+f.

- [ ] **ctrl+h while a held line is up, by your eye** (new, 2026-09-23; the
      measurable half is answered on the dev rig, *Answered*: the held line
      stays, ctrl+h's line beside it, two keys). Look at the rig's shots
      `~/.claude-scratch/pdfpane/vhA/runs/20261211-123723-a1-4215/99-215i-after-ctrl-h-1s.png`
      (1 s after ctrl+h) and `102-215i-after-ctrl-h-7s.png` beside it (7.5 s
      after). **Looks like:** in the first, *"PdfPane: reading the text..."*
      and *"PdfPane: this is a reader; nothing to replace"* both on the bar
      and both readable; in the second, the held line alone. **Tell me** if
      either is cut or hard to read.
- [ ] **Find in Files is never taken away, by your eye** (new, 2026-09-23,
      your rule: *"find in files is not tab-only, so it should not be
      replaced"*; the measurable half is answered on the dev rig, *Answered*).
      Look at the rig's shot
      `~/.claude-scratch/pdfpane/vhA/runs/20261211-123928-a2-4215/56-248-where.png`: Find in Files
      opened from a PDF tab, *Where* typed, a code tab clicked, the PDF tab
      clicked back. **Looks like:** the panel still up with *Where* reading
      `vhawhere`, and no line on the bar. **Tell me** if anything there looks
      taken away.
- [ ] **One landing per keystroke, in YOUR editor** (new, 2026-09-23; your
      packages and find history, which the rig's clean copies do not have). One
      letter typed into the find field is written into FOUR of Sublime's
      widgets, and PdfPane heard two of them until `is_find_widget` was
      narrowed — `findui.typed` ran twice per letter, 1.8 ms apart, and on
      the tree before the fix the first letter sent the tab to the prompt.
      It hears one now in a clean 4213 with no other packages and no find
      history; yours has both. ctrl+f on an empty field, type a word slowly,
      then send the Report's Find log. **Working:** one `landing … right after a
      keystroke` per letter, and no `fallback to the prompt`. **Log:** the
      `landing` lines, and any `fallback` line.
- [ ] **A fallback while you read normally.** If a tab ever goes to the
      prompt by itself, send the Report's Find log: the trace is the whole
      diagnosis. The one in your §8 notes — *"I don't know what I did, as I
      can't repro"* — is explained (a typed landing inside the park, which no
      longer falls back), but nobody has reproduced your sequence.

### 8d. Measurements with the panel open: send me the lines

None of these has a right look; each is a question about Sublime that
decides whether a fallback signal can fire, or fires when it should not.
**Ten of the fourteen were answered on 2026-09-23** — two of them in half — by the
old rig on a real build 4213 (`../PdfPane-Rig`, `ANSWERS.md`, retired since); those
rows are in *Answered*, and so is In Selection with Find Prev (the dev rig,
2026-11-14). The race half of *Find and a sideways scroll at once* is answered too, by
the dev rig's keytilt verb on master 523a927 (2026-12-13, v35, *Answered*; PLAN, *§8 in
the editor, and the round it started*, *The race half on the dev rig (v35)*, with its two
findings v35-F1 and v35-F2). What is left here is yours, where only your own setup can
answer.

- [ ] [panel] **When a set of ours is lost, what does Sublime show?** A watch item
      for your reading, not a run: only if you ever see the view jump back to the page holding the `…` after a Find:
      is it Sublime's own landing again, or the selection where PdfPane
      parked it since (which moves to the page of the match)? PdfPane counts
      both as Sublime undoing it. **Log:** the Report's Find log, right after.
- [ ] [panel] **An IME commit in the find field, only if you use an IME** (the
      rest of *Does `on_modified` fire once per change* is answered on the dev
      rig, *Answered*: once per change, ctrl+z in the field twice; your own
      setup, which the rig's clean copies do not have). Commit a composed word
      into the find field over a PDF tab. **Log:** how many `buffer modified
      in` lines the commit made, and any `fallback to the prompt` line.

### 8f. A second window

The box that opened this section is answered (box 25, landed 2026-10-15), and the dev rig ran its lines again on
HEAD, recorded (0b1bf5e, 2026-12-11, vhF): see *Answered*; the drag between windows too (47c7a68, 2026-12-12, vhG). Left: your eye on the clips.
"Redraw" below means the pages visibly repaint; it shows only with the page appearance "scheme", "readable" or
"invert".

- [ ] **Your eye, on 8f's clips** (the dev rig ran the lines on 0b1bf5e, 2026-12-11, vhF; the clips are in
      `PdfPane-DevRig/runs/`: f2 `20261211-221824-f2/clip-221937.400-221942.500.mp4`, (b) `20261211-222559-f3i/
      clip-222727.500-222729.600.mp4`, (c)(ii) `20261211-222940-f3ii/clip-223145.100-223146.000.mp4`, the new scheme
      `20261211-223210-f4/clip-223301.800-223305.600.mp4`, the "auto" reader `20261211-223358-f5/clip-223503.000-
      223505.000.mp4`). Each repaint there goes through a blank page of the new paper for 84-163 ms; you answered
      that on 2026-12-12 (both swap in one step, no blank): the blank they show is what the decision removes (PLAN,
      *The page appearance*), and the rig's *The swap, no blink* saw no blank on the scheme picker's Down on 00923ed
      (*Answered*; its clips are your eye box in §21). The rest:
      in each line's `record.mkv`, from the first Down to two seconds after the last
      key — the picker over a project window (no flash of a hovered scheme on the PDF
      tab, no caret, no redraw), Esc after a rest (one redraw to Breakers' paper, one
      back), Enter in both layouts ((a) no drop back and no redraw at Enter; (b) one
      redraw to Monokai, never the dark paper again; (c) in layout (ii) the blink
      back to the old colours -- 50-66 ms on 4215, 100-147 ms on 4213 -- and whether you see it), the first rest on a new scheme
      (one redraw, ~0.25 s later than for a known one) and Esc with an `"auto"` reader
      (one redraw, Breakers' paper not much over a second). **Tell me** any second
      redraw, or a paper that is neither the original's nor the entry's.

### 8h. A vim mode

- [ ] **Can the vim check be felt?** Switching into a PDF tab asks Sublime
      for every plugin file (`find_resources("*.py")`), once per switch.
      **Working:** with your many packages installed, a switch into a PDF tab
      never hesitates. **Log:** none.

### 8i. Clones

Clones of one PDF, made with File ▸ Split View (4213's name; build 4200
called it New View into File). The restart and the clone boxes of one window
were answered on the dev rig on 2026-12-11, and a clone in a second window on
2026-12-12 (*Answered*). Left: your decision below.

- [ ] **Clones in two windows: does it matter to you?** (a decision; PLAN, *"Only the
      owner reads landings"*, records it as unconfirmed). Clones in two windows, each
      with its own find panel and query: the window that searched last owns the hidden
      line; in the other, F3, enter or a keystroke in its field takes it back, and only
      its buttons do nothing until then. Tell me whether that ever matters to you.

## 9. Printing — new, 2026-10-15

*File ▸ Print* in a PDF tab opens the pages in the browser (`docs/PLAN.md`,
*"Print: the pages, the way Sublime prints"*). The headless half is the
suite, `print_probe.py` and `tools/print/`'s Chromium checks; the dev rig's
jobs J1–J8 passed 3 of 3 (2026-10-16, PLAN). The rig never opens a browser:
its print boxes run with the browser's launch caught by its recorder, and
read the prepared pages and the status lines. What the browser, its dialog
and a real printer show is yours. The dev rig answered File ▸ Print… on
verify.pdf, the click and typing during the 338-page job, the range prompt's
caption with Cancel Printing, the white paper under scheme, readable and
invert, the PDF that does not allow printing, the wheel during the job and
its half of two prints in a row, on master 7874807 (2026-12-13, 4215 ×2 +
4213; `~/.claude-scratch/pdfpane/v32/answers.md`; *Answered*). Two prints in
a row found v32-F2: the reload's expected text cannot come (PLAN, *Print*).

- [ ] **During the 338-page job, the real browser** (the rig cannot: a browser;
      its half with the recorder answered on 7874807, *Answered*: Sublime kept the
      keyboard and the typed text to the job's end and after it).
      Click into the `.tex` and type while it prepares. **Report:** did the browser
      take the keyboard when the last page landed?
- [ ] **The dialog's defaults** (the rig cannot: the browser's print dialog): no
      date, title or `file:///` header or footer on the sheets.
- [ ] **A real printer, A4:** what happens to page 19 (A5) and page 17
      (landscape)? Is anything cut at `slides.pdf`'s edges? Hairlines and
      text against the same page printed from Edge's PDF viewer?
- [ ] **Scroll the PDF during the 338-page job, by feel:** does it still feel like
      reading? (The rig's half answered on 7874807, *Answered*: 54 px a notch with
      and without the job, the longest UI stall 27.7-31.6 ms during it, 22.3-24.3
      ms without.) The clips, under
      `~/.claude-scratch/pdfpane/v32/20261213-153452-p6-4215/`:
      `clip-153543.900-153558.000.mp4` (10 notches, no job) and
      `clip-153610.544-153630.000.mp4` (10 notches during the job). **Looks like:**
      the page moves one step per notch, the same step in both clips, no blank or
      late frame. **Tell me** whether the second feels like the first.
- [ ] **Two prints in a row, the reload** (the rig cannot: a browser; the rig's
      half answered on 7874807, *Answered*). Print A (pp. 1-3), then B (pp. 4-6),
      then C (pp. 7-9), then reload A's page in the browser. **Looks like** (v32-F2,
      PLAN *Print*): not *These pages were cleared*, which the page shows only while
      it is still polling, but the browser's own file-not-found page: after print C,
      A's folder is gone with its `print.html` (inferred from the code; the rig has
      no browser). **Report:** what the reload shows, and whether that is all right.
- [ ] **Two Sublimes, one %TEMP%** (the Windows half of G1: `msvcrt.locking`; the
      rig cannot: it runs one Sublime per run, and two at once sharing one TEMP would
      be a large rig change; so this runs in your own setup: two Sublimes at once, one
      %TEMP%). Each prints; then one is killed by its pid. **Working:** neither
      print's folder goes while both run; the survivor's next print removes the killed
      one's folders and its `pdfpane-instance-….lock`; while held, the lock file cannot
      be deleted (`os.remove` refused).
      *Note, 2026-12-13:* yours since the dev rig's v33 round (the coordinator's call;
      PLAN, *Print*, lists what the rig lacks). The lock logic itself is covered
      headlessly by `print_instances_probe` (two real processes on one temp folder,
      one killed; under WSL, so with `fcntl.flock`); what only Windows shows is
      `msvcrt.locking`'s part, this box.

## 10. The save net, stage 1 — new, 2026-10-17

A save never writes the page lines over the PDF any more, a rename is
followed, and a close that would take unwritten marks with it is refused
(`docs/PLAN.md`, *"The save net, stage 1"*). The headless half is
`savenet_probe.py` and `tests/test_savenet.py`. Stage 1's refusal path was
replaced by v3.14 (2026-10-24), whose rig acceptance ran on the dev rig
(2026-10-24/25, *Answered*); its three boxes here — a rename then a save, a
locked PDF then ctrl+w, *Don't Save* then the clone — are answered from those
runs (*Answered*).

### 10a. The kept tab — new, 2026-10-18

A tab whose PDF would not open keeps your marks, stays dirty, and opens
again by *PdfPane: Reload* or when you look at it after its file has
changed (`docs/PLAN.md`, *"The save net, stage 1"*, the kept tab). The
headless half is `savenet_probe.py` rows 42–84. B1, B2 and B3's rig half
are answered on the dev rig (2026-12-11, ec0ae2e, *Answered*; PLAN's kept
tab, *On the dev rig*); what is left of B3 is your eye.

- [ ] **B2b, password prompts on tab focus: what only you can see.** The dev
      rig answered the rest (see *Answered*). In your own setup, with your
      packages, a locked tab in front: (a) read the status bar; (b) *PdfPane:
      Open* from the palette with the prompt up, then click back into the
      prompt and type; (c) Alt+Tab to another application and back with the
      prompt up. **Working:** (a) one PdfPane line, "X needs a password --
      PdfPane: Reload asks for it"; (b) the typed text appears in the prompt;
      (c) the prompt is still there and takes what you type. **Tell me:** what
      you saw in each, and any other package's text beside (a).
- [ ] **B3, a reopen between pdfTeX's passes, by your eye** (B3's rig half
      answered 2026-12-11, *Answered*). A kept tab (a marked heir whose first
      read caught `thesis.pdf` mid-write), activated between `latexmk`'s two
      pdfTeX passes: pass 1's PDF is complete (`%%EOF`) and changed since the
      failure, so K7 reopens it (1201 pages, the mark pending) while latexmk
      still runs -- 2 of 5 b3c runs (4215: the pilot 20261211-060046 and
      -062859). Pass 2 then rewrites the file, and the tab says *thesis.pdf
      changed on disk (its date or size) since this tab read it -- PdfPane:
      Reload reads it again* (no reload of its own: a mark is pending);
      `ctrl+s` asks PdfPane's *Reload* first, and after *Reload* the next
      `ctrl+s` writes the mark. The runs:
      `~/.claude-scratch/pdfpane/vfy1/runs/20261211-062859-b3c-4215` and
      `20261211-060046-b3c-4215`. **Tell me** whether a reopen between the
      passes is acceptable, given that after it the tab shows "changed on
      disk" and `ctrl+s` asks *Reload* first.

### 10b. The save net v3.14 — new, 2026-10-24

A refused save fails at the PDF itself, as a read-only text file's does
(since quiet ctrl+s, 2026-12-09, a refused `ctrl+s` shows no "Unable to save"
box, only its lasting bar line; *File ▸ Save*, *Save All* and a close's
"Save changes?" → Yes still show Sublime's box); a
Save As is judged by what its target holds; marks are named by their
object in the file (`docs/PLAN.md`, the 2026-10-24 entry). The headless half
is `savenet_probe.py` rows 141–202, `tests/test_savenet.py` and
`tests/test_renderer.py`'s one-run flush. The dev rig drives the boxes
marked `[dev rig]`; the rest are yours. R40, the note panel, is answered
(2026-12-08, *Answered*); its cause 2 is fixed since, and the fix answered on
the dev rig (2026-12-11, *Answered*: 'Enter right after Reload'); what is left
of it is your eye, the box below. The dev rig answered W1 at 200 MB and what
was left of the inline pages (RB-I2, RB-I4, RB-I12) on master 00923ed
(2026-12-13, 4215 ×2 + 4213; `~/.claude-scratch/pdfpane/v10/answers.md`;
*Answered*). Your eye on their clips and sheets is below.

- [ ] **Enter right after Reload, by your eye** (the rig's answer,
      *Answered*): the first Enter, before the marks are read again, closes
      the note panel and it comes back at once with your text, the caret at
      its end, under *<name>'s marks are still being read -- press Enter
      again in a moment*. The shot:
      `~/.claude-scratch/pdfpane/vfy2/shots/r40p-4215-b-after-enter1-bottom.png`
      (the rig's runs, `~/.claude-scratch/pdfpane/vfy2/runs/*-r40p-*` and
      `*-r40u-*`, the frames `29-after-enter1.png` / `28-after-enter1.png`).
      **Tell me** whether that brief close and return reads as a blink -- and
      whether it bothers you.

- [ ] **The typed Save As dialog** (R24, R25; the rig cannot: a file dialog).
      *File ▸ Save As…*, a name
      typed, with a highlight pending; then onto a folder you cannot write.
      **Looks like:** the copy with the mark at the name; for the folder,
      Sublime's box, and the status bar's *the Save As did not create … --
      nothing was written there*, the tab still on the PDF, modified.
      The rig's dialog-free Save As, when refused, raised Sublime's *Unable to
      save … path not found* box, naming the source (v10-F2, PLAN *Save As of
      a repaired PDF*). Whether the real dialog gives it too is this box.
- [ ] **W1 at 200 MB, by your eye** (the rig's half answered on 00923ed,
      2026-12-13, *Answered*: one UI hold of 3.75-3.90 s, no ghost). The clips,
      from ctrl+s to the "wrote" line, under `~/.claude-scratch/pdfpane/v10/`:
      `20261213-130833-w1-4215/clip-131006.841-131014.341.mp4`,
      `20261213-133857-w1-4215/clip-134030.435-134037.935.mp4` and
      `20261213-141035-w1-4213/clip-141207.813-141215.313.mp4`. A shot each
      second, taken from the recording: `v10/shots/<run>/each-second/at-*.png`
      (+1 to +6 s; the first run's to +5 s). **Looks like:** the normal window,
      still throughout the ~3.8 s hold: the bar holds only the page line, and
      no new picture comes until the "wrote" line. No "Keine Rückmeldung" ghost.
- [ ] **ST-1's clone, by your eye** (Batch 5's rig arms answered, *Answered*):
      in ST2 the Save As pointer "... from an earlier Save As is still kept in
      %TEMP%\..." is on the TAB's bar only, not on its Split View clone's (the
      pointer lives on the views that carry the key, PLAN's ST-1). The clip:
      the rig's run 20261119-103448-b10-st2, `record.mkv`, +25 s. **Tell me**
      whether the clone should carry it too.
- [ ] **RB-I2's large titles, by your eye** (the rig's half answered on
      00923ed, 2026-12-13, *Answered*: the gap exact in all 96 arms). The
      sheets: `~/.claude-scratch/pdfpane/v10/shots/20261213-131210-ri24-mariana-4215-titles.png`
      and `20261213-131900-ri24-breakers-4215-titles.png` (the other runs'
      sheets are beside them; their crops are pixel-identical). A row per gap (4, 22, 60, 100),
      `page_title_size` 1-24 across, each crop the paper's left 260 px.
      **Looks like:** every title whole, its descenders included, at the
      bottom of its gap. **Tell me** if a large title is cut.
- [ ] **RB-I5's horizontal bar, by your eye** (the rest of RB-I5 answered on
      the dev rig, *Answered*): with the scrollbar slack dropped (2aaf990), a
      search brings Sublime's horizontal bar at fit and it stays after Escape
      until the query is cleared. The clips: the rig's runs 20261122-191727
      (2aaf990, 4215) beside 20261122-191955 (master 5547ca3), `record.mkv`.
      **Tell me** whether that bar's coming and going is acceptable.
- [ ] **Inline pages, by your eye** (built 2026-11-20). The default look
      (an 8 px space over the 11 px title, as the fold's), the titles in the
      shield's face (Consolas) whatever your editor's face, and
      the fit page ~64 px narrower than the fold's (since the scrollbar slack
      went, 2026-11-22) and centred (your "centred": the find panel's mark has
      its room on both sides). A cut title's tooltip (the rig cannot show one).
      (RB-I15, the display at 125 % and 150 %, is section 31's.) **Looks
      like:** today's title and gap.
- [ ] **The rebuild start, by your eye** (built 2026-11-20): a small recompile of
      your own LaTeX. **Looks like:** it keeps its page line throughout -- the bar
      does not blink. (big20k's half is answered on the dev rig: its rebuild reads
      in ~1.5 s, so no loading line, the final line ~135 ms, then the page line --
      *Answered*, RS-1.)
## 11. Native opening — new, 2026-11-07

Four cases you already confirmed on 2026-11-07 are not repeated here: shift+click
beside a `.tex`, *Open as Text* and back, an encrypted PDF by a click with
Escape, and Split View with marks. The dev rig ran this section's routes on 571d9d1
(2026-12-12, `~/.claude-scratch/pdfpane/vhH/answers.md`) and the forward search's
refused press again on 369e033 (2026-12-12, `~/.claude-scratch/pdfpane/box7/answers.md`):
all seven of its boxes are in *Answered*; your eye on the clips is the box below.

- [ ] **Your eye, on the clips of this section's routes.** The rig's textscan found no
      text frame before pages on 79 PDF routes in 21 runs (its control: not-a-pdf.pdf's
      text caught on all 12 of its routes). The main clips, under `PdfPane-DevRig/runs/`
      (4215 #1; the full list in vhH's answers.md):
      `20261212-134818-n810/clip-134900.800-134902.000.mp4` (a side-bar click on
      verify.pdf: empty view, placeholder, page 1);
      `20261212-134931-n812/clip-135013.000-135014.000.mp4` (not-a-pdf.pdf: an empty view
      ~0.2-0.3 s, then its text, by design);
      `20261212-135057-n815/clip-135139.600-135145.000.mp4` (the encrypted right click:
      menu, prompt, two Escapes);
      `20261212-135630-n824/clip-135755.500-135756.600.mp4` (forward search opening fw.pdf
      beside: an empty half, placeholder, page);
      `20261212-135902-n826/clip-135943.550-135944.500.mp4` (R1, a click),
      `20261212-135902-n826/clip-140012.750-140013.700.mp4` (R5, the 5.3 MB rot.pdf) and
      `20261212-135902-n826/clip-140043.600-140044.700.mp4` (R7, `window.open_file`).
      **Report:** any frame of text before pages, on any route. And the refused forward
      search: `20261212-203256-n824/clip-203636.300-203639.200.mp4` (369e033, 18 pictures;
      picture 17 as a still: `~/.claude-scratch/pdfpane/box7/shots/f17.png`) -- the
      palette's Enter while a build writes fw.pdf; the right half keeps fw.pdf on page 71,
      fw.tex stays in front with its caret on line 1502, and the window's bar reads
      "PdfPane: fw.pdf is changing on disk -- try again in a moment". **Tell me** whether
      that reads as a press refused with the keyboard still in your .tex.
- [ ] **Explorer's Open With with Sublime closed** (the rig cannot: Explorer and
      your own file association) (new, 2026-12-09, the cold start, PLAN "Cold start"). Close
      Sublime. In Explorer, right click a PDF, *Open with* ▸ Sublime Text (or double-click one if PDFs open in
      Sublime). **Working:** Sublime starts and shows the PDF as a PdfPane tab with its pages, the keyboard on it --
      not as text, with no text frame you can read. Then the same with a session to restore (Sublime closed with a
      few tabs open): the restored tabs come back as they were and the PDF opens as a PdfPane tab in front. Only you
      can drive this: it goes through your own file association.

## 12. Copy ▸ Image — new, 2026-11-12

Built on Windows and offered on macOS and Linux as untested. The first two are
yours, at ship time; when one is ticked, the README's word for that platform
goes from "untested so far" to "tested" in the same turn. The dev rig ran J2
and J4 to J9b of the design on 2026-11-12, and J2b on 2026-11-13 (*Answered*).

- [ ] **(macOS) On a Mac (M9).** A cloud Mac with Sublime 4213 or later. Right-click a
      picture, *Copy ▸ Image*, paste into Preview and into a browser.
      **Working:** the picture pastes, with its transparency in the browser,
      and the status bar said copied. If not, send the PdfPane line from the
      console.
- [ ] **(Linux) On Linux, X11 and Wayland (M10).** Native Linux, never WSLg, which hands
      the clipboard to Windows. One paste test under X11 and one under Wayland
      (GNOME and Plasma). **Working:** the picture pastes. And: an image copied
      through XWayland (xclip) pastes as a picture into a native Wayland app;
      the status bar says copied only once the tool holds the clipboard;
      wl-copy's popup, where it shows, does not make PdfPane think it lost
      focus. Say whether `plugin_host` is a child subreaper, and send the
      Status's Copy ▸ Image line with it.

## 13. Find All as a list — new, 2026-11-15

Built (find-all design v3.9, with v3.12's status lines and tab placement
and v3.13's links as underlined text;
`docs/PLAN.md`'s *Find All as a list of every match*). Your eye first, on a LaTeX project with SyncTeX data: Find a word
that appears on a few dozen pages, then Find All.

The dev rig answered five of its seven boxes here, and R8's measured half, on master 35dc120 (2026-12-13, 4215 ×2 +
4213, three counted runs a box, each done on the first try; `~/.claude-scratch/pdfpane/v13/answers.md`; *Answered*):
the covered PDF's header, the page label's underline, a source link in a changed panel, the stale-sidecar note's dim
links, RT14 in the panel, and R8's index, Find All and `wsl.exe` synctex times. It found one fault, v13-F1 (the rig's
v13 round): in an inert or stale panel a double-click on a row's text says why it cannot go on the PDF tab's own
status key, unseen while the `.tex` is in front (PLAN, *Find All as a list of every match*: fixed in 004b305; the dev
rig's rerun passed 3/3 on master 78a2938, 2026-12-13, v34, *Answered*; its bar crops are yours, *The refused follow's
line, by your eye*). Its
crops for your eye are named in the boxes below, all under `~/.claude-scratch/pdfpane/v13/shots/`, one folder per run
of the first 4215 round; the other two runs have their own shots, uncropped, in `v13/<stamp>-<job>-<build>/`. Left for
the rig: R8's native synctex.exe half (none on the machine). Rule 0.7's arms are yours now: the rig cannot reach them
(the box says why).

- [ ] **Does the list read like Sublime's Find Results?** The header, a blank
      line, one row per match (`p. 126:` and the text around the match), the
      line under the last row saying how far it got. The rig's crops:
      `20261213-111940-labels1-4215/panel-30-B1-live-panel-mariana.png` and
      `panel-33-B1-live-panel-breakers.png` (the panel, live), and the
      `tab-right-58-B3-kept-*.png` beside them (the same list kept in a tab).
      **Working:** you can tell at a glance which page each row is on and
      where the match is in it.
- [ ] **The outline colour on your scheme.** Each row's match is outlined in
      `region.yellowish` (Mariana drew it orange, Monokai yellow, on the rig;
      crops `20261213-110307-rt14p-4215/panel-*-F-*.png`: Mariana, Breakers,
      Monokai, Celeste). **Working:** it reads as the same kind of mark as
      the yellow band on the page.
- [ ] **A source link, underlined** (`trees.tex:12` in its column between
      the page and the text; no hand pointer, no tooltip). The rig's crops:
      `20261213-110307-rt14p-4215/panel-*-F-*.png` (four schemes; on Monokai
      `no source` is #74705d on #282923, very low contrast, and Celeste,
      with no link colour, underlines in black). **Working:** it
      reads as a link, apart from the text; a double-click on it opens the
      `.tex` at that line, a single click only moves to its row, and a
      double-click elsewhere on the row goes to the match; `no source` and
      a frozen tab's `not looked up` read dim on your scheme.
- [ ] **Does Escape feel like "back"?** Move through a few rows, then Escape.
      **Working:** the page is where you were before the first row, and in the
      panel the list closes.
- [ ] **`source links: from the build of 14 Nov 14:02`.** Set
      `"find_all_results": "tab"`, Find All, then rebuild the PDF: the tab
      freezes. The rig's crops: `shots/eye-frozen-header/`, frozen by a
      rebuild (`tab-right-69-B4-frozen-mariana.png`,
      `tab-right-72-B4-frozen-breakers.png`) and by a restart
      (`tab-right-07-R1-restored-mariana.png`,
      `tab-right-10-R1-restored-breakers.png`), and the inert panel's header
      and foot in `20261213-111754-inert-4215/panel-67-C4-shown.png`. **Working:** its
      header and the line under its rows begin with that phrase, and it says
      what it means to you (the build the links' line numbers come from),
      apart from the time in brackets after the cause, which is when it
      froze; the links themselves read `chap.tex:12`, as before the rebuild.
- [ ] **How a frozen tab reads.** The crops of the box above
      (`shots/eye-frozen-header/`). **Working:** its name, its rows and its
      header make it plain that it is the old version, and its header says
      when and how far it had read. **The rig found that part cut:** beside
      the PDF, at half width, the header ends at the pane's edge ("— source
      links: from the build of 13 Dec 11:20 -- frozen: as read bef…"), and
      the rest is off screen: "… as read before the PDF changed (13 Dec
      11:21) -- listed pages 1–22 of 22, finished, 52 matches on 22 pages".
      **Tell me** whether it still reads as the old version, and whether the
      cut header needs to change.
- [ ] **Is the stale-sidecar note noticed, by your eye** (its rig half
      answered, *Answered*: the note is in the header, every link dim). The
      rig's crops: `20261213-110117-stale-4215/panel-58-D3-panel-stale-mariana.png`
      and `panel-61-D3-panel-stale-breakers.png` (a 23-page PDF over the
      22-page build's sidecar), and `tab-*-37-D2-tab-frozen.png` (a results
      tab frozen by that copy, which keeps its links' old underline).
      **Working:** the header's *SyncTeX data is from another build: 22
      pages, this PDF has 23 -- links may be off* note is noticed, and the
      dim underlines read as links you should not trust.
- [ ] **The wheel while pgfmanual indexes, by your eye** (R-PS1's and R-PS3's
      eye; their rig halves answered, *Answered*). The clips (the rig's runs,
      `record.mkv`, 4215): round 1 -- 20261116-181956-ps-find (beec844) beside
      20261116-182918-ps-find (master e1c1e44 before the fix); round 2 --
      20261116-233020-s5-bar (f4c1a1f, the courtesy) beside
      20261116-233338-s5-bar (c80364d), the wheel in pgfmanual right after Find
      All. **Looks like:** on the fixed builds the wheel moves the pages in small
      steady steps where the older one hitches (the end of 233020 is R-PS2's
      arms, which freeze the UI on purpose for ~40 s). **Tell me** whether it
      still hitches.
- [ ] **The refused follow's line, by your eye** (v13-F1's fix; the dev rig's rerun on 78a2938, its measured half
      *Answered*). The bar crops, one per change, named by clip time: `C6-bar/` (trees.tex in front) and `C7-bar/`
      (the PDF's tab clicked first) in `~/.claude-scratch/pdfpane/v34/shots/<run>/`, runs `20261213-181215-` and
      `-182339-inert-4215`, `-183123-inert-4213`; in the first, `C6-bar/181330.641.png` shows the line and
      `181334.640.png` shows it gone. The clips: `record.mkv` in `~/.claude-scratch/pdfpane/v34/<run>/`. **Looks
      like:** right after the double-click the bar under trees.tex reads `Line 25, Column 1; PdfPane: the PDF changed
      since this list read it -- search "anchor" and Find All again`, whole, for about 4 s, then `Line 25, Column 1`
      again; with the PDF in front the same line follows `Page 3 / 22  100%,`. **Tell me** whether the line reads well
      where it stands.
- [ ] [dev rig] **R8's native half, on Windows:** one `synctex edit` through a
      native synctex.exe on a 3 MB sidecar, against the 385-392 ms median
      through `wsl.exe` (its measured half, with native mutool's reads of
      `anchor` and `the`, is answered, *Answered*). **Not run: the machine has
      no native synctex.exe** (the rig's rounds of 2026-12-08 and 2026-12-13,
      `~/.claude-scratch/pdfpane/vfy-rig/answers.md` and `v13/answers.md`);
      it can run once one is installed, which goes with the Windows-TeX
      question, N2 (as RQ-F6 and RQ-F8 do, section 27).
- [ ] **RT14 in your own schemes, by your eye** (the rig switched only Mariana,
      Monokai, Breakers and Celeste, in a results tab and in the panel,
      *Answered*; the panel's crops `20261213-110307-rt14p-4215/panel-*-F-*.png`):
      a Find All list with links up, your own schemes switched live. **Looks
      like:** the links' underline in the scheme's link colour at once,
      `no source` and `not looked up` dim (the rig found Monokai's dim very
      low in contrast, #74705d on #282923, and Celeste's underline black: it
      has no link colour). **Tell me** if any of yours reads badly.
- [ ] **Rule 0.7's arms not reached** (the rig cannot: each needs your setup or
      a decision of yours). RW1, our own save's stat across a close and a
      reopen, on FAT32 or exFAT (a volume: a VHD needs admin), an SMB share
      (none is reachable here: the admin share `\\localhost\C$\…` answers
      WinError 53, "network path not found") and a OneDrive folder (your
      account's); RW4, whether an elevated Sublime (UAC) shares `cache_path()`
      with a normal one. On NTFS the dev rig ran RW1 as the control (35dc120,
      2026-12-13, 3/3): after a mark, ctrl+s, close and reopen, the record's
      after-save stat equals the file's stat at the reopen. **Working:** the
      same on each of yours -- the save is not taken for a new build, so Find
      All's source links stay in the link colour, with no stale note. **Tell
      me** which of these you want run, and where (a share path, a volume).

## 14. Fresh-open landings — new, 2026-11-17

Built (design `~/.claude-scratch/pdfpane/fwd-clamp/design.md`, design 3;
`docs/PLAN.md`'s *Fresh-open landings*). A jump into a PDF Sublime has not
laid out yet waits for the layout and lands once; nothing is recorded from
a view that is not a reading of the pages. The headless half is
`landing_probe.py` and `reopen_probe.py`'s Z25′.

No box left: every part is answered or moot (*Answered*).

## 15. Links in side by side and Split View — new, 2026-11-17

Built (design `~/.claude-scratch/pdfpane/links-fix/design.md` §6-7, attack
`links-fix/attack.md`; `docs/PLAN.md`'s *Links in side by side and Split
View*). A press on a link belongs to the one view on screen whose own
geometry holds it: each group's selected sheets and its active view. The
headless half is `native_probe.py` rows 85-91.

No box left: RQ-W was the last, answered on the dev rig 2026-12-12 (*Answered*).


## 16. A PDF of another WSL distribution — new, 2026-11-23

Built (design `~/.claude-scratch/pdfpane/f15/design-min.md` §4; `docs/PLAN.md`'s
*A PDF of another WSL distribution is refused (F15)*). With mutool, Poppler
or synctex in WSL, a `\\wsl.localhost\X\...` PDF of another distribution
than the default is refused before any run names it. The headless half is
test_renderer `TestOtherDistro`, matches_probe M9-M10s and savenet_probe
1501-1505. Every run: his default distribution only -- no second
distribution, no `wsl --set-default`, nothing installed by the job. The
fixture (his answer to Q1, "OK"): `\\wsl.localhost\<default>\tmp\pdfpane-f15\`
with `a.pdf`, a C: copy reached through `\mnt\c`, and for R2s `a.tex` with
its `a.synctex.gz`, made and removed by the job.

- [ ] **Your eye, the short bar lines** (the dev rig's run is answered below): `~/.claude-scratch/pdfpane/wording/rig/
      shots/build-bars-4215.png` beside `master-bars-4215.png` (nine bars each), `build-fa-panel-header.png`, and
      `e10k-headers-4215-build-then-master.png`: readable whole at your width? At 1920 px every line ends between x
      644 and 1446, with Sublime's right-hand items still drawn; master's were cut.

## 17. Forward search's answer on the .tex — new, 2026-11-23

Built (spec `~/.claude-scratch/pdfpane/fwdfail/spec.md` section 12; `docs/PLAN.md`'s *Forward search's answer on the
.tex (F15 rig F5)*). Every forward-search line is also written on the `.tex` the press came from, key
`pdfpane_forward`, for 6 s. The headless half is `forward_line_probe.py`. Every run: the fix pinned with `--repo <the
build's clone> --commit <hash>`, never `--allow-live`; the fixture as in fwd-live (chapter.tex with `%!TEX root`,
cropped.tex, bare.pdf / bare.tex); FwdProbe also logs every view's `pdfpane_forward` at each SNAP and in status.txt;
every press real, from the palette (at most 3 tries). Control: master 903d550 on RF1/RF2, where the `.tex` bar is
empty.

- [ ] **Your eye, on the stills** (`~/.claude-scratch/pdfpane/fwdfail/rig2/stills/`): `allbars-left-core-4215.png`
      beside `allbars-left-core-master.png`, and `bars-RF*.png` -- Sublime draws PdfPane's text BEFORE "Line N, Column
      1": "PdfPane: chapter.tex:5 is on page 2, Line 5, Column 1" at +0.5 / +2 s, only "Line 5, Column 1" at +7 s;
      master never shows PdfPane's text. Also RF6's still (the `.tex` in front, with the line), RF8's ("…, 4 characters
      selected") and RF12's strip (the whole caveat, ending at x ~494 of a 1920 px bar).

## 18. F3 after a reload — new, 2026-11-24

Built (design `~/.claude-scratch/pdfpane/d1b/design.md` round 2 with its spec check's edits; `docs/PLAN.md`'s *F3
after a reload goes on from the old match (D1b)*). After a Reload or a rebuild by copy-over, F3 goes on from the old
match's page. The headless half is test_pdftext `TestTheWalkAfterAReload` (U1-U15) and `reload_find_probe.py`. Every
run: the dev rig, 4215 (D1B-pal also 4213), the build pinned by `--repo <the build's clone> --commit <hash>`;
stale-find's rig-m `sfm_probe.py` (`views`, `park_and_reload`, `copy_over`); fixture short.pdf (63 pages, "Marker",
p.8 twice), `short-fix.pdf` = `merge short.pdf 1-7,9-63`, `short5.pdf` = `merge short.pdf 1-5`, `long.pdf` = short.pdf
1-63 three times (189 pages). Before any run an oracle counts the query per page from an independent text read (mutool
draw -F txt per page, counted outside PdfPane) and confirms each discriminating page below; every expected landing is
computed from it. Every job also on master 84a73af as the red control. **Working** for each: the bar's line after each
F3 and the page the view shows (his eye on the stills); **answers**: the log's cursor and key after each F3.


All six [dev rig] boxes answered 2026-11-24 (*Answered*: 'D1b on the build').

## 19. A page's bands come with its picture — new, 2026-11-24

Built (spec `~/.claude-scratch/pdfpane/c6/design.md` §7; `docs/PLAN.md`'s *A page's bands come with its picture
(C6)*). The placeholder carries only the flash and the pending marks; hits, Find All's preview
band and link and note anchors come with the page's raster, stretched raster or failed sheet. The headless half is
`sheet_probe.py` c6-1..c6-9 and test_wiring c6-8. Every run: the build pinned by hash beside master a743db1 in the same
hour, alternating, 4215 and 4213; rig2's tools and jobs (`~/.claude-scratch/pdfpane/phantoms/rig2/README.txt`), its box
watch, its leftover check and his retry rule; thresholds on a quiet machine (rig2's load caveat), a loaded run reported
with its load.


All five [dev rig] boxes answered 2026-11-24 (*Answered*: 'C6 on the build').
- [ ] **Your eye (R-C6-4's protocol):** open pgfmanual, Find All a common word, wait for the list, then jump far with a
      list row (a page you have not seen). A working run LOOKS like this: the page comes up blank paper, then its text
      and its yellow bands appear together; on master the yellow bands sit on blank paper for a moment first. Hover a
      link only after the text is there. And the find line on a page with more than 500 matches now reads "(at most 500
      of them marked)" (master: "(500 of them marked)").

## 20. A cut or repaired PDF on disk (EOF) — new, 2026-11-25

Built (spec `~/.claude-scratch/pdfpane/eof/design.md` revision 4 + 4b, section 6; `docs/PLAN.md`'s *EOF: one rule for
"a complete PDF on disk"*). A file is complete only when it ENDS with `%%EOF`; a file mutool had to repair, or one
without `%%EOF`, says so on the page line; WRITING's line says which tier it is in; mutool's refusal of a repaired file
is a short line on the bar and its own sentence on the console. The headless half is test_renderer U1-U6, U7 in
test_declined / test_savenet / test_listing, `disk_probe.py` EOF-*, `savenet_probe.py` 9901-9912, 9990, 9991. Every
run: the dev rig, 4215, the build pinned by `--repo <the build's clone> --commit <hash>`; generated PDFs only (the
committed `tests/fixtures/eof/` files, or made by the job), never his. **The line that answers** is each status key's
value in the job's settings read: `pdfpane_disk`, `pdfpane_save` and `pdfpane` (the page line). He says how much of
each line shows on the bar, alone and combined.

The dev rig answered R1's last box, the "no eof" and "unread" save lines and both combinations, on master 00923ed
(2026-12-13, 4215 ×2 + 4213; `~/.claude-scratch/pdfpane/v10/answers.md`; *Answered*). Its "unread" Save As found
two faults in how the refused copy is reported: v10-F1, the bar's line contradicts itself, and v10-F3, a traceback
on the console (PLAN, *Save As of a repaired PDF*: both fixed in 83ba822; the dev rig's rerun passed 3/3 on master
78a2938, 2026-12-13, v34, *Answered*). What is left here is your eye.

- [ ] **R1's lengths, by your eye** (the rig's answer, *Answered*): at a 10-character name every held line and
      both combinations show whole, but a long name cuts the worst combination -- with
      `dissertation-final-v2.pdf` (25 characters) the save line ends "... does not end with %" at the window's edge,
      and Sublime's own Tab Size and syntax cells are pushed off already at 10. The bar crops:
      `~/.claude-scratch/pdfpane/eof/rig/shots/`, the clips `~/.claude-scratch/pdfpane/eof/rig/clips/`; the
      repaired save line's (110, 2 marks 116, and with STOPPED; 2026-12-11) `~/.claude-scratch/pdfpane/vfy2/shots/`.
      The "no eof" and "unread" lines and both combinations on 00923ed (2026-12-13), each whole at `thesis.pdf`:
      `~/.claude-scratch/pdfpane/v10/shots/20261213-125927-r1noeof-4215/bar-*.png` and
      `20261213-130228-r1unread-4215/bar-*.png`. The worst ends at x 1649 of 1920, about 40 characters to spare.
      **Tell me** whether any line should be shorter -- your call.
- [ ] **The refused Save As's line, by your eye** (v10-F1/F3's fix; the dev rig's rerun on 78a2938, its measured
      half *Answered*). The clip's frames from the message to Sublime's "Unable to save" box: `frames-h1/` and
      `frames-h2/` in `~/.claude-scratch/pdfpane/v34/shots/<run>/`, runs `20261213-181436-` and `-182534-r1unread-4215`,
      `-183317-r1unread-4213`; `20261213-181436-r1unread-4215/frames-h1/181530.765.png` is the whole screen with the box
      up and the line on the bar, `bar-181530.765.png` beside it that bar at 2x in two halves; the rig shots' bars,
      `bar-29-h1-box.png` and `bar-62-h2-box.png` in each run's folder there. **Looks like:** after the save line
      ("your 1 mark is not in thesis.pdf yet -- at the last save attempt thesis.pdf could not be read; ") the bar
      reads `PdfPane: could not write the copy thesis-copy.pdf (thesis.pdf changed on disk since this tab read it) --
      nothing was written there, and thesis.pdf was not written`, whole (it ends at x 1419 of 1920, 1431 with 2
      marks); it ends "… and thesis.pdf was not written", not "is unchanged". **Tell me** whether it reads true.

## 21. The page appearance — new, 2026-11-29

Built (spec `~/.claude-scratch/pdfpane/hue/design.md` rev5.1; `docs/PLAN.md`'s *The page appearance*). One setting,
`page_appearance`: original, scheme, readable, invert or auto, for every PDF tab; *PdfPane: Select Page Appearance*
previews at the highlight. The headless half is test_renderer's appearance classes, test_tint_polarity and
`appearance_probe.py`; the dev rig answered L1-L5, L7, L9, L10, R1 and R2 on the prototype (2026-11-28); L11, the held key, passed on
master 115adf5 (2026-12-01: one mutool at a time; PLAN). The dev rig answered the swap and the broken User file (L12)
on master 00923ed (2026-12-13, 4215 ×2 + 4213; `~/.claude-scratch/pdfpane/v10/answers.md`; *Answered*). What is left
for you is your eye.

- [ ] **The swap, by your eye** (the rig's half answered on 00923ed, 2026-12-13, *Answered*: one picture change
      each way, no flat sheet in any frame). The clips, under `~/.claude-scratch/pdfpane/v10/20261213-130502-swap-4215/`:
      `clip-130602.220-130608.520.mp4` (*PdfPane: Select Page Appearance*, Down to Scheme, a rest, Escape) and
      `clip-130634.920-130641.720.mp4` (*UI: Select Color Scheme* with the tab in Scheme, Down from Mariana to
      Monokai, then Escape). The same pair is in `20261213-133525-swap-4215/` and `20261213-140704-swap-4213/`.
      **Looks like:** the white page becomes the tinted page in one step, about a quarter second after Down, and
      Escape goes back in one step. On the picker's Down, Monokai's tinted page comes in one step about 1.8 s after
      the key, with no blank before it (N1, PLAN *The page appearance*). **Tell me** if you see a flat sheet, or if
      that wait bothers you.
- [ ] **The five looks, and readable's picks.** *Look at* `~/.claude-scratch/pdfpane/hue/compare6/five-Mariana.png`,
      `five-Monokai.png` and `five-Breakers.png` (the coloured pages, verify p16 and the dark slide, one column per
      value), and `whites-Mariana.png`, `whites-Monokai.png`, `whites-Breakers.png` (the white pages without text, and
      pictures p15 and p16). **Working:** readable is never harder to read than scheme, and a page it moves reads
      better where it went.
- [ ] **Holding `i`, by feel** (L11, the held key, passed on master 115adf5, 2026-12-01). Hold `i` in a PDF tab for
      two seconds. **Looks like:** the screen keeps the first press's look until the queue drains, 2-3 s at ~32
      keys/s. **Tell me** whether that is acceptable.

## 22. Keep the old pages across a recompile — new, 2026-12-01

PLAN, *Keep the old pages across a recompile*. The dev rig answered KP-LIVE (2026-12-08,
*Answered*); what is left is your eye.

- [ ] **Your eye, on a recompile of your own LaTeX** (latexmk, a change that moves
      text). **Looks like:** the page you read stays up, then changes to the new build;
      a right-click on it before that shows only *Redrawing … page N* (or *Waiting …
      page N: the PDF on disk is not complete* while latexmk's next pass writes); a forward
      search after the build flashes once the new page is there.

## 23. The tool map's information boxes — new, 2026-12-05

PLAN, *The tool map's texts* (step 5). The headless half is the harness's stand-in box; box a1's behaviour ran on
the dev rig (RG5, 2026-12-08, *Answered*).

- [ ] **Your eye, box a1's look** (H12; its behaviour answered on the dev rig, *Answered*): a PDF inside NixOS
      (no mutool there) with the Windows mutool set opens, then one box, title "Sublime Text", a single OK, the a1
      text. **Tell me** how its title, the OK's label and the text's width read (B4's open question). The rig's
      run: 20261208-035637-rg5 (`~/.claude-scratch/pdfpane/vfy-rig/answers.md`, RG5).
- [ ] **Your eye, box b** (the rig cannot: it needs a Poppler for Windows, which this machine does not have;
      installing one is yours): a Windows PDF with only a Poppler for Windows found (mutool renamed away). **Looks
      like:** view only, one box with the b text, after a restart none.
- [ ] **(macOS) (Linux) The README's commands** (OPEN-RD): each row of *Installing mutool* against that system's own docs (the
      winget id `ArtifexSoftware.mutool` is confirmed: `winget list`, 2026-12-04).

## 24. The tool map's palette and reopen — new, 2026-12-06

PLAN, *The tool map's palette and reopen* (step 6). Headless only: no file dialog was ever opened by an agent (rows
stub `open_dialog`), and the reopen's windows are the harness's. The rig arms RP1-RP5 ran on the dev rig
(2026-12-08, *Answered*). H1 to H11 go through Sublime's file dialog, which the rig never opens, so they are yours;
what comes after a pick (the setting written, the box, a non-mutool refused) is also reachable through the typed-path
route, *Enter the path of mutool…*, which RP1 drove as its input panel's `done()` would.

- [ ] **H1, Browse… for a Windows PDF** (a file dialog): rename the Windows mutool away (or set `mutool_path` to a missing file),
      open a `C:\` PDF, run **PdfPane: Choose the tools…**, pick *Browse for mutool for Windows PDFs…*. **Looks
      like:** Sublime's file dialog in `C:\Program Files` (or the set path's own folder), listing folders and
      `.exe` files only.
- [ ] **H2** (a file dialog): pick a working `mutool.exe`. **Looks like:** the bar says "checking …", then "mutool for Windows PDFs
      is set to …"; your User `PdfPane.sublime-settings` has `"mutool_path": "<that path>"` with your comments
      intact; a box asks "Reopen a.pdf with it now?" for each open tab it changes.
- [ ] **H3, Browse… for a PDF inside WSL** (a file dialog): a PDF in a distribution without mutool on its PATH. **Looks like:** the
      dialog opens at `\\wsl.localhost\<name>\usr\bin`, Linux files shown without an extension.
- [ ] **H4** (a file dialog): pick a real mutool there (`/usr/local/bin`). **Looks like:** `"wsl_mutool_paths": {"<name>":
      "/usr/local/bin/mutool"}` (a `/` path, not the UNC); the box after the lookup.
- [ ] **H5, a symlinked mutool** (a file dialog; NixOS has no mutool today -- RG1, 2026-12-05 -- so install one
      there first), NixOS's `\\wsl.localhost\NixOS\run\current-system\sw\bin\mutool`: either the pick works and
      writes `/run/current-system/sw/bin/mutool`, or the dialog will not show or pick the link. Say which: it decides
      whether NixOS users need the typed path.
- [ ] **H6** (a file dialog): in the dialog's name box, type or paste `\\wsl.localhost\<name>\usr\bin\mutool`, Enter. **Looks
      like:** the same as a pick.
- [ ] **H9** (a file dialog): while the dialog is up, try to type in another tab or switch tabs. Say what Sublime allows (whether
      the dialog needs the Call 21 hold too).
- [ ] **H10** (a file dialog): pick a file that is not mutool (`notepad.exe`). **Looks like:** the bar says "… is not a working
      mutool: …", the dialog comes again, nothing is written.
- [ ] **H11** (a file dialog): a stopped NixOS distribution, Browse… into it. Say how long the dialog takes to list it and whether
      Sublime stays responsive.
- [ ] **The pick box's look** (its buttons' words answered on the dev rig, *Answered*): its title, and how
      "Reopen 4 tabs | Abbrechen" and "Reopen n.pdf (closes the second view of n.pdf) | Abbrechen" read to you.
- [ ] **UP1, your check** (the rig cannot: your own install; the PATH half is answered, *Answered*): does
      `winget upgrade ArtifexSoftware.mutool` remove the versioned folder, and does a restarted Sublime find the new
      mutool (started from the Start menu, not from a shell opened before the upgrade)?

## 25. Undo's keys and Discard's line — new, 2026-12-07, its lines the better undo's (2026-12-08)

PLAN, *Undo, the quick three*, and *The better undo*. No harness models Sublime's key dispatch; the dev rig pressed
real keys in its Sublime with the shipped keymaps and answered both of its boxes on 571d9d1 (2026-12-12,
`~/.claude-scratch/pdfpane/vhI/answers.md`; *Answered*). Nothing is left for you here.

## 26. Show this line in main.pdf — new, 2026-12-07

PLAN, *Show this line in main.pdf* (design `~/.claude-scratch/pdfpane/openinpdf/design.md`, rev 3). The dev rig ran
the build (`~/.claude-scratch/pdfpane/openinpdf/rig2.md`); its answers are in *Answered*, and so is your eye on its
four RQ10 clips (2026-12-08). The dev rig answered its last three boxes here -- RQ10's palette route, the name, and
sideways to the band -- on master 35dc120 (2026-12-13, 4215 ×2 + 4213, each done on the first try;
`~/.claude-scratch/pdfpane/v13/answers.md`; *Answered*; its shots, menu crops and frames in `v13/shots/`:
`20261213-111117-pal26-4215/`, `-111409-name26-4215/`, `-111542-side26-4215/`). What is left is RQ16, on other
platforms. A .tex with `main.pdf` and `main.synctex.gz` beside it (pdflatex -synctex=1).

- [ ] **(Linux) (macOS) RQ16, the other-platform phase (before 1.0)**: on Linux (GTK) and macOS, a PDF named `a&b_c.pdf`: does the
      row show `&` and `_` literally (they do on Windows, 4215 + 4213)?

## 27. Finding the PDF of a .tex — new, 2026-12-08

PLAN, *Finding the PDF of a .tex* (design `~/.claude-scratch/pdfpane/findpdf/design.md`, rev 3.1). The dev rig
answered all eleven of its boxes on master 35dc120 (2026-12-13, 4215 ×2 + 4213, 33 runs, each done on the first try;
`~/.claude-scratch/pdfpane/v27/answers.md`; *Answered*) on a project of its own: a folder with `.git`, `main.tex`
(`\documentclass{report}`, `\include{chapters/ch1}`) and `chapters/ch1.tex`, built with `latexmk -pdf -synctex=1
-outdir=build main.tex` -- so there is no PDF beside `ch1.tex` and nothing names one -- plus a second build
`out/draft.pdf`, a `figure.pdf` with no SyncTeX and another document's `build/notes.pdf`; the wait ran on a copy
inside WSL with an 840-page build. It found one fault, F-A: a second right click on the same spot with no edit in
between starts no look, and its list can be the old one (PLAN, *Finding the PDF of a .tex*: fixed in 074875e; the
dev rig's rerun passed 3/3 on master 78a2938, 2026-12-13, v34, *Answered*).
Left for you: your eye on its shots, below (all under `~/.claude-scratch/pdfpane/v27/shots/`, one folder per run;
the second 4215 run and the 4213 run have the same files under their own stamps; *F-A's fix, by your eye* names its
own, under `v34/shots/`), and the two boxes the rig cannot run.

- [ ] **The menu rows, by your eye**: the clip's picture at each menu read, `menu-*.png` in
      `one-4215-094453/` ("Show this line in ../build/main.pdf"), `list-4215-094604/` and `early-4215-095610/`
      ("Show this line in a PDF…"), `grey-4215-095020/` (G1-G3, the three greyed rows) and `rename-4215-094720/`,
      `renamepick-4215-094855/` (the rows after the rename). **Working:** our row is the first row of Sublime's
      menu, above "Show Unsaved Changes…", white when enabled, in the dim grey of Sublime's own disabled rows
      otherwise, the "…" one glyph. **Tell me** whether each row reads well where it stands.
- [ ] **The lists, by your eye, and the palette's cut line**: the rig's shots cropped to the panel, `panel-*.png` in
      `list-4215-094604/` (`panel-28-L1-list.png`, the list of a PDF…), `renamepick-4215-094855/`
      (`panel-54-P2.png`, `panel-71-P3-list.png`: "chosen before -- …"; the reason placeholder in these shots is
      gone since, your decision, *Answered*) and
      `palette-4215-095139/` (`panel-36-C1-list.png`, `panel-65-C2-list.png` with the Forget row,
      `panel-87-C3-forget-list.png`, the one-row Forget list under the project's line). **Working:** each row shows
      the relative name, under it the whole path in small grey (and "chosen before …" as a second line), the reason
      in italics at the right; Browse is last. **The project's line is cut at the panel's width** (4215 and 4213
      alike): "pdf_pane_pdf in proj.sublime-project decides the PDF of ch1.tex -- change it there" shows as
      "… -- change it t". Your decision on the menu list's placeholder does not reach it: it is `_source_line`, the
      palette's Forget-list placeholder, so this box stays open for it (the coordinator's call, yours to overrule).
      **Tell me** what you saw, and whether that line's wording stays.
- [ ] **The wait line, by your eye**: the status bar from the key −20 ms to +400 ms in
      `bar-20261213-095444-wait-4215/` and `bar-20261213-102335-wait-4213/` (a press during the look), and
      `bar-20261213-095821-restart2-4215/` (a press after a restart). **Working:** "PdfPane: looking for the PDF of
      ch1.tex…, Line 1, Column 1" for about 160 ms (the first picture may catch it half painted; after a restart
      it stood 14-24 ms, one picture), then "PdfPane: looking for a PDF renderer for Ubuntu-24.04's PDFs…".
      **Tell me** whether the line is readable or only a flicker that should not be there.
- [ ] **F-A's fix, by your eye** (the dev rig's rerun on 78a2938, its measured half *Answered*). The clip's picture at
      each menu read, `menu-N1…N5-*.png` in `~/.claude-scratch/pdfpane/v34/shots/rename-4215-181728/` (N3's:
      `menu-N3-same-spot-181820.170.png`), `rename-4215-182030/`, `rename-4213-182814/` and the three `renamelist-*`
      folders beside them; N2's list, `panel-42-N2-list.png` in `renamelist-4215-181905/`, `renamelist-4215-182208/`
      and `renamelist-4213-182954/`; N6's palette list, `panel-99-N6-list.png` in each `rename-*` folder. **Looks
      like:** our row is the first menu row, above the greyed "Show Unsaved Changes…"; at N2 it reads "Show this line
      in a PDF…", at N3 "Show this line in ../build/thesis.pdf". Each list shows the relative name with the whole path
      in small grey under it, the reason in italics on the right, and ../build/thesis.pdf highlighted first;
      ../build/main.pdf reads "built from main.tex, which is gone". **Tell me** whether N3's row and the lists read
      well.
- [ ] **RQ-F3** (the rig cannot: a file dialog): `open_dialog`'s "All files" choice and its return type (str or
      list), and RQ-F2 after the dialog: is the .tex the active view at `set_timeout(0)`? Default built: both
      handled; a non-.pdf is refused with "PdfPane: x is not a PDF -- choose a .pdf" and the dialog opens again.
      (RQ-F2 after a pick in the list: yes, on the rig; *Answered*.)
- [ ] **RQ-F4, coming back from a terminal** (the rig cannot: another program in front): does `on_activated` fire
      for the .tex when you come back to Sublime from a terminal? Default built: the opening's main-file stat (F6)
      catches a rename made in a terminal. (At a start it does fire, on the rig; *Answered*.)
- RQ-F6 (a Windows synctex's Input spelling and matching) and RQ-F8 (a look's read during a Windows TeX's sidecar
  replace) go with the Windows-TeX question, N2 (section 26).

## 28. The better undo: the bubble and the reveal — new, 2026-12-08

PLAN, *The better undo* (design `~/.claude-scratch/pdfpane/undo/design.md` rev 4). The rows carry the file half.
The rig's ASSUMED answers, RQ1, RQ2, RQ4 and RQ8, are answered on the dev rig (2026-12-11, *Answered*; PLAN's
*Measured on the dev rig*), and the last two boxes here came from those runs. The dev rig answered the bubble, D6,
the dot and RQ7 on 571d9d1 (2026-12-12, `~/.claude-scratch/pdfpane/vhI/answers.md`; *Answered*); the eye boxes name
their clips, under `PdfPane-DevRig/runs/` (4215 #1, every picture as taken).

- [ ] **Your eye, the bubble**: `20261212-153238-bub/` (Mariana) -- `clip-153350.100-153353.000.mp4` (ctrl+z: the
      long note's earlier text, four lines, the last ending "…", in a box LEFT of the note -- the notes sit at the
      right margin, so the right side was never shown -- and the note's flash); `clip-153408.000-153416.000.mp4` (still
      there after 20 s; ctrl+z: the short note's one-line box; two ctrl+y); `clip-153426.300-153433.000.mp4` (it stays
      through a click on the paper and one on the strip left of it: such a click runs nothing, *Left click
      everywhere: 2.0*); `clip-153437.200-153441.500.mp4` (zoom 0.6: a click right of the paper ends it);
      `clip-153446.500-153451.000.mp4` (the wheel ends it); `clip-153451.100-153458.000.mp4` (at the top, ctrl+y: the
      view goes to p. 16 and the box is there when it arrives); `clip-153517.100-153521.000.mp4` (the page inverted);
      `clip-153532.000-153536.000.mp4` (Split View: the box in both views). `20261212-152714-bubv/` --
      `clip-152824.900-152834.000.mp4` (Breakers, a light scheme: the long, then the short note's box) and
      `clip-152902.100-152909.500.mp4` (a page 17 px high: no box, the bar line only). **Tell me** whether the box,
      with the scheme's background and a faint border, reads as the note's earlier text on the dark and the light
      scheme, inverted, and in both views of the clone.
- [ ] **Your eye, D6's flashes**: `20261212-154550-d6/clip-154645.300-154656.000.mp4` (at the top, ctrl+z: p. 55
      arrives with its flash already on; again with ctrl+y) and `clip-154716.500-154727.000.mp4` (a refused ctrl+z:
      p. 16 arrives and the refusing note flashes). The rig's first new picture after the key already showed the page
      with the flash (86 ms after the key). **Tell me** whether the landing and the flash read as one step.
- [ ] **Your eye, RQ7**: `20261212-154746-rq7/clip-154910.800-154942.000.mp4` (on 571d9d1) -- the recompile copied
      over k.pdf, *PdfPane: Reload*, p. 2's pending highlight still drawn, p. 64's gone with its page; then ctrl+z
      four times: p. 64's taken back on the bar only, p. 2's with its flash, and the removal the recompile took refused,
      the view going to p. 16 with a flash (a refused step reveals and flashes, as every step does: D6, B8). Its bar
      line there is 571d9d1's, since corrected (*Answered*). **Tell me** whether the marks that stay read as yours,
      unchanged.
- [ ] **The save line after an undo past the save point, by your eye** (RQ4's run): a highlight, ctrl+s, ctrl+z
      (*took back the highlight -- removed from r.pdf on the next save -- ctrl+y to redo*), a new highlight, ctrl+s.
      **Looks like:** the bar says *PdfPane: wrote 1 mark, removed 1 into r.pdf*, the tab clean; a save that only
      removes says *removed 1 mark from r.pdf*. The runs: `~/.claude-scratch/pdfpane/vfy1/runs/*-rq14-*`. **Tell
      me** whether that wording reads right.
- [ ] **Edit's caption after a restart's ctrl+y, by your eye** (RQ1's run): `hot_exit` off and open files remembered;
      a highlight, ctrl+s, ctrl+z, ctrl+s, restart Sublime, ctrl+y (it redoes: *put back the highlight -- put back
      into r.pdf on the next save -- ctrl+z to undo*), then open *Edit*. **Looks like:** its rows read *Undo Pdf Pane
      Redo Mark* and *Repeat Pdf Pane Redo Mark*; everywhere else measured (every state in a session, and after a
      restart before any ctrl+y) *Undo Pdf Pane Replace* and *Repeat Pdf Pane Replace*. The runs:
      `~/.claude-scratch/pdfpane/vfy1/runs/*-rq28-restart-*`. **Tell me** whether that caption bothers you.

## 29. Save As of a repaired PDF writes a whole new file — new, 2026-12-08

PLAN, *Save As of a repaired PDF writes a whole new file* (design `~/.claude-scratch/pdfpane/save-net/repaired-saveas.md`
rev 2.1). The headless half is savenet_probe 9901/9902, 90029 and 99202-99251, test_savenet and test_wiring. Use a
generated repaired PDF (the committed `tests/fixtures/eof/pdfunite-verify+note.pdf` or `verify+note-nines.pdf`,
copied), never one of yours.

The dev rig answered its two boxes here, the whole Save As in the editor and B4 (a rename follows at once), on
master 00923ed (2026-12-13, 4215 ×2 + 4213; `~/.claude-scratch/pdfpane/v10/answers.md`; *Answered*). The whole Save
As raised no box. A refused dialog-free Save As does raise Sublime's *Unable to save* box (v10-F2, PLAN: no fix);
whether a real Save As dialog does is §10b's typed Save As box, yours.

- [ ] **L1's last words differ by side** (the rig's *The hold, measured*, *Answered*): a Save As of a repaired PDF
      to a new name ends L1 with *and x.pdf is unchanged* on a C: tab (6/6), but with *and x.pdf was not written* on a
      `\\wsl.localhost` tab (9/9): there the target's identity is not proven "different", so the line keeps to what
      the pre's bytes proved. The lines: `~/.claude-scratch/pdfpane/vfy3/runs/*-hold-c-*/console.txt` beside
      `*-hold-w-*/console.txt`. **Tell me** whether the WSL sentence is acceptable for a plain Save As to a new name.
- [ ] **The slow write's hold, by your eye** (optional; *L1s paints?*, *Answered*): a Save As of a repaired 200 MiB
      file on a WSL tab with the slow write, the clips of the rig's runs `20261211-075038-l1s`, `-083931-l1s` and
      `-084348-l1s` (`clip-*.mp4`, `record.mkv`). **Looks like:** nothing on screen changes for 16-19 s -- the bar
      keeps the page line and *writing y.pdf whole across WSL's file share* never shows -- then L1. **Tell me**
      whether that still screen bothers you.

## 30. Precise jumps — new, 2026-12-09

PLAN, *Precise jumps*. The headless half is tests/test_jumps.py and tools/harness/jumps_probe.py. The dev rig
answered all ten of its boxes on 571d9d1 (2026-12-12, `~/.claude-scratch/pdfpane/vhJ/answers.md`; *Answered*) with
`tests/fixtures/outline.pdf`, the files `tests/fixtures/dest_cases.py` writes, and two documents of its own that are
NOT in the repo: `~/.claude-scratch/pdfpane/vhJ/fx/src/hr.tex` (a hyperref document with a table of contents, a
`\ref` to a figure and to an equation) and `fx/src/book.tex` (a book with parts), built by `fx/build.sh`
(pdflatex ×3). One eye box is left, yours.

- [ ] **The landings, by your eye**: the rig's shot of each landing, under `~/.claude-scratch/pdfpane/vhJ/runs/`
      `20261212-161941-land-4215/` (the same in `-165216-land-4215` and `-170737-land-4213`):
      `34-A-outline-alpha-one.png` (outline.pdf's *Alpha One*: its line 8 pt under the view's top),
      `55-B-toc-results.png` (hr.pdf's TOC link), `68-C-ref-figure.png` (a `\ref` to a figure) and
      `81-D-ref-equation.png` (a `\ref` to an equation) -- each link's target a third down, the line above it whole.
      **Tell me** whether each feels as chosen.

## 31. Pages at 125 and 150 % — new, 2026-12-10

PLAN, *Pages drawn at the display's pixels*. The headless half is tools/harness/dpi_probe.py, test_layout and
test_renderer; the dev rig's real-scale rows are the agents'. Use `tests/fixtures/verify.pdf` (copied). Measured on
your display (PLAN): pp. 1-2 exact at 125 % and 150 % at full width, and a live switch from 125 % to 100 % (X-DPI-LIVE).

- [ ] **A narrower window and a live switch to 150 %, measured** (the rig cannot alone: it never changes your
      display, so this needs you to set Windows to 125 %, and then to 150 % during the run; the dev rig's v10 round,
      2026-12-13, found your display at 100 % and did not run it; unmeasured so far). verify.pdf at fit width,
      page_gap 22, pages 1 to 7;
      then the window a few centimetres narrower; then you switch Windows to 150 % with the tab open. **Working:**
      at each width and after the switch every page in sight is pixel for pixel its PNG (the rows125 reads: the paper
      box's px against the raster's, the high-frequency ratio 1.000), and the switch refits once, at the same place.
- [ ] **Your eye, at two widths, and a scale change while Sublime runs**: Windows at 125 %, page_gap at its default
      22, verify.pdf at fit width, pages 1 to 7 one after the other; then make the window a little narrower (a few
      centimetres) and look again; then, with the tab open, Settings ▸
      Display ▸ Scale to 150 % (or the window dragged to a monitor of another scale, if you have one). **Looks like:**
      the text as crisp as a native PDF viewer's at both widths and both scales, no softer down than across, and a
      find hit's highlight sitting on its word at the foot of a page as at its top; after the scale change the pages
      are soft for a moment and then crisp again, once, at the same place. **Tell me** if any page stays soft at
      either width, or if the pages never re-render after the change.

## 32. macOS and Linux: the tool map's box b, no renderer, the keys, the palette — new, 2026-12-12

PLAN, *Cross-platform fixes, part 1*. Headless: test_keys, test_renderer `TestUnstartable`, `TestOffWindowsTexts`
and `TestNativeSearch`, notice_probe T49′ and T38-nowait, tool_trouble_probe tt1-tt3 and XP-V6a, reopen_tool_probe
XP-V1 and XP-T1, native_probe rows 128 and 129 (v32-F1). What only a real Mac or Linux can show is below, one box
per system; the two Windows rows, G6 and G1w, were the dev rig's (both answered 2026-12-13, *Answered*; their looks
are yours: *G6's panel, by your eye* and *G1w's box, by your eye*).

Part 2's steps (a) and (b) (PLAN, *Cross-platform fixes, part 2*) add L8, F1, F3, W1 and W2 below. Headless:
test_renderer `TestNativeFailed`, `TestTheRemedies`, `TestTheWindowsWalk`, `TestTheCandidateFolders` and
`TestNoShellAsked`, test_killable `TestTheShellGuard`, tool_trouble_probe tt6/tt7 (the kill rows), F-pick and
F-note, matches_probe PZ-kill, PZ-win and F-broken-refusal. Every "clipped?" box of this section (G2, G5, G6)
also runs once with part 2's longest phrase: a mutool whose shared library is gone ("PdfPane could not use mutool
(it exited with code 127: mutool: error while loading shared libraries: …)") or one whose `#!` interpreter is
missing (N2's hint, "…; the file is there, but its #! interpreter or loader may be missing, or its #! line may
end in a carriage return"). Part 2's last step adds LX3, FQ2, [dev rig] FQ-sp and [dev rig] K0 (the premise of §K),
and rewrites G1 (macOS) (d). Headless: test_renderer LA-none and LA-synctex-none, findpdf_probe FP-esc. G4 is
rewritten for §K. Headless: test_wiring KB-mac and KP-host, savenet_probe NB-mac. The dev rig answered K0 on master
99878af (2026-12-14, 4215 ×2 + 4213, v38; `~/.claude-scratch/pdfpane/v38/answers.md`; *Answered*): GREEN, and §K is
built (PLAN *Cross-platform fixes, part 2*). The dev rig ran FQ-sp on master 99878af (2026-12-14, 4215 ×2 + 4213, v38;
`~/.claude-scratch/pdfpane/v38/answers.md`; *Answered*): a run of spaces or a tab collapses to one space. Your
decision, "Fix: non-breaking spaces (Recommended)", is built: a run of spaces is written as U+00A0 characters; a tab
as one, and a single space kept plain, are the coordinator's call (PLAN *Cross-platform fixes, part 2*, *§Q's
spaces*; headless: findpdf_probe FP-sp). The rerun on the fix (master fbeaaf2, 2026-12-14, 4215 ×2 + 4213, v39;
*Answered*) works.

Step (e) (F.10) adds [dev rig] F10. Headless: test_renderer F-nt rows and U-walk-dir, tool_trouble_probe F-pick-nt
and tt-nt, matches_probe PZ-nt. The dev rig answered F10 on master 48d6f7e (2026-12-13/14, 4215 ×4 + 4213 ×2, v36;
`~/.claude-scratch/pdfpane/v36/answers.md`; *Answered*): PASS, all four arms 6/6; its look is yours, *F10's box, by
your eye* (PLAN *Cross-platform fixes, part 2*, *On the dev rig (v36)*).

The Windows-status wording (PLAN *The Windows-status wording*, branch `winstatus`) added *A missing DLL in a Command
Prompt*, which checked README's new sentence; the dev rig answered it on 2026-12-15 (*Answered*). Headless: test_renderer WS-a and WS-b.

The dev rig answered W1 and W2 on master 7874807 (2026-12-13, 4215 ×2 + 4213, v32;
`~/.claude-scratch/pdfpane/v32/answers.md`; *Answered*). W1's directory arm differs from `spawn_sees` (v32-W1E, PLAN
*Cross-platform fixes, part 2*: class 3, declared X-WALK-DIR). G6 found that the no-renderer panel never shows (v32-F1, PLAN *Cross-platform
fixes, part 1*: fixed, PLAN *The no-renderer quick panel shows*); the same code runs on macOS and Linux, so G2
showed no panel either before the fix. The dev rig's rerun on the fix passed 3/3, with a hookless control, on master
523a927 (2026-12-13, 4215 ×2 + 4213, v35; `~/.claude-scratch/pdfpane/v35/answers.md`; *Answered*).
The dev rig answered G1w on master 4f8386b (2026-12-13, 4215 ×2 + 4213, v33; `~/.claude-scratch/pdfpane/v33/answers.md`;
*Answered*): PASS 3/3, the restart 3/3; in the rig's German UI the WinError text is "PermissionError: [WinError 5]
Zugriff verweigert" (PLAN *Cross-platform fixes, part 1*, *On the dev rig (v33)*).

- [ ] **(macOS) G1, box b** (V5, D0). Setup: Poppler only (`brew install poppler`), no mutool, a fresh session.
      **Works:** (a) the first PDF: box b as soon as its page shows, naming the searched folders; the bar `a.pdf: view
      only (Poppler) -- no mutool found`. (b) A second PDF: no box; quit and reopen Sublime: no box. (c) `brew upgrade
      poppler`, then quit and reopen: no box (skip if brew says it is up to date). (d) `sudo mkdir -p /usr/local/bin &&
      sudo touch /usr/local/bin/mutool` (mode 644, not executable; on Apple silicon /usr/local/bin may not exist yet),
      then quit and reopen: box b says "PdfPane could not start mutool (PermissionError: [Errno 13] Permission denied:
      'mutool')" if /usr/local/bin is on the PATH Sublime started with (Sublime's own read of your login shell usually
      puts it there), else "…: '/usr/local/bin/mutool')", and "Fix what keeps mutool from starting, then restart
      Sublime."; the bar "a.pdf: view only (Poppler) -- mutool could not be started"; quit and reopen once more: no
      box (noted); send also the console's `import os; os.environ["PATH"]`; then `sudo rm /usr/local/bin/mutool`. (e)
      `brew install mupdf-tools`, then quit and reopen: PDFs open in full, no box. **Send:** the box text, and
      `notices.json` from the `PdfPane` folder inside the folder `sublime.cache_path()` prints in the console.
- [ ] **(Linux) G1, box b** (V5, D0). Setup: Poppler only (`sudo apt install poppler-utils`), no mutool, a fresh
      session. **Works:** (a) the first PDF: box b as soon as its page shows, naming the searched folders
      (/usr/local/bin, /usr/bin, /bin, /home/linuxbrew/.linuxbrew/bin or ~/.local/bin); the bar
      `a.pdf: view only (Poppler) -- no mutool found`. (b) A second PDF: no box; quit and reopen Sublime: no box.
      (d) `sudo mkdir -p /usr/local/bin && sudo touch /usr/local/bin/mutool` (mode 644, not executable), then quit and
      reopen: box b says "PdfPane could not start mutool (PermissionError: [Errno 13] Permission denied: 'mutool')"
      (/usr/local/bin is on the PATH, so the bare-name probe fails first) and "Fix what keeps mutool from starting,
      then restart Sublime."; the bar "a.pdf: view only (Poppler) -- mutool could not be started"; quit and reopen
      once more: no box (noted); then `sudo rm /usr/local/bin/mutool`. (e) `sudo apt install mupdf-tools`, then quit
      and reopen: PDFs open in full, no box. **Send:** the box text, and `notices.json` from the `PdfPane` folder
      inside the folder `sublime.cache_path()` prints in the console.
- [ ] **(macOS) G2, no renderer and Choose the tools… from the declined PDF** (V6, T1). Setup: mutool installed; set
      `"backend": "mupdf"` and `"mutool_path": "/nope/mutool"`, then quit and reopen Sublime, so it is a fresh
      session (the panel shows once per session). **Works:** opening a PDF shows the quick panel; its row 0 reads
      exactly "Keep opening PDFs in PdfPane", "mutool_path is set to '/nope/mutool', which does not run as mutool.",
      "Fix or clear mutool_path (PdfPane: Choose the tools…). Then open the PDF with PdfPane: Open PDF." (with
      "backend": "mupdf" only mutool is looked for, so no Poppler phrase). The status line reads "PdfPane: no PDF
      renderer for a.pdf -- see the console (ctrl+`)". The console ends with exactly this (discovery's own line about
      `mutool_path`, printed when PdfPane looked, comes earlier):

      ```
      PdfPane: no PDF renderer found.
      "backend" is "mupdf", so PdfPane looked for mutool only.
      mutool_path is set to '/nope/mutool', which does not run as mutool.
      Fix or clear mutool_path (PdfPane: Choose the tools…).
      Then open the PDF with PdfPane: Open PDF.
      PdfPane looks again when "backend", "mutool_path" or "pdftoppm_path" changes, or at a restart of Sublime.

      To stop PdfPane taking over .pdf tabs, run 'PdfPane: Disable auto-open' from the command palette.
      ```

      Escape. With that PDF in front, run PdfPane: Choose the tools…: its rows show, including "Clear mutool_path
      (/nope/mutool) -- search the PATH Sublime started with, then …"; choose it. Run PdfPane: Open PDF: the PDF opens
      in PdfPane. Afterwards set `"backend"` back to `"auto"`. **Send:** a picture of the panel (clipped?).
- [ ] **(Linux) G2, no renderer and Choose the tools… from the declined PDF** (V6, T1): the same setup, steps and
      texts as the macOS box above, on Linux. **Send:** a picture of the panel (clipped?).
- [ ] **(macOS) G3, keys** (V4). Each line that names a key shows the super+ form, and the named key does what the
      line says: highlight a word: "-- super+s to keep it"; remove a mark: "-- super+s to do it, super+z to keep it";
      Discard: "super+z brings back", then super+z: "-- super+y to discard them again"; a note: "note added --
      super+s to keep it". The find prompt's caption needs the fallback prompt, which every PDF tab uses while Vintage
      is on: remove "Vintage" from `ignored_packages` (Preferences: Settings), open a PDF tab and press super+f.
      **Works:** the caption reads "Find in PDF  (super+alt+r/c/w):", and super+alt+r turns it into "Find in PDF
      [regex]  (super+alt+r/c/w):". Put "Vintage" back afterwards.
- [ ] **(macOS) G4, the note's shift+enter** (part 2 §K; rows KB-mac, KP-host, NB-mac). PdfPane's OSX keymap binds
      shift+enter to a line break while its note panel is open. (a) Right-click a page, Add a note, and type `a`,
      shift+enter, `b`, Enter. **Works:** the caption read "Note (shift+enter for a line break):", and the note's
      hover shows two lines, a and b. (b) Press super+g (Go to page), type `2`, then shift+enter. **Works:** the
      field never shows a second line. Send what happened; that is Sublime's own handling, and it may go to page 2.
      (b′) Add a note, type `a`, Escape; then super+g, `2`, shift+enter. **Works:** no second line in the Go to page
      field. (b″) Add a note, click the page once, super+g, wait 1 s, `2`, shift+enter. **Works:** no second line in
      the Go to page field. (c) With "Vintage" removed from `ignored_packages` (as G3): search a word that occurs at
      least three times (super+f, the word, Enter, Enter), then press Escape; right-click, Add a note, click the page
      once, then press super+f. The find prompt opens in the note panel's place (say whether the note panel closed at
      the click); press shift+enter. **Works:** the search steps back one match, and the prompt stays one line. (c′)
      Still with Vintage on: super+f (the find prompt opens), then right-click the page, Add a note (the note panel
      takes the prompt's place); type `a`, shift+enter, `b`, Enter. **Works:** the note reads a / b. If the typing
      went to the PDF tab instead (nothing appears in the note panel), say so: that is B4, fixed since (the prompt's
      late cancel hands no focus back under an input panel; PLAN *Cross-platform fixes, part 2*, *B4, the find
      prompt's late focus*), so it is a finding. Put "Vintage" back afterwards.
- [ ] **(macOS) G5, PdfPane: Choose the tools…** (V1, V2) on a PdfPane tab. **Works:** the Clear row (with
      `mutool_path` set) and its line after Clear read "-- search the PATH Sublime started with, then /opt/homebrew/bin,
      /usr/local/bin, /opt/local/bin and /usr/bin" (send a picture: clipped?); a typed path not starting with / is
      refused with its line; a wrong `mutool_path`'s console line names the palette; Reopen with the tool now set
      switches the tab.
- [ ] **(Linux) G5, PdfPane: Choose the tools…** (V1, V2) on a PdfPane tab. **Works:** the Clear row and its line
      after Clear read "-- search the PATH Sublime started with, then /usr/local/bin, /usr/bin, /bin,
      /home/linuxbrew/.linuxbrew/bin and ~/.local/bin" (send a picture: clipped?); a typed path not starting with / is
      refused with its line; a wrong `mutool_path`'s console line names the palette; Reopen with the tool now set
      switches the tab.
- [ ] **(Linux) L8, the candidate folders, and what is not read** (part 2, L.2b; texts: L-lx-none, CD-lb). Start
      Sublime from the desktop's application menu, never with `subl` in a terminal. (a) Poppler installed (`sudo apt
      install poppler-utils`); no mutool on the system; a mutool copy in `~/pdfpane-l8/bin`; `export
      PATH="$HOME/pdfpane-l8/bin:$PATH"` in `~/.bashrc` (or `~/.zshrc`); start Sublime from the menu. **Works:** box b
      says "No mutool on the PATH Sublime started with or in /usr/local/bin, /usr/bin, /bin,
      /home/linuxbrew/.linuxbrew/bin or ~/.local/bin." (b) Move the copy to `~/.local/bin/mutool`, quit and reopen.
      **Works:** PDFs open in full, with no box; Status's argv prefix names `~/.local/bin/mutool` as a full path. (c)
      With Homebrew on Linux installed and `brew install mupdf` done, quit and reopen. **Works:** PDFs open in full,
      with no box; Status's argv prefix names `/home/linuxbrew/.linuxbrew/bin/mutool`. **Send:** Sublime's
      `os.environ["PATH"]` from the console (it shows whether the session sourced `~/.profile`). Afterwards undo each
      step.
- [ ] **(Linux) F1, a wrapper with a missing interpreter** (part 2, F; texts: F-x). Setup: `printf '#!/usr/bin/env
      nonexistent-xyz\n' | sudo tee /usr/local/bin/mutool >/dev/null && sudo chmod 755 /usr/local/bin/mutool`, with
      Poppler installed. Quit and reopen. **Works:** box b says "PdfPane could not use mutool (it exited with code 127:
      /usr/bin/env: 'nonexistent-xyz': No such file or directory)." (the quotes as your locale prints them) and "Fix what keeps mutool from working, then
      restart Sublime."; the bar "-- mutool could not be used". Quit and reopen: no box. Remove the file afterwards.
- [ ] **(macOS) F3, an unsigned mutool** (part 2, F; texts: F-d2; the SIGKILL is inferred). Setup: Poppler installed
      (`brew install poppler`); `cp "$(brew --prefix)/bin/mutool" /tmp/mt && codesign --remove-signature /tmp/mt`,
      then `"mutool_path": "/tmp/mt"`. **Send:** the box's first paragraph, which shows the signal. Clear the setting
      and remove the file afterwards.
- [ ] **(macOS) LX3, Sublime's own read of your login profile, and PdfPane with none of its own** (part 2 §L.A; texts:
      LA-none, LA-synctex-none, CD-tex). PdfPane asks no login shell of its own on any OS: on macOS it relies on
      Sublime reading your login shell's environment when it starts (SublimeHQ's changelog, fetched, not measured on a
      Mac). This box measures that. It is a check, not a 1.0
      gate: where Sublime does not read the profile, PdfPane's box says mutool was not found and points to PdfPane:
      Choose the tools…. Setup: Poppler installed (`brew install poppler`);
      `brew install mupdf-tools && brew unlink mupdf-tools`; in a terminal, `brew --prefix mupdf-tools` prints a
      folder F: add `export PATH="F/bin:$PATH"`, with F written out, to `~/.zprofile` (to `~/.bash_profile` if your
      login shell is bash); quit Sublime (⌘Q). (a) Open Sublime from the Dock, and in its console type
      `import os; os.environ["PATH"]`. **Works:** F/bin is in it. Open a PDF: it opens in full with no box, and
      PdfPane: Status's *Tools* part shows mutool run as a bare `mutool`. (b) Quit, then start Sublime with `subl`
      from a terminal, and run the same console line. **Works:** F/bin is in it. (c) Put `sleep 5` as the first line
      of `~/.zprofile`, quit, and open Sublime from the Dock. **Works:** the console line lacks F/bin. Box b reads "No
      mutool on the PATH Sublime started with or in /opt/homebrew/bin, /usr/local/bin, /opt/local/bin or /usr/bin."
      (if G1 noted box b before, no box shows; the bar then ends "-- no mutool found"). Nothing names a login shell or
      profile. (d) Undo the `sleep`, the export and the unlink. **Send:** the three PATH lines; every console line
      Sublime itself wrote about the shell or its environment in (c); the box text of (c). If (a) lacks F/bin, a
      Mac user whose mutool only the profile names sees (c)'s box once and sets the path.
- [ ] **(Linux) (macOS) FQ2, findpdf's list with `&`, `<`, `>` and two spaces in a path** (part 2 §Q; texts: FP-esc).
      Setup (the folder's name has two spaces between `>` and `two`): `mkdir 'x<y&z>  two' && cd 'x<y&z>  two'`, with
      a small `main.tex`; `pdflatex -synctex=1 main.tex`;
      `mkdir out && cp main.pdf 'out/a<b&c.pdf' && cp main.synctex.gz 'out/a<b&c.synctex.gz'` (the copy lists
      main.tex, as FP-esc's sidecar does). (a) With main.tex in front, run PdfPane: Choose the PDF for this file….
      **Works:** each detail line shows its path with `x<y&z>  two` literally: no `&amp;`, `&lt;` or `&gt;`, and
      nothing missing after `x`. The row names show `main.pdf` and `out/a<b&c.pdf` literally. The two spaces of the
      detail lines show as two (PdfPane writes a run of spaces there as non-breaking spaces, FQ-sp). (b) Choose
      `out/a<b&c.pdf`, delete that file, and run the command again.
      **Works:** its row's second line reads "chosen before -- out/a<b&c.pdf is gone". **Send:** a picture of each
      list (clipped?).
- [ ] **F10's box, by your eye** (the dev rig's run on 48d6f7e, its measured half *Answered*: a copy of mutool.exe
      missing a DLL first on the rig Sublime's PATH (1), the same copy as `mutool_path` (3), a crashing copy (4)). The
      crops, each pixel-identical on both builds: `~/.claude-scratch/pdfpane/v36/shots/f10-box-4215.png` (1),
      `f10s-box-4215.png` (3), `f10c-box-4215.png` (4), and their `-4213` twins; the bar crops `f10-bar-4215.png`
      (the same line after (1), the restart (2) and (4)) and `f10s-bar-4215.png` (3), beside them. Every picture of
      the box in `boxframes/` of the runs `~/.claude-scratch/pdfpane/v36/20261214-001305-f10-4215/`,
      `-001541-f10s-4215/`, `-001649-f10c-4215/`, `-001813-f10-4213/`, `-002045-f10s-4213/`, `-002156-f10c-4213/`; the
      clips, the box coming, holding ~3.4-3.5 s and closed by escape:
      `~/.claude-scratch/pdfpane/v36/20261214-001305-f10-4215/clip-001345.106-001349.881.mp4`,
      `~/.claude-scratch/pdfpane/v36/20261214-001541-f10s-4215/clip-001619.028-001623.746.mp4`,
      `~/.claude-scratch/pdfpane/v36/20261214-001649-f10c-4215/clip-001730.155-001734.970.mp4`,
      `~/.claude-scratch/pdfpane/v36/20261214-001813-f10-4213/clip-001851.231-001855.944.mp4`,
      `~/.claude-scratch/pdfpane/v36/20261214-002045-f10s-4213/clip-002124.802-002129.517.mp4` and
      `~/.claude-scratch/pdfpane/v36/20261214-002156-f10c-4213/clip-002235.833-002240.635.mp4`. **Looks like:** a
      "Sublime Text" box in the screen's middle, three paragraphs, one OK; the text wraps inside the box and nothing
      is cut. (1) "a.pdf is on Windows. PdfPane could not use the Windows mutool (it ended with status 0xC0000135, a
      missing DLL, before it answered), so PdfPane opened the PDF with Ubuntu-24.04's mutool (1.23.10), WSL's default
      distribution.", the slow-saves paragraph, then "Fix what keeps the Windows mutool from working, then restart
      Sublime. To choose another mutool: PdfPane: Choose the tools…."; (3) the lead names
      "mutool_path is set to 'C:\\Users\\…\\bin\\mutool.exe'" with doubled backslashes (`%r`), broken at its
      spaces ("Franz-Eric Sill", "Git Repos"); the box ends "Fix or clear mutool_path (PdfPane: Choose the tools…)."; (4)
      as (1) with "(it ended with status 0xC0000005, a crash, before it answered)". The bar line ends "a.pdf:
      Ubuntu-24.04's mutool (the Windows mutool could not be used; slower saves of large PDFs)", in (3) "…
      (mutool_path does not work; slower saves of large PDFs)". **Tell me** whether the box reads whole and well, and
      whether (3)'s long path is all right.
- [ ] **G6's panel, by your eye** (the dev rig's rerun on the fixed build, master 523a927, its measured half
      *Answered*; v32-F1). The crop `~/.claude-scratch/pdfpane/v35/shots/g6-panel-crop.png` (pixel-identical in all
      8 panel shots, 4 runs × 2, both builds, with the probe's hook and without, and to v32's replay crop); the full
      shots `19-panel.png` and `22-panel-2.png` in `~/.claude-scratch/pdfpane/v35/<g6 run>/` (runs
      `20261213-194656-`, `-195229-g6-4215`, `-195643-g6-4213`, and the hookless control `-194812-g6ctl-4215`); the
      clips, the panel coming, holding and closed by Escape:
      `~/.claude-scratch/pdfpane/v35/20261213-194656-g6-4215/clip-194734.265-194752.499.mp4`,
      `~/.claude-scratch/pdfpane/v35/20261213-195229-g6-4215/clip-195306.367-195324.506.mp4`,
      `~/.claude-scratch/pdfpane/v35/20261213-195643-g6-4213/clip-195722.040-195740.283.mp4` and the control's
      `~/.claude-scratch/pdfpane/v35/20261213-194812-g6ctl-4215/clip-194850.928-194909.401.mp4`; the pictures around
      its coming in `~/.claude-scratch/pdfpane/v35/shots/g6-194656-frames/` and `g6-195643-frames/` (the first with
      the panel: `194734.719.png`, `195722.494.png`). **Looks like:** the panel at the top middle with two rows; row 0
      "Keep opening PDFs in PdfPane" with two detail lines; the path reads `'C:\\no&<pe\\mutool.exe'` with `&<`
      literal (no `&amp;`) and doubled backslashes (the texts use `%r`); row 1 "Turn off auto-open for PDFs" with
      "PDFs stay ordinary tabs; open them from the palette instead". Both detail lines are clipped at the panel's
      right edge: line 1 ends at "…wsl_mutool_paths' Ubuntu-24.04 entry", line 2 at "…(PdfPane: Cho". **Tell me**
      whether clipped is all right.
- [ ] **G1w's box, by your eye** (the dev rig's run on 4f8386b, its measured half *Answered*: UNSTARTABLE from a
      denied copy of mutool.exe first on the rig Sublime's PATH, in the rig's German UI). The crop
      `~/.claude-scratch/pdfpane/v33/shots/g1w-box-4215a.png` (pixel-identical in all 3 runs, both builds: `-4215b`,
      `-4213`); every picture of the box in `~/.claude-scratch/pdfpane/v33/<g1w run>/boxframes/` (runs
      `20261213-174811-`, `-175049-g1w-4215`, `-175331-g1w-4213`); the clips, the box coming, holding ~3.5 s and
      closed by escape: `~/.claude-scratch/pdfpane/v33/20261213-174811-g1w-4215/clip-174849.336-174854.201.mp4`,
      `~/.claude-scratch/pdfpane/v33/20261213-175049-g1w-4215/clip-175129.315-175134.196.mp4` and
      `~/.claude-scratch/pdfpane/v33/20261213-175331-g1w-4213/clip-175409.764-175414.524.mp4`; the bar
      `~/.claude-scratch/pdfpane/v33/shots/g1w-bar.png` (after the box) and
      `~/.claude-scratch/pdfpane/v33/shots/g1wr-bar.png` (after the restart). **Looks like:** a "Sublime Text" box in the screen's middle, three paragraphs, one OK; the text wraps
      inside the box and nothing is cut, `[WinError 5] Zugriff verweigert` on line 2; the bar line ends "a.pdf:
      Ubuntu-24.04's mutool (the Windows mutool could not be started; slower saves of large PDFs)"; after the restart
      the same bar line and no box. **Tell me** whether the box reads whole and well.

## 33. Removing PdfPane — new, 2026-12-12

PLAN, *Removing PdfPane*. The headless half is boot_probe's 50 `rm-*` rows. Every rig arm installs PdfPane from a
`file:///` repository holding a `git archive` of the commit, through the REAL Package Control 4.2.8 (vendored in
`~/.claude-scratch/pdfpane/remove-cleanup/vendor/`), with the design's rules for every arm (§9.3): the managed gate
(`MANAGED_AT_LOAD` True, `REMOVE_AT_LOAD` False before acting), the two-way member check at each install, the
calibrated palette queries, and every PdfPane tab's phantom count before each Package Control command. The named
load: `pgfmanual.pdf` at page 400 with its Split View clone in a second group (the keyed view first in window order),
`verify.pdf` at page 37, `outline.pdf`, `marks.pdf` with 2 marks not yet saved, one `.tex` view.

- [ ] **Your eye on the Remove arm's clip, the rest, and the wrapped note** (RC-7; `f-07.png` is *Answered*). Look at
      `~/.claude-scratch/pdfpane/remove-cleanup/after/20261213-014818-rm-remove-4215/rc7/clip-015046.500-015053.000.mp4`
      (frames `f-01.png` …, beside it). **Looks like:** the clean PDF tabs and the clone gone within about 0.25 s,
      before Package Control's line; `marks.pdf (PdfPane removed)` in front, the note legible, one bar line; no box;
      the views in your scheme's colours. **Then the wrapped note:** since that clip the kept tab's note wraps (the
      coordinator's call, yours to overrule: its path line ran off behind a horizontal scrollbar in a half-width
      pane; PLAN, *Removing PdfPane*). The dev rig shot it on master 48d6f7e (2026-12-14, 4215, v36; one Remove of the
      same named load, every gate of the Remove arm held): run
      `~/.claude-scratch/pdfpane/v36/cp/20261214-011321-rm36-4215/`;
      the clip `clip-011538.571-011546.571.mp4` there (1 s before Package Control's remove event to 7 s after); every
      changed picture in `rc7/` (16, `011537.835.png` … `011544.482.png`), all on one page in `rc7-sheet.png`; the
      steady state `rc7/011544.482.png`, the note `rc7/crop-note.png`, the bar `rc7/bar.png`; the rig's own shots
      `111-removed.png` and `117-removed-2.png`. Compare the pre-wrap frame
      `~/.claude-scratch/pdfpane/remove-cleanup/after/20261213-014818-rm-remove-4215/rc7/f-07.png`. **Looks like
      (v36):** at +37 ms after the remove event every PDF view goes blank; at +249 ms the clean tabs and the clone are
      gone, `marks.pdf (PdfPane removed)` in front in the left pane, `verify.tex` beside it, the right pane empty (a
      "1" gutter); no box; the views in the rig's Mariana, not your scheme. **The note wraps inside the half-width
      pane, no horizontal scrollbar:** "PdfPane was removed while this tab held 2 marks not yet saved in /
      C:\Users\Franz-Eric Sill\Documents\Git / Repos\PdfPane-DevRig\runs\…\files\marks.pdf." (the path breaks at
      the space in "Git Repos"), then "They are kept in this tab only. Install PdfPane again and they come / back,
      ready to save -- … / … do not come back after that." (6 lines). One bar line: "PdfPane was removed while this
      tab held 2 marks not yet saved in C:\…\marks.pdf. They are kept in this tab only. Closing this tab (its last
      view) discards them." **Tell me** what you saw, in either clip.
- [ ] **(macOS) One removal by your eye** (T3): Package Control: Remove Package with one clean PDF tab and one with an
      unsaved mark. **Looks like:** the clean tab closes, the other stays as *"(PdfPane removed)"* showing its note,
      and `Packages/User/PdfPane/` is gone. It also gates the README's hand-delete paragraph, which ships for Windows
      only until then.
- [ ] **Your call: a Linux Sublime under WSLg** (its own config folder) for the Linux half of these checks
      (T3), or leave Linux unmeasured.

## 34. A tab's place across a package reload — new, 2026-12-14

PLAN, *Reload loses a clone-paired tab's place*, *Routes 2 and 3, built*. The headless half is snap_probe's rows,
restspot's RS-13b and boot_probe's carried rows. The rig half is the design's §11 (`~/.claude-scratch/pdfpane/
clone-place/design.md` rev 4.1), on the head of branch `reload-place` (its code commit 7da5ddb), 4215 and 4213, 2 runs per build each. **Setup (every arm):**
v36's harness `~/.claude-scratch/pdfpane/v36/cp/probe/rm_harness.py` (its own-move detector; P at `_loaded`'s first
push; the placed y), not clone-place's own `rig/probe/rm_harness.py`; the `rig/jobs/cp-{A,B,C,D}.json` jobs ported to
it (as `v36/cp/tools/mk36.py` did); the build's archive in `pkg/`, installed with the real Package Control 4.2.8; v36's
O8 controller and the probe's own writes dropped, so nothing but PdfPane and Sublime moves a view. The load:
pgfmanual (1,321 pages) at page 400, its Split View clone in group 1 at page 900, the tab in front. **Log-only
fields:** each place's R1 verdict at `carry_out`, at every hold and on each CP-S sample (O1); every own move of
Sublime after `_loaded`, with P, the placed y and the push before it (O2, §3.1's check); any posted callback or push
between the first SYNTAX→Plain and CP-CARRY-OUT (O7). **The control rule:** every arm that reads "no snap" (P, U,
U-B) runs an Enable in the same session, and a run whose control did not snap is not counted (v37: the snap was
absent in 7 consecutive cycles, cause not found).

## 36. The find prompt's late cancel (M1) — new, 2026-12-15

PLAN, *The prompt's late cancel (M1)*. The headless half is findui_probe's M1 and FA rows and matches_probe L15. The
rule's one premise, which routes Sublime keeps and which it replaces, is measured on Windows only; the dev rig checked it on the build (*Answered*), and the boxes below check it on the
other two systems. The fallback prompt needs Vintage on: remove "Vintage" from
`ignored_packages` (Preferences: Settings) and put it back afterwards.

- [ ] **(macOS) M1, the prompt's showings.** With Vintage on, on a PDF tab: (a) super+f, a word, then super+alt+c and
      type more: the highlights follow and Enter walks with the prompt kept; then Escape: the highlights go and the
      keyboard is back in the tab. (b) The prompt up, a click on another PDF tab, super+f there: typing searches, and
      Enter walks with the prompt kept. (b2) After (b), a click on that tab, then Go to page: its Enter goes to the page
      and the PDF does not walk. (b3) As (b) and (b2) with a click on the same PDF's own tab instead of another. (c)
      super+alt+c, then Find All from the field's right-click menu: the list completes, and no "the search was
      cleared". (d) super+alt+c, then the side bar's Rename… on a file: its Enter renames. (e) The field emptied, then
      ctrl+super+g in it; then super+alt+f in it; after each, Go to page: its Enter goes to the page. (f) The field
      emptied, Find All from the field's menu: the field stays; typing searches, Enter walks with the prompt kept,
      Escape clears and closes. **Send** which letter did not do as written: (a) means a re-show is replaced there,
      (b2), (b3) and (e) that a show is kept, which is worse than before (PLAN, directions (i) and (ii)).
- [ ] **(Linux) M1, the prompt's showings.** The same as the macOS box, with ctrl+f, alt+c, alt+F3 and ctrl+h.

## 37. The find panel's options after a keystroke (F-OPT) — new, 2026-12-16

PLAN, *F-OPT: the find panel's option buttons read after a keystroke*. The headless half is test_decoys D1-D4b,
findui_probe F1, F1b, F2, F3, F4, F6, F8 and its typing rows, and suffix_probe X1-X4. The rule the fix rests on (rule S,
where Sublime's find starts) is inferred from landings measured on Windows only; the dev rig measured the fix on its
step-0 commit (le-rig8 S0-A, all of it read), and the boxes below check the build there and on the other two systems.

- [ ] [dev rig] **R-A and R-WALK on the build** (branch `fopt-p1`'s head; 4215 and 4213, 2 counted runs per build;
      le-rig6's kit: `~/.claude-scratch/pdfpane/le-rig6/` `probe/le6_probe.py`, `tools/lerun6.sh`,
      `tools/batch6.sh`). R-A is S0-A again, the whole `jobs/fopt.json` job; R-WALK is its Q2's four sequences again
      (Enter, shift+Enter, the Find button, a click on the tab and back, each then case ON by key). **A working run
      looks like** S0-A's on fopt-s0: every pixel reading equals PdfPane's options; every Find All header names exactly
      the buttons' options; every toggle's line is `research -- the prev set; options now <the buttons'>`; every typed
      landing after the first says `right after a keystroke; options unchanged`; and the deletions (`the`, `The`,
      `and`, `te`) keep all off. Regex on a query without metacharacters is outside it (the known limit). The answers
      go to PLAN.
- [ ] [dev rig] **Wrap ON in PdfPane tabs on the build** (PLAN, *Wrap ON in PdfPane tabs*; the master commit that
      added it; 4215 and 4213, 2 counted runs per build; le-rig11's kit, `~/.claude-scratch/pdfpane/le-rig11/`:
      `probe/le11_probe.py`, `tools/`, the jobs from `mk11.py`). Wrap read by `btn()` (x 118, y 1038; ON (69,75,84),
      OFF (46,50,56), sum >= 190, gated on the find panel up, the window in front, full screen), set OFF by a
      pixel-gated click on `le8.find.wrap` [130,1038]. The rows and their Works / Stops are the design's section 8
      (`~/.claude-scratch/pdfpane/fopt-wrap/design.md`), in short:
      **RW-1, RW-2** (S0-D1, S0-D2, key and click, Wrap clicked OFF and the panel closed before ctrl+f): Wrap reads ON
      right after ctrl+f, the toggle lands in the prev set and is read (buttons, PdfPane, Enter and Find All's header
      `.C.`), no landing but the calibration before the first keystroke.
      **RW-3** (D3 both, D4 both, D5, D6(a), D6(b), D8 the same way): Wrap ON after the opening, every toggle read.
      **RW-4** (ctrl+f, Wrap clicked OFF with the panel up, D1's route: unread, the control; then ctrl+f in the field):
      Wrap ON; one `_panel_opening` and one calibration, read from the find trace's `show_panel for find: answered
      with wrap` or `DevrigCommandLog`, not WCMD; X-WRAP-FLIP's one research landing; a toggle after a backward lay
      read.
      **RW-5** (after RW-1, a text tab in the same window, the panel up): Wrap reads ON.
      **RW-6** (the panel over a text tab, Wrap clicked OFF, a click on the PDF tab with a live search; (b) regex `^$`
      and `\n`; (c) ctrl+tab): Wrap ON, no landing but the calibration, the view and the find line as before.
      **Stops:** a research landing (X-WRAP-FLIP's class goes back to design); in (b) a scroll of Sublime's that stands
      is recorded, a research landing or a false line stops.
      **RW-7** ((a) Wrap OFF with the panel up, esc, ctrl+h from the tab: Wrap ON, no landing but the calibration,
      "nothing to replace" stays; (b) Wrap OFF, ctrl+h in the field: the hook's view of Sublime's `show_panel
      replace`, the flip's research landing, the bar before and after). **Stops:** a false line or a fallback.
      **RW-8** (case and whole word ON by click, Wrap OFF, ctrl+f: `.CWP.H`; regex ON with `t.e`: `R..P.H`).
      **RW-9** (W0-b's key and W0-m's menu route, each with Wrap OFF and the panel closed): Wrap ON, one
      `_panel_opening`, one calibration, no other landing, a toggle after a backward lay read.
      **RW-10** (X-WRAP-FLIP's visible effect, his eye: (a) S0-D1's geometry, page 1's first match off screen, Wrap
      clicked OFF, ctrl+f in the field; (b) the reader after the host's page; (c) a letter and ctrl+f inside 180 ms;
      (d) controls: a click on Wrap OFF, then a click back ON with no other key; (e) the reader's page without a
      match; (f) ctrl+f while the PDF tab holds the keyboard, if the rig finds a way): read the trace, the viewer's
      position before / right after / 1 s after, the find line, the cursor and the host page, frames (`record:
      true`). **A working run looks like:** the view goes to the first match from the page being read on, a third
      down, its highlight the current one, the line names it; no fallback, Wrap ON, the options equal the buttons, one
      calibration, every line on screen names what the view shows. **Stops:** a false line, a fallback, options that
      differ from the buttons, a second calibration, a view that ends anywhere but that match or where it was.
      Controls in every run: S0-D0, le-rig10's C0, and the first reading on a fresh Data/ `...P.H`. The answers go
      to PLAN.
- [ ] [dev rig] **The save on the build** (PLAN, *F-OPT, the save*; the build's commit, on top of Wrap ON; 4213 and
      4215, 2 counted runs each; le-rig11's kit, `probe/le11_probe.py` and `tools/mk11.py`, pinned at the build; Wrap
      read by the pixel at x 118, y 1038; a "Wrap OFF" row clicks Wrap OFF after opening). The rows and their Works /
      Stops are the design's section 6.2 (`~/.claude-scratch/pdfpane/fopt-save/design.md`), in short:
      **R-SAVE** (le-rig8's s0a save rows S0-SAVE(a0), (a), (b), S0-D6(c), S0-D7, S0-D7w, the field focused). **A
      working run looks like:** after RELAY `_Tab.rewritten`, one WCMD `show_panel {"panel": "find", "reverse": false,
      "wrap": true}`, then one calibration line, no `focus_view`, FIELD-FOCUSED true throughout; in S0-SAVE(a) the
      calibration says `options now ...` and, with a live search, one `act research` follows (`calibration read
      options the live search was not made with: searched again`); in the Wrap-OFF rows Wrap reads ON after the relay
      and the flip's landing comes inside the show_panel with one `act research`, the flip's; every toggle after the
      relay says `research -- the prev set; options now <the button's>`; buttons, PdfPane, Enter's flags, Find All's
      header and the live search's flags agree at every reading; RX `field_sel` after the relay is (3, 3), as before
      the save; at the five save scenes' cleanup reopens RX `cleanup-open`'s options equal the live search's flags.
      **S1-FIELD** (`thi` uncommitted, ctrl+s in the field, then `s`: the field `thi`, then `this`; then case ON
      reads). **S1-TAB** (ctrl+s from the tab: the trace says the re-show waits, no WCMD show_panel, the page and view
      as before; then a click in the field: one show_panel, `field_sel` the click's caret, alt+w reads). **S1-BG** (two
      windows as S0-BGSHOW: (a) save_on_focus_lost with A's tab focused, a click on B: B stays in front, no WCMD in A;
      back to A, a click in A's field pays; (b) A's field focused, Save All in B: first whether A's PDF is saved at all
      (no PDFPANE_PRE_SAVE for it is recorded as data, not a pass), then A not raised, and the return, by
      bring_to_front and by a click into A's field, pays; (c) a clone of A's PDF in B saved from B, the same route
      check first). **S1-SOFL-OPEN** (ctrl+f from a dirty tab with save_on_focus_lost on: one more show_panel at the
      relay, no further save in 5 s). **S1-GAP-LIVE** (S0-GAPLEN's burst on the 338-page fixture, and Enter before the
      save with alt+c alone in the gap: one `act research` after the relay, everything `[case]`, the current hit a case
      match; frames for his eye). **S1-OPEN-ACT** (case toggled over a code tab, then a click on the PDF tab: no `act
      research`, the view unchanged). **S1-CLOSED**, **S1-MENU** (if the rig can drive File > Save), **S1-REFUSED**
      (save_on_focus_lost off; the tab's ctrl+s on a held PDF: no PDFPANE_PRE_SAVE within 5 s, the hold named).
      **Stops:** any WCMD show_panel in a window not in front, a `front` reading of A after a save started from B, a
      new top-level window (a file dialog: the rig closes nothing in it), a fallback, options that differ from the
      buttons. R-A and R-WALK run on the same commit, unchanged. Frames of S0-SAVE(b) and S1-TAB for his eye: is the
      re-show visible? The answers go to PLAN.
- [ ] **(Linux) (macOS) F-OPT, a toggle after typing.** On a PDF tab, open the find panel, type `the`, turn case on (its
      button, or alt+c; super+alt+c on macOS), then press the panel's Find All button. **Works:** Find All's header
      names `[case]`. Also: switch Wrap off in the panel over a text file, click a PDF tab and press ctrl+f
      (super+f on macOS). **Works:** the Wrap button is on. **Send** whether each did, on each system.

## 7. Before release (M5), and only then

- [ ] **"Open PDF…" at the end of the File menu: fine for release?** (your call).
      It lands there because Sublime's own File children carry no `id` to anchor
      against.

---

# Answered

One line each. The reasoning, the measurements and the code they changed are
in `docs/PLAN.md`; this is only an index so nothing looks unasked.

| asked | answer |
| --- | --- |
| Q5 of the page appearance: pictures p16 (text over a grey picture) stays white on Monokai and Mariana under readable; keep, or follow scheme? | **Keep** — "it's ok, that's the readability compromise" (2026-11-28, seen on the cropped rows of `hue/compare6/`). |
| RIG-2 (b) again (2b-1): on a 10,368-page AES PDF, does every press during the password check say "checking the password", and at the verdict only "loading"? | **Yes**, 4215 + 4213, at open and after Reload, tab and clone (0278fbb); a wrong password brings back "needs a password" and the prompt; the clone's own bar stays empty. |
| RIG-5 again: does the wait's bar name a page only when certain (decision A)? | **Yes**, on master f953f67, 4 runs: `Page 1 … (laying out; going to 40)` at the empty top, the dash past page 1's slot within 100-264 ms, `Page 1` again on the way back, Home `(laying out)`, the dash at slots 2/3, and no other page at the turn to page lines (2715427 had 151-682 ms of false pages). |
| RIG-4b: a page centred in a narrower Split View? | **Yes** for (a) 14 \| 14 px, the keeps (wheel, PgDn, goto, Back, find, F3, Find All landing), (c) a restart on p. 5 and p. 1, (e) the tab unchanged, `centre_pages` off 0 \| 28 (7821baf); **no** for (b): after ctrl+- a fitting page sits 88 \| 17 px (Sublime allows x only to extent − vw + 17; master 91 \| 0) -- his call, asked; (d) not reachable on the rig (a restart has no wait), its stand-in (a clone fitted in a fresh open's wait) lands centred. |
| RIG-1b, the write-nothing warning (2026-11-18, b6a33e5, 4215 + 4213, RIG-1's listener): first on the bar, the full console text, cleared by a copy back either way, kept across a plugin reload; a refused mark says the file was overwritten; does any of Sublime's own save routes land on the PDF? | **Working as built**, and **no** route of Sublime's own lands on the PDF (Save All, the close prompt, a build's save_all, focus-lost; text and Hexadecimal tabs, 48 route-runs). Notes in `docs/PLAN.md`. |
| RIG-5 (7821baf): the wait's bar in a fresh open, and does `text_to_layout` of a laid prefix match the frame? | The bar read `Page – / N (laying out; going to M)` for the whole wait: the tab's buffer was EMPTY (size 0) from on_ready until it was ours, while the frame showed a blank sheet titled "page 1 of N" (pgfmanual). Fixed by his decision 2026-11-18 (the bar says what the sheet shows; PLAN, W-1). The prefix question is NOT REACHABLE: no measured open had the buffer ours with a partial layout. |
| Links side by side and in Split View (LF-1, 2026-11-17): does a link in an unfocused selected pane follow on the first click, with the selection kept? | **Yes**, every arm on 4215 and 4213; with an image sheet in front it stays two clicks — Sublime runs no command there. |
| Does the context menu of an unfocused selected pane read the pane right-clicked (RQ-CM)? | **Yes** — Sublime focuses it first and runs the menu in it, as on master. |
| RIG-2 (a): ctrl+f on a locked tab, the prompt cancelled -- which panel opens? | **None**: PdfPane's binding's context matched, its command was disabled, and the key did nothing (the designer's dev-rig run, 2026-11-17). So the ctrl+f half was built unconditionally (`docs/PLAN.md`, L-1). |
| A page `mutool draw` refuses (`verify.pdf` page 69): does it look different from a page still loading, and does the bar say so only while you are on it? | **Yes** — confirmed in the editor, the §8 sitting. |
| And the failed sheet in plain and in `invert: "on"` (now `page_appearance: "invert"`)? | **Yes**, and there is none in the scheme appearance (then "scheme-matched dark mode"), which is right: that renderer never counts separations and simply draws the page. |
| Does search still work in a document with an unreadable page? | **Yes** — page 70's phrase is found, the *no match* line carries *"(page 69's text could not be read)"*, and Extract text shows page 70's text with page 69 empty. |
| Does Copy ▸ Sentence on a list without full stops give ONE item now? | **Yes** — and the run found the next bug: *"`¨a` is not being handled in copy"*. Fixed 2026-09-23 at the same two exits as the ligatures (`pdftext.for_export`); `PLAN.md`, *"Standalone accents in copied text"*. |
| And is prose with a spaced dash not broken by it? | **Yes** — one sentence. |
| Do the pages, the gaps and the title colour look as they did before steps 1 and 4? | **Yes**, on Breakers and on Mariana, with the generated scheme named in `Packages/User/PdfPane/` and no *"Unable to find"*. |
| Do the titles sit at the bottom of the strip and follow the editor's font size? | **Yes**, and nothing jumps. |
| A dark scheme, and the scheme appearance (then "scheme-matched dark mode")? | **Yes** — quieter than the page and still legible. |
| A document with no outline: does every title read `page N of M` alone? | **Yes, on `truncated.pdf`** — and the check named the wrong fixture: *"slides.pdf has titles"*, four outline entries, verified with `mutool show`. |
| A very long title: cut at a word with `…`, no horizontal scrollbar, and shown whole as a tooltip? | **Yes, all three** — *"works. I zoomed out until it has been shortened. Tooltip correct, ellipsis appears in bounds"*. So a `title` on a minihtml `div` does show a tooltip, and README's *"shown whole on hover"* stands. |
| Does a cut keep the last whole word that fits? | **It fits the bounds and sometimes drops one word more than it must** — his case at 26 %: *"Symbol-font list (MarVoSym, extracts..."* where *"extracts as..."* would have fitted. His verdict: *"is fine, in my opinion. But if you expected something different, I want you to know."* `PLAN.md` has the numbers; the direction that was the bug is gone. |
| A narrow centred page: does the title start at the paper's left edge? | **Yes.** |
| With `"debug": true`, any *"a page title ran … px past its page"*? | **None.** |
| Is anything printed on every activation? | **No.** |
| Does a scheme switch reach a PDF tab, and silently? | **Yes** — the only console lines were his own Terminus fork's *"Theme adaptive generated"*, twice; nothing of PdfPane's. |
| Does UI: Select Color Scheme list the generated files? | **No** — they are `.hidden-color-scheme`; the first build's `.sublime-color-scheme` files did show, and were deleted by hand once. |
| Hovering schemes in the picker: one file per scheme hovered? | **No** — at most the one kept, and none after escape. |
| `PdfPane: Probe the minimap` on a PDF tab: do the four sets still show? | **The probe cannot answer any more:** *"funny bro, they can't show at all, as we don't have the literal 'X / Y' text anymore, so nothing to highlight"* — the page lines are empty since step 1, and an empty line's region draws nothing, control included. What that costs, and the one way left to draw it, are in `PLAN.md`. |
| Does opening the find panel move anything? | **No** — the calibration landing right after it, and no `act` line. |
| F3 in a PDF tab, the focus in the tab (the rig, 2026-10-10): next, previous, a re-find after escape, and find opened with the field empty? | **Yes, all four** — one `act next` per f3 and `act prev` per shift+f3; after escape f3 re-finds instead of stepping. With a live search it walks from the current match, not the reader's page: `PLAN.md`, *"Stage 1b, batch 1"*. |
| A caret key after a stray click, the panel open and closed, and a wheel with `shift+right` at once (the rig)? | **The view stays put**, for `shift+right` and `ctrl+l`; Sublime had scrolled inside each landing, and the restore put the reader back. The wheel race ends exactly where the wheel left it, twice. `ctrl+home`/`ctrl+end` stay open. |
| ctrl+a in a PDF tab (the rig)? | **Nothing moves** — one `stray` landing and no `pre select_all`. |
| A caret key with no search ever opened (the rig)? | **It jumps** — y 11700 to 975, page 1. The log is not *"none"*: `pre move: … the reader is at (0.0, 11700.0)` is traced, so the position is in hand. The design step is his: `PLAN.md`, *"Stage 1b, batch 1"*. |
| Find ▸ Quick Find All from the menu in a PDF tab (the rig)? | **It reaches the hook** and does what alt+f3 does: `pdf_pane_find_first`, the reader back to the first match. So do the menu's Find Next, Quick Find, Quick Add Next and Replace… on 4213. |
| Zoomed past fit-width, does the view keep its x after a Find (the rig)? | **Yes** — Find ▸ Find Next scrolled x to 681.7 and 656.7, and PdfPane put it back to 520 both times, with no fallback. Measured once; the rig's own job for it took the wrong route and is to be fixed. The race half (a sideways notch inside the restore): the v35 row below. |
| A clone made mid-session with Split View: what does it show, and is it a PdfPane tab (the rig)? | **No PdfPane tab** — `pdf_pane` None, `color_scheme` Mariana. But it is not empty: page 1 is drawn, with no title line, a gutter and *"Line 1, Column 1"* in the bar. Photograph kept; `PLAN.md`, *"Stage 1b, batch 1"*. |
| Typing mid-page: does the view move before you stop? | **No, not even for a frame**, and then the first match from that page on is highlighted and scrolled to. |
| Find and Find Prev, the panel's own buttons? | **One match each, in the order clicked** — so the buttons do report their landings in his editor, which is what the whole design rests on. |
| The toggles, regex included? | **Each searches again with the option**, and Sublime's regex engine agreed with the one the decoys are built with. *Not so any more (the dev rig, 2026-12-15, le-rig4 on 438c9b4, 4215 + 4213): turning a button ON is not read until the panel opens again, and deleting a letter of the query reads case + whole word; `PLAN.md`, *The 1.0 loose ends*, F-OPT. Built since (branch `fopt-p1`, 2026-12-16): `PLAN.md`, *F-OPT: the find panel's option buttons read after a keystroke*; the rig's run on the build is §37.* |
| Options set in another tab's find panel? | **Read by the calibration landing when the panel opens.** |
| Find All, the button and its key? | **It counted every match in the document**, until Find All became the list of every match (2026-11-15, §13). |
| [dev rig] R9, Find All's panel live: the find keys from the list, Escape in the PDF tab with the panel up, a stale panel shown from the switcher, `view.file_name()` per way of opening a PDF? | **Yes, each** (2026-11-15, 4215 and 4213): every find key lands in the PDF, and Ctrl+F, a word, alt+Enter lists the new word; Escape closes the list, a second clears the search; the stale panel is listed again with the caret on its row; the three spellings of the path agree on every route reached (File ▸ Open and drag and drop not reached). It also found the panel's *not in front* on screen nowhere, fixed the same day (v3.12, §13). Measured on d69c443; the find-all rig's README (`~/.claude-scratch/pdfpane/find-all/rig/README.txt`), *R9 -- the panel live*. |
| [dev rig] R10: alt+Enter with *In selection* on — does Find All reach PdfPane? | **No**, as the button does not: the find panel closes and the list keeps the previous query. Measured on d69c443; the same README, *R10*. |
| [dev rig] RT10, the results tab end to end on a `.tex` project? | **Yes, on d69c443 with design v3.9's phantom links**: every row's source filled in the background in ~15 s with F3 and the wheel fluid, every link (pressed through the list's handler) opened its line through a build loop, the freeze, a second tab, `keep in a tab`, a plugin reload and a restart with `hot_exit` all as designed then. It found every Find All adding a pane (four side by side), fixed the same day: PdfPane replaces only the results tab it put there last (v3.12, §13). The freeze's look and the link's gesture have changed since (v3.12, v3.13); §13's boxes cover them. The same README, *RT10*. |
| [dev rig] RT13, `\include` live on Windows? | **Yes, on d69c443 with design v3.9's phantom links** (4215 and 4213, `pdflatex` on Windows, `synctex` through `wsl.exe`): a real single click on `chap.tex:36` opened the `\include`d chapter at line 36, and the subfolder's chapter link (pressed through the list's handler, not a click) opened `sub\chap2.tex` at line 14. A native `synctex.exe` was not there to try. Today a link is opened by a double-click: on the build that is still open (§13, Q-LC). The same README, *RT13*. |
| [dev rig] RT14, re-theming with the lists open? | **On d69c443 with design v3.9's phantom links, everything redrew at once** through four schemes, light and dark — text, status, the links, and the outline's colour — and back on the first the colours were its own exactly. Links are underlined text now: the underline through a live scheme switch is still open (§13). Your own schemes are yours to look at. The same README, *RT14*. |
| enter, shift+enter and F3 in the panel, F3 and shift+F3 in the tab? | **They walk exactly as the buttons do**, the same matches in the same order. |
| The Find menu's Find Next and Find Previous with the panel closed? | **One match each, Find Previous from its first press** — and the rig measured five presses giving five landings, panel open and closed. |
| Find ▸ Find… from the menu, then a toggle and Find Prev? | **A re-search, then a step back.** |
| Does the console in the find panel's place leave the query alone? | **Yes** — no string of look-alike copies. |
| Does the hidden line stay hidden after every kind of press? | **Yes** — a `…` after the title of the search's page, and nothing else of it. |
| Emptying the field: a one-frame flash? | **None.** |
| Edit ▸ Undo from the menu with a search up? | **The tab repairs itself, the `…` is back at once, and the panel still works without typing first** — one *"is not one line per page any more -- rebuilding it"* line. *No longer the route (the dev rig, 2026-12-11): since the better undo (2026-12-07) Edit ▸ Undo in a PDF tab is swapped for the mark undo and never reaches the buffer; File ▸ Revert File, Reopen with Encoding or a foreign edit rebuild it (the row* A buffer repair keeps its page *below).* |
| Does anything step by itself while PdfPane edits the hidden line? | **No.** |
| A click far from the search's page line, then an arrow key? | **It jumped, and both halves are fixed (2026-09-23).** The rig reproduced it on a running 4213 and named the cause: `left` and `right` were the only bare keys in a PDF tab reaching a command of Sublime's, the caret is parked on the match's page, and Sublime scrolls to reveal it *before* telling the plugin, so the post-scroll reading was taken for yours. Now `left`/`right` are `pdf_pane_scroll`, and a landing after a revealing command (`move`, `move_to`, `expand_selection` — measured; `select_all` measured NOT to reveal) restores to where you were. Re-check open in §8c, with the two cases left: a modified caret key, and a tab with no search up. |
| A match in the lower half of the last page? | **The view goes there once and stays**, with no *"a view restore lost its retry too"*. |
| In selection, on and off? | **It bit:** *"not reacting on it. Instead, The buttons don't act anymore, as (I guess) Sublime is stuck in the current selection"* — the guess was right, and both halves were fixed (what the tab said, and the fallback it must not fire). Nothing is left to re-check: with In Selection on, Sublime's own find lands nowhere in a PDF tab (the dev rig, 2026-11-14), and the line the tab said was deleted by your decision (2026-12-01; `PLAN.md`, *His decisions of 2026-12-01*). |
| A double-click across the fold, and a triple-click on the host line? | **Strays, no `act`, and the `…` stays one `…`.** |
| ctrl+c and ctrl+x on the host line? | **Refused with the sentence, and the clipboard kept what it held** — so Sublime does let the hook replace `copy` and `cut`, and README's bullet stands. |
| The five fold keys with a search up? | **None of them does anything** — the ring shows `fold` and `fold_by_level` answered with `pdf_pane_ignore`, so README's fold bullet stands. The same run caught a fallback he could not reproduce; `PLAN.md` explains it. |
| ctrl+h in a PDF tab? | **The find panel opens — and the bar said nothing:** *"nothing in status bar"*. Sublime's own *"N characters selected"* took the transient line as soon as the decoys were parked; on a keyed status since 2026-09-23. Re-check open in §8c. |
| ctrl+i and shift+ctrl+i in a PDF tab? | **They open the find panel.** In the field they are Sublime's own: *"inside the find panel it opens the original again"*, and *"nothing prevents me from opening it in a non-PdfPane Tab and switching to the pdf tab then, same for replacement"* — two seams, both his call, in `PLAN.md`; what "the original" was is open in §8c. |
| alt+f3 with the focus in the tab and in the field, panel open and closed? | **The field's query from the first page**, and `find_all_under: answered with a replacement` for the press in the field. |
| ctrl+d (Quick Add)? | **Refused with its sentence, and nothing selected.** |
| Where does typing search from — does the first letter land? | **It lands, on 4213**: one landing per letter, decoded `predicted=True`, at `(4, 5)` (the rig, candidate runs `20260923-013031` and `-013142`). §8d's premise *"The first letter never lands"* was 4200's, and two boxes rested on it. |
| When does Sublime report a selection change? | **Inside the same turn of the main loop as the keystroke** — the modification, `findui.typed`, all four widgets' selection moves, the tab's own move and the decoded landing share one frame over 5.85 ms; the next frame is 12.1 ms later and starts with PdfPane's 0 ms restore (rig `20260923-013313`). That retires `Viewer.busy()`'s *"which nothing has measured"*. |
| Does Sublime ever apply a find without reporting its landing? | **No** — five Find ▸ Find Next presses, five landings, panel open (`20260923-014547`) and closed (`20260923-015414`); his own button clicks in §8c agree. The same menu item arrives as a **window** command when the panel has the focus and as a **text** command when the tab has it. |
| Has Sublime scrolled already when PdfPane hears the landing? | **Yes** — 447 px away vertically for a typed landing, and 695 px ACROSS for a menu Find Next. What PdfPane reads inside the landing is Sublime's post-find position, not the reader's. |
| Does `on_modified` fire once per typed letter? | **No — the letter is written into FOUR of Sublime's buffers**, and PdfPane heard two of them (`find:input` and `incremental_find:input`) until 2026-09-23, so `findui.typed` ran twice per letter, 1.8 ms apart. All twelve panel widgets exist before ctrl+f is ever pressed. The other changes (a select-all then a letter, a paste, ctrl+z, the history arrows) are answered on the dev rig, 2026-12-11 (below); an IME commit is yours, §8d. |
| After the field is emptied, does the next letter land? | **Yes, exactly as the first one does** (rig `20260923-013410`). |
| Folding what is folded already: do the two selections differ? | **No.** `view.fold()` on a folded region returns `False` and moves no selection — caret inside it, or spanning it — and `unfold()` answers a list of Regions, not a bool. Measured with no find panel open. |
| Can a PDF tab scroll horizontally, and how far? | **The furthest x is `layout_extent − viewport_extent + 17`** — 4 px even at fit-width, where the arithmetic says none — and where nothing scrolls sideways Sublime does not clamp x at all. The `[panel]` half is open in §8d. |
| The real bottom, and does `layout_extent` lag a zoom? | **`viewport_position()[1]` equals `layout_extent − viewport_extent` to 0.0 px**, at five zooms and with a horizontal scrollbar present (which costs exactly 15 px of viewport height), and `layout_extent` has already moved when the zoom command returns. `viewport.py`'s *"How much a little is was never measured"* is corrected. |
| Is a View a new object every time? | **Yes** — `is` is False, `==` is True, `hash()` agrees, and a set of the two holds one element. |
| Does PdfPane's own `show_panel` reach the command hooks? | **Yes** — every ctrl+f over a PDF tab logs `on_post_window_command saw show_panel`, right after the find widget activates. Measured with one window and one tab; the re-show after a tab switch is still open in §8e. |
| Does the right-click menu drop the text entries over BLANK paper? | **Yes** — confirmed 2026-09-11. Word, Line, Sentence, Paragraph, Highlight and *Open the source* are all gone there; Copy keeps *All text on this page* and the note is still offered. |
| …and bring them back in the gap between two rows? | **Yes** — the gate uses the same snap as the press. |
| Does that gate work on an ordinary PDF, not only a SyncTeX one? | **Yes** — every document has indexed on open since 2026-08-29. |
| And before a page's index has arrived? | **The entries are shown**, as designed: not indexed yet is not "no text". |
| What does the menu offer over a figure, and over a table? | **A figure: only *All text on this page*. A table: the text entries**, which is right — a table is text. His follow-up ideas, Copy ▸ Table and Copy ▸ Image, are recorded in `PLAN.md`. |
| Does Sentence on a list without full stops hand over several items? | **Yes, it bites** — confirmed 2026-09-11 on a real document: several items, bullets included. The 2026-08-29 decision to leave it was waiting for exactly this evidence. A finding, not fixed; `PLAN.md` has it. |
| Does `ctrl+z` on a mark saved this session queue its removal, and a second `ctrl+z` call it off? | **Yes.** His follow-up: the undo/redo system could become better — to explore, recorded in `PLAN.md`. |
| Does a long note's tooltip end with *click to read the rest*, and open in full in the panel? | **Yes.** |
| Is a PDF with no annotations untouched — no hands, no tooltips, nothing read? | **Yes.** |
| Does a pending mark survive a plugin reload? | **Yes** — it is mirrored onto the view's settings for exactly this. |
| File ▸ Save on a copy: same pages, same page, same spacing, and does Reload keep both? | **Yes.** |
| Does the save net catch a save from his own binding, on a copy? | **Yes.** The mark was written (152 annotations, one more), the save *"reached this tab and the refusal did not take it"* (the console's words then; reworded 2026-10-24, PLAN), the file was snapshotted, and the save was diverted — 279 bytes to a temp file, the PDF never opened for writing. The watcher's `reloading` and the buffer rebuild after it are the known tail, accepted 2026-08-29. |
| Does an escape pressed in another tab reach that tab rather than the prompt? | **Yes.** |
| Does the row merge keep a table's columns apart? | **Yes** — *"tables look normal"*. |
| After a rebuild, does forward search still work? | **Yes** — the index no longer stalls. |
| A path containing a folder like `page12`? | **Fine.** |
| Does `width` apply in a phantom on OUR prompt too? | **Yes, to the pixel** — `element 'input:input'`, a 40 → 160 px cell moved `layout_extent` 136 → 256. And the wide run's height stayed **80**: it replaced the narrow row instead of stacking, so the PhantomSet fix holds in the editor. |
| Can two controls in the prompt each be clicked? | **Yes** — `CLICK pdfpane:probe/left` and `.../right`, each with its own href. |
| Is the console silent when a PDF opens, i.e. does the page syntax parse? | **Yes** — only *"PdfPane: outline: 4 entries"*. |
| Are the page numbers dim, and do they follow a scheme change? | **Yes** — the applied scopes read `text.pdfpane comment.line.page-number.pdfpane`. |
| Does a left click in the strip between pages still focus the pane? | **Yes.** |
| Is `Layout.chrome` intact after the syntax change — zoom, scroll, and a right-click lands on its word? | **Yes.** |
| Do Reload and a deliberate buffer clobber still repair with the syntax assigned? | **Yes.** |
| Can a phantom sit on the LEFT of the find prompt, with typing to its right? | **Yes, and it does not move** — confirmed in the editor 2026-09-08 on PdfPane's own prompt. `Region(0, 0)` holds under typing, so a control there never needs re-placing. That removes the one complaint the M7 design note had about controls in the prompt (*"has to be re-placed as the query changes"*), and makes a left-anchored chip row **better** than the end-anchored design already recorded, not a fallback. |
| Does the input panel's box grow on shift+enter? | **No — measured 2026-09-08, and the two halves disagree, which is the finding.** The CONTENT grows exactly 18 px per line (`layout_extent` 19 → 37 → 55 → 73), and shift+enter really does reach the widget. The BOX does not: *"no matter how many lines I add, the panel does not grow. I also don't get a scroll bar, I need to use my arrow keys or mouse+text_select."* So a multi-line note is typed and edited **blind**, one line visible at a time. The console alone would have said yes. |
| Does anything of PdfPane's leak into a plain input panel? | **No.** The probe's panel sets no `pdf_pane_find_prompt`, and shift+enter inserted a line break rather than being taken by the find prompt's binding — the three-layer mark discipline holds. |
| Does an explicit `width` apply to an inline-block in a PANEL phantom? | **Yes, exactly — measured 2026-09-08 on Sublime's find panel.** A 40px cell and a 160px cell differ by 120 declared px and the panel's `layout_extent` differed by **120.0**, pixel for pixel. The eye agrees: three rows of the same cell form one continuous column and every second column starts at one x. So the find prompt's mode chips get a real fixed-width column, and the padding-only fallback is not needed. |
| What are the page-number line's "two dependents"? | **Its rendered HEIGHT and its position, not its legibility.** The height IS `Layout.chrome`, from which every page offset, scroll target, anchor and click-to-page mapping is derived; the strip it occupies is the only real buffer space in the tab, and the one place a left click reaches Sublime. So it can be recoloured and nothing else — a `comment` scope in a package-local syntax, which every colour scheme dims for free. |
| Is the page number still the fallback for a page that fails to render? | **No, and it had not been for weeks.** `page_html` falls back to the placeholder, and `self.failed` was read in one place — to stop re-requesting the page — so a page that would never arrive was pixel-identical to one arriving in a moment, forever. It has its own sheet and its own status line now. |
| Should Back and Forward be in the right-click menu? | **Yes, and gated** — confirmed 2026-08-29, both show and hide correctly. The principle he named settles the whole menu: *"it is a 'Context' menu, not the command palette."* The palette is searched by name and lists everything; the menu is read in place and shows only what applies here. The palette entries are unchanged. |
| Does indexing every document on open cost anything a reader notices? | **No** — checked on a 782-page file, with the call disabled and enabled. "Speed feels same because the initial load takes some seconds in both cases." The index runs on the text worker in chunks of 64 pages and disappears into a load that was already seconds long. The fallback if a bigger one ever stutters is to sweep outward from the viewport rather than front to back. |
| Does Copy ▸ Sentence come back whole across rows? | **Yes, confirmed against a real thesis 2026-08-29** — row breaks gone and a typesetter's hyphen rejoined. |
| Does it survive `z. B.`, `Abb. 3`, `Dr. Müller`, `3. Kapitel`? | **Yes.** A terminator ends a sentence only before a CAPITAL, and never after a digit, a single letter or one of fifteen abbreviations. Tell me any that still cut short and the list grows. |
| Does a real hyphen survive a row break? | **Yes** — `E-Mail` keeps it. Only a break followed by lower case is rejoined, which in German is close to exact both ways. |
| Is a stext block close enough to a paragraph? | **Confirmed on a two-column page and on headings.** A heading comes back alone; a column can come back whole. Figures and tables are still open, above. |
| Does Save As write an annotated copy? | **Yes, confirmed end to end 2026-08-29.** The dialog opens first time, the copy carries the mark, the original reads clean, a second Save As offers the COPY's name, `ctrl+s` on the copy commits in place, and a read-only target is refused by Sublime before it reaches us. |
| Does `set_name` clear `file_name()`? | **Yes, measured in the console** — `before '...nametest.txt' ''` / `after None 'zzz'`, the same on an ordinary opened file and on a PdfPane tab. So naming a tab detaches it from its file and every caller must retarget after. It is what broke SublimeLinter's `on_post_save_async` on `open(None)`. |
| Why did a keystroke within a second of a save do nothing? | Sublime **watches the file a view is pointed at**, and the marks were written into the document while the tab still named it — so the watcher reloaded a second later and took the command with it. Diverting before the write fixes it; the reload still comes and no longer swallows anything. |
| Do a retarget's load and the watcher's look the same? | No, and the difference is the whole diagnosis: a retarget's load **does not report as a reload** (`on_reload` never fires) while the watcher's prints `reloading <path>`. |
| Do the 2026-08-28 correctness fixes hold on a fresh profile? | Yes, three of three. `ctrl+s` over a mark writes with **no Save As dialog** and `ctrl+z` brings it back; `ctrl+shift+s` named the count and wrote nothing — superseded 2026-08-29, when Save As learned to write a copy and the key was unbound so Sublime's own runs; an edited note survives the first keystroke. |
| Does refusing File ▸ Save As work? | **No, and it never could.** `prompt_save_as` is dispatched as a command and still reaches neither hook, exactly as `save` does. Refusing was the wrong goal anyway: both File entries should use our own save logic — `PLAN.md` item 2. |
| Does Sublime rename the view before or after `on_pre_save`? | **Before** — measured with `log_commands`, the hook saw `pdf_pane_path` and `file_name()` pointing at two different files. So a Save As **can** be told from a Save, by the comparison `_pdf_of` already makes, and the *save a copy* feature is unblocked. |
| What did a Save As do before that? | Nothing, and then damage. `_pdf_of` returned `None`, so no flush, no snapshot and no diversion — and Sublime wrote **223 bytes of ` 1 / 28`** into a file called `.pdf`, over whatever was at that path. The original was untouched. |
| Does a note on top of a link steal the press? | It did, and no longer does — `click()` asks `annot_at` first. Only annotations carrying text get that far, so a bare highlight over linked text still follows the link. The tooltip half is open, above. |
| Does PdfPane show who made a mark, and when? | It does now. `/T` and `/M` were never read — the script asked for kind, rects, contents and colour and stopped. Both surfaces carry a byline, the panel spelled out with the time of day, and an edit still changes the annotation in place. Confirmed in the editor 2026-08-28. |
| Why was the note's first line easy to miss? | The heading ran on after a colon, so with a byline the note began mid-caption. The heading takes its own line now, byline or not. |
| Do regions draw on the minimap? | **Yes, measured** — the claim had only ever been inferred from `HIDE_ON_MINIMAP` existing as an opt-out. Four sets, one carrying that flag as a control: the three ordinary sets appeared, the flagged one did not. `DRAW_NO_FILL` leaves an outline; a second scope is a different colour. |
| Is a minimap mark worth having at all? | **No, and the idea is closed.** The minimap renders the BUFFER; a phantom is drawn between lines and never appears there. So a mark can only land on the `xx / xx` line — nine characters wide, one line out of hundreds. Built, looked at, reverted the same day. |
| Can a minimap mark be clicked to reach it? | **No.** The minimap is a slider: a click steps the view in that direction, a drag scrolls. So a mark is an indicator the reader scrolls to, never a target — and they are small. That decides what a document map can be, not whether it is possible. |
| Do annotations made elsewhere read correctly? | Yes, all five checks, 2026-08-28: the tooltip wraps near the pointer, a click opens the panel and reuses it, a removal strikes through and commits on `ctrl+s`, an edit changes the text in place, and a note's own line breaks survive into tooltip, panel and prompt. |
| Why did the note panel look highlighted? | Sublime's `replace` leaves the selection over what it wrote. Cleared now — a reading surface selects nothing until the reader does. Same shape as the note prompt arriving fully selected. |
| Does the interim Save As guard hold? | Yes, confirmed in the editor 2026-08-28. Nothing is written to the chosen path, the status bar says why, the tab comes back on the original document at the page you were reading, and `ctrl+s` afterwards still commits marks normally. |
| Does an encrypted PDF prompt for its password? | Yes — after a fix. `except PasswordRequired` failed to catch one, because Sublime reloads modules singly and `importlib.reload` makes new class objects: the imported name was the *previous* class. Every renderer exception is named through the module now, and `test_wiring.py` fails the build if any module catches another's by a bare name. |
| Do password prompts follow the tab in front, on the built package? | Yes, dev rig, 3 runs each, 2026-11-01: one prompt at a restart, for the tab in front; a switch takes it down and asks the next; Escape keeps the tab; Reload and Open ask; with Find up the refusal says to close the panel; a side-bar preview takes the prompt down; nothing raises on a closed view. Details: `PLAN.md`, K2's pwfocus entry. |
| Why has that document no working hyperlinks? | It has none. Zero `/Link` annotations — not the encryption, not the permissions, both measured. Printing to PDF flattens them. `mutool show … grep \| grep -c "/Subtype */Link"` counts them without PdfPane. |
| Does reopening walk the page backwards? | It did — a ratchet: the restore parked on the boundary between two pages, and `chrome` is an estimate until Sublime's first real layout reading moves every offset. Jumps land on the top of the page's *image* now. |
| Why did Go to page never hear its `enter`? | Sublime keeps **one** input-panel view per window and hands it to every `show_input_panel`. Our prompt's mark was left on it. Three holders now: the mark comes off every close route, commands ask the live prompt whether it owns the widget, and a stray mark is erased when the widget takes focus. |
| Does File ▸ Save reach `on_text_command`? | **No** — measured with `log_commands`. The menu's Save never reaches the hook (measured for Save on 4200; on 4213 Print reaches it), so the refusal is a blacklist of command names and the guarantee lives in `on_pre_save`/`on_post_save`. The write is now *diverted* to a throwaway file rather than undone. |
| Does putting the tab's name back clobber the buffer? | Yes, and Sublime does not call it a reload. Three holders: the diversion repairs after the retarget, `PdfPane: Reload` rebuilds whenever the shape is wrong, and a tab repairs itself on activation. The shape check is on `poll()`'s tick, **before** any measurement is read off it — `calibrate()` was being handed a clobbered buffer's height. |
| Did the find entries ever work on a find input? | **No, and the old "it works" line here was wrong** — carried forward unchecked into this index on 2026-08-28 and caught the same day from the editor, which showed only Sublime's cut/copy/paste. Sublime merges menu files by NAME, and a widget uses `Widget Context.sublime-menu`; ours were in `Context.sublime-menu`, which a widget never reads. They are in the right file now, and `Context.sublime-menu` is deleted: a PdfPane tab names its own, a widget names Sublime's, and an ordinary file should see nothing of ours. |
| Does every menu entry appear only where it applies? | Yes, confirmed over a word, a link, a highlight, a note, blank paper and the grey margin. The gate is `is_visible()` and nothing else — a menu item has no context key — and it holds down to the Poppler case, where all that survives is `Copy ▸ All text on this page`. |
| Do the find entries reach a find input, with ticks? | Yes, once they were moved to `Widget Context.sublime-menu`. And **`"checkbox": true` does render in a context menu** — the open unknown when they were built. The three modes carry a tick when on; the three actions carry none. |
| What does a Poppler tab offer? | One entry, and that is correct: no searching, links, annotations, outline, dark mode (now: the scheme, readable and invert appearances) or SyncTeX, so every other entry would have refused. It was indistinguishable from broken until the tab started saying `view only (poppler)` in the status bar and naming the six in the console. |
| Can a package-local file replace the whole context menu? | Yes. Setting `context_menu` to `PdfPane Context.sublime-menu` on the view replaced Sublime's menu outright — no Cut/Copy/Paste, no Goto Definition, no Sublime Merge. It was undocumented for a package-local file. That is what lets a PDF page carry only entries that mean something over an image. |
| Does the click event survive a submenu? | Yes — a command nested in `"children"` gets the same `{x, y, text_point}` as one at the top level, so `Copy ▸` can know what it is over. |
| Does an empty submenu hide itself? | **No.** A parent carries a caption and no command, so nothing can gate it, and it is drawn with every child hidden. Children ARE dynamic — each is a real command with `is_visible()`; the parent is the exception. Hence `All text on this page`, keyed to the page being read rather than the one pressed, so it is right even over the grey margin. |
| Do the find panel's buttons dispatch anything? | Nothing at all — the log is empty when you click them. They cannot be repaired, which is why the find UI is `show_input_panel` and why the actions moved to the right-click menu. |
| Can a find input carry a phantom? | Yes. `LAYOUT_INLINE` renders on the same line and the input stays one line tall; `LAYOUT_BLOCK` grows it. A click reaches us, typing is unaffected, `enter` still walks. So controls in the prompt are a decision, not a question. |
| Does a `title` with a newline render one label per line? | Yes — it is what lets a tooltip hold a whole note, and the tooltip is the only text this package can place near the pointer. |
| Does a press on a phantom report where it landed? | Yes: `{button, modifier_keys, x, y}`, shift included. That is what unlocked M8 and deleted the arming machine. |
| Does a **menu** invocation carry coordinates? | Yes — and an undocumented `text_point`, whose row is the page. So a menu item can act on the word that was right-clicked. |
| Does a `button1` mousemap fire over a page? | No, anchor or not. Button **2** does, with coordinates, and a `press_command` on it pre-empts the menu — so the plain gesture must stay Sublime's. |
| Does a right-click focus the tab? | From any pixel, page or grey margin. That is why the left-margin focus strip was deleted: *"nobody will notice it anyway"*. |
| Can a popup be the table of contents? | **Withdrawn, not measured.** `update_popup` takes content only, so a popup can never be re-aimed; the only focus-loss preservation in the API is auto-complete's; and the placement fix is build 4121, above our 4107 floor. The three probe commands stayed in the self-check as platform measurements (gone with it since the status-report build, 2026-12-11; `f80dbad:core/selfcheck.py`), but nothing waits on them. |
| Does a written annotation show in other readers? | Yes — confirmed in another reader 2026-08-27, so what PdfPane writes carries a usable appearance stream and nothing has to build `/AP` by hand. |
| Is the build floor high enough for the mousemap `"context"` key? | Not needed. `Example.sublime-mousemap` is a file to copy, not shipped behaviour, and it carries the caveat: the key needs build 4151, and a reader on 4107–4150 is told to bind an unused gesture. |
| §8f's `[rig]` box: a project window with its own scheme, and a PDF tab in a second window without it — does each wear its own window's scheme, with no repaint on switching? | **Yes, with box 25** (landed 2026-10-15): on the dev rig, the project window's PDF tab wears Monokai's pair file and the plain window's Mariana's, in every read over three window switches, 3 runs of 3; the recording shows each window change once, when it is raised, then no repaint for 5 s. 47589c7 wore Mariana in the project window. `docs/PLAN.md`, item 1, step 4, *"Box 25"*. |
| Copy ▸ Image's J2 (the dev rig, 2026-11-12): what goes on the clipboard? | **PNG, then CF_DIB, then Windows' own CF_BITMAP and CF_DIBV5; no text** — the opaque picture exact, the soft-masked one within premultiplied rounding; the data stays after the window and the worker are gone; no hang after a text copy. |
| J4: a ctrl+c on text during a 24 Mpx copy? | **"the clipboard changed while copying"**, and the text stays on the clipboard, 8 of 8. |
| J5: does a window flash during a copy? | **No** — no window of any program, no pixel changed, 10 of 10. |
| J6: the cost? | **1.6 Mpx in under 1 s, 24 Mpx in 8–9 s**, about 150 MB more memory at 24 Mpx, given back; scrolling unaffected; typing stalls ~0.5 s now and then as a 24 Mpx image reaches this machine's clipboard, without PdfPane's code too. |
| J6 on pgfmanual (the dev rig, 708d22f)? | **No stall** — its own pictures (0.13 Mpx, it has none larger) copy in 0.7–0.87 s with the plugin host +0.5–2.8 MB; a 1.6 Mpx picture in a document of its size (a stand-in: pgfmanual with a 1.6 Mpx page added) in 1.25–1.5 s, +10.5–13.9 MB; typing and scrolling during a copy never over ~100 ms on 4215 (4213: time, memory and heartbeats only). |
| J7: the transfer at 24 Mpx, 9p or WSL `/tmp`? | **WSL `/tmp` is ~1 s faster** (6.4–6.9 s against 7.9–8.5 s), neither under 3 s; the built one (9p) stays until decided. |
| J8: where does Image appear? | **Where the gate says, 28 of 28**, the far clone included; after a recompile ~0.8 s after the page is drawn, up to 3.5 s far into a long document. |
| J9b: right after a ctrl+c elsewhere, WSLg running? | **Copied 20 of 20**, no busy line. |
| J2b (the dev rig, 2026-11-13): does the transparent picture paste like Paint's own copy? | **Yes** — pasted onto a blue canvas in Paint, ours and Paint's agree within 1 level on all 256 pixels, faint where the picture is faint, no white or black; RichEdit, WinForms and WPF read both the same (on white). Snipping Tool and Win+V not tried. |
| Typing says no "In selection" (the dev rig, fa-isel2, 2026-11-14, 4215 and 4213)? | **Yes** — no line in any typed or pasted query with In selection off (a39b3cb posted it 2 to 4 times per query, the same keys); each query searched. The line's true case could not be produced live: with In selection on, Sublime landed nowhere (*"Unable to find … in selection"*), so it stands on the harness's positive controls. |
| The section drop, Part 1, on the build (the dev rig, 6653b4b and 9a35d75, 2026-11-21, 4215 and 4213)? | **Yes, after one fix** — SD-1/2/3/5/6/8 pass on 6653b4b: the § never leaves the bar through 16 rebuilds, a renamed section changes at the landing, a fresh open pushes once with the § in the titles, a killed walk still opens. SD-4b failed there (big20k's 20,000-item outline: `loadOutline()` ~7.7 s over 9p, the landing ~8 s later, the outline read twice); 9a35d75 skips the walk past 3 s, and the re-check read it once, landing as master within the drive's noise, pgfmanual still walking. SD-7b documents Part 2's case. PLAN, *The section drop after a rebuild, Part 1*. |
| Outlines of damaged PDFs on the build (the dev rig, 9681c35, 2026-11-21, 4215 and 4213)? | **Yes** — OT-1: B's pages show no §, the panel's last row says nothing more can be shown and its pick leaves the reader where it was (same page and y, Back stack unchanged); a second fixture with a deeper cut kept the prefix's § before it. OT-2: M3's hole shows no §, the page after it its own. OT-3: pgfmanual, verify and rotated-and-large — 20 of 20 sampled pages equal a destination-sorted read computed from an independent mutool walk (rotated-and-large's 9 pages where master named "Part II" among them); the panels' rows equal the walk in outline order. OT-4: a plugin reload reads the outline through the worker, the same § on every page. Master, the same reads: 9 of 12 damaged pages wrong. PLAN, *Outlines of damaged PDFs (Part 2)*. |
| RIG-EX1: does a normal exit leave no scratch folder and no print lock (the dev rig, 86dc5f4, 2026-11-22, 4215 ×3 and 4213 ×1)? | **Yes** — after each `run_command('exit')` (nothing reaped) the run's private temp held neither the `pdfpane-mutool-*` folder nor the `pdfpane-instance-*.lock`; master 56735f1's control left both. PdfPane's `on_exit` ran first of the listeners, printed nothing (the exit's captured output empty, 5/5), atexit still never ran; `on_exit`, a `set_timeout` callback and a rig step share the plugin host's MainThread (4215 and 4213), so `open_it`'s premise holds; 4213 dispatches `on_exit` at a real exit as 4215 does. PLAN, *Sublime's exit*. |
| F15 on the dev rig: does a PDF of another WSL distribution get refused, and does the default's still work (f15-min 452637d/bcf689e, 2026-11-23, 4215 and 4213)? | **Yes** — R0 the ask 176-206 ms; R1 a drive-path PDF asks nothing (print too after bcf689e); R2 four spellings of the default's share open and save in place; R2s synctex both ways through the share; RW a Windows mutool opens and saves in place on the share; R3 S1/S3/Save As on real surfaces, no run names the document; R4 S2 in WSL's words, asked again; R5 print adds no ask. Record: PLAN's F15 section. |
| Close Selected S1-S3 on the build (the dev rig, e8f2280, 2026-11-24, 4215 x3 + 4213 x1 per arm, master 8851cb7 as the control)? | **Yes** -- S1: the list ends, its tick stops, Find All again opens a new results tab; S2: Enter lands in the clone, no "not ready yet"; S3: the clone gets 91 `(old)` labels, the `(old)` name and the frozen header; master still shows each bug; ctrl+w controls good. Record: PLAN's *Close Selected Tabs runs Find All's close handling*. |
| The forward line on the .tex on the build (the dev rig, ffbed54, 2026-11-24, 4215 + the core rows on 4213, master 903d550 as the control)? | **Yes** -- RF1-RF13 pass: the `.tex` bar shows the answer ~0.3 s after the press for 6 s (success, 'not part of' + one console line, a timeout, a missing sidecar, one group, a second window, a fresh open 0.8 s, a word selected, presses out of order, a plugin reload erasing it, keep_focus false, the stale caveat whole at 1920 px (459 px), a PDF reload erasing it); master never writes it. Record: PLAN's *Forward search's answer on the .tex*. |
| The short F15 bar lines and E10K on the build (the dev rig, 45756c3, 2026-11-24, 4215 x2 + 4213 x1, master 372b606 as the control)? | **Yes** -- every refusal's bar line whole at 1920 px (open, kept tab, reload, the changed-on-disk reload, SyncTeX, Find All's header, S2, S1m by plant), the whole sentence on the console in the same event, no wsl.exe for any refusal; a clone whose load fails freezes 'could not be opened' / 'went missing' with its way on (garbage, locked, missing, the F15 refusal); a real ctrl+w still 'was closed'; master says 'was closed' for all four and cuts the long lines. Record: PLAN's two sections. |
| D1b on the build (the dev rig, 6c5b24b, 2026-11-24, 27 runs, a mutool oracle first, master 84a73af as the control)? | **Yes** -- all six section-18 boxes: D1B-pal 'page 8, match 2 of 2' / shift+F3 'page 7, match 1 of 1' (4215 + 4213; master 'page 1'); D1B-copy and D1B-fix as the oracle; D1B-short's session id unchanged in every arm; D1B-park 'page 9, match 1 of 1'; D1B-long parked and +0.2 s 'page 71 ... (skipped 125 pages that were not indexed yet)' (the window to chunk 2: 5.06-5.30 s; its window-closed branch not reached). The fix round after it (rename to `old_match`, one past-the-end helper) changes no behaviour. Record: PLAN's *F3 after a reload goes on from the old match*. |

| [dev rig] E10 on the build: once the heir a parked list moved to is closed (Close Selected Tabs with the results tab in the other or the same group; ctrl+w), does the results tab read `frozen: as read before c.pdf was closed (…)`, its subscription gone, `_LIST_HEIRS` empty, also 6 s later? | **Yes, 12/12** (the dev rig, master 372b606, 2026-11-24, jobs cs-e10-other, cs-e10-same, cs-e10-ctl, each 4215 x3 + 4213 x1): after the original closed the 'moved' line as before; after the heir closed and 6 s later the frozen foot, the subscription gone, `_LIST_HEIRS` [], the tab named '(old)'. The exit-close rig's e10-real / e10-plant (the heir closed by `view.close()`) were not run: the same rig measured `view.close()` firing on_pre_close and on_close as ctrl+w does. Record: `~/.claude-scratch/pdfpane/closecmds/README.txt`. |
| C6 on the build (the dev rig, 96ecb13, 2026-11-24, 38 runs alternating with master a743db1, 4215 + 4213, a loaded machine)? | **Yes** -- R-C6-1 pgfmanual: links push 13-21 ms (master 409-643), zoom html 39-51 ms (330-491), the hold after a reload 0-49 ms (1.8-2.1 s), after a zoom 449-621 ms (1.6-2.3 s), three single-run misses under load reported, not judged; R-C6-2 big20k within +-10 % or cheaper; R-C6-3 0 CHECK/census failures, extents equal to master's in 49 groups; R-C6-4 a far page before its raster shows 0 bands and 0 anchors (master: hits and 23-48 anchors on blank paper), then raster, bands and anchors in ONE push, the cap line 'at most 500 of them marked', the pending mark on an evicted page shown; R-C6-5 real link presses follow in the tab and a Split View clone, both builds. Record: PLAN's *A page's bands come with its picture (C6)*. |
| A reload to a shorter PDF on the build (the dev rig, 12aef6d, 2026-11-24, 4 runs, 4215 x3 + 4213, master d27ee22 as the control x3)? | **Yes** -- no 'could not render' on the bar or the console, no 'Page X / N' with X > N in the status log, the clip's bar only 'Page 8 / 63  100%' then 'Page 5 / 5  100%'; the control shows both lies in 3 of 3 ('Page 8 / 5' logged; 'could not render pages 6, 7, 9, 10' 339-374 ms on the clip); a page mutool really refuses (verify.pdf 65-69, page 5) still says 'could not render page 5' and 'this page could not be drawn'. A bar change shorter than a frame can be missing from the clip, so the status log answers too. Record: `~/.claude-scratch/pdfpane/shrink/rig/README.txt`; PLAN's *A reload to a shorter PDF says nothing about the pages it lost*. |
| The budget holds the prefetch on the build (the dev rig, 8faa705, 2026-11-25, 23 runs, master 12aef6d beside)? | **Yes**, RG-1 to RG-6 -- idle 0 renders on every arm; the clone at 128 turns onto a drawn page in either view; at budget 0 every turn waits exactly one render (0.87-1.09 s; the row's bar against master's lucky in-flight batch was the spec's error, L6). Record: `~/.claude-scratch/pdfpane/budget/rig2/README.txt`; PLAN's *The budget holds the prefetch (S1)*, *Rig*. |
| [dev rig] RQ11, PdfPane off or core's import failed (the build e91886a, 2026-12-07, 4215 + 4213)? | **A row IS drawn when core did not import**: a greyed "Pdf Pane Forward Search" first in every text view's menu, a .py included; with PdfPane in `ignored_packages`, nothing. So the boot.py stand-in (design change 12) is built. Record: `openinpdf/rig2.md` (runs oip2-off 231241, 4213 233244); PLAN's *The rig's answers, and the stand-in*. |
| [dev rig] RQ11 on the build a1a3d04 (2026-12-08, 4215 + 4213): does the stand-in hide the row while core's import failed? | **Yes**: no PdfPane row on a .tex, a .tex opened after the break, or a .py (crops md5-identical to the PdfPane-on menus of a .tex without PDF and a .py); healed, the row is back; positive control on e5c2038 shows the greyed row. Record: `~/.claude-scratch/pdfpane/rig-0208/findings.md` (job oip3-off; stills/off-4215, off-4213, off-ctl-4215). |
| [dev rig] RQ12, the Example gesture on `"command"` (e91886a, 4215 + 4213)? | Runs on release with `{button, x, y}`; nothing under the held button; Default's ctrl+shift press does not run (the caret stays); it searches the RELEASE position's line (a drag: where it ends); on an unfocused group it runs with the other view active -- no join, the PDF opens in the focused group. Declared (X-GESTURE-RELEASE, X-GESTURE-UNFOCUSED). Record: `openinpdf/rig2.md` (oip2-gesture 231425, 4213 233425); PLAN, same section. |
| [dev rig] RQ13, `[row, separator]` on a .py (e91886a, 4215 + 4213)? | No leak (pixel-identical with no entry), and the bare row already gets Default's separator below it: none added. Record: `openinpdf/rig2.md` (oip2-menu 230804, 4213 233601). |
| [dev rig] RQ15, the row enabled at the opening and refused at the click (e91886a, 4215 + 4213)? | The menu closes, nothing runs, nothing is said: D6 as declared (a probe row and the real build, the sidecar renamed while the menu was open). Record: `openinpdf/rig2.md` (oip2-menu 230804, 4213 233601). |
| [dev rig] RQ17, a transient .tex as the source (e91886a, 4215)? | A side-bar preview is the active view by menu and key, the PDF joins right of it and the preview stays a preview; a Goto Anything preview is committed by the right click, and the key goes to the overlay (nothing runs). Record: `openinpdf/rig2.md` (oip2-transient 231920, oip2-transient-click 232055). |
| [dev rig] RQ6b, a fixed zoom wider than the half pane (e91886a, 4215)? | The band's x could be out of sight after the join (67 of 602 px visible with the reader at the far right): reveal_rect kept his x. His answer 2026-12-08, "Scroll sideways to it": built on branch `fs-sideways`, PLAN's *Forward search scrolls sideways to the band*; your eye: section 26. Record: `openinpdf/rig2.md` (oip2-zoom 231600). |
| [dev rig] KP-LIVE: no blank page in sight at a recompile (b7c44c3, 2026-12-08, 4215 + 4213, recorded)? | **Yes**, 3 of 3 rebuilds on each build: a 300-page build at p. 150, the page box changes once per rebuild, the old page to the new one 371-974 ms after the copy, no picture between; the control 795d310 shows an all-white page box for 165-194 ms at each of its 3 rebuilds (master's blank on this rig is white, not the scheme's background). The goto's own jump still shows one white picture for 172-180 ms (a navigation, not this box). Record: `~/.claude-scratch/pdfpane/vfy-rig/answers.md` (kp-live 20261208-030655, -030847; the control -031028). |
| The tool map's reopen, the rig arms RP1-RP5 (b7c44c3, 2026-12-08, 4215 + 4213)? | RP1 **yes**: four tabs reopened, each at its old index and page (a hidden tab at index 2 of 4, a .tex and PDF pair, a second window), every window's selections and keyboard as before, +0 to +16 s; RP2 **yes**: the new main.pdf joins the pair, main.tex keeps the keyboard; RP3 **yes**: the clone's API close without the scratch asks "Save Changes?", the reopen's closes ask nothing, the mark carried; RP4 **the premise is false**: inside `close(cb)` the view is in no `window.views()` and no `sublime.windows()`' views (`is_valid()` still True there, False a tick later); RP5 **partly**: the panel stays up and its Enter lands in the new tab, but the keyboard leaves the panel at the reopen and typing goes to the new PDF view until a click into the panel (4/4 on each build; a plain box alone does not). **Settled by the triage** (71d631e, 4215 + 4213): Sublime's own -- on the real route (the palette by keys, with or without a reopen) the palette itself takes the keyboard from an open note or find panel, and with PdfPane off (a plain input panel, the find panel on a .txt) it does the same on both builds; declared under his "no guard against Sublime behavior" (PLAN's *The tool map's palette and reopen*; tri-a 20261208-214509, -220101; tri-off 20261208-215854, -220012, -220950, -221138, -221303, -221528; `~/.claude-scratch/pdfpane/triage-1208/findings.md` (a)). Record: `~/.claude-scratch/pdfpane/vfy-rig/answers.md` (rp-reopen 20261208-032004, -032211; rp3 -032609, -032754; rp5 -032940, rp5b -033318, rp5e -033735, 4213 rp5 -033901). |
| [dev rig] B4, R7: a project with a PDF tab, opened mid-session (b7c44c3, 2026-12-08, 4215)? | **Yes**, 3 of 3: the project's new window shows PdfPane's pages (the PDF keyed, its page lines, the page line on the bar), never the PDF's bytes. The workspace was hand-written, not saved by Sublime. Record: `~/.claude-scratch/pdfpane/vfy-rig/answers.md` (b4 20261208-035935, -040439, -040532). |
| [dev rig] B5, a persistent failure (a complete file that will not open), 10 activations (b7c44c3, 2026-12-08, 4215)? | **Yes**, 3 of 3: a junk PDF complete by the rule, copied over a dirty marked tab, then *PdfPane: Reload*: one console line ("reload of … failed: …"), the bar "changed on disk and could not be read", the tab keeps its pages and its mark; then 10 activations: 0 tool calls, no further line. The line says "reload … failed", not the box's "could not open". Record: `~/.claude-scratch/pdfpane/vfy-rig/answers.md` (b5r 20261208-041051, -041234, -041417). |
| [dev rig] The note panel gives your text back (R40), causes 2 and 3 (b7c44c3, 2026-12-08, 4215; cause 1 recorded at 931130e)? | Cause 3 **yes**, 3 of 3: after another program's edit, Enter says "that note was changed or replaced by another program -- your text is in the console", no panel, nothing written, both texts in the console (on a dirty tab the change is only flagged and Enter writes the edit; ctrl+s then asks Reload, nothing overwritten). Cause 2 (Enter after *PdfPane: Reload*) **differs**, 3 of 3: the panel stays up holding the text, and Enter writes it as an unwritten edit ("note written -- ctrl+s to keep it"); no panel comes back. **Settled by the triage** (71d631e, 4215 + 4213): that Enter came 5 s after the Reload, and writing is right there; Enter right after Reload said "removed or hidden" of a note in the file (3/3 each build), class 1, fixed on `triage-fix` (row 12081; PLAN's 2026-10-24 entry, *R40 cause 2, settled*) -- its live check, §10b's *Enter right after Reload*, answered on the dev rig 2026-12-11 (its row below) (tri-b 20261208-215328, -220517; `~/.claude-scratch/pdfpane/triage-1208/findings.md` (b)). Record: `~/.claude-scratch/pdfpane/vfy-rig/answers.md` (r40 20261208-040929, -043001, -043228; r40c3 -041600, -043123, -043349; r40d -042832). |
| [dev rig] RS-4: a pgfmanual recompile that changes its count (b7c44c3, 2026-12-08, 4215 + 4213, recorded)? | **Yes**: the page line through the read, then the final line on the bar for 183 ms (4213: 209 ms), then the page line. The read took ~0.2-0.3 s, not the box's 1.2-1.6 s (a C: copy with the Windows mutool). Record: `~/.claude-scratch/pdfpane/vfy-rig/answers.md` (rs 20261208-041705, -041955). |
| [dev rig] RS-5: a pgfmanual recompile that keeps its count (b7c44c3, 2026-12-08, 4215 + 4213, 2 rebuilds each, recorded)? | **Yes**: the page line re-set to the same text, no loading line, no final line, no picture change on the bar (on 4215 none in the page box either). Record: `~/.claude-scratch/pdfpane/vfy-rig/answers.md` (rs2 20261208-042246, -042539). |
| [dev rig] R-PS2, a question: 200 `view.size()` calls in a UI callback, the worker idle against looping `pdftext.parse_json` (b7c44c3, 2026-12-08, 4215 + 4213, 3 rounds of 20)? | **Far over 2: `sublime_api` releases the GIL.** Idle ~0.2 ms; parsing with the courtesy off 250-309 ms medians (~1,300×); as built (`YIELD_SLEEP` 1e-4) 0.97-1.31 ms (~5-6×). **The cause, the triage** (71d631e, 4215 + 4213): one GIL wait per short callback -- the worker runs to its next courtesy check (`YIELD_EVERY`, 1 ms), then sleeps 0.53 ms; 200 calls 0.25 ms idle, 1.16-1.58 ms as built; about 1 ms a callback, class 3, declared in PLAN's parse-stall item with its fix direction (tri-e 20261208-215553, -220716; `~/.claude-scratch/pdfpane/triage-1208/findings.md` (e)). Record: `~/.claude-scratch/pdfpane/vfy-rig/answers.md` (ps 20261208-043542, -043835). |
| [dev rig] R-PS3's `sleep(0)` arm, a question (the same runs)? | **`sleep(0)` does not hand over on this host**: the 0 arm's medians 827-1,379 ms, worse than off (250-309 ms), as the model predicted; 1e-4 far under off (0.97-1.31 ms). Record: `~/.claude-scratch/pdfpane/vfy-rig/answers.md` (ps 20261208-043542, -043835). |
| [dev rig] R2, W1 on Windows: a pdfunite output on a drive path, a mark, ctrl+s, then Save As (b7c44c3, 2026-12-08, 4215)? | **Yes on every point**: the short refusal both times, x.pdf unchanged, no copy made; the console carries mutool's "Can't do incremental writes on a repaired file", the Save As's naming "a copy of x.pdf", no chained cause, no `saveas-` name. Beside it, the dialog-free Save As left TWO Sublime "Unable to save x.pdf" boxes (the path not found, then the file in use). **The triage** (71d631e, 4215, two runs): one box per save, no retry -- ctrl+s's is "the file in use" (PdfPane's own hold), on every ctrl+s of a repaired PDF with marks; the dialog-free Save As gave "the path not found" in one run and none in the other. Class 2; its fix is OPEN in PLAN's *EOF* section (r2t 20261208-214948, -215140; `~/.claude-scratch/pdfpane/triage-1208/findings.md` (d)). Record: `~/.claude-scratch/pdfpane/vfy-rig/answers.md` (r2 20261208-040028). |
| W1 timed inside a save at 50 and 200 MB (OPEN-W1T; the §10b box *W1 and 15e on the build*'s timing; 71d631e, 2026-12-08, 4215)? | **Yes, faster than 2026-10-20's**: ctrl+s to "wrote", WSL's mutool on a C: copy, idle (load 0.04-0.23), 3 runs each: pad50 1.10 / 1.07 / 1.08 s, pad200 3.90 / 3.88 / 4.03 s (one run each at b7c44c3: 1.12 s, 3.99 s); the 2026-10-20 figures (1.98-2.08 s, 7.02-7.38 s) were taken at load 18-19. Box a2 now says "about 1 s for a 50 MB PDF and 4 s for 200 MB (measured 2026-12-08)" (branch `triage-fix`). Record: `~/.claude-scratch/pdfpane/triage-1208/findings.md` (c) (w1t-pad50 20261208-213043, -213532, -214019; w1t-pad200 -213307, -213754, -214245); `~/.claude-scratch/pdfpane/vfy-rig/answers.md`, OPEN-W1T. |
| RQ10, the row (clip M1, 4215): right-click a line of the .tex -- "Show this line in main.pdf" at the top of Sublime's menu, above "Show Unsaved Changes…" and Cut? | **Yes** -- his verdict on the clip, 2026-12-08: "cool, looks good" (`~/.claude-scratch/pdfpane/openinpdf/rig2/clips/M1-row-4215.mp4`). The box's other half, nothing of PdfPane's in a `.py`, is the rig's RQ13 above (pixel-identical with no entry), not this clip. |
| RQ10, the click (clip M8, 4215): the row with the PDF not open -- the PDF opens beside the .tex, scrolls to the right-clicked line, the band flashes, the .tex keeps the keyboard, its bar says "main.tex:N is on page P"? | **Yes** -- his verdict on the clip, 2026-12-08: "cool, looks good" (`~/.claude-scratch/pdfpane/openinpdf/rig2/clips/M8-row-click-fresh-join-4215.mp4`). |
| RQ10, hidden behind the .tex (clip M9, 4215): the PDF a hidden tab in the .tex's group, the row -- the PDF joins the .tex side by side, no tab moves? | **Yes** -- his verdict on the clip, 2026-12-08: "cool, looks good" (`~/.claude-scratch/pdfpane/openinpdf/rig2/clips/M9-row-click-hidden-join-4215.mp4`). |
| RQ10, greyed (clip M2, 4215): a PDF with no SyncTeX data (`draft.pdf` in the clip) -- the row greyed, "Show this line in draft.pdf -- it has no SyncTeX data", not clickable? | **Yes** -- his verdict on the clip, 2026-12-08: "cool, looks good" (`~/.claude-scratch/pdfpane/openinpdf/rig2/clips/M2-greyed-4215.mp4`). |
| [dev rig] B2, a hot-exit restart with an encrypted marked tab in front: ONE prompt at the start, Cancel, activations, Reload asks, the password opens the same tab (RF-A, 288f0a2, re-run 3f7339b, 2026-10-31/11-01, 3 runs each, real restarts; the record names no Sublime build)? | **Yes**: one prompt, for the tab in front, none in the other window; Escape keeps the tab with its line, and coming back to it from x.txt asks again (by design: another tab's activation clears the decline); Reload says "checking e1.pdf" and asks; the right password opens the same tab with its mark drawn. `ctrl+s` writing the mark was not run here: answered on the dev rig 2026-12-11 (its row below). The box's old "Cancel's re-activation asks nothing" was false. Record: `~/.claude-scratch/pdfpane/pwfocus/rig/README.txt`, *RF-A results*. |
| [dev rig] The rig acceptance of `save-net-314` (R10, R32, R33, R26, R11-R17, R19, R21, R22, R27, R42, R38's restart arm, D-12's alias arm, R28's sweep arm; b2f2dea 2026-10-24, rechecks 8ac7926, 437ae58, 30fe34c and the merged 98572c9 on 2026-10-25, 4213)? | **Yes on every arm, after the rechecks' fixes**: R10 98/98 on C:\ and 6/6 on \\wsl.localhost, the PDF's sha unchanged at every refusal, the hold open in the gap and gone after, the mark written once when cleared (a Windows program's handle on a \\wsl.localhost PDF does not keep WSL's mutool out); R28's sweep 3/3; R32 9/9; R33 3/3; R26 15/15 (its retarget arm's leftover decoy fixed, 3/3 on 8ac7926); R11 12/12; R12 32 runs; R13 15/15; R14 15/15; R15 15/15; R16 (a)'s C box gone on 8ac7926 (R44, 9/9); R17's fresh tab fixed on 437ae58 (18/18; the 98572c9 spot 3/3); R19's 12 Save As dialogs 0 on 8ac7926; R21, R22 recorded; R27 3/3; R42 9/9; D-12's alias arm 15/15; R38's restart arm 6/6 on a CLEAN restored tab (pdf_pane_identity not read, the dirty arm not reached here: answered on the dev rig 2026-12-11, its row below). Boxes were measured before quiet ctrl+s (2026-12-09). Record: `~/.claude-scratch/pdfpane/save-net/v314rig/README.txt`, *ACCEPTANCE b2f2dea*, *RECHECK 8ac7926*, *RECHECK 437ae58*, *RECHECK 30fe34c*, *SPOT 98572c9*. |
| [dev rig] W1 and 15e on the build: R30 (a)-(h) and row 214's two arms (8ac7926, 2026-10-25, 4213, 3 runs each)? | **Yes**: (a) WSL's copy-in reads the held PDF whole, a Windows writer and WSL's `>>` are refused; (b) fstat = stat = the script's `stat` to the ns; (c) framed tails byte-exact to 1 MB; (d) W1 inside ctrl+s 0.16-0.19 s at 1 MB, 0.27-0.33 s at 10, 0.90-0.97 s at 50, 3.26-3.47 s at 200 MB, no ghost window 12/12; (e) a killed wsl.exe leaves no copy and no process; (f) a killed plugin host leaves a half tail mutool still opens (old marks), the next save appends after it; (g) the print's chain and its Cancel clean up 5/5; (h) a 50 MB Save As by W1, the source unchanged; row 214: a Save As onto the 9p spelling of the PDF's folder is refused by Sublime with PdfPane's "could not read" line, onto `\\wsl$` for a 9p PDF the PDF is put back with D-12's line. 14b not run (the box's leftover); the 200 MB frames are your eye. Record: `~/.claude-scratch/pdfpane/save-net/v314rig/README.txt`, *RECHECK 8ac7926*, block 2. |
| [dev rig] 15f: R17 and R17-REAL on the build, ctrl+w, the tab's ✕ and the API close 20 ms into a Split View pair's read-back (437ae58, 2026-10-25, 4213; spot 98572c9)? | **Yes, 18/18** (50 MB and small, 3 each): the hand-over keys and attaches the clone inside the original's `on_pre_close`, no fresh tab, one tab at the end (keyed, Viewer, clean); a note on the heir saved once; the merged 98572c9 by the tab's ✕ 3/3. R45 is yours. Record: `~/.claude-scratch/pdfpane/save-net/v314rig/README.txt`, *RECHECK 437ae58*, *SPOT 98572c9*. |
| [dev rig] 15g: R46, then the CLOSE-SELECTED pilot on the build (437ae58 and 30fe34c 2026-10-25, 4213; the hooks on f364f69 2026-11-24, 4215 + 4213)? | **Yes**: Close Selected Tabs fires no `on_pre_close`/`on_close` for any view (only `on_close_buffer` and the window command's post); its closed views leave `window.views()` at once, `window()` None, `is_valid()` False 11-37 ms later; Close Tab, Close Tabs to the Right, Close Other / Unselected Tabs and ctrl+w fire the hooks; a clone left behind by Close Selected was unkeyed and read-only on 437ae58. The pilot on 30fe34c, 51/51: the PDF never overwritten; Nein -- the clone adopted, its mark back, ctrl+s writes it once; Ja -- adopted, clean; the clone in another group adopted by the poll; a BOM PDF refused, unchanged. Master 7356f85's clone + ctrl+w + ctrl+s overwrote the PDF with 138 B of page lines (3/3) -- the hole 15g closes. "Adoption planted off" was not planted; its stand-in, I1 alone (master-i1 de507ec/b372141, merged at 98572c9), kept the PDF on ctrl+s, Save All and a focus-lost save. Not read: the closed view's settings, `include_transient=True`. Record: `~/.claude-scratch/pdfpane/save-net/v314rig/README.txt`, *CLOSE-SELECTED*, *RECHECK 30fe34c*, *MASTER-I1*; `~/.claude-scratch/pdfpane/closesel/README.txt`, items 2-4. |
| [dev rig] Batch 5, ST-1: a stuck tab's bar after the reload, tab and clone (d2529ba, 2026-11-19, 4215 + 4213, 4/4 per job)? | **Yes**: ST1 -- only the stuck line on the tab and its clone, at +4 s, +7 s and after an activation; ST2 -- the tab: the stuck line and the Save As pointer while its %TEMP% copy exists, gone once the copy is deleted; the clone: the stuck line alone (the pointer lives on the views that carry the key; whether the clone should carry it is your eye). Record: `~/.claude-scratch/pdfpane/find-all/rig/README.txt`, *Batch 5 (d2529ba)*. |
| [dev rig] The fold's RB-9: the in-document link on verify's p. 15 lands on p. 7 (the inline build a27780d, fadfd89, 7ce192e, 2026-11-20/21, 4215 + 4213)? | **Yes**, on every inline build: the bar reads 'Page 7 / 70'. RB-12 stays open. Record: `~/.claude-scratch/pdfpane/find-all/rig/README.txt`, *Inline build (a27780d)* RB-I12, *Inline final (7ce192e)*. |
| [dev rig] Inline pages on the build, RB-I1 and RB-I3 to RB-I14 (a27780d, fadfd89, 7ce192e 2026-11-20/21; RB-I5 re-stated on 2aaf990 2026-11-22; 4215 + 4213 identical)? | **Yes, after two fix rounds**: RB-I1 pitch - image 22 with the shield's Consolas, single hairlines (fadfd89; a27780d's `""` face drew serif at 23); RB-I3 each gap calibrated (gap + 1.014 on a27780d's face); RB-I6 `_title_scale` 1.0, ~10 phantoms a cycle; RB-I7 4/4; RB-I8 never one point; RB-I9 845 at 11 and 14, 54 px a notch, ctrl+= 34-87 ms; RB-I10/RB-I11 every view on its page at +2 and +6 s; RB-I12 plain, double, triple, drag, shift, ctrl, alt, ctrl+shift, alt double, middle and a right-held press keep the caret and view, the tab takes focus, the link lands, Find All's list keeps its clicks (7ce192e; with the right button held, a left double / triple is Default's and changes the selection); RB-I13 ctrl+home to p. 1; RB-I14 one set of N inline phantoms; RB-I5 (2aaf990, the slack dropped): no bar while reading at 9, 11 and 16, a search brings Sublime's horizontal bar, which stays after Escape until the query is cleared, the mark in view with no sideways scroll. RB-I2 and RB-I4 ran only on a27780d's face, and RB-I12's other bound presses (ctrl double / triple, alt triple, the column drags, shift+right, middle with a modifier) were not pressed: the box's leftover. Record: `~/.claude-scratch/pdfpane/find-all/rig/README.txt`, *Inline build (a27780d)*, *Inline fixes (fadfd89)*, *Inline final (7ce192e)*, *Padding (2aaf990)*. |
| [dev rig] Tool paths on the build, TP-1 to TP-7 (9294363, 2026-11-21, 4215, TP-1 also 4213)? | **Withdrawn: replaced by the tool map** (2026-12-05, PLAN's *R-VALUE, paths only*). On 9294363 every arm did as designed (self-check's line not read; the backend read instead), but today a bare `/usr/bin/...` in `mutool_path` / `pdftoppm_path` is refused for a Windows PDF, so TP-1, TP-3, TP-4 and TP-6 describe gone behaviour; the WSL paths go in `wsl_mutool_paths` etc. The tool map's own checks cover the intent: test_renderer's TestToolMap (T15: every R-VALUE cell of the three maps), `toolmap_probe.py`, and the rig's RG3 (`~/.claude-scratch/pdfpane/vfy-rig/answers.md`). Record: `~/.claude-scratch/pdfpane/find-all/rig/README.txt`, *Toolpath (9294363)*. |
| [dev rig] RS-1: does big20k's rebuild say it is loading (6981c91 2026-11-20; b7c44c3 2026-12-08; 4215 + 4213)? | **Yes on 6981c91**: the loading line painted at +2.70 / +2.73 s, the counts, "laying them out..." held ~0.9 s, then the page line once. **On b7c44c3 the read takes ~1.5 s**, under `REBUILD_LINE_S` 2.0, so by design no loading line: the page line, the final line ~135 ms, the page line (both tools). Records: `~/.claude-scratch/pdfpane/find-all/rig/README.txt`, *Rebuild start (6981c91)*; `~/.claude-scratch/pdfpane/vfy-rig/answers.md`, RS-1. |
| [dev rig] RS-3: the locked 10,368-page file's rebuild (6981c91, 2026-11-20, 4215 + 4213)? | **Yes**: the page line to +2.74 / +2.84 s, the loading line to the first count, a count every ~0.25 s, the final line held 247 / 517 ms, the page line; no flip back before the landing; no password asked again. Record: `~/.claude-scratch/pdfpane/find-all/rig/README.txt`, *Rebuild start (6981c91)*. |
| [dev rig] R7 on pgfmanual: Find All `the` at p. 900, the index line, F3, key repeat (0413c6b = master's e1c1e44, 2026-11-16, 4215 + 4213)? | **Yes**: the line "... N of 1,321 pages indexed" rises at every 64-page chunk and ends 34.6 / 33.0 s after Find All (R7 on d69c443: a static line, rows after ~40-45 s); F3 from p. 900 lands on p. 900; 200 Downs end on row 199, none lost. Record: `~/.claude-scratch/pdfpane/find-all/rig/README.txt`, *Find All final build (0413c6b)* 2. |
| [dev rig] R-PS1, the parses stall nothing (beec844, 2026-11-16, 4215 + 4213, against master e1c1e44 in the same hour)? | **Partly; round 2 followed**: worker-parse gaps over 50 ms cut ~85 % (5-7 idle, 15-23 with Find All, almost all 50-86 ms; master 44-63, most 95-140 ms) but not to 0; parse CPU and the index end equal to or better than master's that hour (the bars against 2026-11-15 were not met as written: the machine was slower). The remainder (convoy and GC) was round 2's (R-PS3). The wheel is your eye. Record: `~/.claude-scratch/pdfpane/find-all/rig/README.txt`, *R-PS1 (parse-stall beec844)*, *Stream 5*. |
| [dev rig] R-PS3, the convoy and the worker's GC passes (f4c1a1f, 2026-11-16, and the A/B of ac1b983 2026-11-17, 4215 + 4213, against c80364d in the same hour; landed rebased as 7c8e78a + 73ca549)? | **Partly against its bars**: P:convoy gaps 0 / 0 (c80364d 5 / 7, PASS); API calls of 1 ms+ median 1.54 / 1.51 ms (bar 1.5, missed by 0.01-0.04; c80364d 5.5); gen-2 passes 12 / 11 (bars 10 / 8) and median 37-40 ms (bar 25), missed; P:gil gaps holding a gen-2 3 / 5 (4215 under half, 4213 not); the index end +4.0 / -2.6 % (PASS). The A/B: the GC hooks cut gen-2 passes to 13-14 (courtesy alone 19) with no index cost; the longer gen-2 max (56-64 ms) is the courtesy's (declared (g), class 3). Report: in-Python shares main 21.2 / 16.6 %, async 23.6 / 33.8 %; ~950 yields a job; `sleep(1e-4)` 0.54 ms; `gc.get_objects()` ~99-104 k at +20 s. The wheel is your eye. Record: `~/.claude-scratch/pdfpane/find-all/rig/README.txt`, *R-PS3 (parse-stall round 2, f4c1a1f)*, *R-PS3 A/B*. |
| [dev rig] Q-LC on the build: a real double-click on a link in the panel and in a results tab (0413c6b = master's e1c1e44, 2026-11-16, 4215 x2 + 4213)? | **Yes**: on the link's first and last character the `.tex` opens once at the row's line, nothing selected; the space just after (left quarter) or before it opens too (declared F1, class 3); elsewhere on the row the double-click follows to the PDF. A triple-click in a results tab ends with the `.tex`'s line 5 selected (declared F2). Record: `~/.claude-scratch/pdfpane/find-all/rig/README.txt`, *Find All final build (0413c6b)* 1. |
| [dev rig] RT14's underline through a live scheme switch, the results tab (0413c6b = master's e1c1e44, 2026-11-16, 4215 + 4213)? | **Yes in a results tab**: Mariana, then Monokai, Breakers, Celeste, Mariana switched live with links on screen -- the underline follows at once (Celeste, with no link colour, draws it black), `no source`, `not looked up` and `lookup failed` stay dim in all four. The panel was not switched live: the box's leftover. Record: `~/.claude-scratch/pdfpane/find-all/rig/README.txt`, *Find All final build (0413c6b)* 8; the job `tools/mk_f.py`'s `scheme_shots`. |
| [dev rig] RZ's measurements (find-all v3.18 §12; f7ea55d = master's 7d74631, 2026-11-16, 4215 + 4213)? | **Yes, with one finding, fixed since**: on a fresh reopen of verify and big the extent is whole at on_ready and the view at the remembered page; the locked PDF prompts, then lands; 5a `.tex | results | PDF` with the keyboard in the PDF, kept by the next follows; 5b `results | PDF`; 5c laid out at its final width; 5d the hidden PDF collapses the pair; two presses during a ~2 s load land once on the second row (a ≥ 3 s load not reached); two frozen tabs back to back: the second says `not ready yet`; a declined locked tab is focused and asked; a deep landing stays on screen through pane-width changes. **But** pgfmanual's fresh reopen did not land (its extent at on_ready a prefix): fixed by *Fresh-open landings* (§14, its R8). Record: `~/.claude-scratch/pdfpane/find-all/rig/README.txt`, *Reopen (f7ea55d)*. |
| [dev rig] Fresh-open landings on the build, all but R-f2, R-f3, R7b, R9's refit and RG1/RG2 (50c402a, 2026-11-17, 3 × 4215 + 2 × 4213)? | **Yes**: R1 forward lines at or after the landing (fig 5/5, hidden 5/5, figbig 5/5, main 15/15), y held 3 s; R2 the page routes land (pgfmanual p. 900, fig p. 56, v70big p. 50, scan150, figbig); R3 the store never 1 or a wrong page (75/75, 45/45); R4 a hidden tab lands; R5 the wheel in the wait: the landing wins; R6 PgDn x2 in the wait lands two on; R7 ctrl+= and Down in the wait land at 125 %; R8 Find All's reopen: one jump, band and line at the landing; R9 minimized lands (the refit after the restore not sampled to 10 s); R10 and R-f1 posted inside a bytes window: kept (883, 882 at 125 %) -- real keys never entered one; RL-1 20/20 on p. 10; 0 restores on a shorter extent; controls unchanged, nothing owed after a settled on_ready. Record: `~/.claude-scratch/pdfpane/find-all/rig/README.txt`, *Fresh-open landings (50c402a)*. |
| [dev rig] R1, do the held lines fit: QUIET, STOPPED and the three load lines (eof-core 1ee9e7b, landed as a912fd9..9c3dd68 with docs 39babec, 2026-11-25, 4215, 4213 pixel-identical)? | **Yes, whole on the bar from their start** at `thesis.pdf`: QUIET 131 (30.9 s after the replacement), STOPPED 108, the repaired load line 46, no-`%%EOF` + repaired 74, no-`%%EOF` 83 (each with the page line). The save lines the run saw were rewritten after it (repaired 93 → 110, "no eof" 103/105 → 107/109), and the "unread" one was never reached (ctrl+s's check gives "held"; "denied" for a deny-read ACE, both whole): the box's leftover. The worst combination is cut at a 25-character name (your eye). Record: `~/.claude-scratch/pdfpane/eof/rig/README.txt`. |
| [dev rig] Enter right after Reload (R40 cause 2, its fix *Marks not known*): a saved note's panel, text typed, *PdfPane: Reload*, Enter at once, then Enter again a few seconds later (f80dbad, 2026-12-11, 4215 + 4213, 6 runs: 3 with the reload's read planted 3 s late, 3 unplanted)? | **Yes, 6/6**: the first Enter, 38-98 ms after Reload, says "marks are still being read -- press Enter again in a moment", the panel closes and comes back holding the text, the caret at its end; the second, ~5 s later, says "note written -- ctrl+s to keep it", the tab dirty with 1 pending, the PDF's sha unchanged; never "removed or hidden". The panel's brief close and return is your eye. Record: `~/.claude-scratch/pdfpane/vfy2/answers.md`, 1; the runs `vfy2/runs/*-r40p-*`, `*-r40u-*`. |
| [dev rig] Quiet ctrl+s, the dot-only case: a read-only PDF whose only change is the dot -- does Sublime's *write-protected* box come (f80dbad, 2026-12-11, 4 runs 4215 + 1 4213, with in-run controls)? | **No box comes**: ctrl+s runs `pdf_pane_refuse_save`, the bar says "r.pdf already holds all of this -- nothing to write", the save is diverted (138 B to a temp file, r.pdf never opened for writing), the tab clean, the PDF's sha unchanged and still read-only; a plain `save` and the writable control the same. The box watcher could see the box: a read-only .txt's plain save brought "File is write-protected" and "Unable to save"; its `save {"quiet": true}` no box, the file left dirty. The box's recipe was wrong: a highlight and *Discard* leave the tab CLEAN at f80dbad (7/7); the dot-only state needs *Discard*, then ctrl+z twice. Record: `~/.claude-scratch/pdfpane/vfy2/answers.md`, 2. |
| [dev rig] W1 and 15e, 14b (R3-3's arm): two W1 saves with a render in between, Windows' sha of the head equal to the frame's `h0` each time (f80dbad, 2026-12-11, 4215 x2 + 4213, a 50 MiB PDF, WSL mutool 1.23.10 pinned for the C: PDF)? | **Yes, 6/6 saves**: a render between the saves (2 `mutool draw` spawns); each frame's `h0` equals the probe's Windows sha through the held handle and `_held_head_sha`; a fourth source, a plain `open()` sha after save 1, matches save 2's `h0` prefix; both saves wrote, no box. Record: `~/.claude-scratch/pdfpane/vfy2/answers.md`, 3. |
| [dev rig] A match after a math letter (U+1D400, outside the BMP) earlier on its line: is the row's outline on the match, or one character late per such letter (f80dbad, 2026-12-11, 4215 x2 + 4213)? | **On the match**: Sublime counts U+1D400 as ONE point (`find('the')` in "𝐀x the" = 3, the Python index; UTF-16 would give 4), and `list_rows`' region arithmetic in a real view lands on "the" with 1, 3 and 0 math letters before it (regions [19,22] [42,45] [65,68], size 73 = the Python count). **Caveat:** the arithmetic was copied into a scratch view, not a drawn Find All outline on a PDF; no outline was seen. Record: `~/.claude-scratch/pdfpane/vfy2/answers.md`, 4. |
| [dev rig] R1, the repaired save line: a generated pdfunite output as `thesis.pdf`, 1 mark, then 2, ctrl+s; and with STOPPED (f80dbad, 2026-12-11, 4215 x2 + 4213, Windows mutool)? | **Yes, whole on the bar** on both builds: 1 mark 110 characters, on the bar ~0.1 s after ctrl+s, no box, the tab dirty; 2 marks 116; the combination seen -- the page line 65 + STOPPED 108 + the 2-mark line 116 -- fits, ending at ~x 1450 of 1920. The "no eof" and "unread" lines and the worst and common combinations were not run: the box's leftover. Record: `~/.claude-scratch/pdfpane/vfy2/answers.md`, 5; the bar crops `vfy2/shots/`. |
| [dev rig] B1, K0 as built: a kept heir (rck's plant), *File ▸ Save*, then +0, +2, +5 and +10 s; then *Save As*, and Sublime's box → *Reload*; dirty throughout, and the activation gives the pages (ec0ae2e = b865a04's code, 2026-12-11, 4215 x3 + 4213)? | **Yes, as built since C-4**: dirty at every read (kept, +0/+2/+5/+10 s, after each box, after a tab activation and a window switch). *File ▸ Save* shows Sublime's box "Unable to save …k.pdf -- Der Prozess kann nicht auf die Datei zugreifen" (§10b: *File ▸ Save* keeps it). *Save As* 4/4 as kept design v3.13's C-4 (2026-10-20, its row 135) refuses it: one box "Unable to save … -- Das System kann den angegebenen Pfad nicht finden", the bar's "k.pdf is not open in this tab -- your 1 mark is kept in it; PdfPane: Reload tries again", the tab back on k.pdf and dirty, nothing at `k-as.pdf`; the box names k.pdf on the API route (the name is put back before it) and the chosen target on the dialog's (rcp (a), 2026-10-16). The box's "(no first box)" was v3.7's divert, stale since C-4. *Sublime's box → Reload* is not reachable by design: C-4 refuses instead of diverting, and the buffer's `reload_file_on_change` is false, so no "changed on disk" box comes (none at any read). The activation does not give the pages while the file is unchanged since the failure: `retry_wanted` False, E-3's price, declared in PLAN's kept tab (*Declared, not settled here*); a changed file reopens (B3's row). Record: `~/.claude-scratch/pdfpane/vfy1/answers.md` (b1 20261211-062648, -064628, -070827; 4213 -071731). |
| [dev rig] B2, what was left: `ctrl+s` after the password -- a hot-exit restart with an encrypted marked tab in front, its password typed into the prompt, then `ctrl+s` (ec0ae2e, 2026-12-11, 4215 x3 + 4213)? | **Yes, 4/4**: no box at the restart; the tab kept and locked, "e.pdf needs a password -- PdfPane: Reload asks for it", the prompt up and focused; the password gives 70 pages, 1 pending; `ctrl+s` says "PdfPane: wrote 1 mark into e.pdf", the tab clean; mutool (with the password) reads `needsPassword` true and 3 highlights: the new one on p. 1 at [115,127,180,138], once, and the fixture's two on p. 16. Record: `~/.claude-scratch/pdfpane/vfy1/answers.md` (b2 20261211-060936/-061035, -063629/-063728, -065827/-065926; 4213 -072708/-072739). |
| [dev rig] B3, K7 as built, RC-K9's routes: a cut file, then whole; a real `latexmk`; F-BOX's Reload; and E2, the PDF missing at a restart, then back (ec0ae2e, 2026-12-11, 4215 x3 + 4213 per arm; latexmk as b3c, its pilot too, and b3c2 with the activations inside pass 1)? | **Yes on the file rule; two wordings were false.** The cut file (b3a 4/4): unchanged, then cut twice, no reopen; whole, one reopen (70 pages, the mark pending); again none; `ctrl+s` writes 3 highlights. Never on a file without `%%EOF`: 0 of 18 activations during `latexmk` (b3c 6, b3c2 12) and 0 of 8 on b3a's cut files reopened, with no tool call; after the compile the first activation on the finished file reopened once (7 runs). **"Never mid-compile" is false as worded:** in 2 of 5 b3c runs (the pilot and #1) an activation between pdfTeX's two passes found pass 1's complete PDF and reopened it while latexmk ran; pass 2's rewrite then gave "changed on disk -- PdfPane: Reload reads it again", and `ctrl+s` asked *Reload* first (after it the mark was written) -- your eye, §10a. The rule as built is the file's: complete and changed since the failure. E2 heals (b3d 4/4): at the restart x.pdf (swapped for a 46-byte text) kept, "could not open x.pdf", m.pdf (away) kept, "m.pdf is not there right now"; the text file's activation no reopen; each PDF back, then an activation: one reopen, 70 pages, 1 pending; `ctrl+s` writes 3 highlights each, once. **F-BOX's Reload could not be run:** no box came at any restart (b3d 4/4 and its pilot; PLAN's F-BOX). Record: `~/.claude-scratch/pdfpane/vfy1/answers.md` (b3a 20261211-055827, -063114, -065312; b3c -060046 pilot, -062859, -064838, -071038; b3c2 -065058, -071252, -071506; b3d -060602/-060720, -063322/-063438, -065520/-065636; 4213 b3a -071915, b3c -072056, b3c2 -072243, b3d -072429/-072517). |
| [dev rig] `save-net-314`, what was left of its rig acceptance: R38's restart arm on a restored DIRTY tab -- open, mark, ctrl+s, rename, a second mark left unsaved, hot exit, restart: does `pdf_pane_identity` come back exactly, and does attach raise a box or read the file again (ec0ae2e, 2026-12-11, 4215 x3 + 4213)? | **Yes, 4/4**: the identity restored equals the one before the exit, exactly, at the restore and 3 s on; the key and the file name `renamed.pdf` before and after; the tab restored dirty, 1 pending, its Viewer loaded; no box; before the `ctrl+s` the restored view saw only `plugin_loaded` and `on_init` -- no `on_load`, `on_reload`, `on_revert` or `on_associate_buffer`, no retarget, no read. `ctrl+s` says "wrote 1 mark into renamed.pdf": 3 → 4 highlights, the second mark once, the identity moving to the written file. A first pair's `ctrl+s` reached no command (a rig artefact: the menu bar left in menu mode), so it is a pilot. Record: `~/.claude-scratch/pdfpane/vfy1/answers.md` (s314 20261211-061445/-061605, -063835/-063952, -070034/-070151; 4213 -072846/-072935; pilot -061155/-061312). |
| [dev rig] RQ1 and RQ8 (ASSUMED in the undo design): does Edit > Undo's caption stay "Undo Pdf Pane Replace", and what does Edit > Redo read after a restart (ec0ae2e, 2026-12-11, 4215 x3 + 4213 each, rq14 and rq28)? | **RQ1 in a session only**: in every state measured in a session (opened, marked, saved, undone past the save point, a new edit, saved again; ctrl+z, ctrl+y, ctrl+z) *Edit* reads "Undo Pdf Pane Replace | Repeat Pdf Pane Replace" (a text view in the same run: "Undo / Repeat Insert Characters"); after a hot-exit restart the same (save-net-314's); after a `hot_exit`-off restart the same until ctrl+y, and after it "Undo Pdf Pane Redo Mark | Repeat Pdf Pane Redo Mark" -- your eye, §28. **RQ8 confirmed, and wider**: *Edit ▸ Redo* reads "Repeat Pdf Pane Replace" after both kinds of restart AND in a session, in every state, while ctrl+y redoes. Record: `~/.claude-scratch/pdfpane/vfy1/answers.md` (rq14 20261211-062328, -064100, -070259; rq28 -062024/-062151, -064356/-064523, -070555/-070722; 4213 rq14 -073043, rq28 -073312/-073411; pilot rq14 -061731). |
| [dev rig] RQ2 (ASSUMED in the undo design): with `hot_exit` off and open files remembered, does a clean PdfPane tab come back read from the file (ec0ae2e, 2026-12-11, 4215 x3 + 4213)? | **Yes**: both settings read back in memory at the run's start and its last step; the session stores r.pdf's buffer with no contents (an undo stack of 1), its sheet keeping `pdf_pane_history`, `pdf_pane_dot` and `pdf_pane_identity`; at the restart the view holds the PDF's bytes read as text at `plugin_loaded` (103,370 characters, clean), then PdfPane shows it (70 pages, nothing pending, clean). The history crossed the restart: ctrl+y redoes the saved removal ("put back the highlight -- put back into r.pdf on the next save -- ctrl+z to undo", 1 pending, dirty). Record: `~/.claude-scratch/pdfpane/vfy1/answers.md` (rq28, as above). |
| [dev rig] RQ4 (ASSUMED in the undo design): a new edit after undoing past the save point -- dirty until saved (ec0ae2e, 2026-12-11, 4215 x3 + 4213)? | **Yes**: after ctrl+z past the save point ("took back the highlight -- removed from r.pdf on the next save -- ctrl+y to redo") and a new highlight the tab is dirty at +0 and +2 s, and still after ctrl+y ("nothing to redo"); ctrl+s says "wrote 1 mark, removed 1 into r.pdf" and the tab is clean, 4 highlights in the file; a text view in the same run the same. The line's wording is your eye, §28. Record: `~/.claude-scratch/pdfpane/vfy1/answers.md` (rq14, as above). |
| [dev rig] The redo keys (§25): a highlight, ctrl+z, then ctrl+shift+z twice; the same with ctrl+u / ctrl+shift+u; and in a plain text file (571d9d1, 2026-12-12, 4215 ×2 + 4213)? | **Yes, 3/3**: ctrl+z *took back the highlight -- it was never saved -- ctrl+y to redo* (clean); ctrl+shift+z *put back the highlight -- not saved yet -- ctrl+z to undo* (dirty, the mark flashes); again *PdfPane: nothing to redo*; ctrl+u / ctrl+shift+u the same three lines. In t.txt the four keys are Sublime's `undo`, `redo`, `soft_undo`, `soft_redo`. Record: `~/.claude-scratch/pdfpane/vhI/answers.md`. |
| [dev rig] Discard's dialog (§25): two highlights, *Discard 2 unsaved changes*, Discard, then ctrl+z and ctrl+y (571d9d1, 2026-12-12, 4215 ×2 + 4213, recorded)? | **Yes, 3/3**: the box "Discard 2 unsaved change(s)? The document is not touched. ctrl+z brings back what still fits it." [Discard \| Abbrechen]; after Discard *discarded 2 unsaved change(s) -- ctrl+z brings back what still fits d.pdf*, clean, both places flash; ONE ctrl+z *brought back 2 unsaved change(s) -- ctrl+y to discard them again* (2 pending, dirty); ctrl+y discards them again; d.pdf never written. On the rig's Windows no window was in front after the box closed (the same after a box of that kind PdfPane did not raise): the run went on by `Window.bring_to_front()` (the rig's call, PLAN *The better undo*). So the first key after a real Discard reaches no window until a click: Windows' and Sublime's own (the same with Sublime's `ok_cancel_dialog` raised by a probe, and with no probe package), so PdfPane does nothing about it; the rig's reading answers it (your ok, 2026-12-12). Record: `~/.claude-scratch/pdfpane/vhI/answers.md`. |
| [dev rig] RQ6', the bubble (§28): a saved note edited, ctrl+s, ctrl+z; what ends it; light, inverted, a clone, a page too small for it, the note out of sight first (571d9d1, 2026-12-12, 4215 ×2 + 4213, recorded)? | **Yes, but not every click ends it.** The page in sight, the note flashes, its earlier text beside it (left: the notes sit at the right margin, so "right" was never shown), four lines, cut with "…" (732 chars), the keyboard in the tab; still there at +20 s; ended by the next ctrl+z (which moves at once), a key that runs a command (`down`), the wheel, a click right of the paper (zoom 0.6). **Not ended** by a click on the paper or on the strip beside it (no command runs there: *Left click everywhere: 2.0*, his 2026-12-07) nor by a key that runs nothing (`escape` with no search). Light (Breakers), inverted, both views of a clone: drawn. "A page narrower than 70 px" cannot happen (every page is at least 120 px wide); a page lower than a one-line box (a 17 px slip): no box, the bar line only. Out of sight first: the view goes to p. 16 and the box is there on arrival, still at +14 s. Your eye, §28. Record: `~/.claude-scratch/pdfpane/vhI/answers.md`. |
| [dev rig] D6, every step (§28): a pending highlight on p. 55, the view at the top, ctrl+z and ctrl+y; a refused ctrl+z, its note changed by another program (571d9d1, 2026-12-12, 4215 ×2 + 4213, recorded)? | **Yes, 3/3**: each step reveals p. 55 and flashes it; the first new picture, 86 ms after the key, already shows the page with the flash (gone 1.4 s later). The refused ctrl+z (*that note changed since (it was changed by another program) -- not undone; older changes stay as they are*) reveals p. 16 and flashes the refusing note; a second ctrl+z the same (D9). Your eye, §28. Record: `~/.claude-scratch/pdfpane/vhI/answers.md`. |
| [dev rig] The dot with nothing to write (§28): a highlight, *Remove this highlight*; does the dot stay, does ctrl+s say *already holds all of this*, does the close box ask (571d9d1, 2026-12-12, 4215 ×2 + 4213)? | **Yes, 3/3, the recipe holds**: Remove says *took the highlight back -- it was never saved*, nothing pending but the history moved past its save point, so the tab keeps its dot; ctrl+s *o.pdf already holds all of this -- nothing to write*, clean, o.pdf untouched (sha1 and mtime); again, then ctrl+w: Sublime's *Save Changes?* [Ja \| Nein \| Abbrechen]. Record: `~/.claude-scratch/pdfpane/vhI/answers.md`. |
| [dev rig] RQ7, the marks across a recompile (§28): a saved history and pending marks, then a recompile copied over the file and *PdfPane: Reload* (571d9d1, 2026-12-12, 4215 ×2 + 4213, recorded)? | **Yes on the box's wording**: p. 2's pending highlight stays drawn, p. 64's goes with its page; ctrl+z takes p. 64's back (bar only: its page is gone), then p. 2's (flash); the removal the recompile took is refused and the history does not move (at 2 = saved_at 2), again on a 4th ctrl+z. "Moves nothing" is the history's: the refusal reveals p. 16 and flashes, as every refused step (D6, B8). **Its line lied** on 571d9d1, "(its page is not where it was)" while p. 16 was there: fixed since, it says the note is gone from the file (62f8bd0..19c984f; PLAN, *The better undo*, the RQ7 paragraph). Your eye, §28. Record: `~/.claude-scratch/pdfpane/vhI/answers.md`. |
| [dev rig] The hold, measured (§29, the design's §4 rig plan): a repaired 384 MiB file and a 10,010-page pdfunite, one mark each, Save As once from a C: tab and once from a `\\wsl.localhost` tab; console stamps at pre start, pre end, post start and post end (b865a04 = master f14d141's code, 2026-12-11, 4215, 3 runs each)? | **One hold each, over his 2 s line at 384 MiB, under it at 10,010 pages**: pre, Sublime's write and post are ONE UI hold (the post starts 9-33 ms after the pre ends). The box's "a native tab" ran as a C: tab, whose own Windows mutool.exe 1.28.5 wrote: 384 MiB pre 1.67-2.04 s, post 0.65-1.03 s, longest hold 2.66-2.80 s (3/3 over); 10,010 pages pre 1.19-1.34 s, post 0.05-0.06 s, hold 1.28-1.45 s. On the WSL tab (its tool WSL mutool 1.23.10) the Windows mutool.exe 1.28.5 wrote the copy in TEMP (the tool map's Save As switch, R-SAVEAS-SWITCH): 384 MiB pre 2.47-2.72 s, post 2.41-2.59 s (the whole copy onto the 9p target), hold 4.91-5.29 s (3/3 over); 10,010 pages pre 1.34-1.57 s, post 0.22-0.24 s, hold 1.61-1.85 s. Every y.pdf unrepaired with the 1 highlight, every x.pdf unchanged, no TEMP leftovers (15/15 with *L1s paints?*). PLAN's X-BIG-SAVE-HOLD (declared) carries the numbers; L1's two endings are your eye (§29). Record: `~/.claude-scratch/pdfpane/vfy3/answers.md` (the rig's runs `20261211-074628-hold-c-384` to `-083528-hold-w-10k`). |
| [dev rig] L1s paints? (§29) A WSL tab with no Windows mutool and WSL's /tmp unavailable (the slow write, planted), a Save As of a repaired 200 MiB file with a mark: is *writing y.pdf whole across WSL's file share -- this can take a while* on the bar during the hold (b865a04 = master f14d141's code, 2026-12-11, 4215, 3 runs)? | **It does not paint, 3/3**: L1s goes to the console and the status message 0.53-0.59 s into the pre, but the screen gets no new picture until L1 after the hold -- the bar keeps the page line throughout, the clip has no frame in between; only the console has it. The hold is 16.29-18.65 s (pre 15.06-17.23 s, the WSL mutool's write across 9p 14.3-16.4 s of it; post 1.19-1.38 s), not the box's "~40 s". Shipped as is; PLAN records it as a fact. Record: `~/.claude-scratch/pdfpane/vfy3/answers.md` (the rig's runs `20261211-075038-l1s`, `-083931-l1s`, `-084348-l1s`, their clips; shots `vfy3/shots/l1s-1` to `l1s-3`). |
| [dev rig] Fresh-open landings (BUILD), what is left (§14): R-f2 `buffer_is_ours` at REVEAL in the RL-1 arms; R-f3 a far clone across a rebuild and a save stays on its page; R7b ctrl+- in a ≤ 600 px group; R9 a refit within 10 s after a minimized open's restore; RG1/RG2 the 10,000-page and 150/300 MB opens, with and without a build beside: they land and the store is never the clamped page (0cc60fc, 2026-12-11, 3 × 4215 + 1 × 4213)? | **Yes, each -- and on 0cc60fc no fresh open waits any more** (the rig's reading: the take-over, 843a078, removed the bytes read the waits came from). **R-f2**: the buffer ours at every REVEAL (size n - 1), p. 10 landed, store 10, 16/16 (4 arms × 4 runs); the presses posted during the build ran their forward search after its reload, and no rebuild showed a bytes window. **R-f3**: fig's tab p. 56 and its far clone p. 10 after a pdflatex rebuild (one restore per view, rows laid, extent unchanged) and after a mark and a real ctrl+s, 4/4. The box's "read-back" does not exist: ctrl+s writes the mark through the save net's temp file (`pdfpane-save-*.txt`) and the buffer is never re-read (on_modified only). **R7b**: figbig in a 499 px view is whole at on_ready (+0.21-0.30 s) and lands p. 40 before the first key; the real ctrl+- (+1.7 s, and +3.2 s) zooms a laid view, p. 40 at 80 % then 64 %, store only 40, 4/4. Its premise, a key IN the wait (A8/E), cannot be reached: no wait on any route tried. **R9**: no refit in 16 s after the restore, both arms (the rig's window as Sublime opens it, and 1100 × 820), 4/4; none is due: Sublime lays a minimized window's tab out at the window's restored size (816 × 659 -> the PDF's viewport 702 × 544; 1100 × 820 -> 957 × 705), so the restore changes no width; p. 56 at on_ready, store 56. **RG1/RG2**: big10k (10,368 pp.) p. 5000 whole at on_ready +1.07-1.16 s, scan150 p. 150 +0.26-0.27 s, scan300 p. 300 +0.28-0.32 s, the same with fwd-clamp's main.tex building beside (3 builds): each lands, the store only None then the target, every poll line ours and settled from the first, 0 unlaid ticks. `LAST_EXIT_S`'s basis (37.9-39.9 s waits) no longer occurs: PLAN, *Fresh-open landings*. Record: `~/.claude-scratch/pdfpane/vfy45/answers.md` (the rig's runs `20261211-*-f2-*`, `-f3-`, `-r7b-`, `-rg1-`, `-rg2-`; R9's valid runs `-114839-`, `-115202-`, `-115543-`, `-120600-`, the earlier r9 runs void: the PDF opened in the main window). |
| [dev rig] The links-fix rig questions RQ-MM and RQ-T (§15; RQ-W stays open there): does the Example mousemap's ctrl+right-click fire on an unfocused selected P' and on P, and in which view; F \| P selected and Q.pdf previewed by Goto Anything: the selection, the active view, the sheets drawn, then a press (0cc60fc, 2026-12-11, 3 × 4215 + 1 × 4213)? | **RQ-MM: it fires, in the pressed view**, 4/4 in each arm: on P' (P focused), on P (P' focused), on R beside F (F focused) and on the focused control, Sublime runs the press_command in the view under the pointer, `clicked()` resolves that view, it takes the keyboard, the selection is kept, `inverse_search_at` runs with that view's place. The links-fix attack's premise that `setting.pdf_pane_view` is absent on a clone is false: the clone reads it true. **RQ-T: Goto Anything never previews a PDF as a PDF**, 4/4: with Sublime's default `binary_file_patterns` (`*.pdf` in it) a closed Q.pdf is never listed (the folder is scanned: another file of it is); typing "Q.pdf" highlights the open P.pdf, shown as the group's transient (selected [P], F hidden), a press at view.right with the overlay up reaches nothing, Escape restores [F, P] with F focused. With `*.pdf` out (a Preferences setting; the window's project settings did not do it) Q.pdf previews as a transient sheet of its raw bytes (X-TAKE-GOTO), no Viewer, selected [Q]; the press is Sublime's drag_select in the bytes and commits the preview: Q becomes a full PdfPane tab (laid out, p. 1), the only selected sheet. PLAN, *Links in side by side and Split View* and X-TAKE-GOTO. Record: `~/.claude-scratch/pdfpane/vfy45/answers.md` (the rig's runs `20261211-*-mm-*`, `-rqt-`, `-rqtb-`). |
| [dev rig] RB-12, the fold on the build (§10; the review's C3-6): big20k, or another long document with an outline -- the stall at the outline's arrival, and at a title tightening step if one comes (0cc60fc, 2026-12-11, 3 × 4215 + 1 × 4213)? | **No stall at the arrival** (SD-4b's runs, before the drawn window: `_deliver_outline` 2.9-3.2 s and a 7.5-8.2 s stall). big20k-outline (big20k with 20,000 named-destination entries) from C: through the WSL mutool 1.23.10, SD-4b's road (the walk skipped, the worker's read): `_deliver_outline` 11.6-13.1 ms in all (install 1.0-1.3 ms, apply_phantoms 9.5-9.9 ms) at +30.3-30.5 s; around it the tick's gaps 45-60 ms (its floor ~40 ms) and pings at most 52 ms, 4/4; the segment's only hold over 100 ms is the landing (341-355 ms tick, 315-333 ms ping). No title tightening step came (0 TIGHTEN calls). With the Windows mutool 1.28.5 the outline comes with the open (install 1.0-1.2 ms, apply 66-68 ms inside a 339-345 ms landing). pgfmanual's 1,182 entries always come with the open's walk (install 0.1-0.2 ms, apply 7-8 ms; the worst hold in its segment 68-109 ms tick, none at the arrival). PLAN's X-FOLD-RETITLE. Record: `~/.claude-scratch/pdfpane/vfy45/answers.md` (the rig's runs `20261211-*-rb12-*`, `-rb12w-`; `-110512-rb12w-` void, a bare WSL `mutool_path`). |
| [dev rig] Sideways to the band, through the join, and the join's refit (§26): the PDF at zoom 2.0 HIDDEN behind the .tex in its group, scrolled fully right, a LEFT-column line (the RQ6b fixture's main.tex line 20); then hidden again at x 0, a RIGHT-column line (line 70): the band whole in sight after the join, when the refit comes, and whether `Place.landed` (the box's "Place.band") is kept (0cc60fc, 2026-12-11, 3 × 4215 + 1 × 4213)? | **Yes, both arms, 4/4 -- and the refit comes BEFORE the reveal; nothing refits after the landing**, so neither of the box's two roads (the old width at the reveal, SW9's; the new extent with the old layout, SW10's) occurs: keep/restore_anchor at +0 ms of the join (J1: x 1584 -> 491, the layout 3335 -> 1525 px), and the reveal ~120 ms later already sees viewport 846 and layout 1525. J1: band 143.7-745.7, view x 144: 601.7 of 602 px in sight (0.3 px = Sublime's integer x), its start at the pane's left edge, a third down (0.333), held to +7 s. J2: no refit (the hidden PDF kept 846 px); band 770.3-1372.3, view x 526: its end at the right edge (0.3 px), 0.334, held. `Place.landed` kept to the end (count = destinations). PLAN, *Forward search scrolls sideways to the band*. Record: `~/.claude-scratch/pdfpane/vfy45/answers.md` (the rig's runs `20261211-*-join-*`; `-104444-` void, the job's own gate). |
| Your eye on the fresh-open clips (§14): the wait (the top sheet blank, the wheel), one clean jump, RL-1's arms no longer snapping back, a key in a rebuild's bytes window, and FS-4 (the `.tex`'s silent bar with keep_focus)? | **Moot on master** (your words, 2026-12-11: *"moot"*, then *"If they aren't relevant on master, you can drop them"*; their irrelevance judged by the main session: the jump and RL-1 needed the wait, FS-4's premise is gone). There is no wait any more: on 0cc60fc every fresh open is whole at on_ready and no rebuild shows a bytes window (dev rig Batches 4+5, `~/.claude-scratch/pdfpane/vfy45/answers.md`: R-f2, R-f3, R7b, RG1/RG2; the Answered row *Fresh-open landings (BUILD), what is left*). So the jump lands once at on_ready (the store only None, then the target), and RL-1's cause -- a late repair from a rebuild's bytes window restoring the poll's anchor -- no longer occurs (R-f2's RL-1 arms 16/16 on 0cc60fc). FS-4's premise is gone too: a forward search now joins a hidden PDF beside the `.tex` (*The join, every route*, e5c2038) and writes its line on the `.tex` as well (`pdfpane_forward`, his "ok, b" 2026-11-23). |
| [dev rig] `${file}` is the PDF (§1): a build system run with a PdfPane tab focused, which nothing guards -- should anything (0cc60fc, 2026-12-11, 4215 + 4213)? | **`${file}` is the PDF's full path**: a real ctrl+b, the build set by `set_build_system`, the exec panel `FILE=C:\…\files\verify.pdf;NAME=verify.pdf;BASE=verify;PATH=C:\…\files;EXT=pdf`. A clean tab's PDF untouched (size, sha256, mtime). **With a pending mark ctrl+b writes the mark first**: Sublime's `save_all_on_build` (default true) saves the tab, *PdfPane: wrote 1 mark into verify.pdf*, 116,061 -> 117,023 bytes, the tab clean, then the build runs. No guard: your decision, 2026-12-11 (*"it saves by default. I know that. So if save before building is enabled, ctrl b should save. That's Sublime"*; PLAN, *What a save of a PDF tab does now*). PdfPane ships no build system: ctrl+b in a PDF tab is a save plus a build of whatever build system is selected; whether "Automatic" saves before saying "No Build System" is unmeasured. Record: `~/.claude-scratch/pdfpane/vhA/answers.md` (runs `20261211-124800-f1-4215`, `-131539-f1-4213`). |
| [dev rig] `places.json` deleted from the cache directory while a tab is open (§3; 0cc60fc, 2026-12-11, 4215 + 4213)? | **Nothing breaks; the file comes back at the next close**: deleted with verify.pdf open on p. 20, 10 wheel notches, still absent 3 s later (places are written only at a tab's close and at exit), the remembered page still 20 in memory; at verify.pdf's close the file is back with both entries (other.pdf 5, verify.pdf 20); no traceback, no *could not* line; reopened, the tab lands on p. 20. Record: `~/.claude-scratch/pdfpane/vhA/answers.md` (runs `20261211-124800-f1-4215`, `-131539-f1-4213`). |
| [dev rig] `Example.sublime-keymap`'s single-key bindings in a User keymap: do they stay confined to PDF tabs (§3; 0cc60fc, 2026-12-11, 4215 ×2 + 4213)? | **Yes**: in a PDF tab j +151 px and k back, + and - zoom 0.6 <-> 0.75, / the find panel, n match 47 -> 48, g Go to page, o the outline, i twice the page appearance twice, r reload; in a Split View clone j, k, +, - act in the clone and g opens the prompt; in a text tab every key types itself (`jk/nNgoriI+-`), no PdfPane command, no panel. **Found: `shift+n` never fires in a PDF tab** on Windows (4215 + 4213): no command at all, while the same binding spelled `"N"` runs `pdf_pane_find_next {forward: false}` (45 -> 44); `shift+i` likely the same, unmeasured. **Since measured and fixed** (batch vhC, 2026-12-11, 4215 + 4213): it is Sublime's key-spelling rule on Windows, PdfPane off too -- a binding written `shift+<letter>` never matches, with or without a context, while the capital does; `shift+i` the same. The Example now writes `"N"` and `"I"` (PLAN, *Keymaps*). Record: `~/.claude-scratch/pdfpane/vhA/answers.md` (runs `20261211-124945-f2-4215`, `-125609-f2-4215` with the `"N"` control, `-131655-f2-4213`). |
| [dev rig] Escape clears the highlights again (§3; restored 2026-09-12): with the focus in the tab, with nothing highlighted, with the panel open and the focus in the tab, and with the focus in the panel (0cc60fc, 2026-12-11, 4215 + 4213)? | **Yes, every arm** (the tab focused by a left press right of the paper, `pdf_pane_press`): panel closed, escape runs `pdf_pane_find_clear`, the search gone; nothing highlighted, no command at all, nothing of ours; panel open and the focus in the tab, escape 1 `pdf_pane_find_clear` with the panel kept, escape 2 `hide_panel {cancel: true}`; the focus in the panel, one escape (`hide_panel {cancel: true}`) does both. Optional shots: `~/.claude-scratch/pdfpane/vhA/runs/20261211-123723-a1-4215/62-88c-before.png` and `66-88c-after1.png`. Record: `~/.claude-scratch/pdfpane/vhA/answers.md` (runs `20261211-123723-a1-4215`, three arms also `-123154-a1-4215`, `-130803-a1-4213`). |
| [dev rig] Copy an accented word off `verify.pdf`'s OT1 page 9 (§6): Word, Sentence, Paragraph, *All text on this page*, then Extract text (0cc60fc, 2026-12-11, 4215 + 4213)? | **Yes, all 12 copies right**: Word gives *Größe*, *Füßen*, *Gänse*, *Über*, *naïve*, *café*, *François*, *Se˜nor*, *ˆıle*; Sentence *Die Größe der Maße in Füßen.*; Paragraph and *All text on this page* (372 characters) the same words; never *Gr¨oße*; the bar echoes each (*PdfPane: copied “Größe”*, *copied 93 characters*); Extract text reads page 9 the same. *Se˜nor* and *ˆıle* stand, as you decided. Record: `~/.claude-scratch/pdfpane/vhA/answers.md` (runs `20261211-130532-f3-4215`, `-131834-f3-4213`; `-125138-f3-4215` void for café's aim; the extracts `vhA/evidence/119-extract-*.txt`). |
| [dev rig] `"auto"`, the settings half (§8b; `"color_scheme": "auto"` in the rig's Preferences, no OS switch; 0cc60fc, 2026-12-11, 4215 + 4213)? | **Yes**: the tab's own settings read `"auto"`, `light_color_scheme` *Packages/User/PdfPane/Pages fcfdfd 333333.hidden-color-scheme* and `dark_color_scheme` *Packages/User/PdfPane/Pages 303841 d8dee9.hidden-color-scheme*, the only two files there; Auto resolved to Mariana (the system style dark), and the tab's own `style()` reads background #303841, foreground #d8dee9, the dark one. The OS switch stays yours (§8b). Optional shot: `~/.claude-scratch/pdfpane/vhA/runs/20261211-130532-f3-4215/15-191-auto.png`. Record: `~/.claude-scratch/pdfpane/vhA/answers.md` (runs `20261211-130532-f3-4215`, `-131834-f3-4213`). |
| [dev rig] The panel switcher lists no `pdfpane_scheme` panel (§8b; 0cc60fc, 2026-12-11, 4215 + 4213)? | **None listed**: the switcher is the status bar icon's RIGHT click (its left click toggles the side bar); its menu, read by the rig: Console, Find, Find in Files, Replace, Output: PdfPane Status (Status run once as the positive control); `window.panels()` at the same moment: console, find, find_in_files, output.PdfPane Status, output.find_results, replace. No shot: the frames do not catch the popup. Record: `~/.claude-scratch/pdfpane/vhA/answers.md` (runs `20261211-123723-a1-4215`, `-130803-a1-4213`). |
| [dev rig] ctrl+h while a held line is up, the measurable half (§8c): both lines readable and the held one not wiped, `pdfpane_sync` and `pdfpane_find` (0cc60fc, 2026-12-11, 4215 + 4213)? | **Yes**: the held line put up by the Viewer's own writer (*PdfPane: reading the text...*, `hold=True`, as Copy's read writes it), then a real ctrl+h: at +1 s `pdfpane_sync` reads *PdfPane: reading the text...* and `pdfpane_find` *PdfPane: this is a reader; nothing to replace*, the find panel open; at +7.5 s ctrl+h's line is gone (its 6 s), the held one still up. The real route (Copy ▸ All text on this page, then ctrl+h) cannot catch a held line with the Windows mutool: *reading page 10...* was held 50 ms, the rig's ctrl+h came 126 ms after the menu's Enter and met *copied N characters*, both readable. Your eye on the two shots: §8c. Record: `~/.claude-scratch/pdfpane/vhA/answers.md` (runs `20261211-123154-a1-4215`, `-123723-a1-4215`, `-130803-a1-4213`). |
| [dev rig] left and right scroll the page (§8c): across and never down, stopping at the edge, nothing said (0cc60fc, 2026-12-11, 4215 ×3 + 4213)? | **Yes**: zoomed to 156 % (layout 2609 px, viewport 1751) right moves 263 px a press (0.15 × 1751), x 425 -> 688 -> 862 and then stays 862 for 6 more presses; left 862 -> 599 -> 336 -> 73 -> 0, then stays 0; y 33226 throughout; no status line from the keys, nothing printed. **The box's "at fit-width there are about 4 px" was false**: at fit-width the layout (1718 px) is narrower than the viewport (1751), so there are 0 px and both keys move nothing (PLAN corrected). Record: `~/.claude-scratch/pdfpane/vhA/answers.md` (runs `20261211-124051-a3-4215`, `-125815-a3-4215`, `-130151-a3-4215`, `-131034-a3-4213`). |
| [dev rig] `ctrl+home` and `ctrl+end` straight after a wheel (§8c): the view stays where you wheeled; the `pre` line, a `stray` landing, no `act` (0cc60fc, 2026-12-11, 4215 ×3 + 4213)? | **Yes, every arm**: the find panel open with 'the', the tab focused by a press, 3 wheel notches, then the key 82-144 ms after the wheel's log line; ctrl+home and ctrl+end, each with the default poll and with `poll_ms` 2000: the trace's *pre move_to: ... the reader is at (0.0, Y)* with Y the wheeled y, then *landing ...: stray -- an empty selection*, no `act`, and the view still at the wheeled y (the wheel 25742 -> 25904 and 25788 -> 25950). PLAN's "not yet chords the rig may send" is stale: the dev rig sends them. Record: `~/.claude-scratch/pdfpane/vhA/answers.md` (runs `20261211-124051-a3-4215`, `-125815-a3-4215`, `-130151-a3-4215`, `-131034-a3-4213`). |
| [dev rig] alt+f3 from incremental find's input and from Find in Files' inputs (§8c): nothing of PdfPane's runs there, the trace's *find_all_under: in a find-family input that is not the query field, left alone* (0cc60fc, 2026-12-11, 4215 ×2 + 4213)? | **Answered as the tab's, as your Q1 (2026-10-17, *kept*) decided; the box's wording predated it**: alt+f3 in incremental find's input (ctrl+i from the find field) and in Find in Files' find and *Where* inputs arrives as the WINDOW command `find_all_under` (on_window_command, no on_text_command), whose view is the tab in front; the trace says *find_all_under: answered with a replacement*, `pdf_pane_find_first_window` runs (`act first`), and the find panel shows. From Find in Files PdfPane searched the find field's query over the PDF (*PdfPane: no match for 'def'*). The *left alone* line belongs to the text route, which no measured key takes. Re-asked 2026-12-11 after the run, his answer "Keep Q1" (PLAN, *And two more, out of the same notes*, 6). Record: `~/.claude-scratch/pdfpane/vhA/answers.md` (runs `20261211-123154-a1-4215`, `-123723-a1-4215`, `-123928-a2-4215`, `-130803-a1-4213`, `-130941-a2-4213`). |
| [dev rig] Find in Files is never taken away, the measurable half (§8c): opened from a PDF tab, *Where* typed, a code tab clicked, the PDF tab clicked back (0cc60fc, 2026-12-11, 4215 + 4213)? | **Yes**: `active_panel()` find_in_files, *Where* still `vhawhere`, no line on the bar, no *swapped for find* in the trace. The control in the same run: incremental find over code.py, then the PDF tab: *incremental_find was up when this tab became the target: swapped for find*, and the bar's *PdfPane: that panel cannot search a PDF page; the find panel took its place*. Your eye on the shot: §8c. Record: `~/.claude-scratch/pdfpane/vhA/answers.md` (runs `20261211-123928-a2-4215`, `-130941-a2-4213`). |
| [dev rig] ctrl+i in the find field: what came back (§8c; your note *"inside the find panel it opens the original again"*; 0cc60fc, 2026-12-11, 4215 + 4213)? | **Sublime's own incremental find panel**, not PdfPane's prompt: with the focus in `find:input` ctrl+i is Sublime's binding (PdfPane's ctrl+i context fails in a widget); `active_panel()` right after reads `incremental_find`, the focus in `incremental_find:input`. **And it costs the search**: the shared find text is emptied (`on_modified` of the find field with "", `findui.typed`, `act research` on an empty query), so the highlights go and the find field reads "" afterwards. An answer, no pass or fail; it contradicts the premise of your 2026-09-23 call (PLAN, *Decided by him, 2026-09-23*, 3). **Whose emptying** (batch vhC, 2026-12-11, 4215 + 4213): PdfPane off, Sublime itself sets the shared find text from the selection at ctrl+i and EMPTIES it over an empty caret; in a PDF tab PdfPane collapses its park to an empty caret first (`_panel_replaced` -> `_rest(panel_open=False)`), so the text empties and the search drops. Your decision is decided 2026-12-11: keep it, declared. The Find log: `vhA/evidence/256-findlog-*.txt`; shot `~/.claude-scratch/pdfpane/vhA/runs/20261211-123723-a1-4215/80-256-after-ctrl-i.png`. **Your decision (2026-12-11): keep it, declared** (PLAN, X-CTRL-I-EMPTIES). Record: `~/.claude-scratch/pdfpane/vhA/answers.md` (runs `20261211-123154-a1-4215`, `-123723-a1-4215`, `-130803-a1-4213`). |
| [dev rig] Does `on_modified` fire once per change for the changes that are not a typed letter (§8d): a select-all then a letter, a paste, ctrl+z in the field, the history arrows (0cc60fc, 2026-12-11, 4215 ×3 + 4213)? | **Once per change, except ctrl+z: twice**: select-all + a letter 1 `buffer modified in` line, 1 `findui.typed`, 1 landing (*research -- right after a keystroke*); a paste the same; ctrl+z undoing that paste 2 modified, 2 typed (both reading the field's 'a'), 1 landing; typed letters 1 each (the baseline). The history arrows ↑, ↑, ↓ changed nothing (0 modified, 0 landings): no recall came, with two earlier Enter searches, and whether ↑/↓ is Sublime's history key there was not established. No fallback line anywhere. An IME commit stays yours (§8d). Record: `~/.claude-scratch/pdfpane/vhA/answers.md` (runs `20261211-124258-a4-4215`, `-130009-a4-4215`, `-130345-a4-4215`, `-131201-a4-4213`). |
| [dev rig] A keystroke between the field activating and the next tick (§8d): Find ▸ Find… from the menu and typing at once; does the query come out as typed (0cc60fc, 2026-12-11, 4215 ×3 + 4213)? | **Yes, 3/3 each arm**: Enter then a text step (the first letter 128 ms after Enter) gives *zebra*; one burst alt+i, Enter, q, u, a, r, t, z gives *quartz* (show_panel 03.702, the field activated 03.706, PdfPane's re-show 03.714, the first letter 03.731); ctrl+f and *word* in one burst give *word*. The window the box fears (activation to the re-show, ~8 ms) is shorter than the rig's fastest keys (30 ms apart), or a hand's. Record: `~/.claude-scratch/pdfpane/vhA/answers.md` (runs `20261211-124258-a4-4215`, `-130009-a4-4215`, `-130345-a4-4215`, `-131201-a4-4213`). |
| [dev rig] Does typing in a reversed find panel search backward (§8d; a User binding `show_panel {"panel": "find", "reverse": true}`; 0cc60fc, 2026-12-11, 4215 ×3 + 4213)? | **No, forward, like the plain panel**: from p. 10 the opening ran PdfPane's calibration (*landing ...: prev -- the sentinel*, `act prev`, the old query walked back); typing *page* gave 4 *landing ...: research -- right after a keystroke* lines and `act research`, ending on p. 14 (y 31049), where the plain panel's typing ends. The box's *"PdfPane arms no typed signal for such a panel"*: the rig read it false from those 4 keystroke landings; they are `findui.typed`'s, and rule 1, the typed signal, is set `arm=not reverse` in `_panel_opening` (read, not run), so for rule 1 the box's sentence holds (PLAN, *The typed signal*). Record: `~/.claude-scratch/pdfpane/vhA/answers.md` (runs `20261211-124258-a4-4215`, `-130009-a4-4215`, `-130345-a4-4215`, `-131201-a4-4213`). |
| [dev rig] The fallback, forced (§8g): the bar's sentence with the build, the decoys gone, the panel closed with the highlights up; ctrl+f and ctrl+i the prompt, F3 the search that was up, alt+f3 the prompt's from the first page; the console's sentence, evidence and trace (0cc60fc, 2026-12-11, 4215 + 4213)? | **Yes**: `fall_back(v, "a test")` called by the rig (the box's console line was not run as written: its `import PdfPane.findui` names a module that is `PdfPane.core.findui` at 0cc60fc), with 'the' searched and the panel open: the bar *PdfPane: Sublime's find panel behaved in a way build 4215 on Windows was not measured for; this tab uses PdfPane's find prompt* (4213 on 4213), the decoy line gone, the panel closed at once with the search up (match 47 of 91); F3 match 48; ctrl+f and ctrl+i the prompt (*Find in PDF*); alt+f3 with the prompt's 'page' from p. 40 lands on p. 1, match 1 of 126; the console the same sentence, *The evidence: a test. What led to it, oldest first:* and the trace. Seen too: Escape in the prompt clears the search. Record: `~/.claude-scratch/pdfpane/vhA/answers.md` (runs `20261211-125417-b1-4215`, `-124439-b1-4215` partly void, `-131314-b1-4213`). |
| [dev rig] Status names it (§8g): after the forced fallback, *PdfPane: Status*'s `find UI` line, the reason and the evidence (0cc60fc, 2026-12-11, 4215 + 4213)? | **Yes**: `find UI  Sublime's find panel`, then *but verify.pdf uses PdfPane's find prompt: Sublime's find panel behaved in a way build 4215 on Windows was not measured for*, then *its evidence: a test*. With the prompt open Status refuses (*PdfPane: Status would close the input box that is open -- ...*), so the rig closed it first. Record: `~/.claude-scratch/pdfpane/vhA/answers.md` (runs `20261211-125417-b1-4215`, `-131314-b1-4213`; `vhA/evidence/466-status-*.txt`). |
| [dev rig] And back (§8g): *PdfPane: Try the native find panel again*; the panel on the next ctrl+f, the entry in a tab that never fell back, a new Status (0cc60fc, 2026-12-11, 4215 + 4213)? | **Yes**: in the fallen tab the row is listed; Enter: *PdfPane: this tab uses Sublime's find panel again*; ctrl+f opens Sublime's find panel; a new Status reads `find UI  Sublime's find panel` with nothing under it. **The box's "in a tab that never fell back the entry is greyed" was false**: there `is_enabled` and `is_visible` are False and the palette HIDES the row (the full caption typed lists nothing; shots `~/.claude-scratch/pdfpane/vhA/runs/20261211-125417-b1-4215/87-472-palette-other-tab.png` against `97-472-palette-fallen-tab.png`). Record: `~/.claude-scratch/pdfpane/vhA/answers.md` (runs `20261211-124439-b1-4215`, `-125417-b1-4215`, `-131314-b1-4213`; `vhA/evidence/472-status-*.txt`). |
| [dev rig] Vintage, what is left (§8h): the bar's whole line and Status with Vintage on; Sublime's panel with it ignored again (0cc60fc, 2026-12-11, 4215 + 4213)? | **Yes**: with Vintage out of `ignored_packages` (`vim_package` 'Vintage') ctrl+f opens the prompt and the bar's whole line is *PdfPane: Vintage is on, whose n, N and / search the buffer themselves; this tab uses PdfPane's find prompt*; Status: `find UI  PdfPane's find prompt, in every PDF tab: Vintage is on, whose n, N and / search the buffer themselves`. Vintage ignored again (`vim_package` None): ctrl+f in a tab opened after (later.pdf) opens Sublime's find panel (`find:input`), in the old tab too. Record: `~/.claude-scratch/pdfpane/vhA/answers.md` (runs `20261211-124630-b2-4215`, `-131438-b2-4213`; `vhA/evidence/480-status-*.txt`). |
| [dev rig] A buffer repair keeps its page (§1): far down a long document, the tab made to repair itself with Edit ▸ Undo from the menu, a search up, and the same from a Split View clone; the same page and position and one *"… is not one line per page any more -- rebuilding it"* line (0cc60fc, 2026-12-11, 4215 ×3 + 4213)? | **Yes where a repair happens, and the box's route makes none**: Edit ▸ Undo (*Undo Pdf Pane Splice*) in the tab and in its clone is swapped for PdfPane's mark undo (`_undo_instead`, since the better undo of 2026-12-07): *PdfPane: nothing to undo*, no repair, both views on their pages (tab p. 40, clone p. 55); a save's read-back rebuilt nothing either. The buffer is rebuilt only by File ▸ Revert File, Reopen with Encoding or a foreign edit: Revert at p. 40 gave exactly one *"PdfPane: the buffer of verify.pdf is not one line per page any more -- rebuilding it"*, and the view was put back to y 90074, where it was, still there at +1 s and +8 s; no jump to the top. Record: `~/.claude-scratch/pdfpane/vhB/answers.md`, 72 (runs `vhB/runs/20261211-133719-d1-4215`, `-134201-d1-4215`, `-134931-d1-4215`, `-142042-d1-4213`). |
| [dev rig] Undo in the other clone (§8i): a search up in one, Edit ▸ Undo from the menu in the other; both tabs repair once, with no flicker loop (0cc60fc, 2026-12-11, 4215 ×3 + 4213)? | **No repair, and none can come: the box's wording was false.** Edit ▸ Undo in the clone is PdfPane's mark undo, never the buffer's: no *"rebuilding it"* line, no repair call in 5 s; it took back the run's saved highlight (*PdfPane: took back the highlight -- removed from verify.pdf on the next save -- ctrl+y to redo*). **Found: its reveal moved the TAB (p. 40 -> p. 1), not the clone it was pressed in** (3/3, 1/1 on 4213). **Fixed on master** (3508b99, PLAN 55c7a2e): a step's reveal lands in the view it was pressed in. Record: `~/.claude-scratch/pdfpane/vhB/answers.md`, 525; shots `vhB/runs/20261211-134201-d1-4215/{145-525-before,167-525-after}.png`. |
| [dev rig] Are folds per view or per buffer (§8i)? Clones side by side, a search up in one: the other's page line shows nothing (0cc60fc, 2026-12-11, 4215 ×3 + 4213)? | **Per view**: the host line's fold taken out in the tab alone leaves the tab's folds `[]` while the clone keeps `[[70, 224]]` (put back at once). PdfPane folds every view, so after a real click into each both list the same fold, and `buffer().views()` holds both clones. The other's page line shows nothing: the layout (560 px) is narrower than the viewport (846), no horizontal scrollbar, its caret at the line start, folded. Optional shot: `vhB/runs/20261211-134743-d2-4215/46-512-searched.png`. Record: `~/.claude-scratch/pdfpane/vhB/answers.md`, 512. |
| [dev rig] [panel] Clicking into the other clone, the panel open: is the Find log's `activated:` line before or after `selection moved in` (§8i; 0cc60fc, 2026-12-11, 4215 ×4 + 4213)? | **Before**: per click `activated:` twice (the tab's `on_activated` first, then the clone's, ~7 ms apart), ~3 ms later *selection moved in* for both views, then PdfPane's re-show and its calibration landing in the clone; the click back into the tab the same order. The `activated:` line names only the file's path, so the Find log cannot tell tab from clone. Record: `~/.claude-scratch/pdfpane/vhB/answers.md`, 521; `vhB/evidence/521-findlog-*.txt`. |
| [dev rig] [panel] Two views of one PDF (§8i): search in one; the other does not rewrite the buffer; the panel open, click into the other and press a toggle: it searches there; close one and the other keeps working (0cc60fc, 2026-12-11, 4215 ×4 + 4213)? | **No rewrite** (no repair, no *"is not one line per page"* line in any run), and **closing one leaves the other working** (ctrl+w on the tab: no box, the clone becomes the tab and loads; its search is not carried over, F3 searches the field's query again, a new search works). **The toggle searches nothing there, and that is Sublime's own**: a find-panel toggle re-searches only while the keyboard is in the find field. After the click PdfPane's re-show hands the keyboard back to the clone, and with the keyboard in any view -- that clone, or the tab the search was made in, and a .txt with PdfPane off alike -- Sublime flips the option and recounts (*"14 matches"*) but moves no selection, so PdfPane has nothing to land and reads the option at its next calibration; clicked into the field first, the toggle searches the clone (batch vhD, 4215 ×3 + 4213, PdfPane off and on). The keyboard being in the clone is PdfPane's own re-show handing it back, which touches your 2026-09-13 reason for keeping the re-show: **your decision (2026-12-11): leave it, Sublime's** -- PdfPane neither searches again on a toggle nor keeps the field's focus at the re-show (PLAN, X-TOGGLE-FROM-VIEW). Record: `~/.claude-scratch/pdfpane/vhB/answers.md`, 507, and `vhD/answers.md`, 507; shot `vhB/runs/20261211-134505-d2-4215/63-507-toggled.png`. |
| [dev rig] The restart (§8i): every tab back with its pages, titles and scheme, no `…` left, the panel if open on the tab in front once with the focus in it, and no console line but PdfPane's usual ones (0cc60fc, 2026-12-11, 4215 ×3 + 4213)? | **Pages, titles, scheme, no `…`, the console: yes.** slides.pdf and outline.pdf back on p. 2 (asleep until seen, then exact), verify.pdf's clone on p. 35 exact; the titles right; every tab in Mariana's generated scheme (background #303841); no host line and no fold in any view; Sublime's console, read over its whole length, holds no *"Unable to find"* and no error line. **The searched tab came back at its page's top, 468 px higher than it was** (y 11766 -> 11298 at zoom 0.6: a restart restores the page, not the point): being built (the restart-spot build, your decision 2026-12-11, *"ok, then write on rest"*); the dev rig re-checks the restored place after that build, so nothing is left for your eye. **The panel** did not come back with hot exit, so its part does not arise. **The clone, not the tab that had the focus, is active after the restart**: Sublime's own (batch vhD: the later sheet of the selection, PdfPane off the same). Record: `~/.claude-scratch/pdfpane/vhB/answers.md`, 502, and `vhD/answers.md`, 502; shots `vhB/shots/502-console-*.png`. |
| [dev rig] The restart spot (§32), design R2/R5/R6/R7: box 502 with the build on every exit route, a narrower window, the clone's pair at rest, the write invisible (8f2744e, 2026-12-11, 4215, 4213 on (a), (c), (g))? | **Yes, except R2 (f)'s x**: tab 11766 -> 11766 and clone 21892 -> 21892 by ✕, File ▸ Exit, twice untouched, wheeled mid-page, hot exit off, a project's reopen (master: 11766 -> 11298); a clone hidden at the restart and zoomed past fit comes back at the wrong x, declared X-HIDDEN-CLONE-X; the narrower window within X-WIDTH-SKEW; the pair agrees 60/60; no change on screen at 30 recorded writes. PLAN, *The restart spot*. Record: `~/.claude-scratch/pdfpane/vhE/answers.md`. |
| [dev rig] §8e, two PDF tabs with the find panel open: the toggle from the other tab, side by side, show_panel at a tab switch, a tab closed in front (0b1bf5e, 2026-12-11, 4215 ×3 + 4213; the close 4215 ×2 recorded)? | **Yes, each.** The Case toggle pressed with the keyboard in the other tab only updates Sublime's counter (no `research`, the focus and the query stay, space scrolls); from the field it searches that tab anew; back in the first, F3 finds there; no `…` left. Side by side: every click BESIDE the paper leaves the focus in the tab clicked (32/32, two groups and two selected sheets); a click ON the paper focuses nothing, PLAN's 2.0 item (his "Defer to 2.0", 2026-12-07). The switch's re-show reaches both hooks: `on_window_command saw show_panel` and `on_post_window_command saw show_panel`. ctrl+w on the tab in front (focus in the tab or the field): the panel ends once on the next tab, the focus in it, no flicker of the field. Record: `~/.claude-scratch/pdfpane/vhF/answers.md`. |
| [dev rig] §8f, the scheme picker on HEAD: over a project window, Esc after a rest, Enter in both layouts, the first rest on a scheme never used, Esc with an "auto" reader (0b1bf5e, 2026-12-11, 4215 ×2 each, recorded)? | **Yes, each, by the reads and frames.** The PDF tab keeps the project's pair throughout (no restyle, no file, no `PdfPane:` line); unfocused, its surroundings tint per hovered entry, never the entry's colour -- Sublime's (PdfPane off the same on a pinned text view). Esc after a rest: colours +314-324 ms, paper +1.10-1.13 s later, one repaint; back in 108-118 ms; the second window follows 1.28 s later; a quick Esc leaves Sublime on the entry (its preview comes 280-325 ms after the Esc). Enter: (a) no change; (b) Mariana's colours around Breakers' paper 1.18-1.21 s, then Monokai in one repaint, never the dark paper; (c) (i) 1.15 s then Breakers, no repaint, (ii) a 50-66 ms blink, no repaint. A never-used scheme: its paper 0.22-0.25 s later than a known one's (1.27-1.32 s vs 1.05-1.07 s). The "auto" reader: colours back in 69-80 ms, Breakers' paper 1.24-1.25 s, one repaint. Every repaint passes through a blank page of the new paper for 84-163 ms (the eye box). Record: `~/.claude-scratch/pdfpane/vhF/answers.md`. |
| [dev rig] §8f, a PDF tab dragged to another window and out into a new one (47c7a68, 2026-12-12, 4215 ×2 + 4213, recorded)? | **Yes.** Torn out of a project window (Monokai) into a new one: its old colours for 311-321 ms on the first tear-off, 73-130 ms later (M8), then the new window's; dropped into the project window's tab bar it wears Monokai from its first frame (the box expected the old colours first: better). No `PdfPane:` line; the Viewer survives every move. Each colour change then showed a blank page of the new paper for 132-322 ms (before 59e5c66's one-step swap). The two windows by the rig's simple way: one F11 window behind, the second by Sublime's own tear-off. Record: `~/.claude-scratch/pdfpane/vhG/answers.md`. |
| [dev rig] §8i, a clone in a second window: find and Back (47c7a68, 2026-12-12, 4215 ×2 + 4213)? | **Yes, identical each run.** The tab on p. 3, its clone torn off to a new window at p. 40: typing "without" → p. 4 (1 of 3), Enter p. 5, F3 p. 9, F3 p. 4; a link on p. 15 → p. 7, alt+left back to p. 15 at the exact y; the clone's bar names its own page at each step; the tab stays on p. 3; no traceback. Record: `~/.claude-scratch/pdfpane/vhG/answers.md`. |
| [dev rig] §15, RQ-W: P' in a second window, the first focused -- does the first click reach the phantom, which window's front view runs the command, does a window-1 sheet hold window 2's point (47c7a68, 2026-12-12, 4215 ×2 + 4213, 12 clicks)? | **The first click follows the link; the command runs in the CLICKED view (window 2); a window-1 sheet can hold the point by geometry but is never asked.** PLAN, *Links in side by side and Split View*. Record: `~/.claude-scratch/pdfpane/rqw/answers.md`. |
| [dev rig] §10, R28 and R45: a keyed PDF tab with a Split View clone dragged to another group, within its group, out to a window and back; the mark written once (3774189, the drag fix; 2026-12-12, 4215 ×2 + 4213)? | **Yes, after the fix** (on 47c7a68 and 9f8f420 the clone took the document during the drag and no save wrote: class 1, PLAN's R45/R28 note). 54 drags: g28 3/3, g45 3/3 and with the clone torn off first 3/3, six fresh tabs 18/18, the reorder past the clone 3/3, a focus-lost save during the drag 3/3 — the Viewer kept, the clone stays a clone, each mark written once, no 'is open in this tab now', no traceback. Every on_pre_move had its on_post_move and the move record was empty after each; no main-thread timeout ran inside any of 55 brackets. Escape does not cancel a tab drag; a drop at its own place is a full bracket; a release on the status bar tears the tab off. The master control the same day still loses the Viewer. Record: `~/.claude-scratch/pdfpane/dragacc/answers.md`. |
| [dev rig] A side-bar click stays a tab (§11; 571d9d1, 2026-12-12, 4215 ×2 + 4213)? | **Yes, 3/3**: verify.pdf by a click is a full keyed PdfPane tab (not semi, not transient) and stays, the same view, after b.txt (a semi preview beside it) and n.tex (replacing that preview). Record: `~/.claude-scratch/pdfpane/vhH/answers.md`. |
| [dev rig] A file that is not a PDF (§11; 571d9d1, 2026-12-12, 4215 ×2 + 4213, three arms each)? | **Sublime's declined view at the clicked place, no box**, the bar *could not open not-a-pdf.pdf -- see the console*; a shift+click beside n.tex leaves both side by side. **A blank moment first, 211-467 ms** (12 routes): an empty PdfPane tab ~150 ms, then Sublime's view. Declared class 3, X-NOTPDF-BLANK (PLAN, the take-over; the main session's call). Record: vhH's answers.md. |
| [dev rig] A right click on an encrypted PDF (§11; 571d9d1, 2026-12-12, 4215 ×2 + 4213)? | **Yes, 3/3**: the menu up at +10-35 ms, the password prompt at +200-400 ms under it with the menu still up; Escape closes the menu, Escape again the prompt; the locked tab says it needs a password. Record: vhH's answers.md. |
| [dev rig] Two groups (§11; 571d9d1, 2026-12-12, 4215 ×2 + 4213)? | **Yes, 3/3**: the side-bar menu has *Open as Text*, and it opens in the PDF's group [1,0], n.tex untouched at [0,0]. Record: vhH's answers.md. |
| [dev rig] Auto-open off (§11; `auto_open_pdfs` false; 571d9d1, 2026-12-12, 4215 ×2 + 4213)? | **Sublime's preview, no pages, no box, 3/3.** ctrl+s is not refused, and Sublime rewrites the PDF (5,367,012 → 5,366,879 B): declared X-SUBLIME-TEXTSAVE, his decision 2026-11-03 (no guard against Sublime's own save). Record: vhH's answers.md. |
| [dev rig] An encrypted PDF open as bytes (§11; 571d9d1, 2026-12-12, 4215 ×2 + 4213; side bar and palette)? | **Yes, 3/3**: *Open in PdfPane* asks first, the byte view unchanged under the prompt; Escape leaves the view as it was (same text, not dirty). Record: vhH's answers.md. |
| [dev rig] Forward search while a build writes the PDF (§11): no second tab, and the keyboard in the `.tex` also on a refused press, its line on the `.tex`'s bar (369e033, 2026-12-12, 4215 ×2 + 4213, 33 presses a run, through a pdflatex loop)? | **Yes, 3/3, 39 refused presses**: after every one the keyboard ends in fw.tex (the PDF's tab active for a few ms on the way, as on every accepted press), and both bars say *PdfPane: fw.pdf is changing on disk -- try again in a moment* (856-6013 ms); one fw.pdf view throughout. A kept press whose reload failed told the .tex *… PdfPane: Reload in fw.pdf's tab tries again*. The `changed` dialog came once (a pilot) and the keyboard after its Cancel was not measured. On 571d9d1 the keyboard stayed on the PDF on 2 of 18 presses. Your eye, §11. Record: `~/.claude-scratch/pdfpane/box7/answers.md`. |
| [dev rig] The landings, as chosen (§30; 571d9d1, 2026-12-12, 4215 ×2 + 4213)? | **Yes, 3/3**: outline.pdf's *Alpha One* 8.05 pt under the view's top; hr.pdf's TOC link, a `\ref` to a figure and one to an equation each a third down (0.3332-0.3333 of the view), the target line and the line above it not cut. Shots for your eye, §30. Record: `~/.claude-scratch/pdfpane/vhJ/answers.md`. |
| [dev rig] ctrl+r opens still (§30; 571d9d1, 2026-12-12, 4215 ×2 + 4213)? | **Yes, 3/3**: the view does not move at the open, the highlighted row is the bar's § (*Beta One*), Escape moves and writes nothing; arrowing previews, Enter stays (one Back entry), Escape after a preview puts the view back. After that Escape the bar names what is at the reading line, not the previewed entry (the code's rule). Record: `~/.claude-scratch/pdfpane/vhJ/answers.md`. |
| [dev rig] Back and Forward (§30; 571d9d1, 2026-12-12, 4215 ×2 + 4213)? | **Yes, 3/3**: Back returns to the TOC's exact viewport (2636 and 2996 px), Forward to the landing (12610, 20318). After Forward the bar names the reading line, not the entry (the code's rule). Record: `~/.claude-scratch/pdfpane/vhJ/answers.md`. |
| [dev rig] The bar while reading (§30; 571d9d1, 2026-12-12, 4215 ×2 + 4213)? | **Yes, 3/3**: scrolled in 54 px steps through outline.pdf, the § equals the heading at the line a third down at all 25 steps; after an outline jump it names the entry picked (*Gamma One*) until the first scroll; at the top outline.pdf names *Alpha*, and hr.pdf's title page nothing. Record: `~/.claude-scratch/pdfpane/vhJ/answers.md`. |
| [dev rig] The last entry (§30; 571d9d1, 2026-12-12, 4215 ×2 + 4213)? | **Yes, 3/3**: ctrl+r to hr.pdf's *Coda at the bottom of the document*: the view ends at the document's end (Down moves nothing), the bar names *Coda*; one step up and it names the reading line's *Third closing note on the last page*. Record: `~/.claude-scratch/pdfpane/vhJ/answers.md`. |
| [dev rig] Sideways (§30; 571d9d1, 2026-12-12, 4215 ×2 + 4213)? | **Yes, 3/3**: at 250 % on the page's right half (x 2270), a jump to a target out of sight scrolls sideways (x 796, the target in sight); the next jump, its target in sight, leaves x at 796. Record: `~/.claude-scratch/pdfpane/vhJ/answers.md`. |
| [dev rig] Split View (§30; 571d9d1, 2026-12-12, 4215 ×2 + 4213)? | **Yes, 3/3**: a link pressed in the clone moves the clone only (941 → 5622 px, a third down), the tab stays at 3338; each bar names its own § (*Scope …* and *Results …*). Record: `~/.claude-scratch/pdfpane/vhJ/answers.md`. |
| [dev rig] Page titles (§30; 571d9d1, 2026-12-12, 4215 ×2 + 4213, recorded)? | **Yes, 3/3**: book.pdf's part page *I First Part*, chapter page *Opening Chapter (+2)*, a page with no heading the section continuing (*Beta Section*), *Closing Chapter (+1)*; each title the first one drawn, none changed after. Record: `~/.claude-scratch/pdfpane/vhJ/answers.md`. |
| [dev rig] The fixtures' crosses (§30; 571d9d1, 2026-12-12, 4215 ×2 + 4213)? | **Yes, 3/3**: on dests.pdf's cropped, rotated (90, 180, 270 + crop) and offset pages each XYZ row's blue cross lands within 0.8-1.3 px of PdfPane's target point; the FitR and Fit rows land at the page top. Record: `~/.claude-scratch/pdfpane/vhJ/answers.md`. |
| [dev rig] Another file (§30; 571d9d1, 2026-12-12, 4215 ×2 + 4213, recorded)? | **Yes, 3/3**: the hover shows `file:other.pdf#page=1&zoom=nan,100,600` (~630 ms after the hover, every recording); a press says *PdfPane: that link goes to another file -- other.pdf* and the view stays (a named-destination link the same). Record: `~/.claude-scratch/pdfpane/vhJ/answers.md`. |
| [dev rig] Deleted with Sublime closed (§8j): `Packages/User/PdfPane/` deleted, then Sublime started with a PDF tab restored; does *"Unable to find"* appear first, does the tab come back in its scheme, is the folder written again (0cc60fc, 2026-12-11, 4215 + 4213)? | **It appears first, as three modal boxes**: at the window's first activation Sublime shows *"Error loading colour scheme Packages/User/PdfPane/Pages 303841 d8dee9.hidden-color-scheme: Unable to find …"* [OK] three times, one after the other, and the console fills with more than 50 such error lines around PdfPane's own *"Sublime has not listed … after 5 s"*. After the boxes the folder is written again and the tab is in its scheme (#303841, p. 12 kept). The boxes are inferred to be Sublime's own error for a missing scheme (unmeasured with PdfPane off). README's *"harmless while Sublime is closed"* was false and is corrected; declared in PLAN (class 3, the main session's call; an existence check at activation is not built). Record: `~/.claude-scratch/pdfpane/vhB/answers.md`, 546; shots `vhB/shots/546-console-*.png`, `vhB/runs/20261211-141536-e2r-4215/08-546-restored-first.png`. |
| [dev rig] Deleted while Sublime runs (§8j): the folder deleted, then a PDF opened; what does the tab draw against the scheme, and does the console say *"Unable to find"* (0cc60fc, 2026-12-11, 4215 ×2 + 4213)? | **Modal boxes, and white**: Sublime's *"Error loading colour scheme … Unable to find …"* box three times at the open, then once at every later activation of a PDF tab (6 in a run), and the same text as console error lines; both tabs, the new one and the one already open, draw on white (`style()` background #ffffff against Mariana's #303841), the hidden line's caret visible at the right of the page line; the folder stays absent until the next start. Inferred to be Sublime's own error for a missing scheme (unmeasured with PdfPane off); README corrected, declared in PLAN (class 3, the main session's call; an existence check at activation is not built). Optional shots: `vhB/runs/20261211-140242-e3-4215/{25-553-b-open,36-console-553}.png`. Record: `~/.claude-scratch/pdfpane/vhB/answers.md`, 553. |
| [dev rig] Undo on a tab PdfPane could not open (§10b; your list 3): ctrl+z and *Edit ▸ Undo* there, and is the Edit menu's *Undo* row enabled (0cc60fc, 2026-12-11, 4215 ×2 + 4213)? | **Both say** *PdfPane: x.pdf is not open in this tab -- not undone; PdfPane: Reload tries again*, word for word; the row reads *Undo Pdf Pane Replace* and is **enabled** (read with `GetMenuState` on the open menu; the control, a new text view's *Undo*, reads greyed). Nothing visual left. Record: `~/.claude-scratch/pdfpane/vhB/answers.md`, 698. |
| [dev rig] Quiet ctrl+s (§10b): a pdfunite output with a highlight, ctrl+s and then *File ▸ Save*; a healthy PDF; a read-only PDF with a highlight (0cc60fc, 2026-12-11, 4215 + 4213)? | **Yes**: ctrl+s shows no box, the bar *PdfPane: your 1 mark is not in u.pdf yet -- mutool refused to write it; Save As writes it into a new file*, the tab dirty; *File ▸ Save* Sublime's *Unable to save* (declared); the healthy PDF *wrote 1 mark into h.pdf*; the read-only one refused by `pdf_pane_refuse_save` before any save, no box, *… the last save attempt found it read-only; clear that, then save again* (the designed past tense: the press is the attempt). *File ▸ Save* on the read-only tab shows two boxes, *File is write-protected*, then *Unable to save*: W then U, as declared; *no box can come* is ctrl+s's. Record: `~/.claude-scratch/pdfpane/vhB/answers.md`, 706. |
| [dev rig] A PDF that turned into a password PDF (§10b; item P, your list 11): the bar and Reload, closing and reopening with the password; with an unsaved highlight, ctrl+s and ctrl+z (0cc60fc, 2026-12-11, 4215 + 4213)? | **Yes, every line**: with no mark the bar says by itself, 0.5 s after the copy, *PdfPane: p.pdf needs a password now -- close this tab and open p.pdf again*, and Reload says it again; reopened, *Password for p.pdf:*, and the password opens it (70 pages). With an unsaved highlight: the disk-change line, then Reload *q.pdf needs a password now* (no remedy); ctrl+s *your 1 mark is not in q.pdf yet -- q.pdf needs a password now*, no box; ctrl+z takes the highlight back and the remedy returns, the tab clean. Record: `~/.claude-scratch/pdfpane/vhB/answers.md`, 718; shot `vhB/shots/718-p-asks-bottom.png`. |
| A document over the save-rescue limit says so instead of pretending (§3)? | **Moot: there is no limit any more.** The save net's (C), commit 2 (2026-10-31) took `RESCUE_LIMIT`, the snapshot and `put_back` out; every save of a PDF tab is diverted, whatever the PDF's size (`docs/PLAN.md`, the save net v3.14, *(C), commit 2*; `test_wiring` pins `RESCUE_LIMIT` gone). |
| Find's fallback prompt (§3): does ctrl+f show the old query selected, typing replace it, and alt+r keep what stands there (the dev rig, 0648453, 2026-11-06, 4215 + 4213, 3/3, the prompt forced with `findui.fall_back`)? | **Yes**: `V.select_panel_text` selects the query at an open and at ctrl+f; "the" open, alt+r, x gives "x"; a typed "the", alt+r, x gives "thex". The mode's caption is not seen while the prompt stays up (X-PROMPT-MODE, declared). `docs/PLAN.md`, *Input panels (the rig, 4215, 2026-11-06)*; record `~/.claude-scratch/pdfpane/native-open/rig/README.txt`, *Master 0648453: panels*. |
| [dev rig] ctrl+h in a PDF tab, re-checked (§8c): the find panel, and "PdfPane: this is a reader; nothing to replace" still on the bar after the park, for some six seconds (95c58db, 2026-11-22, 4215)? | **Yes**: set at ctrl+h (08:20:37.957), on the bar with the find panel open, erased at ctrl+h + 6.006 s; ctrl+h opens Sublime's find panel (`find:input`) also from Find All's list (R9, d69c443, 2026-11-15). Record: `~/.claude-scratch/pdfpane/find-all/rig/README.txt`, *Find line inferences (95c58db)*, "ctrl+h race", and *R9*. |
| [dev rig] In Selection on, then Find Prev (§8d): does the landing read `anomaly=True` (68ae92d, 2026-11-14, 4215 + 4213, fa-isel2's arm P, In Selection's state read from its button's pixel)? | **There is no landing**: with In Selection on, the toggle, Find, Find Prev and Find again gave no landing and no line, and Sublime's own bar said "Unable to find the in selection" -- nothing is searched inside, and no find is applied unreported (as *In selection, on and off?* above). Record: `~/.claude-scratch/pdfpane/find-all/rig/README.txt`, *In-selection fix 68ae92d*, (2). |
| §8f's project file edited outside Sublime (a record): does the code tab follow, and the PDF tab -- at once, after a click, or not at all (box 25's dev-rig check, afcf5b6 and 47589c7, 2026-10-15, 4213)? | **Neither follows**: nothing changed within ~20 s on either commit, the code tab included, Sublime in front throughout; ctrl+1 changed nothing. Record: `~/.claude-scratch/pdfpane/box25/devrig-check/README.txt`, *l4*. |
| [dev rig] Vintage on (§8h): does ctrl+f in a PDF tab open PdfPane's prompt and say why (95c58db, 2026-11-22, 4215, the find-line inferences' O3)? | **Yes**: with `ignored_packages` [] in the rig's Preferences, the standing reason read "Vintage is on, ..." and ctrl+f put the focus in the prompt (`input:input`), its line on the bar beside "INSERT MODE". The whole bar line, the self-check's line and the way back stay a [dev rig] box (§8h). Record: `~/.claude-scratch/pdfpane/find-all/rig/README.txt`, *Find line inferences (95c58db)*, O3. |
| Only on a Mac (§8k): is Find All Under ctrl+cmd+g, as PdfPane binds it in a PDF tab? | **Yes**: Sublime's own `Default (OSX).sublime-keymap` (build 4215, read from the dev rig's `Default.sublime-package`, 2026-12-11) binds `ctrl+super+g` to `find_all_under`, the key PdfPane's OSX keymap binds. |
| [dev rig] §10's rename, then save: does the tab follow the new name and the save write the mark into the renamed file (save-net-314 b2f2dea, 2026-10-24, 4213, R38; ec0ae2e, 2026-12-11, 4215)? | **Yes**: R38 (b), a rename on `\\wsl.localhost` (case-sensitive) then ctrl+s or *File ▸ Save*, 6/6: "thesis.pdf was renamed to Thesis.pdf -- this tab follows it", the mark written once, no box; R38 (a) on C:\ the same, 6/6; a rename to `renamed.pdf` across a hot-exit restart follows with the same line (3/3, 2026-10-24) and ctrl+s says "wrote 1 mark into renamed.pdf" (2026-12-11). The rename was Sublime's `rename_file` with the new name given. Record: `~/.claude-scratch/pdfpane/save-net/v314rig/README.txt`, *R38*, *BLOCK 3*; `~/.claude-scratch/pdfpane/vfy1/answers.md`, s314. |
| [dev rig] §10's locked PDF, then ctrl+w and *Save*: one Sublime box, the tab kept and dirty with its line, and the mark written once the file is free (save-net-314's acceptance, R10 and R32, b2f2dea, 2026-10-24, 4213)? | **Yes**: held by another program, "Unable to save" only; read-only, the write-protected box, then "Unable to save"; the PDF's sha unchanged after every refusal; the tab stays, dirty, its mark pending, with "your 1 mark is not in c.pdf yet -- the last save attempt found it read-only; clear that, then save again" (R32, 9/9); cleared or released, one save writes the mark once. A close's *Save* still shows Sublime's box under quiet ctrl+s. Record: `~/.claude-scratch/pdfpane/save-net/v314rig/README.txt`, *ACCEPTANCE b2f2dea*, R10, R32. |
| [dev rig] §10's *Don't Save* on the original, then the clone: does the clone keep the mark, and its save write it once (save-net-314, CLOSE-SELECTED (c) on 437ae58 and RECHECK 30fe34c, 2026-10-25, 4213)? | **Yes**: ctrl+w on the original, the clone open, *Nein*: the clone is the heir, dirty with the mark, and ctrl+s writes it once (116992 B, "Highlight:" once, 3/3); Close Tab and the tab menu's other closes the same, the original's pending mark carried into the clone (24/24). Record: `~/.claude-scratch/pdfpane/save-net/v314rig/README.txt`, *CLOSE-SELECTED* (c), *RECHECK 30fe34c* ("master's plain ctrl+w arms on the build"). |
| [dev rig] Find All's status line (§13): `PdfPane: Find All "…" -- the list is in the panel below`, never Sublime's `Found N matches`, gone when the list closes; spaces only say `search first, then Find All lists them` (the find-all final build 0413c6b, 2026-11-16, 4215 + 4213)? | **Yes, with one flash**: the line at +0/+1/+3 s; the whitespace-only line at +0/+1/+3 s with no "Found N"; Escape at ~1.5 s took it away by +300 ms; Sublime's "Found 26 matches" (the decoys' count) showed once in 12 grabs, at +0 on 4213, painted before PdfPane's line, gone within a second. Record: `~/.claude-scratch/pdfpane/find-all/rig/README.txt`, *Find All final build (0413c6b)*, 4. |
| [dev rig] A covered PDF, the panel form (§13): does the bar say `… is not in front -- Enter brings it`, and a click on the PDF's tab take it away (0413c6b, 2026-11-16, 4215 + 4213, P4)? | **Yes**: every Down posted it and the bar showed it at +0/+0.4/+1.2 s; a real click on the PDF's tab: gone at the first grab. The list's header was not read: a [dev rig] box (§13). Record: as above, 4 (P4). |
| [dev rig] Results tabs beside the PDF (§13): the PDF and the newest list selected, the keyboard in the list, older lists behind, your own ctrl+click kept, and the panel's `keep in a tab` (0413c6b and e1c1e44 = its code, 2026-11-16, 4215 + 4213)? | **Yes**: three Find Alls in the tab form leave [main.tex, newest, main.pdf] selected, the keyboard in the newest, the older ones out of the selection; a list you put beside the PDF yourself stays (four panes); `keep in a tab` from the panel joins the same way, the new tab beside the sheet that joined the selection last. Record: `~/.claude-scratch/pdfpane/find-all/rig/README.txt`, *Find All final build (0413c6b)*, 5, and *F5 cause* (arm b). |
| [dev rig] A closed PDF's frozen tab opens it again at the match (§13; find-all v3.18 RZ, f7ea55d, 2026-11-16, 4215 + 4213)? | **Yes**: Enter, keypad Enter and a real double-click on a row's text each opened the PDF beside the results tab (`.tex \| results \| PDF`, all selected, the keyboard in the PDF), one landing on the row's page, the band on the row's word, also after zooming in twice and out once; no "opening …" beside '"anchor" (the list) -- page N'; alt+left went back to where it opened; the PDF rewritten while closed: "main.pdf changed on disk since this list read it -- open it and Find All again", nothing opened; after a restart: "this list is frozen -- main.pdf was closed, and its matches were not kept across the restart …". pgfmanual's fresh reopen did not land then (fixed since: §14, *Fresh-open landings*). Record: `~/.claude-scratch/pdfpane/find-all/rig/README.txt`, *Reopen (f7ea55d)*. |
| [dev rig] Box a1 on a real absent tool (§23): a NixOS PDF with no mutool there and the Windows mutool set (RG5, b7c44c3, 2026-12-08, 4215)? | **Yes, as designed**: the PDF opens (300 pages, the Windows mutool), then ONE box, title "Sublime Text", a single OK, the a1 text; a second PDF of NixOS: no box; both bars "a.pdf: Windows mutool (no mutool in NixOS; slower saves of large PDFs)". Its look stays yours (§23). Record: `~/.claude-scratch/pdfpane/vfy-rig/answers.md`, RG5. |
| [dev rig] The pick box's buttons on this German Windows (§24; RP1 and RP3, b7c44c3, 2026-12-08, 4215 + 4213)? | "Reopen 4 tabs \| Abbrechen" (four tabs changed) and "Reopen n.pdf (closes the second view of n.pdf) \| Abbrechen" (a tab with a clone). The title was not recorded; the look stays yours (§24). Record: `~/.claude-scratch/pdfpane/vfy-rig/answers.md`, RP1, RP3. |
| UP1's PATH half (§24): does your PATH hold `WinGet\Links` or the versioned folder? | **The versioned folder**: `cmd.exe /c where mutool` (launched from WSL, 2026-12-05, after your "I just installed it with winget") printed `…\WinGet\Packages\ArtifexSoftware.mutool_…\mupdf-1.28.5-windows\mutool.exe`, not `WinGet\Links`. |
| [dev rig] Remove (§33, RC-3): Package Control 4.2.8's Remove Package on the named load (516bfe5, 2026-12-13, 4215 ×2 + 4213 ×2)? | **Yes, 4/4**: route "event"; the clean tabs and the clone closed, and no view but the kept tab carries `pdf_pane_path` -- the kept tab keeps it by design (the note and the give-back go through it), so the box's "no view carries `pdf_pane_path`" was wrong: the rig's first run (`-014144-`) stopped on exactly that gate, and the rig narrowed the gate to every view but the kept tab after it (that run's state equals the others'). The kept `marks.pdf` nameless, read-only, dirty, its text the note with N = 2, one bar line; the scheme file gone, no box, no "meanwhile" line, no status line of ours (the job's REMOVE-VERDICT: no fails). `_detach_all` + `_removal_pass` 60.09-78.18 ms (plan 1.56-4.38 ms, detach 9.16-19.31 ms, pass 50.93-58.87 ms) against his 2 s; Package Control's syntax reset over 5 views +2.86 to +29.83 ms after the event, on the MainThread; no crash. Record: `~/.claude-scratch/pdfpane/remove-cleanup/after/` (runs `20261213-014144-` and `-014818-rm-remove-4215`, `-014443-` and `-015155-rm-remove-4213`). |
| [dev rig] RC-9 (§33): Install Package again in the same session (516bfe5, 2026-12-13, 4213 ×2 + 4215)? | **Yes, 3/3**: the kept tab named at marks.pdf again, a Viewer, 2 marks pending, page lines (70), dirty, page 5 as before, `places.json` 5 -- written by calling `save_places` through the API (its natural writers are a Viewer's close and an unload), so that check covers the reading of the place, not its natural write. Record: `~/.claude-scratch/pdfpane/remove-cleanup/after/` (runs `-014443-`, `-014818-`, `-015155-rm-remove-*`). |
| [dev rig] RC-9b (§33): remove with the dirty tab, restart with hot exit "always" (`--reuse-data`), then Install Package (516bfe5, 2026-12-13, 4215)? | **Yes**: the tab came back nameless, read-only and dirty with the note; after Install Package a Viewer, 2 marks pending, page lines (70), page 5. Record: `~/.claude-scratch/pdfpane/remove-cleanup/after/` (runs `20261213-015603-rm-rc9b-1-4215`, `-015808-rm-rc9b-2-4215`). |
| [dev rig] Hand delete (§33): the installed zip deleted with `verify.pdf` at page 37 and `install_missing: true`, then a restart (516bfe5, 2026-12-13, 4215)? | **Yes**: the unload 106.4 ms after the delete, route "nowhere", the clean tabs closed, the scheme files gone, the cache kept (`places.json` written), exactly one status line ("PdfPane removed -- see the console"); after the restart Package Control reinstalled from the local repository and `verify.pdf` opened at page 37. Record: `~/.claude-scratch/pdfpane/remove-cleanup/after/` (runs `20261213-015927-rm-hand-1-4215`, `-020117-rm-hand-2-4215`). |
| [dev rig] Disable and Enable (§33; 516bfe5, 2026-12-13, 4215 ×2, master f436492 ×2)? | **Disable: yes**, every run: nothing closed, no scheme file deleted, route none, `places.json` equal to each tab's place before. **Enable** gave every tab back, but pgfmanual's keyed tab, whose buffer has a clone in another group, came back at the wrong page (400 -> 7: build 2/2, master 2/2): that is the older finding, PLAN *Reload loses a clone-paired tab's place* (OPEN), not the removal's. Record: `~/.claude-scratch/pdfpane/remove-cleanup/after/` (runs `20261213-012139-`, `-013200-rm-deup-4215`; master `-012514-`, `-020236-rm-deup-master-4215`). |
| [dev rig] Upgrade (§33): 1.0.1 through Upgrade Package, the query `UpgradePackage` calibrated (Package Control ran `UpgradePackageCommand`, not Upgrade All) (516bfe5, 2026-12-13, 4215 ×2, master ×2)? | **Detach and give-back only, nothing closed**, every run; pgfmanual's clone-paired tab came back at the wrong page (7 -> 1: build 2/2, master 1/2 -- master's run `-012514-` kept 7): PLAN *Reload loses a clone-paired tab's place* (OPEN). Record: `~/.claude-scratch/pdfpane/remove-cleanup/after/` (runs as Disable and Enable's). |
| [dev rig] Upgrade place (§33): big20k at 3000 with its clone parked at 15000 in group 1, pgfmanual hidden at 250, then Upgrade Package (516bfe5, 2026-12-13, 4215 ×2, master ×2)? | **Nothing closed, the managed gate held, the clone kept 15000 and the hidden tab drew its pages at 250 when shown**; big20k's keyed tab kept 3000 in one run of each and came back at 55 in the other (build and master alike): PLAN *Reload loses a clone-paired tab's place* (OPEN). Record: `~/.claude-scratch/pdfpane/remove-cleanup/after/` (runs `20261213-013537-`, `-020912-rm-uplace-4215`; master `-013841-`, `-020610-rm-uplace-master-4215`). |
| [dev rig] RQ-F7, the one build that lists it (§27): `chapters/ch1.tex` with one build, `build/main.pdf`, a right click on a line; and before PdfPane has looked (35dc120, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3**: "Show this line in ../build/main.pdf" the menu's first row, enabled; its click: "PdfPane: ch1.tex:201 is on page 7" (synctex: 7), main.pdf joined beside the .tex (selected [ch1.tex, main.pdf]), the keyboard stayed in ch1.tex. On C: the activation's look ends 19-40 ms after the opening, before any click. **Before PdfPane has looked** (ch1.tex opened into the right group with main.tex focused, the first right click 9 ms after its look started): "Show this line in a PDF…"; its click opened "Show ch1.tex:19 in which PDF?" with ../build/main.pdf first and preselected; Enter: "ch1.tex:19 is on page 1" (expected 1), joined beside the .tex; the pick equals rule P's own answer, so nothing is stored, as designed. Shots for your eye, §27. Record: `~/.claude-scratch/pdfpane/v27/answers.md` (runs `20261213-094453-`, `-095920-`, `-101343-one-*`; `-095610-`, `-101034-`, `-102503-early-*`). |
| [dev rig] RQ-F7, CHOOSE and the list (§27): a second build that includes the chapter (`latexmk -pdf -synctex=1 -outdir=out -jobname=draft main.tex`), a right click in `ch1.tex` (35dc120, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3**: "Show this line in a PDF…"; its click: "Show ch1.tex:201 in which PDF?", the rows ../out/draft.pdf, ../build/main.pdf (each with its whole path as details), ../figure.pdf "no SyncTeX data", ../build/notes.pdf "its SyncTeX data does not name this file's path", "Browse for the PDF of ch1.tex…" last, index 0 preselected. **The box's order was wrong, not the list**: it had `../build/main.pdf` first, but both builds are equally near (distance 1.5) and sorted by name, so draft.pdf is first and is the build preselected. Picking draft: "ch1.tex:201 is on page 7" in draft.pdf, joined beside the .tex, the record stored; the next right click: "Show this line in ../out/draft.pdf". Record: `~/.claude-scratch/pdfpane/v27/answers.md` (runs `20261213-094604-`, `-100031-`, `-101453-list-*`). |
| [dev rig] RQ-F7, his rename example (§27): `main.tex` renamed `thesis.tex` and rebuilt, a right click in `ch1.tex`, with no pick and with a pick remembered (35dc120, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3, with a finding (F-A) and a note.** The rename and the rebuild's thesis.pdf were put in through the API, with no activation. **No pick:** a right click on a new spot read "Show this line in a PDF…" (F6's stat), then "Show this line in ../build/thesis.pdf"; its click: "ch1.tex:101 is on page 4" in thesis.pdf (expected 4); the palette's list: ../build/thesis.pdf first and preselected, ../build/main.pdf "built from main.tex, which is gone". **A pick remembered** (build/main.pdf picked, then the rename): "Show this line in a PDF…", its list under "../build/main.pdf was built from main.tex, which is gone -- Show ch1.tex:101 in which PDF?": thesis.pdf first and preselected, main.pdf with "chosen before -- ../build/main.pdf was built from main.tex, which is gone", draft.pdf "built from main.tex, which is gone", then figure, notes, Browse. **Note, as designed (like D-F1):** the first right click after the rename still named ../build/main.pdf, because no look had checked the record since the pick (the pick's look started before the record existed); its click gave F5's correction, "PdfPane: the menu showed ../build/main.pdf, but ../build/main.pdf was built from main.tex, which is gone -- choose its PDF", and the same list. A rename made in a terminal does not meet it: coming back runs a look. **F-A (master 35dc120 itself, rare):** a second right click at the same pixel with no edit in between starts no look and its click is answered by the old look; after the rename, two clicks at the first spot gave the list from before it (main.pdf first and preselected, no "gone", no thesis.pdf), so Enter would jump into the gone main file's PDF. PLAN, *Finding the PDF of a .tex*, F-A (fixed in 074875e; its rerun passed on 78a2938, the v34 row below). Record: `~/.claude-scratch/pdfpane/v27/answers.md` (runs `20261213-094720-`, `-100146-`, `-101609-rename-*`; `-094855-`, `-100320-`, `-101743-renamepick-*`). |
| [dev rig] RQ-F7, the greyed rows (§27): `build/` deleted, `"pdf_pane_pdf": "nope.pdf"` in the project, a `% !TEX root = ../mian.tex` line (35dc120, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3**, all greyed (is_enabled False): build/ and out/ deleted, in main.tex "Show this line in main.pdf -- not built yet"; the root line in ch1.tex "Show this line in the PDF -- %!TEX root names ../mian.tex, which does not exist"; `"pdf_pane_pdf": "nope.pdf"` in the opened proj.sublime-project (written by set_project_data), in ch1.tex "Show this line in ../nope.pdf -- pdf_pane_pdf points there, and it does not exist", and the key (the rig's User binding of pdf_pane_forward_search) "PdfPane: pdf_pane_pdf points to ../nope.pdf, which does not exist". Record: `~/.claude-scratch/pdfpane/v27/answers.md` (runs `20261213-095020-`, `-100445-`, `-101910-grey-*`). |
| [dev rig] The palette entry (§27): "PdfPane: Choose the PDF for this file…" in `ch1.tex`, a pick, Forget, and with `pdf_pane_pdf` in the project (35dc120, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3**, run from the real palette (typed): "Choose the PDF for ch1.tex", the CHOOSE list's rows, no Forget row; picking draft: "PdfPane: ch1.tex's PDF is ../out/draft.pdf now" and no jump (no PDF tab, no forward_search), the record stored; the palette again: draft "chosen before", the last row "Forget the PDF chosen for ch1.tex (../out/draft.pdf)". With `pdf_pane_pdf: build/main.pdf` in the project and the record still there: a one-row list, that Forget row, under "pdf_pane_pdf in proj.sublime-project decides the PDF of ch1.tex -- change it there"; Forget: "PdfPane: ch1.tex has no chosen PDF now -- the next search looks for it again"; with no record: the one line "PdfPane: pdf_pane_pdf in proj.sublime-project decides the PDF of ch1.tex -- change it there". Record: `~/.claude-scratch/pdfpane/v27/answers.md` (runs `20261213-095139-`, `-100604-`, `-102029-palette-*`). |
| [dev rig] The wait (§27): a project inside WSL opened through `\\wsl.localhost` (an 840-page build, its sidecar 7.39 MB), forward search pressed in a chapter during the look and right after Sublime starts (35dc120, 2026-12-13, 4215 ×2 + 4213, and a restart each)? | **Yes, 3/3 + 3/3, never past 0.2 s.** The key 150 ms after opening ch1.tex came during the activation's look (313-351 ms) and waited on it: "PdfPane: looking for the PDF of ch1.tex…" on the .tex's bar from key +24-28 ms to the answer, 190 / 191 / 168 ms; the jump's line ("ch1.tex:1 is on page 1") at key +2.13 / 2.24 / 2.33 s, mostly the 840-page PDF's open and synctex through wsl.exe. At a restart (`--reuse-data`, ch1.tex restored) the rig's first key comes about 32 s after the start (the sender's update-notice wait), after the start's look; the press still waits for a fresh look (F1): the line 24 / 14 / 20 ms, the jump at +2.15 / 2.03 / 2.15 s. **Not reachable on the rig:** the 5 s "gave up waiting for the PDF of ch1.tex -- still …" (nothing there makes a look hang: no offline share), and a press within the first ~30 s after a start. Shots for your eye, §27. Record: `~/.claude-scratch/pdfpane/v27/answers.md` (runs `20261213-095444-`, `-100908-`, `-102335-wait-*`; `-095723-`+`-095821-`, `-101147-`+`-101245-`, `-102617-`+`-102716-restart1/2-*`). |
| [dev rig] RQ-F1 (§27; 4215 + 4213): the list's rows -- the details line, the annotation, the placeholder, the "…" (35dc120, 2026-12-13, 4215 ×2 + 4213)? | **Yes, on both builds**: every row a QuickPanelItem; the trigger the relative name, the details the whole Windows path plus "chosen before" or "chosen before -- <reason>" as a second details line, the annotation at the right in italics; the "…" in "Show this line in a PDF…" (the menu) and in "Browse for the PDF of ch1.tex…" one ellipsis glyph. **A long placeholder is cut at the panel's width**, the same on 4215 and 4213: "… -- Show ch1.tex:101 ir" (the question lost), "… -- change it t"; your eye, §27. Record: `~/.claude-scratch/pdfpane/v27/answers.md` (shots `v27/shots/`). |
| [dev rig] RQ-F2, the list's arm (§27): after Enter in the list, is the .tex the active view at `set_timeout(0)`, so the PDF joins beside it (35dc120, 2026-12-13, 4215 ×2 + 4213, four jobs)? | **Yes, 3/3 in each**: at the panel's answer and at `_picked` (the `set_timeout(0)` after Enter) ch1.tex is the window's active view (selected [ch1.tex] only); `_join_wanted` answered True and the PDF opened as a new tab beside the .tex (selected [ch1.tex, draft.pdf], [ch1.tex, main.pdf]); with the .tex in the right group the PDF joined it there. The default built holds. After the file dialog: RQ-F3, yours. Record: `~/.claude-scratch/pdfpane/v27/answers.md` (the list, renamepick and early runs). |
| [dev rig] RQ-F4, the restart's arm (§27): does `on_activated` fire for a restored .tex at a start (35dc120, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3**, and the sweep too: after the probe's import (it loads after PdfPane) the plugin_loaded sweep at +5-7 ms calls findpdf.activated(ch1.tex) and its look starts; on_init(views=[ch1.tex]) at +15-23 ms; on_activated(ch1.tex) at +17-27 ms reaches findpdf.activated inside the 2 s throttle, so no second look. The start's look 232-290 ms over `\\wsl.localhost`. The sweep is redundant on these builds and harmless. PLAN, *Finding the PDF of a .tex*. Record: `~/.claude-scratch/pdfpane/v27/answers.md` (the restart runs). |
| [dev rig] RQ-F5 (§27): the look's listings of 20 and 200 entries and an 840-page sidecar's read over `\\wsl.localhost`, none on the UI thread (35dc120, 2026-12-13, 4215 ×2 + 4213)? | **None on the UI thread**: every `_list`, `run_look` and `_read_facts` ran on a `Thread-N (_work)` worker (0 on the UI thread in all 9 WSL runs). Looks: chapters/ (20 entries) 1.8-3.7 ms, proj/ (200) 2.0-4.7 ms, build/ (7) 1.1-3.6 ms; the sidecar's read (7.39 MB gz) cold 220-324 ms, a warm look 14-25 ms (cached per version). Idle, 5× on a worker: 20 entries 0.76-1.5 ms, 200 entries 1.1-1.55 ms, the uncached `_read_facts` 187-215 ms. The design's inference was 2-10 ms per listing and 2-5× of 75 ms for the read. PLAN, *Finding the PDF of a .tex*. Record: `~/.claude-scratch/pdfpane/v27/answers.md` (the wait and restart runs). |
| [dev rig] RQ-F9 (§27): which wins for `pdf_pane_pdf`, a project's settings or a syntax-specific settings file (35dc120, 2026-12-13, 4215 ×2 + 4213)? | **The syntax-specific file, 3/3**: with `build/main.pdf` in the project and `../out/draft.pdf` in User/LaTeX.sublime-settings, ch1.tex's `view.settings()` gave "../out/draft.pdf" and `anchor_of` None (the .tex's folder: the value is not the project's); the row read "Show this line in ../out/draft.pdf" and the key jumped into out/draft.pdf. With the syntax file removed: "build/main.pdf", anchored at the project file's folder, the row "../build/main.pdf", the jump into build/main.pdf. The anchor rule holds under this order. PLAN, *Finding the PDF of a .tex*. Record: `~/.claude-scratch/pdfpane/v27/answers.md` (runs `20261213-095321-`, `-100747-`, `-102213-f9-*`). |
| [dev rig] A covered PDF, the panel form, its header (§13): Find All "anchor" by real keys, the .tex opened over the PDF in its group, the keyboard in the list, a real Down; then a real click on the PDF's tab (35dc120, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3**: the header reads "— 52 matches on 22 pages -- main.pdf is not in front -- Enter brings it" +7 / +10 / +8 ms after the key (in the clip of the first 4215 run +40 ms), the foot carries it too, and the bar shows the list's own "PdfPane: main.pdf is not in front -- Enter brings it". The click on the PDF's tab takes the note from header and foot at once (+6 / +8 / +6 ms; in the clip +60 ms), the header back to "— 52 matches on 22 pages", the message cleared. Record: `~/.claude-scratch/pdfpane/v13/answers.md`, 1 (runs `20261213-105237-`, `-112925-`, `-114907-cover-*`; crops `v13/shots/20261213-105237-cover-4215/`). |
| [dev rig] The page label's underline (§13; find-all v3.18 RU, his decision 2026-11-16: always underlined): live, in a hidden panel rebuilt, after `keep in a tab`, in a frozen tab (on `p. N` only), in a Split View clone, after a restart, in a saved tab; Enter on a row that cannot go; Mariana and Breakers (35dc120, 2026-12-13, 4215 ×2 + 4213, a restart pair each)? | **Yes, 3/3, on both schemes**: every row's `p. N` carries one label region, `markup.underline.link`, flags 800 (NO_FILL\|NO_OUTLINE\|SOLID_UNDERLINE), its text exactly `p. N` in every state: the live panel 52/52; a hidden panel rebuilt keeps 52/52, shown again it is re-listed, 52/52; the kept tab 52/52; that tab frozen by a rebuild ("(old)" on all 52 rows) 52/52, ` (old)` not underlined; a live results tab and its Split View clone 12/12 each; after a hot-exit restart the tab live at the exit comes back frozen 10/10, the changed-frozen one 52/52; a tab frozen by its PDF's close 12/12; a tab saved as a file 0 labels, 0 links. Enter on the frozen tab's row says "PdfPane: this list is frozen -- Find All lists the current version" (changed) / "… -- Find All lists it again" (restored), on the tab's own key, on the bar 34 ms later (the frame checked on 4213). The underline in the link colour, #6699cc on both schemes. Record: `~/.claude-scratch/pdfpane/v13/answers.md`, 2 (runs `20261213-111940-`+`-112217-`, `-113043-`+`-113307-`, `-115022-`+`-115245-labels1/2-*`; crops `v13/shots/20261213-111940-labels1-4215/`, `-112217-labels2-4215/`). |
| [dev rig] A source link in a panel whose PDF changed (§13; his decision 2026-11-17: the source links behave as the page labels): Find All "anchor", "zebra" searched, the PDF rebuilt while the list is hidden, the list shown from the panel switcher; a double-click on a link, then on a row's text (35dc120, 2026-12-13, 4215 ×2 + 4213)? | **Yes on every measured part, with finding v13-F1.** The list is inert, its header "— source links: from the build of 13 Dec 10:51 -- the PDF changed", its foot "source links: from the build of 13 Dec 10:51 -- the PDF changed -- these rows are the version read before; search "anchor" and Find All again to list the current one" (10:51 the build before the rebuild); the links keep their underline (4 link regions, the scope unchanged, no region call at the change). A real double-click on `trees.tex:25` runs `pdf_pane_matches_open` once and opens trees.tex once, at line 25, nothing selected; its first press posts "PdfPane: the PDF changed since this list read it -- search "anchor" and Find All again" on the window (seen). **v13-F1:** a double-click on the row's text puts that refusal on the PDF tab's own status key, and with trees.tex the active view the bar stays "Line 25, Column 1" -- the bar unchanged for 2.9 s in 3/3 (`tools/c6bar.py`); it shows 50 ms after the PDF is activated (the control). PLAN, *Find All as a list of every match*, v13-F1, fixed in 004b305 (its rerun passed on 78a2938, the v34 row below). Record: `~/.claude-scratch/pdfpane/v13/answers.md`, 3 and F1 (runs `20261213-111754-`, `-113433-`, `-115410-inert-*`; crops `v13/shots/20261213-111754-inert-4215/`). |
| [dev rig] Is the stale-sidecar note there (§13): a 23-page PDF copied over main.pdf (the 22-page build's sidecar kept), Find All "anchor" in the panel; and a results tab live, then that copy (35dc120, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3**: the header reads "— 52 matches on 22 pages  (SyncTeX data is from another build: 22 pages, this PDF has 23 -- links may be off)", and every link region is added in `comment` (dim), never `markup.underline.link`. The tab, live with 41-48 links, freezes at the copy and keeps `markup.underline.link` (no region re-added in `comment`). Whether the note is noticed is your eye (§13). Record: `~/.claude-scratch/pdfpane/v13/answers.md`, 4 (runs `20261213-110117-`, `-113615-`, `-115551-stale-*`; crops `v13/shots/20261213-110117-stale-4215/`, the D3 and D2 crops). |
| [dev rig] R8 on Windows, its measured half (§13): native mutool's text index and Find All of `anchor` and `the` on pgfmanual (1,321 pp, on C:), and `synctex edit` through `wsl.exe` on a 2.95 MB sidecar (35dc120, 2026-12-13, 4215 ×2 + 4213, Windows mutool 1.28.5)? | **Measured, 3/3.** The text index, open to complete: 51.3 / 43.3 / 44.4 s (the pilot 53.5 s), against the 17 s WSL figure of design 6.1. Find All "anchor" after the index: the first row +2.9 / 3.2 / 2.7 s, done at 27.5 / 23.6 / 22.6 s, 934 matches on 205 pages (the design's WSL count). Find All "the": the first row +3.0 / 2.1 / 3.1 s, capped at 37.6 / 32.5 / 33.4 s, "stopped after page 297 of 1,321 at 10,035 matches (the limit is 10,000)". `synctex edit` through `wsl.exe -d Ubuntu-24.04 -e synctex` on big.pdf's 2.95 MB sidecar (339 pp, on C:; 20 rows a run, 0 failures): min 377 / 369 / 369 ms, median 392 / 385 / 385 ms, max 471 / 522 / 497 ms. A native synctex.exe: none on the machine, not run (§13). Record: `~/.claude-scratch/pdfpane/v13/answers.md`, 5 (runs `20261213-112350-`, `-113920-`, `-115854-r8-*`). |
| [dev rig] RT14's underline through a live scheme switch, in the panel (§13): Find All with links up, Mariana → Breakers → Monokai → Celeste → Mariana, 3.5 s each (35dc120, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3**: each switch changed the rows' box exactly once, 38-53 ms after the call, and nothing after (the pictures pixel-identical across the three runs). Link and label underline #6699cc (Mariana), #6699cc (Breakers), #67d8ef (Monokai), #000000 (Celeste: no link colour); `no source` #a6acb9 on #303841, #999999 on #fcfdfd, #74705d on #282923 (Monokai: very low contrast), #888888 italic on #ffffff; back on Mariana every colour as at the start. `not looked up` cannot appear in the panel (only a frozen tab writes it, matches.py:2925). Your own schemes are your eye (§13). Record: `~/.claude-scratch/pdfpane/v13/answers.md`, 6 (runs `20261213-110307-`, `-113751-`, `-115726-rt14p-*`; crops `v13/shots/20261213-110307-rt14p-4215/`). |
| [dev rig] RQ10, the palette's route (§26): main.pdf a hidden tab behind main.tex in one group, the real palette's "PdfPane: Forward search (LaTeX) — show this line in the PDF", the PDF left (H1) and right (H2) of the .tex (35dc120, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3, as the row does**: H1, tabs [main.pdf, main.tex], line 30: selected [main.pdf, main.tex], the PDF on its own side, the tab order unchanged, the keyboard on main.tex, "PdfPane: main.tex:30 is on page 1", the band whole in sight, y 0.333; H2, tabs [main.tex, main.pdf], line 70: selected [main.tex, main.pdf], the order unchanged, page 2, y 0.334. Record: `~/.claude-scratch/pdfpane/v13/answers.md`, 8 (runs `20261213-111117-`, `-114428-`, `-120402-pal26-*`, `record.mkv`; shots `37-H1-joined.png`, `62-H2-joined.png`). |
| [dev rig] The name (§26): `pdf_pane_pdf` of `build/main.pdf`, then of the same build inside WSL at a 160-character `\\wsl.localhost` path, another "drive" (35dc120, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3**: the menu's first row (read from the HMENU) "Show this line in build/main.pdf", enabled; clicked, "main.tex:61 is on page 2". The WSL path: "`Show this line in \\wsl.localhost\Ubuntu-24.04\…\build\main.pdf`" (one ellipsis glyph, the file name whole, its folder kept), enabled; clicked, it jumps into that PDF, page 2. No D: drive used (yours). Record: `~/.claude-scratch/pdfpane/v13/answers.md`, 9 (runs `20261213-111409-`, `-114556-`, `-120529-name26-*`; menu crops `v13/shots/20261213-111409-name26-4215/menu-*`). |
| [dev rig] Sideways to the band (§26): the PDF joined beside the .tex by the row (pane 846 px), two real ctrl+= (zoom 1.5625, layout 1,195 px), fully right, a left-column line; fully left, a right-column line; then ctrl+0 (35dc120, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3**: line 20 (page 1, the left column) from x 349: x → 113.0, the band 113.1-583.4, its start 0.1 px from the pane's left edge, 470.3 of 470.3 px in sight, y 0.333, flashed, held to +5 s. From x 0, line 70 (page 2, the right column): x → 227.0, the band 602.6-1072.9, its end 0.1 px from the right edge, y 0.333. At fit width (real ctrl+0, layout 813 < 846) lines 20 and 70 land with x 0 → 0, and `shown_across` is never asked. Record: `~/.claude-scratch/pdfpane/v13/answers.md`, 10 (runs `20261213-111542-`, `-114713-`, `-120646-side26-*`; frames `v13/shots/20261213-111542-side26-4215/frame-J1-*.png`). |
| [dev rig] B4, a rename follows at once (§29): x.pdf (verify.pdf), File: Rename File from the real palette, `y` typed, Enter (00923ed = master 7874807's code, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3**: Sublime's retarget gives `file_name` y.pdf at Enter +23 / +6 / +20 ms, and in the clip the caption reads "y.pdf" 47 ms after the Enter (a 4215 pilot's frame). The Viewer's path and `pdf_pane_path` follow at +707 / +422 / +616 ms, with the console's "PdfPane: x.pdf was renamed to y.pdf -- this tab follows it" at the same moment. "no longer on disk" 0 times, on the console and in status.txt. At +10 s the tab is loaded, 70 pages, the page line unchanged; y.pdf exists and x.pdf is gone. PLAN, *Save As of a repaired PDF*. Record: `~/.claude-scratch/pdfpane/v10/answers.md`, §29 B4 (runs `20261213-125529-`, `-132549-rename-4215`, `-135730-rename-4213`). |
| [dev rig] The whole Save As in the editor (§29): the dialog-free Save As (`retarget` + `save`, as in vfy3), Windows mutool 1.28.5; `pdfunite-verify+note.pdf` as thesis.pdf and `verify+note-nines.pdf` as nines.pdf, each with a highlight, the real ctrl+s, then a Save As to a new name (00923ed, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3, and no box**: 0 boxes in the 6 Save As and the 6 ctrl+s. thesis.pdf: the ctrl+s line +55 / +61 / +60 ms after the key, "PdfPane: your 1 mark is not in thesis.pdf yet -- mutool refused to write it; Save As writes it into a new file" (110 characters), beside the page line "Page 1 / 70  100%  thesis.pdf: mutool had to repair it to read it" (65), ending at x 849 of 1920. The Save As moves the tab to thesis-copy.pdf, its page line "Page 1 / 70  100%" without the repair words, and L1 (151) "PdfPane: wrote thesis-copy.pdf with 1 mark(s), whole from mutool's repaired reading of thesis.pdf -- this tab now shows it, and thesis.pdf is unchanged", whole, ending at x 858. The marks: 6 and 1 pending before, 7 and 0 pending after. The copy ends with %%EOF, with 3 /Highlight against the source's 2; thesis.pdf's sha unchanged; no `pdfpane-saveas-*` left in TEMP. nines.pdf: the page line 103, the ctrl+s line (109) +47 / +50 / +48 ms, ending at x 1019; after the Save As the tab is on nines-copy.pdf without the repair words, and L1 (251) goes on "; nines.pdf has objects after its first %%EOF (later updates a repair can miss) -- check nines-copy.pdf", whole, ending at x 1511 of 1920 beside the page line. So on this route (C:, Windows mutool) the two "Unable to save" boxes of 2026-12-08 did not come; a REFUSED dialog-free Save As gives one (v10-F2, R1's row). PLAN, *Save As of a repaired PDF*. Record: `~/.claude-scratch/pdfpane/v10/answers.md`, §29 (runs `20261213-125656-`, `-132718-saveas-4215`, `-135858-saveas-4213`; crops `v10/shots/20261213-125656-saveas-4215/bar-*`). |
| [dev rig] R1, what is left (§20): the "no eof" and "unread" save lines alone, and the worst and the common combination with them, at `thesis.pdf` (00923ed, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3: every line is on the bar from its start, whole at thesis.pdf**; the text and extents are identical in all 3 runs and on both builds. "no eof" (outline+mark.pdf as thesis.pdf, a mark, `luatex-midbuild.pdf` copied over it, gated WRITING, ctrl+s): 7-11 ms after the key, "PdfPane: your 1 mark is not in thesis.pdf yet -- at the last save attempt thesis.pdf did not end with %%EOF", 107 characters, 109 for 2 marks, ending at x 678 and x 690. "unread", by the box's Save As recipe (a mark; a hidden powershell started by the probe replaces thesis.pdf with the LuaTeX leftover and holds it with FileShare.None for 30 s, an open() failing as the positive control; then a Save As by the API): "… at the last save attempt thesis.pdf could not be read", 102, 104 for 2 marks, ending at x 643 and x 656; the "held" pre-check does not answer first on this route; after the release QUIET (131) joins it. The worst (outline+mark-cut60.pdf, 2 marks, a planted `_stopped_at`, ctrl+s): the page line 110 + STOPPED 108 + "no eof" 109, whole, ending at x 1649 of 1920, about 40 characters to spare; Sublime's syntax cell is gone, Tab Size and the branch pushed to x 1764-1909. The common (1 mark, the leftover, ctrl+s, a wait of 35 s): the page line 25 + QUIET 131 + "no eof" 107, whole, ending at x 1323; QUIET ~27 s after the ctrl+s. Each "unread" Save As raised one Sublime box, answered with Enter (v10-F2), printed a traceback (v10-F3), and set a status message that contradicts itself (v10-F1): PLAN, *Save As of a repaired PDF*. Record: `~/.claude-scratch/pdfpane/v10/answers.md`, §20 R1 (runs `20261213-125927-`, `-132950-r1noeof-4215`, `-140128-r1noeof-4213`, `-130228-`, `-133251-r1unread-4215`, `-140430-r1unread-4213`; crops `v10/shots/<run>/bar-*.png`). |
| [dev rig] The swap, no blink (§21): verify.pdf in sight on Mariana, the setting original; *PdfPane: Select Page Appearance* from the real palette, Down to Scheme, a rest, Escape; then *UI: Select Color Scheme* with the tab in Scheme, Down (Mariana to Monokai's preview), Escape; recorded (00923ed, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3, no flat sheet in any frame**: the page box (100,90 1550×900) goes from the white page to the tinted page in ONE picture change at +241 / +264 / +253 ms after Down, with no picture of any other state between (the probe: `restyle`, then `invalidate(stretch=True)`, 46-60 ms after the key). Escape: the palette leaves at +97-121 ms over the tinted page, and the page goes back to white at +197-220 ms in one step. The picker's Down: one change from Mariana's tinted page to Monokai's at +1.82 s (1826 / 1828 / 1815 ms), no flat sheet (N1, PLAN *The page appearance*); its Escape back to Mariana's in one step at +323-349 ms. The instrument, `flat.py` (every picture of the clip in the box), reports vhF's known 163 ms blank (f3ii #1, master 47c7a68) as FLAT (ink 0.39 %); here 0 FLAT pictures and 0 intermediate pictures. Your eye on the clips: §21. Record: `~/.claude-scratch/pdfpane/v10/answers.md`, §21 the swap (runs `20261213-130502-`, `-133525-swap-4215`, `-140704-swap-4213`). |
| [dev rig] The bar over a broken User file, L12 (§21): the rig's own `Packages/User/PdfPane.sublime-settings` (192 B) given a `"x": }` line (202 B), Sublime's parse box answered with Enter, then Scheme picked in the selector (palette, Down, Enter) (00923ed, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3, and the 1920 px bar shows all of it**: Sublime's box "Error trying to parse settings: Expected value in Packages\User\PdfPane.sublime-settings:3:7" came ~4 s after the edit. The pages take Scheme (the Viewer's appearance 'scheme' at the Down, `page_appearance` 'scheme' from the Enter on). The bar's line, 185 characters beside the page line: "PdfPane: page appearance: Scheme -- not saved: User/PdfPane.sublime-settings has an error (Error trying to decode value: Expected value in (data):3:7); this holds until Sublime restarts", ending at x 1274 of 1920 at +0.4 s and +2 s, gone by +5 s (a status message). The file is byte for byte as written: sha 4c9e8356…, 202 B, at the parse box, after the Enter, and +3 s and +6.5 s later. The parse box is a TaskDialog; the probe's refront put the rig window back 160-175 ms after it closed (PLAN, *Save As of a repaired PDF*, the rig's method). Record: `~/.claude-scratch/pdfpane/v10/answers.md`, §21 L12 (runs `20261213-130659-`, `-133724-l12-4215`, `-140901-l12-4213`; crops `v10/shots/<run>/bar-51-chosen-0.4s.png`). |
| [dev rig] W1 at 200 MB, recorded on HEAD (§10b): save-pad200.pdf (209,714,991 B) on C:, WSL's mutool 1.23.10 set in memory (`w1_applies` True, the tool gated to mode wsl), a highlight on p. 1, the real ctrl+s; a window watch and a shot each second (00923ed, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3: one UI hold of ~3.8 s, no ghost.** ctrl+s to "PdfPane: wrote 1 mark into save-pad200.pdf" 3.75 / 3.90 / 3.76 s; the UI hold by the tick 3.78 / 3.93 / 3.80 s, by a ping on Sublime's own thread 3.75 / 3.89 / 3.76 s. The file then ends with %%EOF, 209,715,893 B, one /Highlight in the tail. The watch (a probe thread every 50 ms with a heartbeat each second: any window of class `Ghost` or titled "Keine Rückmeldung" / "Not Responding", and IsHungAppWindow of every rig top-level) beat through the hold: no ghost, and IsHungAppWindow false at every beat (Windows marks a window hung after 5 s without messages). The clip has no new picture from the key until "wrote": the picture 7 ms after the key stays until +3.8 s. The rig's PrintWindow shots block until the hold ends, so the shots each second are taken from the recording. Your eye on the clips: §10b. Record: `~/.claude-scratch/pdfpane/v10/answers.md`, §10b W1 (runs `20261213-130833-`, `-133857-w1-4215`, `-141035-w1-4213`). |
| [dev rig] Inline pages, what was left (§10b): RB-I2 (`page_title_size` 1-24 × `page_gap` 4 / 22 / 60 / 100, set in memory, 96 arms a scheme a run), RB-I4 (a global `font_face` of Courier New) and RB-I12's unrun presses, on Mariana and Breakers (00923ed, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3 each, on both schemes, with one limit.** RB-I2 (verify.pdf at fit, page 2's gap mid-screen, two GDI reads that agreed in every arm): the gap's rows on the screen = the gap (pitch − image) in all 96 arms; Breakers exactly one hairline row above and one below (the paper's own edge), Mariana none; a title in every arm -- at gap 4 one ink row (shrunk) with 3 rows under it, elsewhere ending 1-3 rows above the next page (0 rows at t ≥ 22-23 on gaps 60 / 100), at gap 22 growing to t 19 and then staying at 17 ink rows (the fit shrink); the 96 crops pixel-identical across the three runs and both builds. RB-I4: the tab's face stays Consolas, the gap 22 rows, the title on rows 10-19, Breakers' hairlines single; the worst UI tick gap in the 8 s after the change 31-32 ms, the timer floor (no stall). RB-I12 (verify.pdf at zoom 0.51, paper x 320-879, in a 0.7 group beside verify.tex; each press right of the paper with the .tex focused by the API and its caret at 0): ctrl double, ctrl triple, alt triple, alt+shift, ctrl+alt+shift, shift+right, ctrl+shift+right, alt+shift+right, ctrl+middle, alt+middle and plain -- no caret move in the PDF, no jump (viewport y 636), the .tex's caret unchanged, the PDF tab focused, no popup menu after a right-button press. Controls: a press in the .tex moves its caret 0 → 471; a left double with the right button held (Default's) changes the PDF's selection, so the instrument sees a change. **Limit:** the rig's `drag` verb allows only shift and ctrl, so the two column "drags" (alt+shift, ctrl+alt+shift) were presses at one point; PdfPane's binding is a `press_command`, which runs on the press. Whether large titles' descenders are whole is your eye (§10b). PLAN, *Inline pages*. Record: `~/.claude-scratch/pdfpane/v10/answers.md`, §10b inline pages (runs `*-ri24-mariana-*`, `*-ri24-breakers-*`, `*-ri12-*`; 4215 #1's first ri12 void, a probe bug before any press, re-run as `20261213-142910-ri12-4215`). |
| [dev rig] File ▸ Print… on verify.pdf (§9): the range prompt, Enter, the browser's launch caught by the rig's recorder, the prepared pages read from the files the page reads; the winget mutool 1.28.5, MuPDF's threshold 30 (master 7874807, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3**: the prompt first, `Print pages (Enter for all 70 -- about 58 MB on disk, more for photographs):`, initial `all`. The recorder's launch line +172 / +144 / +180 ms after the Enter, print.html's title `verify (printout)`, its note `Preparing page 0 of 70…`. `state.js`'s `done` grew 0 → 3 → 12 → … → 69, the bar counting `PdfPane: preparing pages for printing -- k of 70` each second. 70 sheets: 17 and 18 landscape (841.89 × 595.276 pt), 19 A5 (419.528 × 595.276), the other 67 A4; page 69 failed (`argument error: too many separations | cannot draw …`), its sheet reading "page 69 could not be drawn", the console's `PdfPane: page 69 could not be drawn for printing: …`. `PdfPane: prepared 70 pages for printing in 13.4 / 9.6 / 12.3 s`, then `all 70 pages are in your browser`. What only the browser shows is yours. PLAN, *Print*. Record: `~/.claude-scratch/pdfpane/v32/answers.md`, §9 (runs `20261213-152514-`, `-153834-p1-4215`, `-155132-p1-4213`). |
| [dev rig] During the 338-page job, click into the .tex and type (§9): rotated-and-large.pdf left, verify.tex right, File ▸ Print, Enter, the job running before the click and after the typing, the recorder in the browser's place (7874807, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3**: the click put the focus in the .tex and `typed during print ` went into it (the line `pdfsubject={One edge case per page},typed during print `, dirty, focused, at the typing and +6 s). The bar kept counting `preparing pages for printing -- k of 338` every second across the click and the typing (65 / 53 / 65 lines, to 332 / 328 / 332), then `prepared 338 pages for printing in 64.9 / 53.1 / 65.4 s`. The rig's Sublime stayed the foreground window at +6 s, at the job's end and after it, the .tex focused with the text. With the recorder nothing is launched at the end; the real browser is your box (§9). Record: `~/.claude-scratch/pdfpane/v32/answers.md`, §9 (runs `20261213-152642-`, `-153952-p2-4215`, `-155257-p2-4213`). |
| [dev rig] The range prompt's caption on the 338-page document, and File ▸ Cancel Printing only during the job (§9) (7874807, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3**: `Print pages (Enter for all 338 -- about 272 MB on disk, more for photographs):`, whole on one line of the input panel (crop `v32/shots/p3-prompt-crop-20261213-152905-p3-4215.png`, pixel-identical on 4213). The File menu read by Win32 with the menu open: idle, no "Cancel Printing"; while the job ran, "Cancel Printing" last, after "Open PDF…"; after the job, gone (frames `v32/shots/p3-menu-{idle,running,after}/`). The job prepared 338 pages in 59.0 / 55.7 / 63.0 s. Record: `~/.claude-scratch/pdfpane/v32/answers.md`, §9 (runs `20261213-152905-`, `-154202-p3-4215`, `-155521-p3-4213`). |
| [dev rig] The scheme, readable or invert appearance: white paper in the prepared pages, with a search up and an unsaved highlight (§9): verify.pdf page 1 printed four times, a baseline (original, no search, no mark), then a Highlight on p. 1 (72,72-200,90 pt) and per appearance the find panel up with `the` searched (7874807, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3**: all four corners (255,255,255) in every print's `page-0001.jpg` (2481 × 3508). Only the highlight differs from the baseline: 41,442 px, all inside x 286-846, y 300-374 (= 72-200 × 72-90 pt at 300 dpi), mean colour (254.9, 254.9, 4.1), 98.4 % yellow; 0 differing pixels outside it (the largest difference there 24 of 765), so no search colour on the paper. Scheme, readable and invert print byte-identical pages (md5 ae8c2a89…), the same in all 3 runs and on both builds. Record: `~/.claude-scratch/pdfpane/v32/answers.md`, §9 (runs `20261213-153128-`, `-154422-p4-4215`, `-155750-p4-4213`; shot `<run>/61-p4-scheme-search.png`). |
| [dev rig] A PDF that does not allow printing (§9): `tests/fixtures/print/noprint.pdf` (one page, so no prompt), the recorder in the browser's place (7874807, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3**: the launch caught (the recorder's line), then `state.js` failed with `this PDF does not allow printing`, 0 pages; the page script shows `PdfPane could not prepare these pages: ` + the reason on a failure and calls `window.print()` only when done, so no print call. The bar (and console): `PdfPane: this PDF does not allow printing -- "PdfPane: Open in external viewer" may`. Record: `~/.claude-scratch/pdfpane/v32/answers.md`, §9 (runs `20261213-153346-`, `-154633-p5-4215`, `-160009-p5-4213`). |
| [dev rig] The wheel during the 338-page job (§9): 10 notches down at the view's centre, one per step, first with no job, then during the job (running before and after the notches), the recorder in the browser's place (7874807, 2026-12-13, 4215 ×2 + 4213)? | **The same step, and no stall, 3/3**: every notch moved the pages 54 px, idle and during the job, on both builds (10/10; 4215 #2's job phase sampled 9, its 10th notch after the 18 s window). Each move landed 9-39 ms before the sender's own stamp for that notch, idle and during the job alike: no notch waited. The longest UI stall (a 10 ms timer chain on the plugin host's UI thread): idle 24.3 / 24.2 / 22.3 ms, during the job 27.7 / 31.3 / 31.6 ms, the tick's floor. Your feel on the clips: §9. Record: `~/.claude-scratch/pdfpane/v32/answers.md`, §9 (runs `20261213-153452-`, `-154742-p6-4215`, `-160121-p6-4213`). |
| [dev rig] Two prints in a row, the rig's half (§9): print A (pp. 1-3), 20 s, print B (pp. 4-6), print C (pp. 7-9), the recorder in the browser's place (7874807, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3**: A's folder still had its 3 pages 20 s after it was done (no timer) and after print B; after print C, A's folder was gone entirely (print.html, state.js, the pages, the marker), B's kept (the newest done one). Each print prepared 3 pages in 1.4 s. The box's "reload A's page: *These pages were cleared*" cannot come after that sweep (v32-F2, PLAN *Print*); the reload is your box (§9). Record: `~/.claude-scratch/pdfpane/v32/answers.md`, §9 (runs `20261213-153650-`, `-154946-p7-4215`, `-160318-p7-4213`). |
| [dev rig] W1 (§32, Windows): the walk by the OS's own rules, in the rig's own Sublime, behind the box watch; a 1024 B PE32+ program importing only KERNEL32 (its import table read before the first run) that prints its own `GetModuleFileNameW` (7874807, 2026-12-13, 4215 ×2 + 4213)? | **As `spawn_sees` says in 5 arms; the directory arm differs, 3/3.** Recorded: `sys.executable` = `GetModuleFileNameW(None)` = the Sublime folder's `plugin_host-3.14.exe`, `os.getcwd()` the same folder, `NoDefaultCurrentDirectoryInExePath` (X) absent, `NeedCurrentDirectoryForExePathW` True, `_create_process_folders` = [the Sublime folder, the Sublime folder (cwd), C:\WINDOWS\system32, C:\WINDOWS\System, C:\WINDOWS, then the PATH] (31 folders). Arms: the cwd copy with X absent, rc 0 and the cwd copy; X set by `SetEnvironmentVariableW(X, "")`, `spawn_sees` None and `run_raw` FileNotFoundError [WinError 2]; X deleted, the cwd copy; the image-folder arm not run (it is the cwd's folder); a control with the copy on the PATH only, the PATH copy. **The directory arm:** a FOLDER `zzpdfpane5.exe` in the cwd (the walk's second folder) and the copy later on the PATH: `spawn_sees` names the PATH copy, `run_raw` cannot start it, PermissionError [WinError 5] (v32-W1E, PLAN *Cross-platform fixes, part 2*, open). Every copy and folder deleted, X and the cwd restored. Record: `~/.claude-scratch/pdfpane/v32/answers.md`, §32 W1 (runs `20261213-150054-`, `-150528-w1-4215`, `-150843-w1-4213`). *Note (v36 F-1, 2026-12-14):* the box watch here, v32's `bw32.ps1`, never saw a box (its function `Cls` is shadowed by PowerShell's built-in alias `cls`); W1's runs had no other box reader during the spawns. PLAN, *Cross-platform fixes, part 2*, *On the dev rig (v36)*. |
| [dev rig] W2 (§32, Windows): the exit codes of a mutool.exe that cannot load or crashes, behind the box watch; arm 1 today's error mode, arm 2 `SetErrorMode(FAIL \| NOGP)` in the plugin host (restored), arm 3 `SetThreadErrorMode` on the spawning thread (7874807, 2026-12-13, 4215 ×2 + 4213)? | **A prompt exit code and no box in every arm, 3/3.** Sublime's plugin host already runs with error mode 0x8001 (SEM_FAILCRITICALERRORS \| SEM_NOOPENFILEERRORBOX), and children inherit it; PdfPane's core/ sets none. A plugin_host copy alone, with the cwd at its own folder: rc 3221225781 = 0xC0000135 in 0.01 s, no box, in all three arms (with the host's cwd as it is, it found its DLLs there and ran). Crashes: 0xC0000005 and 0xC0000409, ~1 s in arms 1 and 3, 0.13-0.19 s in arm 2, no box; stderr empty. A thread's error mode is not inherited (the child read 0x8001 in arm 3), so no per-spawn route exists. A ping copy killed by `taskkill /F` after 3 s: `run_raw` rc 1, not timed out. So F.10 takes its second branch (PLAN *Cross-platform fixes, part 2*). Record: `~/.claude-scratch/pdfpane/v32/answers.md`, §32 W2 (runs `20261213-150146-`, `-150619-w2-4215`, `-150935-w2-4213`). *Note (v36 F-1, 2026-12-14):* the box watch here, v32's `bw32.ps1`, never saw a box (its function `Cls` is shadowed by PowerShell's built-in alias `cls`); the "no box" rests on the probe's own window reader around each spawn (`box` False in every arm). PLAN, *Cross-platform fixes, part 2*, *On the dev rig (v36)*. |
| [dev rig] G1w (§32, Windows): D0's UNSTARTABLE, on a denied copy of mutool.exe first on the rig Sublime's PATH; a Windows PDF in a fresh session, then a restart of the rig's Sublime (4f8386b, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3, and the restart 3/3.** Per pair the winget mutool.exe (1.28.5) was copied to `PdfPane-DevRig\runs\v33-g1w-scratch\bin\mutool.exe` and denied (`icacls <copy> /deny "%USERNAME%":(RX)`; the copy then refused to start, "Zugriff verweigert"), and the rig put that folder first on the launched Sublime's PATH (its job key `path_first`, the rig's env-launch change, perf-jobs a290691; gated in the launched Sublime: PATH's head, `shutil.which` and `spawn_sees("mutool")` the copy); no PdfPane setting. PdfPane tried the copy, then WSL's default distribution, and its box came ~1.1 s after the first spawn, the same text in all 3 runs, leading "a.pdf is on Windows. PdfPane could not start the Windows mutool (PermissionError: [WinError 5] Zugriff verweigert), so PdfPane opened the PDF with Ubuntu-24.04's mutool (1.23.10), WSL's default distribution." and ending "Fix what keeps the Windows mutool from starting, then restart Sublime. To choose another mutool: PdfPane: Choose the tools…." (the whole text: PLAN). **The fixture's reference WinError text, in the rig's German UI: `PermissionError: [WinError 5] Zugriff verweigert`** (a direct `subprocess.run([copy, "-v"])` in the plugin host gave the same: `PermissionError(13, 'Zugriff verweigert', None, 5, None)`). The bar: "a.pdf: Ubuntu-24.04's mutool (the Windows mutool could not be started; slower saves of large PDFs)", the box's bar line exactly; `notices.json` holds one key, its Windows verdict "unstartable" with that text. PdfPane printed nothing in the console. The restart (the kept Data/ and TEMP, the same `path_first`): the tab back, a 25 s watch, `message_dialog` never called, no box; the notice noted, the same bar line. Cleanup per pair: the deny removed, the copy deleted, the original's sha256 unchanged. Your eye on the box: §32. PLAN, *Cross-platform fixes, part 1*. Record: `~/.claude-scratch/pdfpane/v33/answers.md`, §32 G1w (runs `20261213-174811-`, `-175049-g1w-4215`, `-175331-g1w-4213`; restarts `20261213-174916-`, `-175157-g1wr-4215`, `-175437-g1wr-4213`). |
| [dev rig] The same spot after a build, F-A's fix (§27): v27's rename job, two right clicks at N1's pixel (N2, N3) after main.tex became thesis.tex and thesis.pdf was put in, with no activation; a new spot's opening and its click (78a2938, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3: F-A is fixed; the box's list at N3 was written for the old build.** The time-free facts and the look trace are identical in all 3 runs of each job. Counted by the probe's LOOK-START (each `findpdf.start` call with the seq it returns; a new seq is a look started, the same seq a join). N2's opening: 1 LOOK-START, seq 3, new, by `description`, the caption "Show this line in a PDF…"; N3's opening: 1 LOOK-START, seq 4, new, by `description`, the caption **"Show this line in ../build/thesis.pdf"** (on 35dc120 both openings had 0). N3's row clicked: `FWD-RUN` and no LOOK-START by the run; the forward line `PdfPane: ch1.tex:201 is on page 7`, in build\thesis.pdf (synctex: 7). **The box's N3 expectation** (a list, thesis.pdf preselected, Enter) was written for 35dc120's "a PDF…" caption: on the fixed build N2's look has already named thesis.pdf, so N3's caption names it and its click jumps straight in -- the fix working; the gone main.pdf is offered nowhere on the menu path. **The list and its Enter**, by the rig agent's added `renamelist` job (N2's row clicked): `Show ch1.tex:201 in which PDF?`, preselected 0, its rows `../build/thesis.pdf`, `../build/main.pdf` "built from main.tex, which is gone", `../figure.pdf` "no SyncTeX data", `../build/notes.pdf` "its SyncTeX data does not name this file's path", `Browse for the PDF of ch1.tex…`; Enter: page 7 in thesis.pdf; the next reopening there (N3) reads "…../build/thesis.pdf". **A new spot** (N4, N5): its opening calls `findpdf.start` twice (`is_enabled`, `description`) with one seq, one look; its click: `FWD-RUN`, no LOOK-START, `ch1.tex:101 is on page 4` in thesis.pdf (synctex: 4); the LOOK-START after each jump is `findpdf.activated` (ch1.tex active again once thesis.pdf opens beside it), not the click. N6's palette list: thesis.pdf first and preselected, main.pdf "built from main.tex, which is gone". Your eye: §27, *F-A's fix, by your eye*. PLAN, *Finding the PDF of a .tex*, *On the dev rig (v34)*. Record: `~/.claude-scratch/pdfpane/v34/answers.md`, §27 (runs `20261213-181728-`, `-182030-rename-4215`, `-182814-rename-4213`; `-181905-`, `-182208-renamelist-4215`, `-182954-renamelist-4213`). |
| [dev rig] A refused follow is said where it is seen, v13-F1's fix (§13): v13's inert sequence, then a double-click on the `trees.tex:25` row's text with trees.tex in front (C6), and the same with the PDF's tab clicked first (C7, the control) (78a2938, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3.** The probe's spy wraps `PdfPane.core.matches.post` and `PdfPane.core.host.window_status_message`, installed after PdfPane loads and gated, one `POST` line a call, a host call inside `post` marked inner; the positive control in every run: C5's link double-click logs the preview's refusal, 1 outer POST, kind `refused`. Every gate of v13's sequence passed (the list inert, its header and foot "source links: from the build of …"; trees.tex opened once, the active view after C5). **C6:** `FOLLOW` (row 2), then exactly 1 outer POST, via `matches.post`, kind `refused`, window 2, active trees.tex, text `PdfPane: the PDF changed since this list read it -- search "anchor" and Find All again`, then its inner host line; `status.txt` has the PDF's `pdfpane_find` key and the window message 1 ms apart. The bar (box 0,1058,1100,22) reads `Line 25, Column 1; PdfPane: the PDF changed …` at +58 / +58 / +60 ms after the sender's double-click and `Line 25, Column 1` again at +4057 / +4059 / +4058 ms, so the line stood about 4.0 s (the crop identical in all 3 runs; on 35dc120 the bar stayed unchanged for 2.9 s). **C7** (the PDF's tab clicked for real, gated: main.pdf active, the panel still shown): `FOLLOW` (row 2) and 0 POST lines, the key alone in `status.txt`; the bar `Page 3 / 22  100%, PdfPane: the PDF changed …` at +40 / +55 / +58 ms. Your eye: §13, *The refused follow's line, by your eye*. PLAN, *Find All as a list of every match*, v13-F1. Record: `~/.claude-scratch/pdfpane/v34/answers.md`, §13 (runs `20261213-181215-`, `-182339-inert-4215`, `-183123-inert-4213`). |
| [dev rig] A refused Save As says it truly, v10-F1/F3's fix (§20): v10's `r1unread` job unchanged, two Save As by the API (1 mark, then 2 marks), each with thesis.pdf replaced and held by another program (78a2938, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3.** The status message, the same in all 6 Save As: `PdfPane: could not write the copy thesis-copy.pdf (thesis.pdf changed on disk since this tab read it) -- nothing was written there, and thesis.pdf was not written`, on the bar after the save line, whole, ending at x 1419 (1 mark) and 1431 (2 marks) of 1920, the same on both builds. The console: per Save As exactly two `could not write the copy` lines (`… thesis-copy.pdf: thesis.pdf changed on disk since this tab read it`, and the bar's sentence); 0 `Traceback` and 0 `err\|` lines in every console.txt (the positive control: v10's r1unread consoles on 00923ed, the same capture, have 2 Traceback lines each). Sublime's "Unable to save …\hN\thesis.pdf" box (v10-F2, unchanged) came once per Save As and was answered by Enter; the refront thread brought the rig back in 158-170 ms, twice a run. Your eye: §20, *The refused Save As's line, by your eye*. PLAN, *Save As of a repaired PDF*, v10-F1/F3. Record: `~/.claude-scratch/pdfpane/v34/answers.md`, §20 (runs `20261213-181436-`, `-182534-r1unread-4215`, `-183317-r1unread-4213`). |
| [dev rig] Find and a sideways scroll at once, the race half (§8d): the Find menu's Find Next committed by Enter and one sideways wheel notch in one burst (the rig's keytilt verb, the notch 0-30 ms after the key), Sublime's find panel open over a zoomed PDF (523a927, 2026-12-13, 4215 ×2 + 4213)? | **Yes, 3/3: no fallback and the panel stayed; two findings, v35-F1 and v35-F2.** verify.pdf at zoom 2.0, page 3, "orchard" (one hit) typed in the panel; the reader's place where the typed search left it, x0 = 788, y0 = 10506, put back by the API before each burst. Per burst: alt+i, Down (the Find menu, Find Next highlighted), then one keytilt burst: Enter (the menu's commit) and one notch at the view's centre, the gap swept right 0-30 ms step 2 (16 bursts) and left 0-28 step 4 (8). 90 bursts, 30 a run: 72 with a notch, 12 the find alone, 3 plant-x, 3 plant-y. **The 84 find bursts:** 0 fallbacks -- no `findui.fall_back` call, no "fallback to the prompt" trace line, no prompt line on the console, `fell_back` False -- and the panel still `find` after each. **The positive control, plant-y** (the view set back to the y Sublime's find had scrolled to, before each of PdfPane's checks): fell back 3/3, "a view restore lost its retry too: wanted (788.0, 10506.33), the view is at (788.0, 8964.0)", seen by the hook, the trace, `fell_back` and the console, the panel closed. **Times after the commit** (bursts without the keytilt watch): Sublime's landing 0.47-1.83 ms, PdfPane's restore set 1.5-4.7, its first check 16.7-34.4, a retry's second check 34.2-54.9. The box's "2 to 19 ms" is the set to the check at their 0 and 16 ms timers; measured, the first check came as late as ~34 ms. **Where the notches landed** (sent from −3.7 to +26.8 ms after the commit; a notch is applied frame-paced): 46 of 72 applied between the set and the first check -- the check read x0 ± 25 and the retry wrote x0 back (v35-F1) -- and 26 after the first check held, kept at x0 ± 25 (813 / 763); none was applied before the set, while x was still Sublime's find x, so that sub-window was not reached. **v35-F2:** plant-x showed that a set to Sublime's find x (3159.74) is clamped to 1631, so `_undone`'s x branch cannot match at this width. Run `20261213-194403-f8-4215` is void, not counted: the rig agent's trace reader sliced from the length at arming and `findui.TRACE` is capped at 120 lines, so its plant gate saw nothing (its 30 bursts gave no fallback either); replaced by `-195802-`. PLAN, *§8 in the editor, and the round it started*, *The race half on the dev rig (v35)*. Record: `~/.claude-scratch/pdfpane/v35/answers.md`, §8 (runs `20261213-194930-`, `-195802-f8-4215`, `-195344-f8-4213`; per-burst tables `v35/logs/sum8-<run>.txt`). |
| [dev rig] G6 on the fix (§32, Windows): the no-renderer panel's long and escaped lines, with `"backend": "mupdf"`, `"mutool_path": "C:\\no&<pe\\mutool.exe"`, the default distribution's `wsl_mutool_paths` entry `/nope/mutool` and a fresh session (523a927, 2026-12-13, 4215 ×2 + 4213, and a control on 4215 with no probe hook)? | **Yes, 3/3, and the control: the panel shows.** Discovery spawned `C:\no&<pe\mutool.exe -v`, the cross step, then `wsl.exe -d Ubuntu-24.04 -e /nope/mutool -v`: no renderer. PdfPane's `show_quick_panel` got two QuickPanelItems, annotation `""` (the fix), row 0's details escaped once (`C:\\no&amp;&lt;pe\\mutool.exe`); the panel's first picture came 48 / 61 / 47 ms after the call (the control, with no hook to stamp the call, 19:48:51.389), held ~17.2 s until Escape and was gone in the first picture after it. Row 0 "Keep opening PDFs in PdfPane" with two detail lines, **both clipped at the panel's right edge** (line 1 at "…wsl_mutool_paths' Ubuntu-24.04 entry", line 2 at "…(PdfPane: Cho"); `&<` literal, no `&amp;`, the path with doubled backslashes (`%r`); row 1 "Turn off auto-open for PDFs". The console: the no-renderer block as built, and 0 `String required`, 0 `deferred command failed`, 0 Traceback lines in all 4 runs. The panel's crop is pixel-identical in all 8 panel shots and to v32's replay crop. Your eye: §32, *G6's panel, by your eye*. PLAN, *The no-renderer quick panel shows*; *Cross-platform fixes, part 1*, *On the dev rig (v35)*. Record: `~/.claude-scratch/pdfpane/v35/answers.md`, §32 G6 (runs `20261213-194656-`, `-195229-g6-4215`, `-195643-g6-4213`; the control `-194812-g6ctl-4215`). |
| [dev rig] F10 (§32, Windows): a Windows mutool that starts and cannot load a DLL, and one that crashes -- a 1024 B PE32+ copy importing `KERNEL32.dll` and `zzpdfpane-missing.dll` (no such DLL anywhere on the walk), first on the rig Sublime's PATH (1), the restart (2), the same copy as `mutool_path` (3), a crashing copy (4) (48d6f7e, 2026-12-13/14, 4215 ×4 + 4213 ×2)? | **Yes, all four arms 6/6.** Gated before each box run: the copy's import table read in the plugin host (exactly the two DLLs; the crash arm `KERNEL32.dll` only), no `zzpdfpane-missing.dll` in the copy's folder, the host's cwd or any of the 32 folders of `_create_process_folders("mutool.exe")` (31 in (3)), `spawn_sees("mutool")` the copy, a fresh session; the host's error mode 0x8001. **(1)** The box (Sublime's `message_dialog`, "Sublime Text", one OK), the same text in every run (by sha256), read by a log-only wrapper, the probe's window reader and the rig: lead "a.pdf is on Windows. PdfPane could not use the Windows mutool (it ended with status 0xC0000135, a missing DLL, before it answered), so PdfPane opened the PDF with Ubuntu-24.04's mutool (1.23.10), WSL's default distribution.", last paragraph "Fix what keeps the Windows mutool from working, then restart Sublime. To choose another mutool: PdfPane: Choose the tools….", "Install mutool for Windows" nowhere. The bar (key `pdfpane`): "Page 1 / 70  100%  § Front matter (page labels i and ii)  a.pdf: Ubuntu-24.04's mutool (the Windows mutool could not be used; slower saves of large PDFs)". `notices.json` holds exactly one key, its Windows verdict `["Windows", "unstartable", "", "ended with status 0xC0000135, a missing DLL, before it answered"]`. The console: PdfPane printed nothing. Spawn to box: 1001-1164 ms on 4215, 1008 and 1198 on 4213. No loader box: the probe's window reader saw only PdfPane's box; the fixed box watch (v36 F-1) logged exactly that one box in its runs. **(2)** The restart (the kept Data/, the same PATH): the tab back, a 25 s watch, `message_dialog` never called, no window seen, the same bar line, the note file the same one key. **(3)** The console line "PdfPane: mutool_path is set to '<the copy, as %r shows it>', which could not be used (it ended with status 0xC0000135, a missing DLL, before it answered). Fix or clear that setting (PdfPane: Choose the tools…)." (no "will not fall back" clause); the box's lead "a.pdf is on Windows. mutool_path is set to '<…>', which could not be used (…), so PdfPane opened the PDF with Ubuntu-24.04's mutool (1.23.10), WSL's default distribution.", its last paragraph "Fix or clear mutool_path (PdfPane: Choose the tools…)." (the box named none for this arm: recorded); the bar "… a.pdf: Ubuntu-24.04's mutool (mutool_path does not work; slower saves of large PDFs)"; the note's Windows verdict `["Windows", "entry wrong", "mutool_path", <the copy>]`. Spawn to box 987-1104 ms on 4215, 1002 and 1178 on 4213. **(4)** The lead names "(it ended with status 0xC0000005, a crash, before it answered)", the rest and the bar (1)'s, the verdict `["Windows", "unstartable", "", "ended with status 0xC0000005, a crash, before it answered"]`; no WER dialog (the window reader saw only PdfPane's box). Spawn to box 2002-2586 ms on 4215, 2155 and 2329 on 4213: about 1 s more than (1), W2's WER (the copy started directly took 1.008-1.136 s to exit 0xC0000005). Cleanup every set: the copies and the control deleted, the scratch folder removed, no setting left, the note files gone with their Data/, 0 new processes. Your eye: §32, *F10's box, by your eye*. PLAN, *Cross-platform fixes, part 2*, *On the dev rig (v36)*. Record: `~/.claude-scratch/pdfpane/v36/answers.md`, Part 1 (sets a, b, c, d on 4215 and two on 4213, e.g. `20261214-001305-f10-4215`, `-001412-f10r-4215`, `-001541-f10s-4215`, `-001649-f10c-4215`; the table there names all 24). |
| The list's cut placeholder (§27): "../build/main.pdf was built from main.tex, which is gone -- Show ch1.tex:101 in which PDF?" shows as "… -- Show ch1.tex:101 ir" on 4215 and 4213 -- should the question come first, or the wording stay? | **"Drop the reason, that's too much text for a context menu entry"** (2026-12-13). Built: the placeholder is always "Show <name>:<line> in which PDF?"; the reason stays in the record's row, "chosen before -- <reason>". PLAN, *A long list placeholder is cut at the panel's width*. The palette's cut project line (`_source_line`) stays open in §27: the coordinator's call. |
| The Remove arm's clip, `f-07.png` (§33, RC-7; `after/20261213-014818-rm-remove-4215/rc7/`): one 17 ms frame of the old caption with the note already in -- a blink you can ignore, or not? | **"not noticed the frame"** (2026-12-13): the one-frame old caption is declared, class 3. His answer covers `f-07.png` only: the clip's other looks and the wrapped note stay open in §33 (the coordinator's call). PLAN, *Removing PdfPane*, *His eye on RC-7's clip*. |
| [dev rig] FQ-sp (§32, Windows): does a run of spaces in a quick panel's details collapse? Details made as `_item` made them (`html.escape(d, quote=False)`): `a b`, `a  b`, `a\tb`, and a control panel `ab`, `a b`, two NBSPs, five spaces (99878af, 2026-12-14, 4215 ×2 + 4213)? | **Yes, it collapses, 3/3, identical.** The gap between the `a` and `b` ink in PrintWindow shots: `a b` 4 px, `a  b` 4 px, `a\tb` 4 px; the control panel `ab` 1, `a b` 4, two NBSPs 7, five spaces 4. The instrument sees a space (1 → 4) and an extra NBSP (4 → 7), so the equal gaps are a collapse. The crops are pixel-identical across the runs and both builds. Your decision: "Fix: non-breaking spaces (Recommended)", built (PLAN *Cross-platform fixes, part 2*, *§Q's spaces*); the box reruns on the fix (§32, *FQ-sp on the fix*). Record: `~/.claude-scratch/pdfpane/v38/answers.md`, FQ-sp (runs `20261214-103708-`, `-103841-fqsp-4215`, `-103944-fqsp-4213`; crops `v38/shots/fq-{box,ctl}-crop-<run>.png`). |
| [dev rig] FQ-sp on the fix (§32, Windows): does a run of spaces in a quick panel's details now show its width? Rows made by PdfPane's own loaded `_item` (checked first: two spaces → two U+00A0, five → five, a tab → one, one space plain): `a b`, `a  b`, `a     b`, `a\tb`, and v38's control panel (fbeaaf2, 2026-12-14, 4215 ×2 + 4213)? | **Yes, it works, 3/3, identical.** The gap between the `a` and `b` ink in PrintWindow shots: `a b` 4 px (the control), `a  b` 7 px, `a     b` 16 px (each extra U+00A0 adds 3 px), `a\tb` 4 px (one space, as decided); a second shot 400 ms later the same. The control panel's crop is pixel-identical to v38's (`ab` 1, `a b` 4, two NBSPs 7, five plain spaces 4), so the instrument is unchanged. The box panel's crops are pixel-identical across the runs and both builds. Record: `~/.claude-scratch/pdfpane/v39/answers.md` (runs `20261214-145707-`, `-145821-fqsp-4215`, `-145925-fqsp-4213`; crops `v39/shots/fq-{box,ctl}-crop-<run>.png`). |
| [dev rig] K0 (§32, Windows; the premise of part 2 §K): is a plugin's context query asked for a key pressed in an input panel? A probe package (an EventListener and a User Windows keymap) in the rig's Sublime, a fresh session: (1) `ctrl+alt+shift+k` → `insert Z` on `zz_k0_widget`, True iff the view is the probe's input widget and `active_panel()` is "input"; (2) the same key in a tab; (3) two `ctrl+alt+shift+j` entries inserting `1` then `2`; (4) panel A replaced by panel B, then `focus_view(<a tab>)` 50 ms after B; (5) cleanup (99878af, 2026-12-14, 4215 ×2 + 4213)? | **Yes, GREEN, identical in all 3 runs.** One query per press; the widget's id 3, the tab's 14. (1) Queried for view 3 (the id `show_input_panel` returned), element `input:input`, `active_panel` 'input', answer True: the field reads `Z`. A forced-False control in the widget (1n) left it empty; a positive control in the tab (0) put `Z` there. (2) Queried for the tab (view 14, element None), False: no insert. (3) Sublime asked only the later entry's key (`zz_k0_j2`), never the earlier one's: the field reads `2`. (4) A's `on_cancel` ran after B's show returned (1.8-3.4 ms), `active_panel()` already 'input' inside it; B's widget id = A's; after Escape `active_panel()` None. With B up, `focus_view(tab)` took the keyboard to the tab (the key asked for the tab, a typed `q` in the tab) while B stayed drawn: B4 reachable on Windows. (5) The probe and keymap removed and checked gone. §K is built (PLAN *Cross-platform fixes, part 2*, §K); B4 fixed on your decision (PLAN *B4, the find prompt's late focus*); on a Mac, §32 G4. Record: `~/.claude-scratch/pdfpane/v38/answers.md`, K0 (runs `20261214-103148-`, `-103342-k0-4215`, `-103512-k0-4213`; frames `v38/shots/k0-<run>.png`, the 4213 clip of 4b). |
| [dev rig] P (§34): a plain plugin reload, with an in-session Enable control: does the reload land 400 / 900, with no own move of Sublime after `_loaded` and the bar "Page 400 / 1321" throughout (0f13134, 2026-12-14, 4215 ×2 + 4213 ×2)? | **Yes, 4 runs, 8 reloads.** The control Enable snapped 4/4 (both views to exactly P). carry_out carried 400 / 900, `_loaded` placed 433,735 / 977,235, the final keys and bar 400 / 900, 8/8; no own move of Sublime after `_loaded` in 0 of 16 view-cycles (watched 9.4–16.5 s); every page key written in the reload cycles 400 / 900. The control itself ended at page 7 / 15, as §34's B (with him). Record: `~/.claude-scratch/pdfpane/v40/answers.md`, Box 2 (runs `20261214-215343-`, `-223358-p-4215`, `-221238-`, `-225026-p-4213`). |
| [dev rig] U and U-B (§34): an Upgrade 1.0.0 → 1.0.1 of the build's archive, with an in-session Enable control: does carry_out carry 400 / 900, `_loaded` place 400 / 900, and (O2) does Sublime move either view after the Upgrade's `_loaded` (0f13134, 2026-12-14, 4215 ×2 + 4213 ×2 each)? | **Yes, 8/8; O2: no move, 0 of 16 view-cycles (watched 18.3–18.8 s).** The control snapped 8/8. CP-CARRY-OUT carried 400 / 900 and `_loaded` placed 433,735 / 977,235, 8/8; the bar 400 / 900 throughout. The first push after `_loaded` retires block 0 at +5.5…+17.1 ms, over the tab's pages layout (the clone's layout at that push unknown). O7: no push in any SYNTAX → CARRY-OUT gap (9.9–54.8 ms); a poll start in 2 sessions, `ensure_buffer` / `restyle` posts in 2. O1: the tab read "no reading" at the Upgrade's carry_out in 6/8; R2 carried 400 / 900 anyway. The second Enable: U back to 400 / 900 by the restore, U-B at 7 / 15 (as B). Record: `~/.claude-scratch/pdfpane/v40/answers.md`, Box 3. |
| [dev rig] A, B, C, D (§34): R1 at a Package Control Disable / Enable — tab at 400 + clone at 900 (A), the renderer reload suppressed (B, the proxy for his folder install), no clone (C), the clone in the same group (D): does CP-CARRY-OUT carry 400 / 900, is nothing written from a "no reading" sample, does the bar name the page shown once the rows are back, and where does each view end (0f13134, 2026-12-14, 4215 ×2 + 4213 ×2)? | **R1's checks pass, 16/16.** CP-CARRY-OUT at the Disable carried 400 / 900; the only bar line under "no reading" was the stored "Page 400"; once the rows were back the bar named the page shown. A, C, D end at 400 / 900 (12/12; the hold took the stored anchor inside R1's window, 16/16), after about 0.4 s of page 7 / 15 (C: page 4). **B ends at page 7 / 15, not the 448 / ≈15 the design named** (4/4; every Enable without the renderer reload's hold, 20/20): Sublime's second move no longer comes. Your decision: "Declare it" — Sublime's own Enable snap (PLAN, the declaration). Record: `~/.claude-scratch/pdfpane/v40/answers.md`, Box 1; frames `v40/shots/20261214-223643-b-4215/`, `v40/shots/20261214-214734-a-4215/`. |
| A missing DLL in a Command Prompt (§32, Windows; README's sentence on "a missing DLL"): v36's F10 fake (1 KB, imports `zzpdfpane-missing.dll`, sha256 9fdc444e…6618) run by its full path with `-v` from a Command Prompt that the rig started minimized by `Start-Process` from a PowerShell with Explorer's error mode (0x8001, read from both), behind the box watch; does Windows name the DLL (the dev rig, 2026-12-15, at his "ok")? | **Yes, in a box; the Command Prompt prints nothing.** A box "mutool.exe - Systemfehler" (csrss's, one OK) read "Die Ausführung des Codes kann nicht fortgesetzt werden, da zzpdfpane-missing.dll nicht gefunden wurde. Durch eine Neuinstallation des Programms kann das Problem möglicherweise behoben werden." (his Windows is German); the run's stdout and stderr were empty; the status was -1073741515 (0xC0000135). The Command Prompt and mutool ran with error mode 0 (boxes shown), though their parent had 0x8001. A control the same day: cmd.exe started by CreateProcess without ShellExecute kept 0x8001, and so did its children, so cmd does not reset the mode; the ShellExecute launch gave 0. Win+R also launches through ShellExecute, from Explorer, but that your Win+R Command Prompt gets mode 0 too is inferred, not measured. The same batch run on the real mutool captured its `-v` line through `2>&1` (the capture's positive control). The box watch closed the box by WM_CLOSE after 3 s. README now says "box". Record: `~/.claude-scratch/pdfpane/vdll/logs/run-20261215-080130.log`, `boxwatch-20261215-080130.log`. |
| [dev rig] §35, Escape and the annotation panel (le-escape 438c9b4; R0 and R0′ on the base 8c6eee8; 4215 + 4213, 2 runs each): does the first Escape close the panel and keep the search, and does the panel open where the press was? | **Yes, every row 4/4 per build.** On the base both lies were seen (Escape 1 cleared the search with the panel up; a press in a second window's clone opened the panel behind, in the tab's window). On the build: Escape 1 is `hide_panel` and Escape 2 clears (R1, R6), no search or a click into the panel closes it (R2, R3), Status and Find All's list as their records (R4), the find panel and the note box as before (R5), the clone's window gets the panel and its own line (R7); R-A1: the box stays up with its typed text, no on_cancel, and the bar says the sentence. The *escape to close* line was seen outliving the panel by up to ~3 s, as declared. Record: `~/.claude-scratch/pdfpane/le-rig4/answers.md`. |
| [dev rig] §36, M1 on the build (master aa801c6, its code 584c778; 4215 + 4213, 2 runs each, le-rig7): does a replaced showing's late cancel leave the newer prompt alone, does Find All that lists nothing keep the prompt working, and does every other close still act? | **Yes, every row 4/4.** RM-O and RM-O own tab: the old showing's cancel came under "input" 2.65-4.16 ms after the new show and changed nothing; the prompt stayed up and Enter walked. RM-TF: the list's cancel carried `shown == listed` and changed nothing; "79 matches on 14 pages [case]", no "the search was cleared". RM-FA-empty (field menu, after alt+c, command palette), -space, -rx, -rxs: the prompt kept, typing searched, Enter walked, Escape acted; -list closed it. RM-R page, RM-T esc, RM-R esc, RM-T goto (Go to page: the prompt's cancel acted, page 3, no walk), RM-T foreign-in-field, RM-T find, RM-native: the cancel acted. Controls C0-C4 as designed (C2's planted `cancelled(shown-1)` ignored with its trace line; C3's `cancelled(shown)` acts). The RM-T goto arm through File ▸ Open PDF… could not run as written: with a.pdf open, Open focuses that tab and shows no panel (4/4, both builds; dropped, its intent covered by RM-T foreign). The first Enter goes to match 2, because typing already landed on match 1 (C0 the same). Record: `~/.claude-scratch/pdfpane/le-rig7/answers.md`; PLAN, *The prompt's late cancel (M1)*. |

## Standing platform facts

Not checks — facts about minihtml and about Sublime's own surfaces on
one build, which is why they stay:

- **A `title` on a minihtml `div` shows a tooltip.** Measured in the editor
  in the §8 sitting, on a page title cut with `…`: *"Tooltip correct,
  ellipsis appears in bounds"*. Until then it had only ever been measured on
  an `<a>` and on a bare `<img>`, and README's *"shown whole on hover"* rested
  on the gap.
- **Sublime's own writer owns the transient status line.** As soon as a
  non-empty selection is parked it writes *"N characters selected"* over
  whatever `status_message` put there, and the line does not come back when
  the selection collapses. A message that has to survive a park belongs on a
  keyed `view.set_status` — measured again on 2026-09-23, from ctrl+h saying
  nothing at all.
- The later of two overlapping click targets takes the press. Since M8 a
  press carries its own coordinates, so this no longer decides *what is
  clicked* — it still decides which **tooltip** shows, because a `title`
  belongs to an element rather than to a point.
- Forty rows on one page all answer, when they are written top to bottom.
- The gap between two pages is real buffer space, and the only place in the
  tab where button 1 reaches Sublime. A click there focuses natively.
- **A declared `width` on an inline-block inside a `LAYOUT_BLOCK` phantom in
  a PANEL is honoured to the pixel** — 120 px declared, 120.0 px measured.
  So a fixed-width column is a real layout tool there, not an approximation.
- **`color(var(--foreground) a(0.12))` renders in a panel phantom.** The
  colour-scheme variables and the `color()` adjusters the review found in
  §02 do reach a phantom attached to a widget — this is the first use of any
  of them in the package, and it means a control can take the reader's own
  accent instead of a literal computed in Python.
- **Phantom text is not selectable.** In a find panel carrying one, only the
  query selects; the phantom's own rows do not. So a phantom can never be a
  place to copy text out of.
- **An input panel's BOX is sized to one line, whatever its content.** Typed
  or inserted newlines grow `layout_extent` by a line height each and the
  widget shows none of it: no growth, **no scrollbar**, and the only way to
  reach the other lines is the arrow keys or a mouse selection. But a
  `LAYOUT_BLOCK` **phantom** in the same panel DOES make it taller — the
  width probe's two phantom rows were both visible under the query. So the
  box follows phantoms and not text, which is the asymmetry any multi-line
  prompt has to be designed around.
- **A new `PhantomSet` with an existing key does NOT erase the old one's
  phantoms.** A set only owns what it put up itself, so a second one stacks
  rather than replaces — and if something holds the first alive it will
  never collect and never erase either. Keep and reuse ONE per view.
