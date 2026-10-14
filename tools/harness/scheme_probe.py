"""The colour scheme a PDF tab wears: step 4 of the native find plan
(docs/PLAN.md, item 1).

Every PDF tab wears a scheme generated from the reader's own (scheme.py).
The reader's colours come from hidden output panels, because the tab's own
style() reports OURS as soon as it is on. What has to hold, with Sublime
faked as it was measured (step 0, items 21 to 23; the fake is
scheme_fixture.py):

  * the file goes where sublime.packages_path() says -- here a path with a
    space, somewhere the harness is not -- and nowhere else;
  * a window's first reading is acted on in the call that took it (P18);
    any later change only when a second reading, a settle timer later,
    agrees: hovering thirty schemes in the picker leaves no file, and
    keeping one leaves one;
  * a NEW file is never applied before find_resources lists it (Sublime
    logs "Unable to find" for one that is); the stub lists a file only when
    the probe says the index has caught up, and one file is looked for by
    one poll at a time;
  * nothing is read, written or set while the reader's colours stand
    still, and a switch IS noticed although the tab's own style() does not
    show it;
  * the Preferences hook reads nothing (inside it every inheriting view
    still answers the old scheme, as measured), so a switch is read once
    the set has returned and acted on a timer later; LAG, a view whose
    style() answers the old scheme for one read after its scheme is set,
    is refuted on 4213 and kept for two sections here: with it the pages
    still follow the scheme just applied, "auto" still reads the reader's
    light and dark schemes, and no stale file is ever set (T5);
  * "auto" and an OS switch (P19); two windows with two schemes; a tab
    still loading; a restored tab; a tab on the first build's
    `.sublime-color-scheme` file;
  * a reading left behind never blocks its window: a tab reopened after
    its window's timer ran without it (S1), a project taking a scheme once
    hovered in the picker (S2); panels that find_output_panel cannot find
    again are kept rather than made anew (S3);
  * a file never listed, and a folder that cannot be written, each say so
    in the console once;
  * no file is ever deleted.

Box 25's own checks -- a window's project, the picker's Enter and Esc, a
scheme someone else puts on a tab -- are scheme_follow_probe.py's.

`second()` stands for about a second passing: every timer queued fires
once, and whatever they queue waits for the next second. The stub queues
timers in order rather than by delay, so a 100 ms listing look and a
1000 ms settle timer both fire within one `second()`.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 scheme_probe.py
"""
import builtins
import contextlib
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from scheme_fixture import *            # noqa: F401,F403 -- the fake Sublime
from scheme_fixture import _open

# ----------------------------------------------------------------------
# the first tab: a reading that settles, and a new file that waits
# ----------------------------------------------------------------------
W1 = FakeWindow()
tab, viewer = open_tab(W1)
# Rule S1b (box 25): a window's first reading is acted on in the call that
# took it. Until 2026-10-14 this said "nothing is written before a second
# reading agrees".
check("P18 the first tab in a no-project window: its file is written in the "
      "first call, and no settle timer is armed",
      ours() == [scheme.file_name(*NAMED[MARIANA])]
      and tab.own("color_scheme") is None and V._scheme_gen == 0
      and [timer[2].__qualname__ for timer in sublime._delayed]
      == ["_await_listing.<locals>.<lambda>"],
      repr((ours(), V._scheme_gen,
            [timer[2].__qualname__ for timer in sublime._delayed])))
second()
check("the file is written where packages_path() says, a second later",
      os.path.isfile(on_disk(MARIANA)), FOLDER)
check("holding the scheme made from the panel's colours",
      contents(MARIANA) == scheme.text(*NAMED[MARIANA]))
check("as a .hidden-color-scheme, which the scheme picker does not list",
      on_disk(MARIANA).endswith(".hidden-color-scheme"))
check("and nothing is written beside the harness",
      not os.path.exists(os.path.join(HARNESS, "User")))
check("the tab keeps the reader's scheme until Sublime lists it",
      tab.own("color_scheme") is None, repr(tab.own("color_scheme")))
for _ in range(5):
    second()
check("still, five seconds later, with the index behind",
      tab.own("color_scheme") is None and looks_queued() == 1,
      "%d timers queued" % looks_queued())
sublime.index_resources()
second()
check("and wears it once listed", tab.own("color_scheme") == resource(MARIANA),
      repr(tab.own("color_scheme")))
check("Sublime never logged Unable to find", ERRORS == [], repr(ERRORS))
check("the looking stops", sublime._delayed == [])
check("the tab looks like the reader's scheme",
      tab.style()["background"] == "#303841")
check("the reader's panel was made unlisted, once",
      W1.created == [(V.SCHEME_PANEL, True)], repr(W1.created))
check("and never shown", W1.shown == [], repr(W1.shown))

# ----------------------------------------------------------------------
# nothing moved: nothing read, written or set
# ----------------------------------------------------------------------
del WRITES[:], READS[:], tab._s.keys_set[:]
for _ in range(3):
    viewer.restyle()                        # three activations
check("an activation with nothing moved writes no file", WRITES == [],
      repr(WRITES))
check("opens no file at all", READS == [], repr(READS))
check("sets nothing on the tab", tab._s.keys_set == [], repr(tab._s.keys_set))
check("and waits for nothing", sublime._delayed == [])

# ----------------------------------------------------------------------
# the reader switches, and the tab's own style() does not show it
# ----------------------------------------------------------------------
viewer.invert = True                        # scheme-matched dark mode
viewer.refresh_placeholder()
check("tinted from Mariana", viewer.tint == tint(MARIANA), repr(viewer.tint))
del PUSHED[:]
switch(color_scheme=BREAKERS)
check("the tab's own style() still reports ours, Mariana's colours",
      tab.style()["background"] == "#303841")
check("the switch is not acted on at once",
      not os.path.isfile(on_disk(BREAKERS)))
second()
check("but a second later, through the panel",
      os.path.isfile(on_disk(BREAKERS)))
check("the new file is not worn before it is listed",
      tab.own("color_scheme") == resource(MARIANA) and ERRORS == [],
      repr((tab.own("color_scheme"), ERRORS)))
check("so the pages have nothing new to show yet",
      viewer.tint == tint(MARIANA) and PUSHED == [], repr(PUSHED))
sublime.index_resources()
second()
check("worn once listed", tab.own("color_scheme") == resource(BREAKERS)
      and ERRORS == [], repr((tab.own("color_scheme"), ERRORS)))
check("and the pages follow it", viewer.tint == tint(BREAKERS)
      and ("invalidate", tab.id()) in PUSHED, repr((viewer.tint, PUSHED)))

# ----------------------------------------------------------------------
# back to a scheme seen before, with a tab still loading
# ----------------------------------------------------------------------
loading_tab, loading = open_tab(W1, loaded=False)
check("a tab opened in a window that has settled wears the scheme at once",
      loading_tab.own("color_scheme") == resource(BREAKERS))
del WRITES[:]
switch(color_scheme=MARIANA)
second()
check("going back is worn a second later", tab.own("color_scheme")
      == resource(MARIANA), repr(tab.own("color_scheme")))
check("without writing the file again or waiting for the index",
      WRITES == [] and sublime._delayed == [], repr(WRITES))
check("and restyle_all reaches the tab still loading too",
      loading_tab.own("color_scheme") == resource(MARIANA),
      repr(loading_tab.own("color_scheme")))
check("the first file is still there", os.path.isfile(on_disk(BREAKERS)))

# ----------------------------------------------------------------------
# the tab's style() answers the old scheme once after it is set
# ----------------------------------------------------------------------
# The hook's own reading is the old scheme here, and matches what the tab
# wears: only the settle timer the hook arms reads again and sees the switch.
LAG[0] = True
del PUSHED[:]
first_set = len(tab._s.sets)
switch(color_scheme=BREAKERS)
second()
second()
check("a switch the hook reads a moment late is still acted on",
      tab.own("color_scheme") == resource(BREAKERS),
      repr(tab.own("color_scheme")))
check("and the pages follow it in the same pass, not the next activation",
      viewer.tint == tint(BREAKERS) and ("invalidate", tab.id()) in PUSHED,
      repr(viewer.tint))
# T5 (box 25): what the tab was set to while the views lagged.
lagged_sets = [value for key, value in tab._s.sets[first_set:]
               if key in scheme.SCHEME_KEYS]
check("T5 under LAG no stale file is ever set on the tab",
      set(lagged_sets) <= {resource(BREAKERS)}, repr(lagged_sets))
LAG[0] = False
for view in VIEWS:          # T7: no stale answer outlives its LAG section
    view.stale = None

# ----------------------------------------------------------------------
# the scheme picker's preview
# ----------------------------------------------------------------------
before = ours()
for name in HOVERED:                        # 250 ms apiece
    switch(color_scheme=name)
switch(color_scheme=BREAKERS)               # escape: back to where it was
for _ in range(3):
    second()
check("hovering thirty schemes and escaping writes no file",
      ours() == before, "%d new" % (len(ours()) - len(before)))
check("and leaves nothing looking for one", V._scheme_waiting == set()
      and sublime._delayed == [], repr(V._scheme_waiting))
for name in HOVERED[:5]:
    switch(color_scheme=name)
second()
check("hovering five and keeping the fifth writes one file",
      len(ours()) == len(before) + 1
      and os.path.isfile(on_disk(HOVERED[4])),
      "%d new" % (len(ours()) - len(before)))
check("and looks for that one only",
      V._scheme_waiting == {resource(HOVERED[4])}, repr(V._scheme_waiting))
sublime.index_resources()
second()
check("which is worn once listed",
      tab.own("color_scheme") == resource(HOVERED[4]))

# ----------------------------------------------------------------------
# one poll per file
# ----------------------------------------------------------------------
# Two tabs in one window want the same new file in one pass.
tab_b, viewer_b = open_tab(W1)
switch(color_scheme=SIXTEEN)
second()
check("two tabs wanting one new file start one poll for it",
      V._scheme_waiting == {resource(SIXTEEN)} and looks_queued() == 1,
      "%d timers queued" % looks_queued())
sublime.index_resources()
second()
check("and both wear it once listed",
      tab.own("color_scheme") == tab_b.own("color_scheme")
      == resource(SIXTEEN))

# ----------------------------------------------------------------------
# "auto", read through panels that lag
# ----------------------------------------------------------------------
LAG[0] = True
first_set = len(tab._s.sets)
switch(color_scheme="auto", light_color_scheme=BREAKERS,
       dark_color_scheme=MARIANA)
OS[0] = "light"
for _ in range(6):
    second()
check('"auto": the tab is set to auto', tab.own("color_scheme") == "auto",
      repr(tab.own("color_scheme")))
check("with its own light and dark files, read right through the lag",
      (tab.own("light_color_scheme"), tab.own("dark_color_scheme"))
      == (resource(BREAKERS), resource(MARIANA)),
      repr((tab.own("light_color_scheme"), tab.own("dark_color_scheme"))))
check("from two more unlisted panels, set to the reader's two schemes",
      sorted(W1.created) == sorted([(V.SCHEME_PANEL, True),
                                    (V.SCHEME_PANEL + "_light", True),
                                    (V.SCHEME_PANEL + "_dark", True)])
      and W1.panels[V.SCHEME_PANEL + "_light"].own("color_scheme") == BREAKERS
      and W1.panels[V.SCHEME_PANEL + "_dark"].own("color_scheme") == MARIANA,
      repr(W1.created))
# The first panel holds the window project's scheme keys as its own (box
# 25), and W1's project names none. Until 2026-10-14: "the reader's own
# panel is never set".
first_panel = W1.panels[V.SCHEME_PANEL]
check("P2 the reader's own panel holds no scheme key of its own in a window "
      "whose project names none",
      all(key not in first_panel._s for key in scheme.SCHEME_KEYS),
      repr({key: first_panel.own(key) for key in scheme.SCHEME_KEYS}))
check("the tab shows the light one, and the pages with it",
      tab.style_now()["background"] == "#fcfdfd"
      and viewer.tint == tint(BREAKERS), repr(viewer.tint))
lagged_sets = [value for key, value in tab._s.sets[first_set:]
               if key in scheme.SCHEME_KEYS]
check('T5 "auto" under LAG: no stale file is ever set on the tab',
      set(lagged_sets) <= {"auto", resource(BREAKERS), resource(MARIANA)},
      repr(lagged_sets))
LAG[0] = False              # LAG ends here since box 25 (see the twin below)
for view in VIEWS:
    view.stale = None


def p19():
    """HEAD's OS switch, through the real activation (box 25 T22)."""
    del WRITES[:], READS[:], tab._s.keys_set[:], PUSHED[:]
    OS[0] = "dark"
    listener.on_activated_async(tab)            # the activation after it
    sublime.drain()
    check("P19 an OS switch opens, writes and sets nothing",
          WRITES == [] and READS == [] and tab._s.keys_set == [],
          repr((WRITES, READS, tab._s.keys_set)))
    check("and the pages follow it", viewer.tint == tint(MARIANA)
          and ("invalidate", tab.id()) in PUSHED, repr(viewer.tint))


p19()
# A project's dark scheme, which reaches PdfPane through an activation and
# no hook (set_project_data with no project file). Until 2026-10-14 this ran
# under LAG and the panel was read only on a later call; the stale read a
# hook pass would act on is P0 now (scheme_follow_probe.py), and this is its
# twin with LAG off: found at the activation, acted on one timer later (S2).
W1.project.put(dark_color_scheme=SIXTEEN)
listener.on_activated_async(tab)
sublime.drain()
check("a dark scheme changed without a hook is not acted on at the activation",
      tab.own("dark_color_scheme") == resource(MARIANA),
      repr(tab.own("dark_color_scheme")))
second()
check("but one settle timer later, the pages with it",
      tab.own("dark_color_scheme") == resource(SIXTEEN)
      and tab.own("light_color_scheme") == resource(BREAKERS)
      and viewer.tint == tint(SIXTEEN),
      repr((tab.own("light_color_scheme"), tab.own("dark_color_scheme"),
            viewer.tint)))
check("Sublime never logged Unable to find", ERRORS == [], repr(ERRORS))
W1.project.put(dark_color_scheme=MARIANA)
OS[0] = "light"
switch(color_scheme=MARIANA)
for _ in range(3):
    second()
check("and back to a fixed scheme", tab.own("color_scheme")
      == resource(MARIANA), repr(tab.own("color_scheme")))

# ----------------------------------------------------------------------
# two windows, two schemes
# ----------------------------------------------------------------------
# The reason the files are named by their colours rather than one
# `Pages.sublime-color-scheme`: a project with a scheme of its own in one
# window and a PDF tab in another would share that file.
W2 = FakeWindow(color_scheme=BREAKERS)
tab2, viewer2 = open_tab(W2)
second()
check("each window's tab wears its own window's scheme",
      tab.style()["background"] == "#303841"
      and tab2.style()["background"] == "#fcfdfd",
      repr((tab.style()["background"], tab2.style()["background"])))
for activated in (viewer2, viewer, viewer2):
    activated.restyle()
second()
check("and activating one does not repaint the other",
      tab.style()["background"] == "#303841"
      and tab2.style()["background"] == "#fcfdfd")

# ----------------------------------------------------------------------
# a reading seen, then left behind
# ----------------------------------------------------------------------
# S1: a restored tab is prepared and closes within the second -- an
# encrypted one that fails to open -- so the settle timer finds no PDF tab
# in its window. The tab reopened there after the password prompt must not
# wait for a timer that has already run.
W3 = FakeWindow()
closing, _ = open_tab(W3)
del V.VIEWERS[closing.id()]
second()
second()
reopened, viewer3 = open_tab(W3)
for _ in range(3):
    viewer3.restyle()
    second()
check("S1 a tab reopened after its window's timer ran without it wears ours",
      reopened.own("color_scheme") == resource(MARIANA),
      repr(reopened.own("color_scheme")))

# S2: a scheme hovered in the picker and escaped. The tab stays, and the
# hovered scheme is nobody's candidate afterwards: a project that later
# takes it, reaching PdfPane through an activation and no hook, is read
# twice a second apart like any other change, and is then picked up.
switch(color_scheme=BREAKERS)               # hovered
switch(color_scheme=MARIANA)                # escape
second()
second()
check("S2 hovering a scheme and escaping leaves the tab where it was",
      tab.own("color_scheme") == resource(MARIANA))
W1.project.put(color_scheme=BREAKERS)
viewer.restyle()                            # an activation
check("S2 a project taking the hovered scheme is not acted on at once",
      tab.own("color_scheme") == resource(MARIANA),
      repr(tab.own("color_scheme")))
for _ in range(3):
    second()
    viewer.restyle()
check("S2 but a second later, with no hook to wake it",
      tab.own("color_scheme") == resource(BREAKERS),
      repr(tab.own("color_scheme")))
dict.pop(W1.project, "color_scheme")
for _ in range(3):
    viewer.restyle()
    second()
check("S2 and the project giving it up again",
      tab.own("color_scheme") == resource(MARIANA))

# S3: a window whose find_output_panel does not find our unlisted panels,
# and whose create_output_panel hands back a new view each time -- both
# unmeasured. The panels must be kept, or every "auto" reading is
# unsettled and the settle timer re-points them once a second for ever.
W4 = FakeWindow(color_scheme="auto", light_color_scheme=BREAKERS,
                dark_color_scheme=MARIANA)
W4.find_output_panel = lambda name: None
tab4, viewer4 = open_tab(W4)
for _ in range(10):
    second()
# The tab's "auto" is the project's, inherited, so only the two files are
# its own.
check('S3 "auto" settles when its panels are not found again',
      (tab4.settings().get("color_scheme"), tab4.own("light_color_scheme"),
       tab4.own("dark_color_scheme"))
      == ("auto", resource(BREAKERS), resource(MARIANA)),
      repr((tab4.settings().get("color_scheme"),
            tab4.own("light_color_scheme"))))
check("S3 with three panels made, and no timer left running",
      len(W4.created) == 3 and sublime._delayed == [],
      "%d panels, %d timers" % (len(W4.created), len(sublime._delayed)))

# A reader whose Preferences name no dark scheme: no panel is set to
# nothing, and the tab keeps what it has. (The dark one: with the OS light,
# the reader's own panel still reads, so the loop is reached.)
W5 = FakeWindow(color_scheme="auto", dark_color_scheme=None)
tab5, _ = open_tab(W5)
second()
second()
check("no panel is pointed at a scheme that is not named",
      all(dict.get(panel._s, "color_scheme", "unset") is not None
          for panel in W5.panels.values())
      and tab5.own("color_scheme") is None,
      repr([dict.get(panel._s, "color_scheme", "unset")
            for panel in W5.panels.values()]))

# ----------------------------------------------------------------------
# a restored session (step 6)
# ----------------------------------------------------------------------
# A restart: the module's memory is gone, the files are not, Sublime has
# indexed them, and an older PdfPane wrote the one the tab points at.
for state in (V._scheme_settled, V._scheme_candidate, V._scheme_checked,
              V._scheme_listed, V._scheme_waiting, V._scheme_said,
              V._hidden_panels, V._scheme_worn, V._scheme_foreign,
              V._scheme_read_lately, V._scheme_given_up, V._scheme_woken):
    state.clear()
# Box 25 (T11, M14): a restart drops every Viewer and every tab's settings
# callback; only W1's tabs are restored here, as rebuild_views would.
for view_id, kept in list(V.VIEWERS.items()):
    if kept.view.window() is not W1:
        del V.VIEWERS[view_id]
for view in VIEWS:
    view._s.clear_on_change(V.SCHEME_WATCH)
with _open(on_disk(MARIANA), "w", encoding="utf-8") as f:
    f.write('{"globals": {"background": "#303841", "foreground": "#d8dee9"}}')
sublime.index_resources()
restored = FakeView(W1)
restored._s.put(color_scheme=resource(MARIANA))     # what the session kept
V.prepare_view(restored, "/tmp/x.pdf")              # rebuild_views
# The first build wrote `.sublime-color-scheme` files, which the picker
# lists: a tab restored pointing at one is moved to the hidden file.
dated = FakeView(W1)
dated._s.put(color_scheme=resource(MARIANA).replace(
    scheme.EXTENSION, ".sublime-color-scheme"))
V.prepare_view(dated, "/tmp/x.pdf")
for view in (restored, dated):
    V.sync_scheme(view)
second()
for view in (restored, dated):
    V.sync_scheme(view)
check("an older PdfPane's file is rewritten in place",
      contents(MARIANA) == scheme.text(*NAMED[MARIANA]))
check("a tab already wearing the right file is left alone",
      "color_scheme" not in restored._s.keys_set and ERRORS == [],
      repr(restored._s.keys_set))
check("a tab left on a .sublime-color-scheme file of ours is moved off it",
      dated.own("color_scheme") == resource(MARIANA),
      repr(dated.own("color_scheme")))

# ----------------------------------------------------------------------
# said once: a file never listed, a folder that cannot be written
# ----------------------------------------------------------------------
said = io.StringIO()
with contextlib.redirect_stdout(said):
    switch(color_scheme=NEVER)
    second()
    looks = 0
    while sublime._delayed and looks < 1000:
        sublime.drain_delayed(limit=1)
        looks += 1
    viewer.restyle()                        # and the next look, after
    again = 0
    while sublime._delayed and again < 1000:
        sublime.drain_delayed(limit=1)
        again += 1
check("a file never listed is looked for a bounded number of times",
      looks == V.SCHEME_LISTING_TRIES, "%d looks" % looks)
check("never worn", tab.own("color_scheme") == resource(MARIANA)
      and ERRORS == [], repr(tab.own("color_scheme")))
check("and the console says so once, not after every poll",
      said.getvalue().count("has not listed") == 1
      and again == V.SCHEME_LISTING_TRIES, repr(said.getvalue()))
sublime.index_resources()
viewer.restyle()
second()
check("it is worn once listed", tab.own("color_scheme") == resource(NEVER))

os.makedirs(on_disk(BLOCKED))             # a path that cannot be a file
said = io.StringIO()
with contextlib.redirect_stdout(said):
    switch(color_scheme=BLOCKED)
    second()
    for _ in range(20):
        viewer.restyle()                    # twenty activations
check("a file that cannot be written is said once in twenty activations",
      said.getvalue().count("could not write") == 1, repr(said.getvalue()))
check("and the tab keeps the scheme it has",
      tab.own("color_scheme") == resource(NEVER))
os.rmdir(on_disk(BLOCKED))                # the fixture, not a file of ours

# ----------------------------------------------------------------------
check("no file PdfPane wrote was ever deleted",
      WRITTEN and all(os.path.isfile(path) for path in WRITTEN),
      "%d files" % len(WRITTEN))

builtins.open = _open
print("")
print("%d FAILED" % len(FAIL) if FAIL else "all passed")
sys.exit(1 if FAIL else 0)
