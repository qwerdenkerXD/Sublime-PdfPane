"""Box 25: the scheme a window's PDF tabs wear (docs/PLAN.md, item 1, step
4, "Box 25"). A PDF tab follows its own window's scheme, a project's
included; Select Color Scheme's Enter and Esc leave it on the right scheme
and its pages on the right paper; a scheme someone else puts on a tab is
put back, and the pages never take their paper from it.

The fake Sublime is scheme_fixture.py: the Preferences hook inside the set
with every inheriting view still on the old scheme (measured), a view's own
callbacks inside its set (M17), a real clock (`tick`) and Default/ui.py's
picker line by line (`Picker`). Every check runs from nothing (`guarded`),
in a folder of ours that starts empty, and under all four models: M17 off
and on (a Preferences set fires every PDF tab's own callback inside it) by
FIRES off and on (a same-value Preferences set fires the hook,
unmeasured). Each output line starts with its model. Inside the checks that
are about them, the fixture also models the PDF tab activated when the
palette closes (CLOSE_ACT, unmeasured), a new file listed only 470 ms after
it appears (LIST_MS), plugins that fight PdfPane from a deferred callback,
and a panel unreadable for one turn.

Each label's first word is the check's id in the box-25 design
(~/.claude-scratch/pdfpane/box25/design-v3.2.md to design-v3.6.1.md, which
name the revert each one must fail under); a second id in parentheses is
the offline prototype's. V.SCHEME_ROUTES names the checks that drive each
route, and tests/test_wiring.py holds the two together. Labels marked
"record" pin a stated cost or residue rather than a fix: they fail when the
behaviour they describe changes.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 scheme_follow_probe.py

SCHEME_MODELS=plain,M17 runs only those models; ONLY=P30 only the checks
whose id starts with it.
"""
import builtins
import contextlib
import importlib
import io
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from scheme_fixture import *            # noqa: F401,F403 -- the fake Sublime
from scheme_fixture import _open
import scheme_fixture as F

CHECKS = []


def checking(name):
    """Register a check, run in order under every model."""
    def register(fn):
        CHECKS.append((name, fn))
        return fn
    return register


# ------------------------------------------------------------------ spies
# Counted, never changed: who armed the settle timer is the fixture's
# (F.ARMS); here the settle passes that ran, the 0 ms readings and every
# restyle_all. Installed again after a module reload (P5).

SETTLES, READINGS_0MS, RESTYLE_ALLS = [], [], []


def install_spies():
    real_settle = V._settle
    real_read = V._read_after_own_file
    real_restyle_all = V.restyle_all

    def settle_spy(gen):
        if gen == V._scheme_gen:
            SETTLES.append(gen)
        return real_settle(gen)

    def read_spy(view):
        READINGS_0MS.append(sublime._now[0])
        return real_read(view)

    def restyle_all_spy(only=None):
        RESTYLE_ALLS.append(sublime._now[0])
        return real_restyle_all(only)

    V._settle = settle_spy
    V._read_after_own_file = read_spy
    V.restyle_all = restyle_all_spy


install_spies()


def watcher_arms():
    return sum(1 for caller in F.ARMS if caller == "_tab_scheme_changed")


def pages_of(pair):
    """The resource path of the file for a colour pair."""
    return V.SCHEME_RESOURCES + scheme.file_name(*pair)


# ======================================================================
# v3.2: the reading, a window's project, the Preferences hook, the watcher
# ======================================================================

@checking("F0")
def f0():
    W = FakeWindow(); t, v = open_tab(W); settle()
    seen = []
    real = V.preferences_changed
    V.preferences_changed = lambda: (seen.append(
        W.panels[V.SCHEME_PANEL].style()["background"]), real())
    try:
        switch(color_scheme=BREAKERS)
    finally:
        V.preferences_changed = real
    check("F0 fixture: inside the hook an inheriting panel answers the old "
          "scheme, after it the new",
          seen == ["#303841"]
          and W.panels[V.SCHEME_PANEL].style()["background"] == "#fcfdfd",
          repr(seen))


SENTINEL = ("sentinel", ())


@checking("P0")
def p0():
    """Under LAG a hook pass acts on the stale reading in its own call: the
    probe sees what 25d guards per build. The LAG-off twin in a second
    window wears the new pair in that call."""
    PREFS.put(color_scheme="auto")           # light Breakers, dark Mariana
    listed(BREAKERS, MARIANA, SIXTEEN)
    stale = ("auto", (NAMED[BREAKERS], NAMED[MARIANA]))
    seen = {}
    for lag in (True, False):
        W = FakeWindow(rig_marker="x")       # a window with a project file
        t, v = open_tab(W); settle()
        LAG[0] = lag
        project_set(W, dark_color_scheme=SIXTEEN)
        V._scheme_settled[W.id()] = SENTINEL
        listener.on_post_save_project_async(W); sublime.drain()
        seen[lag] = (W.panels[V.SCHEME_PANEL + "_dark"].own("color_scheme"),
                     V._scheme_settled.get(W.id()), t.own("dark_color_scheme"))
        LAG[0] = False
        for view in VIEWS:
            view.stale = None
    check("P0 under LAG a project's dark key, woken by its hook: in that call "
          "the dark panel holds the new name and the stale pair is settled",
          seen[True][0] == SIXTEEN and seen[True][1] == stale,
          repr(seen[True]))
    check("P0 and the LAG-off twin wears Pages(new) in that call",
          seen[False][0] == SIXTEEN
          and seen[False][1] == ("auto", (NAMED[BREAKERS], NAMED[SIXTEEN]))
          and seen[False][2] == resource(SIXTEEN), repr(seen[False]))


@checking("P1")
def p1():
    listed(MARIANA, BREAKERS)
    W1 = FakeWindow(); a, _ = open_tab(W1)
    W2 = FakeWindow(); b, _ = open_tab(W2); settle()
    project_set(W2, color_scheme=BREAKERS)       # a project opened into W2
    listener.on_load_project_async(W2); sublime.drain()
    check("P1 a project opened into a window: its PDF tab wears the project's "
          "scheme in the hook's pass; a window with no project keeps "
          "Preferences'",
          b.own("color_scheme") == resource(BREAKERS)
          and a.own("color_scheme") == resource(MARIANA),
          repr((name_of(a.own("color_scheme")), name_of(b.own("color_scheme")))))


@checking("P2")
def p2():
    """Per key the first panel draws the R1 merge, and holds as its own
    exactly the keys the project names."""
    listed(MARIANA, BREAKERS, SIXTEEN)
    W = FakeWindow(rig_marker="x"); t, v = open_tab(W); settle()
    panel = W.panels[V.SCHEME_PANEL]
    wrong = []
    for keys in ({"color_scheme": BREAKERS},
                 {"light_color_scheme": SIXTEEN},
                 {"color_scheme": "auto", "light_color_scheme": SIXTEEN,
                  "dark_color_scheme": BREAKERS},
                 {}):
        drop = [key for key in scheme.SCHEME_KEYS if key not in keys]
        project_set(W, drop=drop, **keys)
        listener.on_post_save_project_async(W); sublime.drain()
        for key in scheme.SCHEME_KEYS:
            merged = keys[key] if key in keys else PREFS.get(key)
            if panel._s.get(key) != merged \
                    or (key in panel._s) != (key in keys):
                wrong.append((sorted(keys), key, panel._s.get(key)))
    check("P2 the reader's panel holds the project's scheme keys as its own, "
          "and only those: per key the merge a tab in that window draws",
          not wrong, repr(wrong))


def p3(project, prefs, want_light, want_dark, quiet_tab=False):
    PREFS.put(**prefs)
    listed(MARIANA, BREAKERS, SIXTEEN)
    W = FakeWindow(rig_marker="x"); t, v = open_tab(W); settle()
    del t._s.keys_set[:], WRITES[:]
    project_set(W, **project)
    listener.on_post_save_project_async(W); sublime.drain(); settle()
    if quiet_tab:
        return t._s.keys_set == [] and WRITES == [], (t._s.keys_set, WRITES)
    got = (t.own("light_color_scheme"), t.own("dark_color_scheme"))
    return got == (resource(want_light), resource(want_dark)), \
        tuple(name_of(x) for x in got)


@checking("P3a")
def p3a():
    ok, got = p3({"color_scheme": "auto", "light_color_scheme": SIXTEEN,
                  "dark_color_scheme": BREAKERS}, {}, SIXTEEN, BREAKERS)
    check("P3a a project naming auto, light and dark: the tab's own light and "
          "dark files are the project's", ok, repr(got))


@checking("P3b")
def p3b():
    ok, got = p3({"color_scheme": "auto"}, {}, BREAKERS, MARIANA)
    check("P3b a project naming auto alone: the tab's light and dark files are "
          "Preferences'", ok, repr(got))


@checking("P3c")
def p3c():
    ok, got = p3({"light_color_scheme": SIXTEEN}, {"color_scheme": "auto"},
                 SIXTEEN, MARIANA)
    check("P3c a project naming light only, Preferences on auto: the project's "
          "light and Preferences' dark", ok, repr(got))


@checking("P3d")
def p3d():
    ok, got = p3({"light_color_scheme": SIXTEEN}, {}, None, None,
                 quiet_tab=True)
    check("P3d a project naming light only, Preferences fixed: nothing set on "
          "the tab, nothing written", ok, repr(got))


@checking("P4")
def p4():
    listed(MARIANA, BREAKERS)
    W = FakeWindow(color_scheme=BREAKERS); t, v = open_tab(W); settle()
    worn = t.own("color_scheme") == resource(BREAKERS)
    project_set(W, drop=("color_scheme",), rig_marker="x")
    listener.on_post_save_project_async(W); sublime.drain()
    check("P4 the project drops its scheme: the tab is back on Preferences' in "
          "the waking call", worn and t.own("color_scheme") == resource(MARIANA),
          repr((worn, name_of(t.own("color_scheme")))))


@checking("P5")
def p5():
    """A module reload (a Package Control upgrade) forgets every record:
    a key the panel mirrored from the project goes at the next reading all
    the same, because the panel's own keys are the record."""
    listed(MARIANA, BREAKERS)
    W = FakeWindow(color_scheme=BREAKERS); t, v = open_tab(W); settle()
    held = W.panels[V.SCHEME_PANEL].own("color_scheme")
    quiet()
    importlib.reload(V)
    V._ticking = True
    F._real_arm = V._settle_later
    V._settle_later = F._spy_arm
    install_spies()
    V.VIEWERS[t.id()] = v                     # rebuild_views
    project_set(W, drop=("color_scheme",), rig_marker="x")
    listener.on_activated_async(t); sublime.drain()
    check("P5 after a module reload a key the panel mirrored is erased at the "
          "next reading", held == BREAKERS
          and W.panels[V.SCHEME_PANEL].own("color_scheme") is None,
          repr((held, W.panels[V.SCHEME_PANEL].own("color_scheme"))))


@checking("P6")
def p6():
    listed(MARIANA, BREAKERS, SIXTEEN)
    W = FakeWindow(color_scheme=BREAKERS); t, v = open_tab(W); settle()
    panel = W.panels[V.SCHEME_PANEL]
    del t._s.keys_set[:], panel._s.keys_set[:]
    switch(color_scheme=SIXTEEN); settle()
    check("P6 a Preferences switch while the project names the scheme: nothing "
          "set on the project window's tab or its panel",
          t._s.keys_set == [] and panel._s.keys_set == []
          and t.own("color_scheme") == resource(BREAKERS),
          repr((t._s.keys_set, panel._s.keys_set)))


@checking("P7b")
def p7b():
    listed(MARIANA, BREAKERS, SIXTEEN)
    W = FakeWindow(rig_marker="x"); t, v = open_tab(W); settle()
    settled = W.id() in V._scheme_settled
    gen = V._scheme_gen
    project_set(W, color_scheme=BREAKERS)
    listener.on_post_save_project_async(W); sublime.drain()
    fixed = t.own("color_scheme")
    project_set(W, color_scheme="auto", light_color_scheme=SIXTEEN,
                dark_color_scheme=BREAKERS)
    listener.on_load_project_async(W); sublime.drain()
    auto = (t.own("color_scheme"), t.own("light_color_scheme"),
            t.own("dark_color_scheme"))
    check("P7b an existing window gains a project scheme, fixed then auto: "
          "each hook's own pass puts it on, arming nothing",
          settled and fixed == resource(BREAKERS)
          and auto == ("auto", resource(SIXTEEN), resource(BREAKERS))
          and V._scheme_gen == gen,
          repr((settled, name_of(fixed), [name_of(x) for x in auto],
                V._scheme_gen - gen)))


@checking("P7e")
def p7e():
    listed(MARIANA, BREAKERS)
    W = FakeWindow(); t, v = open_tab(W); settle()
    project_set(W, color_scheme=BREAKERS)    # set_project_data, no file: no event
    listener.on_activated_async(t); sublime.drain()     # the next activation
    at_once = t.own("color_scheme")
    settle()
    check("P7e set_project_data with no file: found at the activation, acted on "
          "one settle timer later",
          at_once == resource(MARIANA) and t.own("color_scheme") == resource(BREAKERS),
          repr((name_of(at_once), name_of(t.own("color_scheme")))))


@checking("P7f")
def p7f():
    """P7e in a window that had a hook pass that moved nothing (A2)."""
    listed(MARIANA, BREAKERS)
    W = FakeWindow(rig_marker="x"); t, v = open_tab(W); settle()
    listener.on_post_save_project_async(W); sublime.drain()
    project_set(W, color_scheme=BREAKERS)
    listener.on_activated_async(t); sublime.drain()
    at_once = t.own("color_scheme")
    settle()
    check("P7f (A2) no-file change after an earlier hook pass: not acted on at "
          "the activation, one timer later",
          at_once == resource(MARIANA) and t.own("color_scheme") == resource(BREAKERS),
          repr((name_of(at_once), name_of(t.own("color_scheme")))))


@checking("P8")
def p8():
    listed(MARIANA)
    bad = []
    for shape in (None, {}, {"settings": []}, "x",
                  {"settings": {"color_scheme": None}}):
        W = FakeWindow()
        try:
            t, v = open_tab(W); settle()
            W.project_data = lambda shape=shape: shape
            v.restyle(); settle()
            if t.own("color_scheme") != resource(MARIANA):
                bad.append((shape, name_of(t.own("color_scheme"))))
        except Exception as e:
            bad.append((shape, "raised %r" % e))
    check("P8 odd project_data() shapes: no exception, Preferences' scheme "
          "(the null case checks the rule: a panel that draws nothing for a "
          "null leaves the tab as it was)", not bad, repr(bad))


@checking("P9")
def p9():
    listed(MARIANA, BREAKERS, SIXTEEN)
    W1 = FakeWindow(); t, v = open_tab(W1)
    W2 = FakeWindow(color_scheme=BREAKERS); u, _ = open_tab(W2); settle()
    empty_queue = not sublime._pending and not sublime._delayed
    t._w = W2; t._s.parent = W2.project           # dragged into W2
    listener.on_post_move(t); sublime.drain()
    into_w2 = t.own("color_scheme")
    w1_forgotten = W1.id() not in V._scheme_settled
    W3 = FakeWindow(color_scheme=SIXTEEN)         # dropped outside: a new window
    t._w = W3; t._s.parent = W3.project
    listener.on_post_move(t); sublime.drain()
    check("P9 a PDF tab moved to another window, then dropped into a new one: "
          "right after each move hook's pass, and its old window forgotten "
          "once empty",
          empty_queue and into_w2 == resource(BREAKERS) and w1_forgotten
          and t.own("color_scheme") == resource(SIXTEEN)
          and W2.id() in V._scheme_settled,
          repr((empty_queue, name_of(into_w2), w1_forgotten,
                name_of(t.own("color_scheme")))))


def counting_moves():
    """Wrap _follow_project; the list of moves it reports."""
    moves = []
    real = V._follow_project

    def spy(window, panel):
        moved = real(window, panel)
        moves.append(moved)
        return moved
    V._follow_project = spy
    return moves, real


@checking("P11")
def p11():
    """A panel layer erase cannot remove (M15's kind): at most one move, and
    a hover in that window afterwards writes no file."""
    listed(MARIANA, SIXTEEN)
    W = FakeWindow(light_color_scheme=SIXTEEN); t, v = open_tab(W); settle()
    panel = W.panels[V.SCHEME_PANEL]
    real_erase = panel._s.erase
    panel._s.erase = lambda k: None if k == "light_color_scheme" \
        else real_erase(k)
    moves, real = counting_moves()
    try:
        project_set(W, drop=("light_color_scheme",), rig_marker="x")
        for _ in range(5):
            listener.on_post_save_project_async(W); sublime.drain(); second()
        before = ours()
        listener.on_post_save_project_async(W)      # a hook pass during a hover
        picker_hover(HOVERED[5], [t])
    finally:
        V._follow_project = real
    check("P11 a panel layer erase cannot remove: at most one move in five "
          "hook passes, and a hover then writes no file",
          sum(moves) <= 1 and ours() == before,
          "moves=%d new files=%r" % (sum(moves), sorted(set(ours()) - set(before))))


@checking("P12")
def p12():
    listed(MARIANA, BREAKERS, SIXTEEN)
    W1 = FakeWindow(rig_marker="x"); a, _ = open_tab(W1)
    W2 = FakeWindow(); b, _ = open_tab(W2); quiet()
    prefs_set("color_scheme", SIXTEEN)
    start = sublime._now[0]
    gen = V._scheme_gen
    del F.ARMS[:]
    landed = None
    for _ in range(20):
        listener.on_post_save_project_async(W1); tick(100)
        if landed is None and b.own("color_scheme") == resource(SIXTEEN):
            landed = sublime._now[0] - start
    check("P12 20 project hooks 100 ms apart arm nothing and do not delay "
          "another window", V._scheme_gen == gen and F.ARMS == []
          and landed is not None and landed <= 1100,
          "gen +%d arms=%r W2 wears the change at +%r ms"
          % (V._scheme_gen - gen, F.ARMS, landed))


def p14_hovers(project):
    listed(MARIANA)
    W = FakeWindow(**project); t, v = open_tab(W); quiet()
    settled = dict(V._scheme_settled)
    before = ours()
    del t._s.sets[:]
    p = Picker(W, [t])
    names = [HOVERED[i] for i in range(22, 26)] + ["auto"] \
        + [HOVERED[i] for i in range(26, 30)]
    pointed = []
    for name in names:                       # 300 ms apart for about 3 s
        p.highlight(name); tick(300)
        light = W.panels.get(V.SCHEME_PANEL + "_light")
        pointed.append(light is not None and light.own("color_scheme") is not None)
    during = (sorted(set(ours()) - set(before)),
              [s for s in t._s.sets if s[0] in scheme.SCHEME_KEYS
               and str(s[1]).startswith("Packages/")],
              V._scheme_settled == settled)
    p.esc()
    landed = landed_within(lambda: wears_prefs(t), 1500)
    return during, any(pointed), landed


@checking("P14")
def p14():
    for project, label in (({}, "no project"),
                           ({"light_color_scheme": SIXTEEN},
                            "a project naming light only")):
        if project:
            listed(SIXTEEN)
        (files, sets, same), pointed, landed = p14_hovers(project)
        check("P14 hovers 300 ms apart for 3 s, Auto among them (%s): no file, "
              "no scheme set, nothing settled; acted on after the last only"
              % label, not files and not sets and same and pointed
              and landed is not None,
              repr((files, sets, same, pointed, landed)))
        F.reset()


@checking("P16")
def p16():
    """A project null (R1): a panel that holds it draws what Sublime draws for
    one; a panel that cannot hold it falls back to Preferences, with no move
    reported for ever and the hovers still debounced."""
    NULL[0] = "holds"
    W = FakeWindow(color_scheme=None); t, v = open_tab(W); settle()
    holds = t.own("color_scheme")
    F.reset()
    NULL[0] = "erases"
    listed(MARIANA)
    W = FakeWindow(color_scheme=None); t, v = open_tab(W); settle()
    moves, real = counting_moves()
    try:
        for _ in range(5):
            listener.on_post_save_project_async(W); sublime.drain(); second()
        before = ours()
        listener.on_post_save_project_async(W)
        picker_hover(HOVERED[6], [t])
    finally:
        V._follow_project = real
    check("P16 a project null on a panel that holds it: the tab wears what the "
          "panel draws", holds == pages_of(NULL_DRAWN), repr(holds))
    check("P16 on a panel that cannot: Preferences' scheme, no move reported, "
          "a hover still debounced",
          t.own("color_scheme") == resource(MARIANA) and sum(moves) <= 1
          and ours() == before,
          "tab=%s moves=%d new=%r" % (name_of(t.own("color_scheme")), sum(moves),
                                      sorted(set(ours()) - set(before))))


@checking("P17")
def p17():
    listed(MARIANA, BREAKERS)
    W = FakeWindow(color_scheme=BREAKERS)
    t = FakeView(W); t._s.put(color_scheme=resource(MARIANA))   # restored
    V.prepare_view(t, "/tmp/x.pdf")                            # rebuild_views
    firsts = [s for s in t._s.sets if s[0] == "color_scheme"][:1]
    check("P17 restart into a project window: the first scheme set is the "
          "project's, in the first call, arming nothing",
          firsts == [("color_scheme", resource(BREAKERS))] and V._scheme_gen == 0,
          repr((firsts, V._scheme_gen)))


@checking("P18b")
def p18b():
    listed(MARIANA)
    W = FakeWindow(); t, v = open_tab(W)
    check("P18b the first tab in a window whose pair is listed wears it in its "
          "first call", t.own("color_scheme") == resource(MARIANA)
          and V._scheme_gen == 0, repr((name_of(t.own("color_scheme")),
                                        V._scheme_gen)))


@checking("P20")
def p20():
    W = FakeWindow(); t, v = open_tab(W); settle()
    reads = []
    real_style = FakeView.style
    real = V.preferences_changed

    def counting(self):
        reads.append(self.id())
        return real_style(self)

    def hook():
        FakeView.style = counting
        try:
            real()
        finally:
            FakeView.style = real_style
    V.preferences_changed = hook
    try:
        del t._s.sets[:], WRITES[:]
        switch(color_scheme=BREAKERS)
    finally:
        V.preferences_changed = real
    check("P20 nothing is read, set or written inside the Preferences hook",
          reads == [] and [s for s in t._s.sets if s[0] in scheme.SCHEME_KEYS] == []
          and WRITES == [], repr((reads, t._s.sets, WRITES)))


@checking("P21")
def p21():
    PREFS.put(color_scheme="auto")
    W = FakeWindow(); t, v = open_tab(W); settle()
    v.invert = True; v.refresh_placeholder(); settle()
    del PUSHED[:]
    switch(color_scheme=SIXTEEN); switch(color_scheme="auto")
    check("P21 auto, a fixed scheme hovered and escaped: no tint from it, "
          "nothing pushed", v.tint == tint(BREAKERS) and PUSHED == [],
          repr((v.tint, PUSHED)))


@checking("P22")
def p22():
    W = FakeWindow(); t, v = open_tab(W); settle()
    original = t.own("color_scheme")
    picker_hover(BREAKERS, [t]); settle()
    rested = t.own("color_scheme") == resource(BREAKERS)
    t.settings().set("color_scheme", original)        # reset_views
    switch(color_scheme=MARIANA)
    check("P22 cancelling after a rest never puts the rested scheme back",
          rested and t.own("color_scheme") == original,
          repr((rested, name_of(t.own("color_scheme")))))


@checking("P23")
def p23():
    W = FakeWindow(color_scheme=BREAKERS); t, v = open_tab(W); settle()
    K = FakeView(W)                                   # an ordinary tab
    before = ours()
    ok = t.own("color_scheme") == resource(BREAKERS)
    worn = []
    for name in HOVERED[:5]:
        del t._s.sets[:]
        picker_hover(name, [t, K])
        worn.append((t.own("color_scheme") == resource(BREAKERS),
                     t._s.sets[:2] == [("color_scheme", name),
                                       ("color_scheme", resource(BREAKERS))]))
    settle()
    check("P23 project window: every hover's raw set on the PDF tab is undone "
          "inside it; the code tab previews; no file",
          ok and all(a and b for a, b in worn) and K.own("color_scheme") == HOVERED[4]
          and ours() == before and t.own("color_scheme") == resource(BREAKERS),
          repr((ok, worn, name_of(K.own("color_scheme")), len(ours()) - len(before))))


@checking("P23b")
def p23b():
    W = FakeWindow(color_scheme=BREAKERS); t, v = open_tab(W); settle()
    ok = t.own("color_scheme") == resource(BREAKERS)
    inside = []
    for name in HOVERED[:5]:
        PREFS.put(color_scheme=name); V.preferences_changed()
        t.settings().set("color_scheme", name)          # ui.py:143, no drain yet
        inside.append(t.own("color_scheme") == resource(BREAKERS))
        sublime.drain()
    check("P23b (A1) the picker's raw set is undone inside the set, before any "
          "queue runs", ok and all(inside), repr((ok, inside)))


@checking("P23n")
def p23n():
    NULL[0] = "holds"
    W = FakeWindow(color_scheme=None); t, v = open_tab(W); settle()
    wearing = t.own("color_scheme")
    picker_hover(HOVERED[3], [t])
    check("P23n (A4) a project naming color_scheme null: the picker's raw set on "
          "the PDF tab is undone",
          wearing == pages_of(NULL_DRAWN) and t.own("color_scheme") == wearing,
          repr((name_of(wearing), name_of(t.own("color_scheme")))))


@checking("P24")
def p24():
    W = FakeWindow(); t, v = open_tab(W); settle()
    picker_hover(BREAKERS, [t])
    check("P24 no-project window: the hover previews raw on the PDF tab, as "
          "every tab does", t.own("color_scheme") == BREAKERS,
          repr(t.own("color_scheme")))


@checking("P25")
def p25():
    W = FakeWindow(color_scheme=BREAKERS); t, v = open_tab(W); settle()
    calls = []
    real = W.project_data
    W.project_data = lambda: (calls.append(1), real())[1]
    del t._s.sets[:]
    for page in range(100):
        t.settings().set("pdf_pane_page", page)
    check("P25 the watcher is quiet on page turns: no project read, no scheme "
          "set", calls == [] and [k for k, _ in t._s.sets
                                   if k.endswith("color_scheme")] == [],
          repr((len(calls), t._s.sets[-2:])))


@checking("P26")
def p26():
    W = FakeWindow(color_scheme=BREAKERS); t, v = open_tab(W); settle()
    real_get = t._s.get
    t._s.get = lambda k, d=None: ("Masked.sublime-color-scheme"
                                  if k == "color_scheme" else real_get(k, d))
    del t._s.sets[:]
    t.settings().set("color_scheme", BREAKERS)       # foreign, under a layer that wins
    for page in range(10):
        t.settings().set("pdf_pane_page", page)
    undo = [s for s in t._s.sets if s == ("color_scheme", resource(BREAKERS))]
    check("P26 a key masked from above is undone at most once, never on every "
          "change", len(undo) <= 1, "%d undo sets" % len(undo))


@checking("P26s")
def p26s():
    W = FakeWindow(color_scheme=BREAKERS); t, v = open_tab(W); settle()
    real_get = t._s.get
    t._s.get = lambda k, d=None: ("Masked.sublime-color-scheme"
                                  if k == "color_scheme" else real_get(k, d))
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        t.settings().set("pdf_pane_page", 1)
        for _ in range(3):
            t.settings().set("pdf_pane_page", 2)
    lines = [l for l in said.getvalue().splitlines()
             if "above this tab's own wins" in l]
    check("P26s (X26s) the give-up is said once", len(lines) == 1, repr(lines))


@checking("P27")
def p27():
    PREFS.put(color_scheme="auto")
    W = FakeWindow(rig_marker="x"); t, v = open_tab(W); settle()
    before = V._scheme_settled.get(W.id())
    listener.on_post_save_project_async(W)            # queued, not yet run
    switch(dark_color_scheme=SIXTEEN)                 # its pass runs first, then the note
    after = V._scheme_settled.get(W.id())
    first = t.own("dark_color_scheme")
    settle()
    check("P27 QD (ii): a light or dark panel pointed in a hook pass is not a "
          "move, so not acted on at once",
          before == after and first == resource(MARIANA)
          and t.own("dark_color_scheme") == resource(SIXTEEN),
          repr((before == after, name_of(first), name_of(t.own("dark_color_scheme")))))


@checking("P28")
def p28():
    W = FakeWindow(); t, v = open_tab(W); settle()
    v.invert = True; v.refresh_placeholder(); settle()
    del PUSHED[:]
    settled = dict(V._scheme_settled)
    for name in HOVERED[:5]:
        picker_hover(name, [t])
    check("P28 (P31) the note never acts: hovers push nothing and settle nothing",
          PUSHED == [] and V._scheme_settled == settled, repr((PUSHED[:3], len(PUSHED))))


@checking("P28b")
def p28b():
    W = FakeWindow(); t, v = open_tab(W); settle()
    before = ours()
    picker_hover(HOVERED[7], [t])
    v.restyle()                     # a listing pass or an activation meanwhile
    check("P28b (A3) a reading between a hover and its timer does not act on "
          "the hover", t.own("color_scheme") == HOVERED[7] and ours() == before,
          repr((name_of(t.own("color_scheme")), len(ours()) - len(before))))


@checking("P29")
def p29():
    W1 = FakeWindow(); a, va = open_tab(W1)
    W2 = FakeWindow(); b, vb = open_tab(W2); settle()
    listener.on_pre_close(b); sublime.drain()
    switch(color_scheme=BREAKERS); settle()
    c, vc = open_tab(W2)
    check("P29 (P30) a window whose last PDF tab closed keeps no reading: the "
          "next tab there is set at once", c.own("color_scheme") == resource(BREAKERS),
          repr(name_of(c.own("color_scheme"))))


@checking("P29b")
def p29b():
    W1 = FakeWindow(); a, va = open_tab(W1)
    W2 = FakeWindow(); b, vb = open_tab(W2); settle()
    listener.on_pre_close(b); sublime.drain()
    check("P29b (A5) a close forgets only windows with no PDF tab",
          W1.id() in V._scheme_settled and W2.id() not in V._scheme_settled,
          repr((W1.id() in V._scheme_settled, W2.id() in V._scheme_settled)))


# ======================================================================
# v3.3: a foreign set PdfPane does not undo arms the settle timer
# ======================================================================

def list_both():
    """Breakers and Mariana each worn once: both files exist and are listed."""
    switch(color_scheme=BREAKERS); settle(); switch(color_scheme=MARIANA); settle()


def p31(fires):
    W = FakeWindow(); t, v = open_tab(W); settle(); list_both()
    original = t.own("color_scheme")
    picker_hover(SIXTEEN, [t]); picker_hover(BREAKERS, [t])     # no rest
    picker_confirm([(t, original)], BREAKERS, fires)
    at_enter = t.own("color_scheme")
    one_timer()
    after = t.own("color_scheme")
    check("P31 (E2) Enter with no rest, same-value set %s: the original at "
          "Enter, the pick one timer later" % ("fires" if fires else "silent"),
          at_enter == original and after == resource(BREAKERS),
          repr((name_of(at_enter), name_of(after))))


checking("P31s")(lambda: p31(False))
checking("P31f")(lambda: p31(True))


@checking("P32")
def p32():
    W = FakeWindow(); t, v = open_tab(W); settle()
    original = t.own("color_scheme")
    t.settings().set("color_scheme", "Raw.sublime-color-scheme")   # a console line
    sublime.drain()
    at_once = t.own("color_scheme")
    one_timer()
    check("P32 (E3) no project: a raw scheme set on a PDF tab stands, and is put "
          "back one timer later",
          at_once == "Raw.sublime-color-scheme" and t.own("color_scheme") == original,
          repr((at_once, name_of(t.own("color_scheme")))))


@checking("P33")
def p33():
    W = FakeWindow(); t, v = open_tab(W); settle()
    real_get = t._s.get
    t._s.get = lambda k, d=None: ("Masked.sublime-color-scheme"
                                  if k == "color_scheme" else real_get(k, d))
    gen = V._scheme_gen
    del t._s.sets[:]
    for page in range(10):
        t.settings().set("pdf_pane_page", page)
    for _ in range(5):
        one_timer()
    sets = [s for s in t._s.sets if s[0] == "color_scheme"]
    check("P33 (E4) a key masked from above, no project: at most one arm and "
          "one set back, no loop", V._scheme_gen - gen <= 1 and len(sets) <= 1,
          repr((V._scheme_gen - gen, len(sets))))


@checking("P34")
def p34():
    W = FakeWindow(color_scheme=BREAKERS); t, v = open_tab(W); settle()
    K = FakeView(W)
    hooks = []
    real = V.preferences_changed
    V.preferences_changed = lambda: (hooks.append(1), real())
    try:
        gen = V._scheme_gen
        for name in HOVERED[:5]:
            picker_hover(name, [t, K])
    finally:
        V.preferences_changed = real
    check("P34 (E5) project window naming color_scheme: the undo arms nothing "
          "(gen moves by the hooks only)", V._scheme_gen - gen == len(hooks),
          repr((V._scheme_gen - gen, len(hooks))))


def p36(timers):
    W = FakeWindow(); t, v = open_tab(W); settle()
    for name in (BREAKERS, SIXTEEN, HOVERED[3]):      # every pair listed first
        switch(color_scheme=name); settle()
    switch(color_scheme=MARIANA); settle()
    worn = []
    for name in (BREAKERS, SIXTEEN, HOVERED[3]):
        picker_hover(name, [t])
        for _ in range(timers):
            one_timer()
        worn.append(t.own("color_scheme") == resource(name))
    check("P36 (X36-%d) record of his decision 4: listed pairs, %d timer(s) per "
          "entry, each entry worn" % (timers, timers), all(worn), repr(worn))


checking("P36-1")(lambda: p36(1))
checking("P36-2")(lambda: p36(2))


@checking("P37")
def p37():
    W1 = FakeWindow(); a, va = open_tab(W1)
    W2 = FakeWindow(); b, vb = open_tab(W2); settle()
    calls = []
    real = V.Viewer.restyle

    def counting(self):
        calls.append(self.view.window().id())
        return real(self)
    V.Viewer.restyle = counting
    try:
        project_set(W1, color_scheme=BREAKERS)
        listener.on_post_save_project_async(W1); sublime.drain()
    finally:
        V.Viewer.restyle = real
    check("P37 (E8) a project hook's pass restyles only its own window",
          calls == [W1.id()], repr(calls))


# ======================================================================
# v3.4: the 0 ms reading after someone else puts one of PdfPane's files
# on a tab; PdfPane's own sets unheard; the marker
# ======================================================================

def watch(t, v, until_ms, step=10):
    """(ms, the tab's own color_scheme, tint) at each change, from now."""
    out, last = [], None
    start = sublime._now[0]
    while sublime._now[0] - start <= until_ms:
        now = (short(t.own("color_scheme")), v.tint)
        if now != last:
            out.append((sublime._now[0] - start,) + now)
            last = now
        tick(step)
    return out


@checking("P30")
def p30():
    W, t, v = setup()
    p = Picker(W, [t])
    p.highlight(BREAKERS); tick(250 + 1500)
    rested = t.own("color_scheme") == resource(BREAKERS) and v.tint == tint(BREAKERS)
    del PUSHED[:]
    p.enter(); at_once()
    at_enter = t.own("color_scheme")
    tr = watch(t, v, 3000)
    check("P30 Enter after a rest, fixed reader, tinted: the pick worn once the "
          "0 ms queue ran, never the old scheme after it, nothing re-rendered",
          rested and at_enter == resource(BREAKERS) and PUSHED == []
          and all(s == short(resource(BREAKERS)) for _, s, _ in tr),
          "rested=%s at_enter=%s pushed=%r trace=%r"
          % (rested, short(at_enter), PUSHED, tr[:4]))


@checking("P30a")
def p30a():
    PREFS.put(color_scheme="auto")
    W, t, v = setup()
    prefs_set("color_scheme", "auto"); quiet()
    worn_auto = t.own("color_scheme") == "auto"
    p = Picker(W, [t])
    p.highlight(BREAKERS); tick(250 + 1500)
    p.enter(); at_once()
    at_enter = t.own("color_scheme")
    watch(t, v, 2500)
    later = t.own("color_scheme")
    check("P30a record (a residue, pinned): Enter after a rest, the tab wore "
          "auto: the reset puts back auto, not one of our files; the pick a "
          "timer later", worn_auto and at_enter == "auto"
          and later == resource(BREAKERS),
          "worn_auto=%s at_enter=%s later=%s" % (worn_auto, short(at_enter), short(later)))


@checking("P28a")
def p28a():
    PREFS.put(color_scheme="auto")
    W, t, v = setup()
    prefs_set("color_scheme", "auto"); quiet()
    p = Picker(W, [t])
    p.highlight(SIXTEEN); tick(250 + 1500)
    p.enter(); quiet()
    p2 = Picker(W, [t])
    del PUSHED[:]
    p2.highlight(MARIANA); tick(250 + 300)
    p2.highlight("auto"); tick(250 + 300)            # the Auto entry: a raw "auto"
    pushed = list(PUSHED)
    p2.esc(); quiet()
    check("P28a hovering Auto, the tab having worn auto before: nothing "
          "re-rendered before a timer", pushed == [], "pushed=%r" % (pushed,))


@checking("P30b")
def p30b():
    W, t, v = setup()
    prefs_set("color_scheme", "auto"); quiet()       # the record: auto + two files
    prefs_set("color_scheme", SIXTEEN)               # a change not yet settled
    del PUSHED[:]
    t.settings().set("color_scheme", SIXTEEN)        # a raw value ...
    t.settings().set("light_color_scheme", resource(MARIANA))   # ... then ours
    at_once(); tick(500)
    pushed = list(PUSHED)
    quiet()
    check("P30b a mixed foreign set (one of our files and a raw name): nothing "
          "re-rendered before a timer", pushed == [] and wears_prefs(t),
          "pushed=%r end=%s" % (pushed, short(t.own("color_scheme"))))


@checking("P30c")
def p30c():
    W, t, v = setup()
    p = Picker(W, [t])
    p.highlight(BREAKERS); tick(250 + 1500)          # committed
    p.highlight(SIXTEEN); tick(250 + 300)
    p.highlight(BREAKERS); tick(250 + 300)           # back, before Sixteen's timer
    p.enter(); at_once()
    at_enter = t.own("color_scheme")
    quiet()
    check("P30c rest, another entry, back, Enter: the pick worn once the 0 ms "
          "queue ran (the marker is per value)",
          at_enter == resource(BREAKERS) and wears_prefs(t),
          "at_enter=%s end=%s" % (short(at_enter), short(t.own("color_scheme"))))


@checking("P31b")
def p31b():
    W, t, v = setup()
    p = Picker(W, [t])
    p.highlight(SIXTEEN); tick(300); p.highlight(BREAKERS); tick(400)
    del PUSHED[:]
    p.enter(); at_once(); tick(100)
    pushed = list(PUSHED)
    at_enter = t.own("color_scheme")
    quiet()
    check("P31b record: Enter with no rest: the original at Enter, nothing "
          "re-rendered at Enter; the pick later",
          pushed == [] and at_enter == resource(MARIANA) and wears_prefs(t),
          "at_enter=%s pushed=%r end=%s" % (short(at_enter), pushed,
                                           short(t.own("color_scheme"))))


@checking("P35")
def p35():
    W, t, v = setup()
    p = Picker(W, [t])
    p.highlight(BREAKERS); tick(250 + 1500)
    rested = v.tint == tint(BREAKERS)
    del PUSHED[:]
    p.esc(); at_once()
    at_esc = (t.own("color_scheme"), v.tint)
    pushed_at_esc = len(PUSHED)
    quiet()
    check("P35 Esc after a rest, fixed reader, tinted: scheme and paper back "
          "once the 0 ms queue ran; one re-render in all",
          rested and at_esc == (resource(MARIANA), tint(MARIANA))
          and pushed_at_esc == 1 and len(PUSHED) == 1 and wears_prefs(t),
          "rested=%s at_esc=%s/%s pushed at Esc=%d, in all=%d"
          % (rested, short(at_esc[0]), paper(v), pushed_at_esc, len(PUSHED)))


@checking("P35b")
def p35b():
    W, t, v = setup()
    p = Picker(W, [t])
    p.highlight(BREAKERS); tick(250 + 300)
    del PUSHED[:]
    p.esc(); quiet()
    check("P35b Esc with no rest: nothing re-rendered, the original worn",
          PUSHED == [] and wears_prefs(t),
          "pushed=%r end=%s" % (PUSHED, short(t.own("color_scheme"))))


@checking("P35r")
def p35r():
    """The fixture can see route 7v's mode (a): were the 0 ms queue run
    INSIDE cancel(), between reset_views and the Preferences set back, the
    rested scheme would come back for a second (why mode (a) withdraws the
    0 ms reading)."""
    W, t, v = setup()
    p = Picker(W, [t])
    p.highlight(BREAKERS); tick(250 + 1500)
    p.reset_views(); at_once()                       # the queue runs inside cancel()
    prefs_set("color_scheme", p.original)            # cancel()'s set back
    tr = watch(t, v, 2500)
    flashed = bool(tr) and tr[0][1] == short(resource(BREAKERS))
    check("P35r record (a positive control of the fixture): with the 0 ms queue "
          "run inside cancel(), the rested scheme comes back for a second",
          flashed, "trace=%r" % (tr[:4],))


@checking("P32b")
def p32b():
    W, t, v = setup()
    raw = "Raw.sublime-color-scheme"
    out = []
    for _ in range(2):
        t.settings().set("color_scheme", raw); tick(1200)
        out.append(wears_prefs(t))
    check("P32b (X3r, X12) a console set, put back; the same set again is put "
          "back too", all(out), "%r marker=%r" % (out, V._scheme_foreign.get(t.id())))


@checking("P32p")
def p32p():
    W, t, v = setup()
    t.settings().set("color_scheme", resource(SIXTEEN)); at_once()
    check("P32p another file of ours set on the tab, reader settled: put back "
          "once the 0 ms queue ran", wears_prefs(t),
          "tab=%s" % short(t.own("color_scheme")))


@checking("P32w")
def p32w():
    W = FakeWindow(); t, v = open_tab(W); settle()
    original = t.own("color_scheme")
    t._w = None                                      # mid-move: no window
    t.settings().set("color_scheme", "Raw.sublime-color-scheme")
    sublime.drain()
    t._w = W
    one_timer()
    check("P32w (X3w) a foreign set on a tab with no window arms, and is put "
          "back once it has one", t.own("color_scheme") == original,
          repr(name_of(t.own("color_scheme"))))


@checking("P33i")
def p33i():
    W, t, v = setup()
    real_get = t._s.get
    t._s.get = lambda k, d=None: ("Masked.sublime-color-scheme"
                                  if k == "color_scheme" else real_get(k, d))
    del F.ARMS[:]
    sets0 = len([s for s in t._s.sets if s[0] == "color_scheme"])
    for page in range(5):
        t.settings().set("pdf_pane_page", page)
        tick(1100)
    arms = watcher_arms()
    sets = len([s for s in t._s.sets if s[0] == "color_scheme"]) - sets0
    t._s.get = real_get
    check("P33i a key masked from above, a page turn after every pass: one arm, "
          "one set back, no 1 Hz loop", arms <= 1 and sets <= 1,
          "watcher arms=%d sets=%d" % (arms, sets))


@checking("P11f")
def p11f():
    W, t, v = setup()

    def fighter():
        if t.own("color_scheme") != "Fight.sublime-color-scheme":
            t.settings().set("color_scheme", "Fight.sublime-color-scheme")
    t.settings().add_on_change("fighter", fighter)
    del F.ARMS[:]
    t.settings().set("color_scheme", "Fight.sublime-color-scheme")
    tick(5000)
    arms = len(F.ARMS)
    after_5s = t.own("color_scheme")
    listener.on_activated_async(t); tick(0)
    after_act = t.own("color_scheme")
    still = quiet()
    t.settings().clear_on_change("fighter")
    check("P11f record (a residue): a plugin re-setting the tab from its own "
          "callback keeps its scheme; one arm, then quiet, the same after an "
          "activation", arms <= 1 and after_5s == after_act
          == "Fight.sublime-color-scheme" and still is not None,
          "arms in 5 s=%d after 5 s=%s after an activation=%s quiet=%s"
          % (arms, name_of(after_5s), name_of(after_act), still))


def own_sync_arms(label, prepare, change, from_start=False):
    del SETTLES[:], F.ARMS[:]
    tab = prepare()
    if not from_start:
        del F.ARMS[:]
    change()
    q = quiet()
    check(label, watcher_arms() == 0,
          "arms by caller=%r settle passes=%d quiet after %s ms tab=%s/%s/%s"
          % (F.ARMS, len(SETTLES), q, name_of(tab.own("color_scheme")),
             name_of(tab.own("light_color_scheme")),
             name_of(tab.own("dark_color_scheme"))))


@checking("P38a")
def p38a():
    PREFS.put(color_scheme="auto")

    def prepare():
        W = FakeWindow()
        t, v = open_tab(W)
        return t
    own_sync_arms("P38a (X1a) the first PDF tab, Preferences auto, no project: "
                  "PdfPane's own three-key set arms no timer", prepare,
                  lambda: None, from_start=True)


@checking("P38b")
def p38b():
    holder = []
    own_sync_arms("P38b (X1b) a fixed reader turns to auto, no project: "
                  "PdfPane's own three-key set arms no timer",
                  lambda: holder.append(setup()) or holder[0][1],
                  lambda: prefs_set("color_scheme", "auto"))


@checking("P38c")
def p38c():
    PREFS.put(color_scheme="auto")
    holder = []

    def prepare():
        holder.append(setup())
        prefs_set("color_scheme", "auto"); quiet()
        return holder[0][1]

    def change():
        prefs_set("light_color_scheme", SIXTEEN)
        prefs_set("dark_color_scheme", BREAKERS)
    own_sync_arms("P38c (X1c) auto settled, light and dark both changed: no "
                  "watcher arm", prepare, change)


@checking("P38d")
def p38d():
    holder = []
    own_sync_arms("P38d (X1d) a project naming light only; Preferences turns to "
                  "auto: no watcher arm",
                  lambda: holder.append(setup(project={"light_color_scheme": SIXTEEN}))
                  or holder[0][1],
                  lambda: prefs_set("color_scheme", "auto"))


def x3(rest1_ms, gap_ms, rest2_ms, second_action):
    W, t, v = setup()
    p = Picker(W, [t])
    p.highlight(BREAKERS); tick(250 + rest1_ms)
    p.enter(); tick(gap_ms)
    p2 = Picker(W, [t])
    p2.highlight(SIXTEEN); tick(250 + rest2_ms)
    getattr(p2, second_action)()
    q = quiet()
    check("X3 rest %d, Enter, %d ms, a second picker rest %d, %s: the tab ends "
          "on Preferences' scheme, quiet" % (rest1_ms, gap_ms, rest2_ms,
                                            second_action),
          wears_prefs(t) and q is not None,
          "tab=%s prefs=%s quiet %s ms" % (name_of(t.own("color_scheme")),
                                          name_of(PREFS.get("color_scheme")), q))


checking("X3a")(lambda: x3(1500, 100, 0, "enter"))
checking("X3b")(lambda: x3(1500, 100, 0, "esc"))
checking("X3c")(lambda: x3(0, 100, 0, "enter"))
checking("X3d")(lambda: x3(1500, 700, 1500, "enter"))
checking("X3e")(lambda: x3(400, 0, 300, "esc"))


@checking("X4b")
def x4b():
    W, t, v = setup()
    p = Picker(W, [t])
    p.highlight(BREAKERS); tick(250 + 1500)
    p.esc(); quiet()
    p = Picker(W, [t])
    p.highlight(SIXTEEN); tick(250 + 1500)           # acted on: the record moves
    p.enter(); quiet()
    t.settings().set("color_scheme", resource(MARIANA))   # the old marker's value
    tick(1200)
    check("X4b after Esc after a rest, a foreign set of the stale marker's value "
          "is put back within 1.2 s", wears_prefs(t),
          "tab=%s prefs=%s" % (name_of(t.own("color_scheme")),
                              name_of(PREFS.get("color_scheme"))))


@checking("X5b")
def x5b():
    PREFS.put(color_scheme="auto")
    W, t, v = setup()
    prefs_set("color_scheme", "auto"); quiet()
    p = Picker(W, [t])
    p.highlight(BREAKERS); tick(250 + 300)
    p.esc(); quiet()
    check("X5b Preferences auto, no project: a hover and Esc end on auto",
          t.settings().get("color_scheme") == "auto",
          repr(t.settings().get("color_scheme")))


@checking("X9")
def x9():
    W, t, v = setup()
    p = Picker(W, [t])
    per = []
    for name in HOVERED[2:7]:
        del F.ARMS[:]
        p.highlight(name); tick(300)
        per.append(len(F.ARMS))
    p.esc(); quiet()
    check("X9 record: timer arms per hover, no project: the hook's plus up to "
          "two", max(per) <= 3, repr(per))


@checking("X12b")
def x12b():
    W, t, v = setup()
    raw = "Raw.sublime-color-scheme"
    t.settings().set("color_scheme", raw)            # marker Raw, timer armed
    project_set(W, color_scheme=MARIANA)             # no file: undo inside it
    marker_after_undo = V._scheme_foreign.get(t.id())
    quiet()
    dict.__delitem__(W.project, "color_scheme")      # dropped with no callback
    quiet()
    t.settings().set("color_scheme", raw); tick(1200)
    check("X12b (contrived) a raw set, the project gains a scheme (undo), loses "
          "it silently, the raw set again: put back", wears_prefs(t),
          "marker after the undo=%r tab=%s" % (marker_after_undo,
                                               name_of(t.own("color_scheme"))))


@checking("X12c")
def x12c():
    W, t, v = setup()
    raw = "Raw.sublime-color-scheme"
    t.settings().set("color_scheme", raw)
    project_set(W, color_scheme=MARIANA)             # undo inside it
    quiet()
    W2 = FakeWindow()                                # no project, Preferences Mariana
    t._w = W2; t._s.parent = W2.project              # dragged there
    listener.on_post_move(t)
    quiet()
    t.settings().set("color_scheme", raw); tick(1200)
    check("X12c (contrived) a raw set, undone in a project window, dragged to a "
          "same-scheme window, the raw set again: put back", wears_prefs(t),
          "tab=%s marker=%r" % (name_of(t.own("color_scheme")),
                                V._scheme_foreign.get(t.id())))


# The rule attack's fuzz (X2): random picker sessions, page turns, foreign
# sets, activations and Preferences changes, one and two tabs.
FUZZ_NAMES = [BREAKERS, SIXTEEN, MARIANA, HOVERED[1]]
FUZZ_RUNS = int(os.environ.get("SCHEME_FUZZ", "300"))


def fuzz_one(seed, two_tabs):
    rnd = random.Random(seed)
    W, t, v = setup()
    tabs = [t]
    if two_tabs:
        t2, v2 = open_tab(W)
        v2.invert = True; v2.refresh_placeholder()
        quiet()
        tabs.append(t2)
    picker = None
    foreigns = set()
    for _ in range(rnd.randint(4, 14)):
        r = rnd.random()
        if picker is None and r < 0.35:
            picker = Picker(W, list(tabs))
            for x in tabs:
                foreigns.add(x.own("color_scheme"))
        elif picker is not None and r < 0.6:
            picker.highlight(rnd.choice(FUZZ_NAMES))
        elif picker is not None and r < 0.72:
            (picker.enter if rnd.random() < 0.6 else picker.esc)()
            picker = None
        elif r < 0.78:
            rnd.choice(tabs).settings().set("pdf_pane_page", rnd.randint(0, 9))
        elif r < 0.84:
            x = rnd.choice(tabs)
            val = rnd.choice(["Raw.sublime-color-scheme"]
                             + sorted(f for f in foreigns if f))
            x.settings().set("color_scheme", val)
        elif r < 0.88:
            listener.on_activated_async(rnd.choice(tabs))
        elif r < 0.92 and picker is None:
            prefs_set("color_scheme", rnd.choice(FUZZ_NAMES))
        tick(rnd.choice([0, 0, 100, 250, 300, 600, 900, 1100, 1300, 1600, 2500]))
    if picker is not None:
        picker.esc()
    bad = []
    if quiet() is None:
        bad.append("no quiet: a loop")
    for x in tabs:
        if not wears_prefs(x):
            bad.append("tab %d on %s, prefs %s" % (
                x.id(), name_of(x.own("color_scheme")),
                name_of(PREFS.get("color_scheme"))))
    for x in tabs:          # the paper too, after an activation (review 1, F4)
        listener.on_activated_async(x); quiet()
        if paper(V.VIEWERS[x.id()]) != tab_paper(x):
            bad.append("tab %d paper %s around %s" % (
                x.id(), paper(V.VIEWERS[x.id()]), tab_paper(x)))
    for val in ["Raw.sublime-color-scheme"] + sorted(f for f in foreigns if f) \
            + [resource(n) for n in FUZZ_NAMES]:
        for x in tabs:
            if x.own("color_scheme") == val:
                continue
            x.settings().set("color_scheme", val)
            tick(1200)
            if not wears_prefs(x):
                bad.append("foreign %s on tab %d stood (marker %r)" % (
                    name_of(val), x.id(), V._scheme_foreign.get(x.id())))
            quiet()
    del F.ARMS[:]
    for x in tabs:
        x.settings().set("pdf_pane_page", 42)
    if F.ARMS:
        bad.append("a page turn after quiet armed %r" % F.ARMS)
    return bad


def x2(two_tabs):
    fails = []
    for seed in range(FUZZ_RUNS):
        F.reset()
        try:
            bad = fuzz_one(seed, two_tabs)
        except Exception as e:
            bad = ["raised %r" % e]
        if bad:
            fails.append((seed, bad))
    what = "two tabs" if two_tabs else "one tab"
    end_bad = [f for f in fails if any(b.startswith(("tab ", "no quiet", "raised"))
                                       for b in f[1])]
    swallow = [f for f in fails if any(b.startswith("foreign ") for b in f[1])]
    turns = [f for f in fails if any(b.startswith("a page turn") for b in f[1])]
    check("X2 fuzz, %d histories (%s): every tab ends on Preferences' scheme, "
          "its pages on that scheme's paper, quiet" % (FUZZ_RUNS, what), not end_bad, "%d bad %r" % (len(end_bad), end_bad[:2]))
    check("X2 then every foreign value is put back within 1.2 s (%s)" % what,
          not swallow, "%d bad %r" % (len(swallow), swallow[:2]))
    check("X2 then a page turn arms nothing (%s)" % what, not turns,
          "%d bad" % len(turns))


checking("X2a")(lambda: x2(False))
checking("X2b")(lambda: x2(True))


# ======================================================================
# v3.5: the reading acts only where it allows; the marker and the flag
# ======================================================================

def p30d(gap):
    W, t, v = setup()
    p = Picker(W, [t])
    p.highlight(BREAKERS); tick(250 + 1500)          # Breakers committed
    p.highlight(SIXTEEN); tick(gap)                  # Sixteen not yet committed
    del PUSHED[:]
    p.enter()
    tr = trace([t], 3000)
    check("P30d rest Breakers (committed), Sixteen, Enter %d ms later: at most "
          "one re-render, never the pre-picker paper, Sixteen (name and paper) "
          "at the end" % gap,
          len(PUSHED) <= 1 and "Mariana" not in papers_of(tr) and wears_prefs(t)
          and PREFS.get("color_scheme") == SIXTEEN and paper(v) == "Sixteen",
          "pushes=%d trace=%r" % (len(PUSHED), tr))


checking("P30d-100")(lambda: p30d(100))
checking("P30d-600")(lambda: p30d(600))


@checking("P30d-two")
def p30d_two():
    W, t, v = setup()
    t2, v2 = open_tab(W); quiet()
    v2.invert = True; v2.refresh_placeholder(); quiet()
    p = Picker(W, [t, t2])
    p.highlight(BREAKERS); tick(250 + 1500)
    p.highlight(SIXTEEN); tick(600)
    del PUSHED[:]
    p.enter()
    tr = trace([t, t2], 3000)
    check("P30d two groups, Enter 600 ms after Sixteen: one re-render per tab, "
          "never the pre-picker paper",
          len(PUSHED) <= 2 and "Mariana" not in papers_of(tr) and wears_prefs(t)
          and wears_prefs(t2) and paper(v) == paper(v2) == "Sixteen",
          "pushes=%d trace=%r" % (len(PUSHED), tr))


def auto_chain(t, W):
    """ui.py's Auto chain after a committed rest: the Name handler on Auto,
    then the Light and Dark handlers, then run()'s three sets."""
    p = Picker(W, [t])
    p.highlight(BREAKERS); tick(250 + 1500)
    p.highlight("auto"); tick(400)
    del PUSHED[:]
    p.reset_views(); tick(200)                       # Name's confirm(); run() waits
    light = Picker(W, [t]); light.highlight(SIXTEEN); tick(250 + 300)
    light.reset_views(); tick(200)
    dark = Picker(W, [t]); dark.highlight(MARIANA); tick(300); dark.reset_views()
    prefs_set("color_scheme", "auto"); prefs_set("light_color_scheme", SIXTEEN)
    prefs_set("dark_color_scheme", MARIANA)


@checking("P30d-auto")
def p30d_auto():
    W, t, v = setup()
    auto_chain(t, W)
    tr = trace([t], 4000)
    check("P30d the Auto chain after a committed rest: at most one re-render, "
          "never the pre-picker paper, the auto pair's paper at the end",
          len(PUSHED) <= 1 and "Mariana" not in papers_of(tr)
          and t.own("color_scheme") == "auto" and paper(v) == "Sixteen",
          "pushes=%d trace=%r" % (len(PUSHED), tr))


@checking("P30b-s")
def p30b_s():
    W, t, v = setup()
    prefs_set("color_scheme", "auto"); quiet()       # an auto record, settled
    rec = dict(V._scheme_worn.get(t.id(), {}))
    t.settings().set("color_scheme", "Raw.sublime-color-scheme")
    t.settings().set("light_color_scheme", resource(SIXTEEN))    # raw + ours
    at_once()
    at_0 = t.own("color_scheme")
    tick(1200)
    later = (t.own("color_scheme"), t.own("light_color_scheme")) == \
        (rec["color_scheme"], rec["light_color_scheme"])
    check("P30b-s his narrow trigger: a mixed set (raw + ours) under a settled "
          "reading: nothing put back at 0 ms; the record a timer later",
          at_0 == "Raw.sublime-color-scheme" and later,
          "at 0 ms=%s later back=%s" % (short(at_0), later))


def p30e(gap):
    W, t, v = setup()
    p = Picker(W, [t])
    p.highlight(BREAKERS); tick(250 + 1500)
    p.highlight(SIXTEEN); tick(gap)
    del PUSHED[:]
    p.reset_views(); at_once()                       # confirm(); the queue; then run()
    prefs_set("color_scheme", p.last)
    tr = trace([t], 3000)
    check("P30e record: as P30d %d ms with confirm() and run() in two turns: "
          "one re-render, the pick at the end" % gap,
          len(PUSHED) <= 1 and wears_prefs(t) and paper(v) == "Sixteen",
          "pushes=%d trace=%r" % (len(PUSHED), tr))


checking("P30e-100")(lambda: p30e(100))
checking("P30e-600")(lambda: p30e(600))


def p33m(above_value, foreign_value):
    PREFS.put(color_scheme="auto")
    W, t, v = setup()
    prefs_set("color_scheme", "auto"); quiet()
    rec = dict(V._scheme_worn.get(t.id(), {}))
    real_get = t._s.get
    t._s.get = lambda k, d=None: (above_value if k == "color_scheme"
                                  else real_get(k, d))
    t.settings().set("pdf_pane_page", 1); quiet()
    out = []
    for _ in range(3):
        t.settings().set("dark_color_scheme", foreign_value); tick(1200)
        out.append(t.own("dark_color_scheme") == rec.get("dark_color_scheme"))
        quiet()
    t._s.get = real_get
    check("P33m color_scheme masked from above (%s); a foreign dark key (%s) "
          "set three times: put back each time"
          % (name_of(above_value)[:10], name_of(foreign_value)[:10]), all(out),
          "put back=%r marker=%r" % (out, V._scheme_foreign.get(t.id())))


checking("P33m-a")(lambda: p33m("Masked.sublime-color-scheme", "Raw.sublime-color-scheme"))
checking("P33m-b")(lambda: p33m("Masked.sublime-color-scheme", resource(SIXTEEN)))
checking("P33m-c")(lambda: p33m(resource(SIXTEEN), resource(BREAKERS)))


@checking("K1")
def k1():
    W, t, v = setup()
    record_cs = t.own("color_scheme")
    raw = "Raw.sublime-color-scheme"
    prefs_set("color_scheme", SIXTEEN); tick(300)    # browsing: nothing settles
    t.settings().set("color_scheme", raw); tick(100)            # foreign: arms
    t.settings().set("color_scheme", record_cs); tick(100)      # someone puts ours back
    prefs_set("color_scheme", BREAKERS); tick(300)
    prefs_set("color_scheme", MARIANA); tick(300)
    t.settings().set("color_scheme", raw)            # the same raw value again
    quiet()
    check("K1 the record put back by another party, then the same raw value "
          "again: put back", wears_prefs(t), "end=%s" % name_of(t.own("color_scheme")))


def two_tabs_one_window(project=None):
    W = FakeWindow(**(project or {}))
    t1, v1 = open_tab(W); t2, v2 = open_tab(W)
    tick(3000)
    for name in (BREAKERS, SIXTEEN, MARIANA):
        prefs_set("color_scheme", name); tick(3000)
    return W, t1, t2


@checking("K2")
def k2():
    W, t1, t2 = two_tabs_one_window()
    seen = [t2.own("color_scheme")]

    def mirror():                                    # edge-triggered, on T2
        now = t2.own("color_scheme")
        if now != seen[0]:
            seen[0] = now
            if now == resource(MARIANA):
                t1.settings().set("color_scheme", "Other.sublime-color-scheme")
    t2.settings().add_on_change("mirror", mirror)
    t2.settings().set("color_scheme", "Raw.sublime-color-scheme")
    quiet()
    t2.settings().clear_on_change("mirror")
    check("K2 a plugin sets T1 inside PdfPane's own put-back of T2: T1's "
          "watcher hears it, T1 put back", wears_prefs(t1) and wears_prefs(t2),
          "t1=%s t2=%s" % (name_of(t1.own("color_scheme")), name_of(t2.own("color_scheme"))))


@checking("K3")
def k3():
    W, t, v = setup()
    t._w = None                                      # mid-move
    t.settings().set("color_scheme", resource(SIXTEEN))
    at_once()
    t._w = W
    tick(1500)
    check("K3 one of our files set on a windowless tab is put back once it has "
          "a window", wears_prefs(t), "end=%s" % name_of(t.own("color_scheme")))


@checking("K3b")
def k3b():
    W, t, v = setup()
    t._w = None                                      # mid-move at the callback
    t.settings().set("color_scheme", resource(SIXTEEN))
    t._w = W                                         # in its window by the 0 ms turn
    at_once()
    at_0 = wears_prefs(t)
    quiet()
    check("K3b windowless at the callback, in a window at the reading: put back "
          "at 0 ms", at_0, "end=%s" % name_of(t.own("color_scheme")))


@checking("K4")
def k4():
    W, t, v = setup()
    prefs_set("color_scheme", "auto"); quiet()
    rec = dict(V._scheme_worn.get(t.id(), {}))
    t.settings().set("light_color_scheme", resource(SIXTEEN))
    at_once()
    ok = t.own("light_color_scheme") == rec.get("light_color_scheme")
    quiet()
    check("K4 an auto tab, another file of ours on its light key alone: put back "
          "once the 0 ms queue ran", ok,
          "record light=%s now=%s" % (name_of(rec.get("light_color_scheme")),
                                      name_of(t.own("light_color_scheme"))))


@checking("K5")
def k5():
    W, t, v = setup()
    p = Picker(W, [t])
    p.highlight(BREAKERS); tick(250 + 1500)
    del RESTYLE_ALLS[:]
    p.esc(); at_once()
    at_esc = len(RESTYLE_ALLS)
    quiet()
    check("K5 Esc after a rest: one 0 ms reading for the reset (per value), not "
          "one per callback", at_esc == 1,
          "restyle_all at Esc=%d, in all=%d" % (at_esc, len(RESTYLE_ALLS)))


@checking("K6")
def k6():
    W1 = FakeWindow()
    W2 = FakeWindow(color_scheme=BREAKERS)
    t1, v1 = open_tab(W1); t2, v2 = open_tab(W2)
    tick(3000)
    for name in (BREAKERS, SIXTEEN, MARIANA):
        prefs_set("color_scheme", name); tick(3000)
    fired = []

    def nested():                    # a plugin: on T1's switch to auto, it sets T2
        if t1.own("color_scheme") == "auto" and not fired:
            fired.append(1)
            t2.settings().set("color_scheme", "Raw.sublime-color-scheme")
    t1.settings().add_on_change("nested", nested)
    del F.ARMS[:]
    prefs_set("color_scheme", "auto"); quiet()
    t1.settings().clear_on_change("nested")
    check("K6 a plugin sets T2 inside PdfPane's three-key write of T1; T2 put "
          "back inside it: T1's remaining keys stay unheard, the flag cleared",
          fired and watcher_arms() == 0 and t1.own("color_scheme") == "auto"
          and t2.own("color_scheme") == resource(BREAKERS)
          and V._scheme_setting is None,
          "fired=%s watcher arms=%d t1=%s t2=%s flag=%r"
          % (bool(fired), watcher_arms(), short(t1.own("color_scheme")),
             short(t2.own("color_scheme")), V._scheme_setting))


@checking("K7")
def k7():
    W, t, v = setup()
    W2 = FakeWindow()
    t._w = W2; t._s.parent = W2.project              # dragged; no move hook yet
    first = W2.id() not in V._scheme_settled
    t.settings().set("color_scheme", resource(SIXTEEN)); at_once()
    ok = first and wears_prefs(t)
    quiet()
    check("K7 a tab in a window with no reading acted on yet: another file of "
          "ours put back at 0 ms", ok, "first=%s end=%s" % (first, short(t.own("color_scheme"))))


@checking("P39")
def p39():
    corners = [(resource(MARIANA), True),
               ("Packages/User/PdfPane/Mine.sublime-color-scheme", False),
               ("Packages/User/PdfPane/Mine.tmTheme", False),
               ("Packages/Theme - Other/" + resource(MARIANA).rsplit("/", 1)[1], False),
               ("Packages/User/Pages 303841 d8dee9.hidden-color-scheme", False),
               (MARIANA, False), ("auto", False), (None, False), (7, False)]
    bad = [(value, V._is_pages(value)) for value, want in corners
           if V._is_pages(value) != want]
    check("P39 _is_pages: the prefix and the suffix, four corners and the "
          "non-strings", not bad, "wrong=%r" % (bad,))


@checking("A5")
def a5():
    W, t, v = setup()
    p = Picker(W, [t])
    p.highlight(BREAKERS); tick(250 + 1500)
    p.highlight(SIXTEEN); tick(100)
    del PUSHED[:]
    p.esc()
    tr = trace([t], 3000)
    check("A5 record (a residue, Sublime's): Esc 100 ms after a keypress: "
          "ui.py's pending preview lands after cancel(); the original at once, "
          "the entry a second later, two re-renders",
          PREFS.get("color_scheme") == SIXTEEN and len(PUSHED) == 2
          and wears_prefs(t), "pushes=%d trace=%r" % (len(PUSHED), tr))


@checking("B4")
def b4():
    W, t, v = setup()
    p = Picker(W, [t])
    p.highlight(BREAKERS); tick(250 + 1500)
    os.remove(on_disk(MARIANA))                      # the original's file deleted
    del PUSHED[:]
    p.esc()
    tr = trace([t], 2500)
    check("B4 record (a residue, contrived): Esc after a rest, the original's "
          "file deleted meanwhile: Sublime's fallback paper for a second",
          len(PUSHED) == 2 and paper(v) == "Mariana" and wears_prefs(t),
          "pushes=%d trace=%r" % (len(PUSHED), tr))


# ======================================================================
# v3.6: the gate in the redraw (rule A), the per-tab limit (rule B)
# ======================================================================

def at_close_activated(fn):
    def run():
        SWITCH["CLOSE_ACT"] = True
        fn()
    return run


def p30f(gap):
    W, t, v = setup()
    p = Picker(W, [t])
    p.highlight(BREAKERS); tick(250 + 1500)
    p.highlight(SIXTEEN); tick(gap)
    del PUSHED[:]
    p.enter()                                        # the tab is activated after it
    tr = trace([t], 3000)
    check("P30f P30d with the PDF tab activated at close, Enter %d ms after "
          "Sixteen: one re-render, never the pre-picker paper, Sixteen at the "
          "end" % gap,
          len(PUSHED) <= 1 and "Mariana" not in papers_of(tr) and wears_prefs(t)
          and paper(v) == "Sixteen", "pushes=%d trace=%r" % (len(PUSHED), tr))


checking("P30f-100")(at_close_activated(lambda: p30f(100)))
checking("P30f-600")(at_close_activated(lambda: p30f(600)))


@checking("P30f-auto")
def p30f_auto():
    W, t, v = setup()
    auto_chain(t, W)
    listener.on_activated_async(t)                   # the palette closed after run()
    tr = trace([t], 4000)
    check("P30f the Auto chain after a committed rest, the tab activated at "
          "close: one re-render, never the pre-picker paper, the auto pair's "
          "paper at the end",
          len(PUSHED) <= 1 and "Mariana" not in papers_of(tr)
          and t.own("color_scheme") == "auto" and paper(v) == "Sixteen",
          "pushes=%d trace=%r" % (len(PUSHED), tr))


@checking("P35f")
@at_close_activated
def p35f():
    W, t, v = setup()
    p = Picker(W, [t])
    p.highlight(BREAKERS); tick(250 + 1500)
    del PUSHED[:]
    p.esc()
    tr = trace([t], 3000)
    check("P35f Esc after a rest, the tab activated at close: scheme and paper "
          "back at once, one re-render",
          len(PUSHED) <= 1 and any(row[0] <= 10 and row[1] == ("P(Mariana)", "Mariana")
                                   for row in tr)
          and wears_prefs(t) and paper(v) == "Mariana",
          "pushes=%d trace=%r" % (len(PUSHED), tr))


def p30h(close):
    SWITCH["LIST_MS"] = 470
    W, t, v = setup()
    h1 = HOVERED[10 + (close == "enter")]            # never written
    h2 = HOVERED[12 + (close == "enter")]
    p = Picker(W, [t])
    del PUSHED[:]
    p.highlight(h1); tick(1300)                      # committed at ~1250, its file new
    p.highlight(h2)                                  # moves on; h2 previewed at +250
    tr = trace([t], 700)
    at_close = paper(v)
    (p.esc if close == "esc" else p.enter)()
    tr2 = trace([t], 3000)
    hovered = h2.split(".")[0][:7]
    seen = papers_of(tr) + (papers_of(tr2) if close == "esc" else [])
    back_to_a = close == "enter" and at_close != "Mariana" \
        and "Mariana" in papers_of(tr2) and paper(v) != "Mariana"
    check("P30h LIST_MS=470: rest 1.3 s on a NEW scheme, move on, %s: never the "
          "paper of an entry only hovered%s; the record at the end"
          % (close, ", no drop back to the pre-picker paper after Enter"
             if close == "enter" else ""),
          hovered not in seen and not back_to_a and wears_prefs(t),
          "pushes=%d during=%r after=%r" % (len(PUSHED), tr, tr2))


checking("P30h-esc")(lambda: p30h("esc"))
checking("P30h-enter")(lambda: p30h("enter"))


@checking("P30h-browse")
def p30h_browse():
    SWITCH["LIST_MS"] = 470
    W, t, v = setup()
    p = Picker(W, [t])
    del PUSHED[:]
    for name in HOVERED[14:20]:
        p.highlight(name)
        trace([t], 1300)
    p.esc()
    trace([t], 3000)
    check("P30h-browse record: LIST_MS=470, six NEW schemes at 1.3 s each, then "
          "Esc: no paper change, no re-render, back on the original",
          PUSHED == [] and paper(v) == "Mariana" and wears_prefs(t),
          "pushes=%d end=%s" % (len(PUSHED), short(t.own("color_scheme"))))


@checking("P30i")
def p30i():
    W, t, v = setup()
    t2, v2 = open_tab(W); quiet()
    v2.invert = True; v2.refresh_placeholder(); quiet()
    t2.settings().set("color_scheme", NEVER)         # a console or plugin set on tab 2
    tick(50)
    p = Picker(W, [t, t2])                           # its first preview takes NEVER as original
    p.highlight(BREAKERS); tick(250 + 1500)
    del PUSHED[:]
    p.esc()
    tr = trace([t, t2], 3000)
    bad = [row for row in tr if row[2][1] == "Never"]
    check("P30i a raw scheme the picker took as tab 2's original; a rest; Esc: no "
          "tab is drawn from it", not bad, "pushes=%d trace=%r" % (len(PUSHED), tr))


def fight(t, fight_value, delay, until_ms):
    """A plugin that re-sets `fight_value` on the tab from a timer queued in its
    on_change, `delay` ms later. (error, put-backs per s, readings per s)."""
    reads, puts = [], []
    real_read = V.reader_colours

    def counting_read(window):
        reads.append(sublime._now[0])
        return real_read(window)
    V.reader_colours = counting_read

    def counting_put():
        if t.own("color_scheme") != fight_value:
            puts.append(sublime._now[0])
    t.settings().add_on_change("counter", counting_put)

    def fighter():
        if t.own("color_scheme") != fight_value:
            sublime.set_timeout(lambda: t.settings().set("color_scheme",
                                                         fight_value), delay)
    start = sublime._now[0]
    t.settings().add_on_change("fighter", fighter)
    t.settings().set("color_scheme", fight_value)
    err = None
    try:
        tick(until_ms)
    except RuntimeError as e:
        err = str(e)
    t.settings().clear_on_change("fighter")
    t.settings().clear_on_change("counter")
    V.reader_colours = real_read
    del sublime._pending[:], sublime._delayed[:]
    secs = until_ms // 1000
    per_s = [sum(1 for x in puts if s * 1000 <= x - start < (s + 1) * 1000)
             for s in range(secs)]
    rd_s = [sum(1 for x in reads if s * 1000 <= x - start < (s + 1) * 1000)
            for s in range(secs)]
    return err, per_s, rd_s


def p40(kind):
    W, t, v = setup()
    value = resource(SIXTEEN) if kind == "pages" else "Raw.sublime-color-scheme"
    del PUSHED[:]
    err, per_s, rd_s = fight(t, value, 0, 5000)
    check("P40%s a plugin re-setting %s from a 0 ms timer in its on_change, 5 s: "
          "no loop, at most two put-backs a second, no re-render"
          % ("p" if kind == "pages" else "r",
             "one of our files" if kind == "pages" else "a raw name"),
          err is None and max(per_s) <= 2 and max(rd_s) <= 6 and not PUSHED,
          "error=%r put-backs per s=%r readings per s=%r pushes=%d"
          % (err, per_s, rd_s, len(PUSHED)))


checking("P40p")(lambda: p40("pages"))
checking("P40r")(lambda: p40("raw"))


def p40d(delay):
    W, t, v = setup()
    del PUSHED[:]
    err, per_s, rd_s = fight(t, resource(SIXTEEN), delay, 6000)
    check("P40d record: a fighter re-setting one of our files %d ms after each "
          "change, 6 s: no loop, at most two put-backs a second" % delay,
          err is None and max(per_s) <= 2 and not PUSHED,
          "error=%r put-backs per s=%r readings per s=%r" % (err, per_s, rd_s))


checking("P40d-100")(lambda: p40d(100))
checking("P40d-600")(lambda: p40d(600))
checking("P40d-1500")(lambda: p40d(1500))


def fighters(two_windows):
    W, t, v = setup()
    W2 = FakeWindow() if two_windows else W
    t2, v2 = open_tab(W2); quiet()
    fights = {t.id(): resource(SIXTEEN), t2.id(): resource(BREAKERS)}
    puts = {t.id(): [], t2.id(): []}

    def arm(tab):
        def counter():
            if tab.own("color_scheme") != fights[tab.id()]:
                puts[tab.id()].append(sublime._now[0])

        def fighter():
            if tab.own("color_scheme") != fights[tab.id()]:
                sublime.set_timeout(lambda: tab.settings().set(
                    "color_scheme", fights[tab.id()]), 0)
        tab.settings().add_on_change("counter", counter)
        tab.settings().add_on_change("fighter", fighter)
    for tab in (t, t2):
        arm(tab)
    start = sublime._now[0]
    t.settings().set("color_scheme", fights[t.id()])
    t2.settings().set("color_scheme", fights[t2.id()])
    err = None
    try:
        tick(5000)
    except RuntimeError as e:
        err = str(e)
    for tab in (t, t2):
        tab.settings().clear_on_change("fighter")
        tab.settings().clear_on_change("counter")
    del sublime._pending[:], sublime._delayed[:]
    per = {tid: [sum(1 for x in xs if s * 1000 <= x - start < (s + 1) * 1000)
                 for s in range(5)] for tid, xs in puts.items()}
    check("Q1%d two deferred fighters on two tabs in %s: no loop, at most two "
          "put-backs a second per tab"
          % (1 if two_windows else 0, "two windows" if two_windows else "one window"),
          err is None and all(max(x) <= 2 for x in per.values()),
          "error=%r put-backs per s per tab=%r" % (err, per))


checking("Q10")(lambda: fighters(False))
checking("Q11")(lambda: fighters(True))


@checking("P41a")
def p41a():
    W, t, v = setup()
    p = Picker(W, [t])
    p.highlight(BREAKERS); tick(250 + 1500)
    p.esc(); at_once()
    p2 = Picker(W, [t])
    p2.highlight(SIXTEEN); tick(1300)                # committed at ~1250
    del PUSHED[:]
    p2.esc()
    tr = trace([t], 3000)
    check("P41a a second Esc after a rest, 1.3 s after the first: scheme and "
          "paper back at once (the limit does not bite a picker)",
          any(row[0] <= 10 and row[1] == ("P(Mariana)", "Mariana") for row in tr)
          and len(PUSHED) <= 1 and wears_prefs(t),
          "pushes=%d trace=%r" % (len(PUSHED), tr))


@checking("P41b")
def p41b():
    W, t, v = setup()
    t.settings().set("color_scheme", resource(SIXTEEN)); at_once()
    first = wears_prefs(t)
    tick(1100)
    t.settings().set("color_scheme", resource(BREAKERS)); at_once()
    at_0 = wears_prefs(t)
    tick(1100)
    check("P41b one of our files set on a tab 1100 ms after a 0 ms reading "
          "there: put back at once (outside the limit)", first and at_0 and wears_prefs(t),
          "first=%s at 0 ms=%s" % (first, at_0))


def p41c(after_ms):
    W, t, v = setup()
    t.settings().set("color_scheme", resource(SIXTEEN)); at_once()
    first = wears_prefs(t)
    tick(after_ms)
    t.settings().set("color_scheme", resource(BREAKERS)); at_once()  # inside the limit
    at_0 = wears_prefs(t)
    land = landed_within(lambda: wears_prefs(t), 1500)
    quiet()
    check("P41c a second file of ours %d ms after a 0 ms reading on the same "
          "tab: not at 0 ms, put back within SCHEME_SETTLE_MS + 10 ms, worn at "
          "quiet with no activation" % after_ms,
          first and not at_0 and land is not None and land <= 1010 and wears_prefs(t),
          "first=%s at 0 ms=%s landed at +%r" % (first, at_0, land))


checking("P41c-500")(lambda: p41c(500))
checking("P41c-900")(lambda: p41c(900))


@checking("P41d")
def p41d():
    W, t, v = setup()
    W2 = FakeWindow()
    t2, v2 = open_tab(W2); quiet()
    t.settings().set("color_scheme", resource(SIXTEEN)); at_once()
    first = wears_prefs(t)
    tick(500)
    t2.settings().set("color_scheme", resource(BREAKERS)); at_once()
    at_0 = wears_prefs(t2)
    quiet()
    check("P41d the limit is per tab: tab 2 (another window), 500 ms after tab "
          "1's 0 ms reading: put back at once", first and at_0,
          "tab 1 at 0 ms=%s tab 2 at 0 ms=%s" % (first, at_0))


@checking("P41e")
def p41e():
    W, t, v = setup()
    t2, v2 = open_tab(W); quiet()
    t.settings().set("color_scheme", resource(SIXTEEN)); at_once()
    first = wears_prefs(t)
    tick(500)
    t2.settings().set("color_scheme", resource(BREAKERS)); at_once()
    at_0 = wears_prefs(t2)
    quiet()
    check("P41e the limit per tab inside one window: tab 2, 500 ms after tab "
          "1's reading: put back at once", first and at_0,
          "tab 1 at 0 ms=%s tab 2 at 0 ms=%s" % (first, at_0))


@checking("P41f")
def p41f():
    W, t, v = setup()
    t2, v2 = open_tab(W); quiet()
    t.settings().set("color_scheme", resource(SIXTEEN)); at_once()    # tab 1 at 0
    tick(500)
    t2.settings().set("color_scheme", resource(SIXTEEN)); at_once()   # tab 2 at 500
    ok2 = wears_prefs(t2)
    tick(600)                                       # 1100: tab 1's limit is over
    t2.settings().set("color_scheme", resource(BREAKERS)); at_once()  # in tab 2's
    at_0 = wears_prefs(t2)
    land = landed_within(lambda: wears_prefs(t2), 1500)
    quiet()
    check("P41f each tab's limit is its own: tab 2's second value 600 ms after "
          "its reading (1100 ms after tab 1's) takes the timer",
          ok2 and not at_0 and land is not None and land <= 1010,
          "tab 2 first=%s second at 0 ms=%s landed at +%r" % (ok2, at_0, land))


@checking("P42")
def p42():
    PREFS.put(color_scheme="auto", light_color_scheme=BREAKERS,
              dark_color_scheme=MARIANA)
    W, t, v = setup()
    prefs_set("color_scheme", "auto"); quiet()
    worn_auto = t.own("color_scheme") == "auto"
    before = paper(v)
    prefs_set("light_color_scheme", SIXTEEN); at_once()      # a candidate pending
    OS[0] = "dark"                                           # the OS turns dark
    listener.on_activated_async(t); at_once()                # an activation
    then = paper(v)
    quiet()
    check("P42 an auto tab on its record, a candidate pending, the OS turns "
          "dark, an activation: the dark paper at once (the gate's first arm)",
          worn_auto and before == "Breaker" and then == "Mariana",
          "auto=%s before=%s at the activation=%s" % (worn_auto, before, then))


@checking("K5b")
def k5b():
    W, t, v = setup()
    p = Picker(W, [t])
    p.highlight(BREAKERS); tick(250 + 1500)
    p.highlight(SIXTEEN); tick(100)
    p.enter(); at_once()
    del F.ARMS[:]
    enter_at = sublime._now[0]
    for i in range(4):
        t.settings().set("pdf_pane_page", i + 1); tick(200)
    arms = watcher_arms()
    landed = None
    while sublime._now[0] - enter_at < 3000 and landed is None:
        if wears_prefs(t):
            landed = sublime._now[0] - enter_at
        tick(10)
    quiet()
    check("K5b page turns in the second after a 0 ms reading that left one of "
          "our files: no watcher arm, the pick lands a timer after Enter",
          not arms and landed is not None and landed <= 1010,
          "watcher arms=%d pick worn at +%r ms" % (arms, landed))


@checking("K8")
def k8():
    PREFS.put(color_scheme="auto")
    W, t, v = setup()
    prefs_set("color_scheme", "auto"); quiet()
    real_get = t._s.get
    t._s.get = lambda k, d=None: ("Masked.sublime-color-scheme"
                                  if k == "color_scheme" else real_get(k, d))
    t.settings().set("pdf_pane_page", 1); quiet()    # the mask is found
    marker = V._scheme_foreign.get(t.id())
    del F.ARMS[:]
    t.settings().set("pdf_pane_page", 2); quiet()    # an unrelated change
    arms = list(F.ARMS)
    t._s.get = real_get
    check("K8 after a masked write, an unrelated settings change on the tab "
          "arms nothing", arms == [], "arms=%r marker=%r" % (arms, marker))


@checking("K9")
def k9():
    W, t, v = setup()
    real = V.reader_colours
    t0 = sublime._now[0]
    V.reader_colours = lambda window: None if sublime._now[0] == t0 \
        else real(window)                           # unreadable for this turn
    try:
        t.settings().set("color_scheme", resource(SIXTEEN))
        at_once()
        at_0 = name_of(t.own("color_scheme"))
        tick(1500)
        ok = wears_prefs(t)
    finally:
        V.reader_colours = real
    quiet()
    check("K9 no reading can be taken in the 0 ms turn: the foreign file of "
          "ours is put back a timer later", ok,
          "at 0 ms=%s after 1.5 s=%s" % (at_0, name_of(t.own("color_scheme"))))


# ======================================================================
# v3.6.1: the limit's path pinned; when PdfPane gives up on a file, the
# pages follow the tab
# ======================================================================

def p43_blocked(earlier_rest):
    W, t, v = setup()
    blocked = on_disk(BLOCKED)
    os.makedirs(blocked)                    # a directory where the file goes
    try:
        p = Picker(W, [t])
        if earlier_rest:
            p.highlight(BREAKERS); tick(250 + 1500)          # Breakers committed
        p.highlight(BLOCKED); tick(250 + 1500)               # its file cannot be written
        with contextlib.redirect_stdout(io.StringIO()):
            p.enter()
            tick(1500)
            q_paper, q_tab = paper(v), tab_paper(t)
            tick(4500)
            listener.on_activated_async(t); tick(100)
            a_paper, a_tab = paper(v), tab_paper(t)
            quiet()
    finally:
        os.rmdir(blocked)
    check("P43%s %san entry whose file cannot be written rested, Enter: 1.5 s "
          "later and after an activation the pages wear the paper of the tab's "
          "own scheme" % ("a" if earlier_rest else "b",
                          "Breakers committed, then " if earlier_rest else ""),
          q_paper == q_tab and a_paper == a_tab,
          "1.5 s: paper=%s tab=%s; after an activation: paper=%s tab=%s"
          % (q_paper, q_tab, a_paper, a_tab))


checking("P43a")(lambda: p43_blocked(True))
checking("P43b")(lambda: p43_blocked(False))


@checking("P43c")
def p43c():
    W, t, v = setup()
    SWITCH["LIST_MS"] = 7000                 # after setup: its own files are listed
    p = Picker(W, [t])
    p.highlight(BREAKERS); tick(250 + 1500)          # Breakers committed
    p.highlight(HOVERED[21]); tick(1300)             # a NEW entry rested, listed late
    with contextlib.redirect_stdout(io.StringIO()):
        p.enter()
        tick(5500)                                   # past the poll's 5 s
        q_paper, q_tab = paper(v), tab_paper(t)
        tick(2000)                                   # listed at 7 s
        listener.on_activated_async(t); tick(100)
        a_paper, a_tab = paper(v), tab_paper(t)
        quiet()
    check("P43c LIST_MS=7000: Breakers committed, a NEW entry rested, Enter: once "
          "the poll gives up the pages wear the tab's scheme's paper; after the "
          "listing an activation puts the pick on",
          q_paper == q_tab and a_paper == a_tab and wears_prefs(t),
          "5.5 s: paper=%s tab=%s; then: paper=%s tab=%s pick worn=%s"
          % (q_paper, q_tab, a_paper, a_tab, wears_prefs(t)))


@checking("P44")
def p44():
    PREFS.put(color_scheme="auto", light_color_scheme=BREAKERS,
              dark_color_scheme=MARIANA)
    W, t, v = setup()
    prefs_set("color_scheme", "auto"); quiet()
    before = paper(v)
    prefs_set("dark_color_scheme", SIXTEEN); at_once()   # a candidate pending
    t.settings().set("light_color_scheme", resource(NEVER))
    listener.on_activated_async(t); at_once()            # an activation in that second
    then = paper(v)
    quiet()
    check("P44 an auto tab whose light key alone is foreign, a candidate pending, "
          "an activation: the pages keep their paper (every recorded key is "
          "compared)", before == "Breaker" and then == "Breaker",
          "before=%s at the activation=%s" % (before, then))


@checking("P45")
def p45():
    W, t, v = setup()
    real = V.reader_colours
    t0 = sublime._now[0]
    try:
        V.reader_colours = lambda window: None if sublime._now[0] == t0 \
            else real(window)
        t.settings().set("color_scheme", resource(SIXTEEN))  # another pair's file
        v.restyle()                                          # an activation, same turn
        then = paper(v)
    finally:
        V.reader_colours = real
    quiet()
    check("P45 no reading can be taken at the gate: the pages keep their paper",
          then == "Mariana", "paper then=%s end=%s" % (then, paper(v)))


@checking("RV1")
def rv1():
    """While a new file's listing is merely pending (up to the poll's 5 s)
    the gate keeps the paper; only the give-up lets the pages follow the
    tab (v3.6.1 sec. 2; review 1, F1)."""
    W, t, v = setup()
    SWITCH["LIST_MS"] = 7000                 # after setup: its own files are listed
    p = Picker(W, [t])
    p.highlight(BREAKERS); tick(250 + 1500)          # Breakers committed
    p.highlight(HOVERED[21]); tick(1300)             # a NEW entry committed, listing pending
    seen = []
    with contextlib.redirect_stdout(io.StringIO()):
        p.enter()
        for _ in range(4):
            tick(1000); seen.append((paper(v), tab_paper(t)))
        tick(1500)
        given = (paper(v), tab_paper(t))
        quiet()
    check("RV1 a listing still pending after Enter (1-4 s): the pages keep the "
          "rested paper; after the give-up they follow the tab",
          all(pp == "Breaker" for pp, _ in seen) and given[0] == given[1],
          "pending=%s given up=%s" % (seen, given))


@checking("RV5")
def rv5():
    """The give-up arm needs the window's reading SETTLED: an unwritable entry
    committed earlier, Breakers committed, the unwritable entry previewed
    again and Enter at once: until it settles the pages keep Breakers' paper
    (v3.6.1 sec. 2; review 1, F1)."""
    W, t, v = setup()
    blocked = on_disk(BLOCKED)
    os.makedirs(blocked)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            p = Picker(W, [t])
            p.highlight(BLOCKED); tick(250 + 1500)       # committed; its file cannot be written
            p.highlight(BREAKERS); tick(250 + 1500)      # Breakers committed
            p.highlight(BLOCKED); tick(300)              # previewed again, not committed
            p.enter(); tick(100)
            early = (paper(v), tab_paper(t))
            tick(2000)
            late = (paper(v), tab_paper(t))
            quiet()
    finally:
        os.rmdir(blocked)
    check("RV5 an unsettled reading whose file was given up earlier: the pages "
          "keep their paper until it settles, then follow the tab",
          early[0] == "Breaker" and late[0] == late[1],
          "early=%s late=%s" % (early, late))


@checking("RV6")
def rv6():
    """Record of a named residue (review 1, F2): Preferences on a scheme whose
    file cannot be written, then a plugin or console sets a raw scheme on the
    PDF tab. The tab wears the raw scheme around the old paper for as long as
    the file stays unwritable: the gate refuses the raw value's paper, and no
    reading settles that would put a file of ours back."""
    W, t, v = setup()
    blocked = on_disk(BLOCKED)
    os.makedirs(blocked)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            prefs_set("color_scheme", BLOCKED); quiet()
            before = (paper(v), tab_paper(t))
            t.settings().set("color_scheme", SIXTEEN); quiet()
            listener.on_activated_async(t); quiet(); tick(10000)
            after = (paper(v), tab_paper(t), name_of(t.own("color_scheme")))
    finally:
        os.rmdir(blocked)
    check("RV6 record (a residue, contrived): an unwritable reading, then a raw "
          "scheme set on the tab: the raw scheme around the old paper, 10 s and "
          "an activation later",
          before == ("Mariana", "Mariana")
          and after == ("Mariana", "Sixteen", SIXTEEN),
          "before=%s after=%s" % (before, after))


@checking("RV7")
def rv7():
    """The give-up arm on an "auto" tab needs BOTH light and dark to be
    PdfPane's files: OS dark, the light scheme's file unwritable (given up),
    then a plugin sets a raw scheme on the tab's dark key: no paper from it
    (v3.6.1 sec. 2, _wears_own_files; review 1, F1)."""
    PREFS.put(color_scheme="auto", light_color_scheme=BREAKERS,
              dark_color_scheme=MARIANA)
    OS[0] = "dark"
    W, t, v = setup()
    prefs_set("color_scheme", "auto"); quiet()
    blocked = on_disk(BLOCKED)
    os.makedirs(blocked)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            prefs_set("light_color_scheme", BLOCKED); quiet()
            before = paper(v)
            t.settings().set("dark_color_scheme", SIXTEEN); quiet()
            listener.on_activated_async(t); quiet()
            after = (paper(v), tab_paper(t))
    finally:
        os.rmdir(blocked)
    check("RV7 an auto tab, one key a foreign raw scheme, PdfPane gave up on the "
          "other: the pages take no paper from the raw key",
          after == ("Mariana", "Sixteen"), "before=%s after=%s" % (before, after))


# ======================================================================
# a module reload last: it re-binds every function V holds
# ======================================================================
CHECKS.append(CHECKS.pop([name for name, _ in CHECKS].index("P5")))

MODELS = {"plain": (False, False), "M17": (True, False),
          "FIRES": (False, True), "M17_FIRES": (True, True)}


def main():
    wanted = [m for m in os.environ.get("SCHEME_MODELS",
                                        "plain,M17,FIRES,M17_FIRES").split(",") if m]
    only = os.environ.get("ONLY", "")
    for model in wanted:
        F.MODEL.update(M17=MODELS[model][0], FIRES=MODELS[model][1])
        F.LABEL_PREFIX[0] = "[%s] " % model
        for name, fn in CHECKS:
            if only and not name.startswith(only):
                continue
            guarded(name, fn)
    F.LABEL_PREFIX[0] = ""
    builtins.open = _open
    print("")
    print("%d FAILED" % len(FAIL) if FAIL else "all passed")
    sys.exit(1 if FAIL else 0)


main()
