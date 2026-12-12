"""The page appearance (hue design rev4): one setting, `page_appearance`,
its five values on a light and a dark scheme, the selector and the
key-binding command (no memory).

Driven through the real Viewer, the real scheme code, the real commands and
the real listener (core/pdfpane.py's AppearanceInputHandler,
PdfPaneSelectAppearanceCommand, PdfPanePageAppearanceCommand,
PdfPaneListener.on_activated), with Sublime faked by scheme_fixture.py.
Writes are counted by the fake's sublime.SAVED; the bar is one slot, so a
row about it checks its LAST line. Nothing outside the harness's own
folders is read or written.

Arms:
  V  the five values x Breakers / Mariana: what a tab draws (appearance,
     tint, the placeholder), and a backend that can neither tint nor invert
  S  the selector: its five rows; a preview at once (no timer, his rule);
     Escape puts the choice back and writes nothing; Enter writes once
  K  the key-binding command: a value; a cycle; no argument original <->
     scheme; bad arguments say so; nothing remembered
  B  the bar's one line: "auto" judged on a PDF tab in sight
  P  a list closed without cancel(); a view's activation through the real
     listener ends a preview; a choice redraws the tabs in sight only, the
     rest at their activation, also with the settings callback run inside
     the set; a retired generation
  F  a User file that does not parse, one with a BOM, one not UTF-8; the
     save's outcome on the bar's last line; the auto-open offer's line
  O  the old keys (one console line naming the five values), an unknown
     value
  A  "auto" follows a scheme switch (the rows of the retired
     invert_auto_probe.py), and an OS switch under color_scheme "auto",
     which only an activation sees

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 appearance_probe.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from scheme_fixture import *            # noqa: F401,F403 -- the fake Sublime

import contextlib
import io

import PdfPane.core.host as H

PS = sublime.load_settings("PdfPane.sublime-settings")
PAPER_WHITE = V.PAPER
BAR = []
sublime.status_message = BAR.append


def printed(fn):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        fn()
    return out.getvalue()


def start_arm(value=None, scheme=MARIANA):
    """The setting `value` (None: unset), the scheme, one tab in sight."""
    for key in ("page_appearance", "invert", "invert_style"):
        PS.erase(key)
    if value is not None:
        PS.set("page_appearance", value)
    V._previewed[0] = None
    V._seen_choice[0] = None
    for viewer in list(V.VIEWERS.values()):
        V.VIEWERS.pop(viewer.view.id(), None)
    prefs_set("color_scheme", scheme)
    tick(3000)
    window = FakeWindow()
    tab, viewer = open_tab(window)
    tick(3000)
    viewer.restyle(); tick(3000)
    V.appearance_settings_changed()     # what plugin_loaded does
    del PUSHED[:], STRETCHED[:], BAR[:]
    del sublime.SAVED[:]
    return tab, viewer


def pair(name, readable=False):
    bg, fg = (int(c[1:], 16) for c in NAMED[name])
    return (fg, bg) + (("readable",) if readable else ())   # _tint_colours


def placeholder_rgb(viewer):
    return {V.solid_png(PAPER_WHITE): "white",
            V.solid_png((0, 0, 0)): "black"}.get(viewer.placeholder, "scheme")


def redraws():
    return [p[0] for p in PUSHED].count("invalidate")


def cache_files():
    folder = os.path.join(sublime.cache_path(), "PdfPane")
    return sorted(os.listdir(folder)) if os.path.isdir(folder) else []


# --------------------------------------------------------------- V: values

EXPECT = {  # value -> scheme -> (appearance, tint, placeholder)
    "original": {BREAKERS: ("original", None, "white"),
                 MARIANA: ("original", None, "white")},
    "scheme": {BREAKERS: ("scheme", pair(BREAKERS), "scheme"),
               MARIANA: ("scheme", pair(MARIANA), "scheme")},
    "readable": {BREAKERS: ("readable", pair(BREAKERS, True), "scheme"),
                 MARIANA: ("readable", pair(MARIANA, True), "scheme")},
    "invert": {BREAKERS: ("invert", None, "black"),
               MARIANA: ("invert", None, "black")},
    "auto": {BREAKERS: ("original", None, "white"),
             MARIANA: ("readable", pair(MARIANA, True), "scheme")},
}


def value_arm(value, scheme):
    def run():
        tab, viewer = start_arm(value, scheme)
        got = (viewer.appearance, viewer.tint, placeholder_rgb(viewer))
        check("draws %s" % (EXPECT[value][scheme],), got == EXPECT[value][scheme],
              repr(got))
        check("render arguments match", viewer.invert == (got[0] == "invert"),
              "invert %s" % viewer.invert)
    LABEL_PREFIX[0] = "[V %s on %s] " % (value, scheme.split(".")[0])
    guarded("value", run)


for value in V.APPEARANCES:
    for scheme in (BREAKERS, MARIANA):
        value_arm(value, scheme)


class Drawing:
    name = "poppler"
    supports_invert = supports_tint = False
    supports_links = supports_stext = False
    speed_factor = 1.0


def poppler_arm(value):
    def run():
        tab, viewer = start_arm(None, MARIANA)
        viewer.backend = Drawing()
        PS.set("page_appearance", value)
        V.restyle_all(); tick(3000)
        check("draws the original", (viewer.appearance, viewer.tint) ==
              ("original", None), repr((viewer.appearance, viewer.tint)))
        check("and says why", viewer.appearance_why is not None,
              repr(viewer.appearance_why))
    LABEL_PREFIX[0] = "[V %s, a backend that only draws] " % value
    guarded("poppler", run)


for value in ("scheme", "readable", "invert", "auto"):
    poppler_arm(value)


# ------------------------------------------------------------- S: selector

def handler_rows():
    handler = P.AppearanceInputHandler()
    items, selected = handler.list_items()
    return handler, items, selected


def selector_rows():
    tab, viewer = start_arm("readable", MARIANA)
    handler, items, selected = handler_rows()
    check("five rows, in order", [i.value for i in items] == list(V.APPEARANCES),
          repr([i.value for i in items]))
    check("the current one pre-selected", items[selected].value == "readable",
          repr(selected))
    check("and marked Current, only it",
          [i.value for i in items if i.kind == P._CURRENT_KIND] == ["readable"])


LABEL_PREFIX[0] = "[S rows] "
guarded("rows", selector_rows)


def selector_escape():
    tab, viewer = start_arm("original", MARIANA)
    handler, items, selected = handler_rows()
    handler.preview("original")         # Sublime: the pre-selected row
    tick(300)
    check("the opening preview redraws nothing", redraws() == 0, repr(PUSHED))
    handler.preview("readable")
    check("the preview shows at once, with no timer",
          viewer.appearance == "readable" and not sublime._delayed,
          repr(sublime._delayed))
    tick(300)
    check("the preview shows on the tab", (viewer.appearance, viewer.tint) ==
          ("readable", pair(MARIANA, True)), repr((viewer.appearance, viewer.tint)))
    check("by one redraw", redraws() == 1, repr(PUSHED))
    check("the setting is untouched", PS.get("page_appearance") == "original")
    check("and nothing is written", sublime.SAVED == [], repr(sublime.SAVED))
    handler.cancel()
    tick(500)
    check("Escape puts the choice back", (viewer.appearance, viewer.tint) ==
          ("original", None), repr((viewer.appearance, viewer.tint)))
    check("by one more redraw", redraws() == 2, repr(PUSHED))
    check("and writes nothing", sublime.SAVED == [], repr(sublime.SAVED))


LABEL_PREFIX[0] = "[S preview + Escape] "
guarded("escape", selector_escape)


def selector_quick_escape():
    tab, viewer = start_arm("original", MARIANA)
    handler, items, selected = handler_rows()
    handler.preview("invert")
    handler.cancel()
    tick(1000)
    check("Escape right after a highlight puts the choice back",
          viewer.appearance == "original" and redraws() == 2,
          repr((viewer.appearance, PUSHED)))


LABEL_PREFIX[0] = "[S Escape right after a highlight] "
guarded("quick escape", selector_quick_escape)


def selector_enter():
    tab, viewer = start_arm("original", BREAKERS)
    handler, items, selected = handler_rows()
    handler.preview("scheme")
    tick(300)
    before = redraws()
    handler.confirm("scheme")
    P.PdfPaneSelectAppearanceCommand(tab.window()).run(appearance="scheme")
    tick(1000)
    check("Enter keeps the previewed value", (viewer.appearance, viewer.tint) ==
          ("scheme", pair(BREAKERS)), repr((viewer.appearance, viewer.tint)))
    check("the setting holds it", PS.get("page_appearance") == "scheme")
    check("written once", sublime.SAVED == ["PdfPane.sublime-settings"],
          repr(sublime.SAVED))
    check("no second redraw", redraws() == before, repr(PUSHED))
    check("the preview is over", V._previewed[0] is None)
    check("and the bar says it, last",
          BAR[-1:] == ["PdfPane: page appearance: Scheme"], repr(BAR))


LABEL_PREFIX[0] = "[S preview + Enter] "
guarded("enter", selector_enter)


def selector_enter_without_rest():
    tab, viewer = start_arm("original", MARIANA)
    handler, items, selected = handler_rows()
    handler.preview("scheme")
    handler.preview("invert")               # Down, Down
    handler.confirm("invert")
    P.PdfPaneSelectAppearanceCommand(tab.window()).run(appearance="invert")
    tick(1000)
    check("Enter right after two highlights draws each once, the last kept",
          viewer.appearance == "invert" and redraws() == 2, repr(PUSHED))


LABEL_PREFIX[0] = "[S Enter right after highlights] "
guarded("enter quick", selector_enter_without_rest)


# ------------------------------------------- K: the key-binding command

def key(tab, **args):
    P.PdfPanePageAppearanceCommand(tab.window()).run(**args)
    tick(1000)


def key_no_argument():
    tab, viewer = start_arm("original", BREAKERS)
    key(tab)
    check("original -> scheme", (PS.get("page_appearance"), viewer.appearance)
          == ("scheme", "scheme"), repr(PS.get("page_appearance")))
    check("written", sublime.SAVED == ["PdfPane.sublime-settings"],
          repr(sublime.SAVED))
    key(tab)
    check("scheme -> original", PS.get("page_appearance") == "original"
          and viewer.appearance == "original")
    PS.set("page_appearance", "invert"); V.appearance_settings_changed()
    V.restyle_all(); tick(500)
    key(tab)
    check("any other value -> original", PS.get("page_appearance") == "original")
    check("nothing remembered: no cache file, no 'last'",
          cache_files() == [] and not hasattr(V, "last_appearance"),
          repr(cache_files()))


LABEL_PREFIX[0] = "[K no argument] "
guarded("key none", key_no_argument)


def key_cycle():
    tab, viewer = start_arm("original", MARIANA)
    seen = []
    for _ in range(4):
        key(tab, cycle=["original", "readable", "invert"])
        seen.append(PS.get("page_appearance"))
    check("steps through the listed values and round",
          seen == ["readable", "invert", "original", "readable"], repr(seen))
    PS.set("page_appearance", "scheme"); V.appearance_settings_changed()
    key(tab, cycle=["readable", "invert"])
    check("a setting not in the cycle goes to its first",
          PS.get("page_appearance") == "readable")


LABEL_PREFIX[0] = "[K a cycle] "
guarded("key cycle", key_cycle)


def key_value():
    tab, viewer = start_arm("original", MARIANA)
    key(tab, appearance="readable")
    check("{appearance: readable} sets it", viewer.appearance == "readable"
          and PS.get("page_appearance") == "readable")
    check("the selector's input() asks nothing when the argument is given",
          P.PdfPaneSelectAppearanceCommand(None).input({"appearance": "x"}) is None)


LABEL_PREFIX[0] = "[K a value] "
guarded("key value", key_value)


def key_bad_arguments():
    tab, viewer = start_arm("original", MARIANA)
    key(tab, appearance="Invert")
    check("a bad value changes nothing", viewer.appearance == "original"
          and PS.get("page_appearance") == "original" and not sublime.SAVED)
    check("and says why, last", BAR[-1:] == [
        "PdfPane: page appearance 'Invert' is not one of original, scheme, "
        "readable, invert, auto"], repr(BAR))
    for bad in ([], ["dark"], "invert"):
        del BAR[:]
        key(tab, cycle=bad)
        check("a bad cycle %r changes nothing and says why" % (bad,),
              PS.get("page_appearance") == "original" and not sublime.SAVED
              and BAR[-1:] == ["PdfPane: a cycle is a list of original, "
                               "scheme, readable, invert, auto"], repr(BAR))


LABEL_PREFIX[0] = "[K bad arguments] "
guarded("key bad", key_bad_arguments)


# ------------------------------------------------------------- B: the bar

def bar_auto():
    tab, viewer = start_arm("original", BREAKERS)
    key(tab, appearance="auto")
    check("auto judged on the PDF tab in sight",
          BAR[-1:] == ["PdfPane: page appearance: Auto (Original here)"], repr(BAR))
    tab.shown = False                   # no PDF tab in sight in its window
    key(tab, appearance="original")
    key(tab, appearance="auto")
    check("with none in sight, on the window's scheme, never '(Auto here)'",
          BAR[-1:] == ["PdfPane: page appearance: Auto (Original here)"], repr(BAR))
    tab.shown = True
    tab2, viewer2 = start_arm("original", MARIANA)
    key(tab2, appearance="auto")
    check("on a dark scheme, readable",
          BAR[-1:] == ["PdfPane: page appearance: Auto (Readable here)"], repr(BAR))


LABEL_PREFIX[0] = "[B auto on the bar] "
guarded("bar auto", bar_auto)


# ------------------------------------------- P: previews and their ends

class Widget:
    """The command palette's input view, as on_activated sees it."""
    def element(self): return "command_palette:input"


def closed_without_cancel():
    tab, viewer = start_arm("original", MARIANA)
    handler, items, selected = handler_rows()
    handler.preview("invert")
    tick(300)
    PS.set("page_appearance", "scheme")         # his hand edit
    V.appearance_settings_changed(); V.restyle_all(); tick(1000)
    check("the hand edit ends the preview", viewer.appearance == "scheme"
          and V._previewed[0] is None, repr((viewer.appearance, V._previewed)))


LABEL_PREFIX[0] = "[P a list closed without cancel] "
guarded("no cancel", closed_without_cancel)


def activation_through_the_listener():
    """Measured (hue rev3, L1): a click into the view, another window taking
    the focus and the list's window closing call no cancel(). The real
    listener's on_activated ends the preview, before anything else it runs
    (rev4, UI A7)."""
    tab, viewer = start_arm("original", MARIANA)
    handler, items, selected = handler_rows()
    handler.preview("invert"); tick(300)
    listener = P.PdfPaneListener()
    V.focus_left_the_list(Widget())
    check("the list's own input taking the focus keeps the preview",
          viewer.appearance == "invert")
    try:
        listener.on_activated(tab)
    except Exception as e:                      # the rest of the hook's fakes
        print("   (on_activated raised after its first call: %r)" % e)
    tick(500)
    check("a view's activation through on_activated ends it",
          viewer.appearance == "original" and V._previewed[0] is None,
          repr(viewer.appearance))
    check("nothing written", not sublime.SAVED, repr(sublime.SAVED))


LABEL_PREFIX[0] = "[P activation ends a preview] "
guarded("listener", activation_through_the_listener)


def enter_then_activation():
    """Measured (rev4, L10): Enter runs validate, confirm, then Sublime
    activates the view, then run. The activation must not end the preview
    that is about to be chosen: one redraw, not three."""
    tab, viewer = start_arm("original", MARIANA)
    handler, items, selected = handler_rows()
    handler.preview("invert"); tick(300)
    handler.confirm("invert")
    V.focus_left_the_list(tab)                  # the activation in between
    P.PdfPaneSelectAppearanceCommand(tab.window()).run(appearance="invert")
    tick(1000)
    check("the chosen look drawn by the preview's one redraw",
          viewer.appearance == "invert" and redraws() == 1, repr(PUSHED))


LABEL_PREFIX[0] = "[P Enter, then the activation] "
guarded("enter activation", enter_then_activation)


def only_tabs_in_sight():
    tab, viewer = start_arm("original", MARIANA)
    hidden_tab, hidden = open_tab(FakeWindow())
    hidden_tab.shown = False
    tick(3000); hidden.restyle(); tick(1000)
    del PUSHED[:], STRETCHED[:]
    handler, items, selected = handler_rows()
    handler.preview("scheme")
    tick(300)
    check("the tab in sight takes the preview", viewer.appearance == "scheme")
    check("keeping its pages up (stretch)", STRETCHED == [True], repr(STRETCHED))
    check("the tab out of sight is not redrawn",
          hidden.appearance == "original"
          and ("invalidate", hidden_tab.id()) not in PUSHED, repr(PUSHED))
    handler.cancel(); tick(500)
    check("Escape puts it back", viewer.appearance == "original")
    del PUSHED[:]
    P.PdfPaneSelectAppearanceCommand(tab.window()).run(appearance="invert")
    tick(500)
    check("a choice redraws the tab in sight", viewer.appearance == "invert")
    check("and not the tab out of sight (rev4, UI A6)",
          hidden.appearance == "original"
          and ("invalidate", hidden_tab.id()) not in PUSHED, repr(PUSHED))
    hidden.restyle(); tick(300)                 # what its activation runs
    check("which takes it at its activation", hidden.appearance == "invert")


LABEL_PREFIX[0] = "[P tabs in sight] "
guarded("in sight", only_tabs_in_sight)


def the_settings_callback_too():
    """Sublime runs a settings object's add_on_change callbacks inside the
    set (measured for Preferences and a tab's settings, PLAN.md "the
    callback fires inside the `set` call"; the fake's add_on_change is a
    no-op). So a choice also runs PdfPane's own callback, _settings_changed,
    and that must not redraw the tab out of sight either (UI A6): the
    callback's restyle is the tabs in sight too."""
    tab, viewer = start_arm("original", MARIANA)
    hidden_tab, hidden = open_tab(FakeWindow())
    hidden_tab.shown = False
    tick(3000); hidden.restyle(); tick(1000)
    del PUSHED[:], STRETCHED[:]
    discover = V.discover_backend
    real_set = PS.set

    def set_inside(name, value):            # the callback inside the set
        real_set(name, value)
        P._settings_changed()
    PS.set = set_inside
    V.discover_backend = lambda force=False: None   # no tool search here
    try:
        key(tab, appearance="scheme")
        handler, items, selected = handler_rows()
        handler.preview("invert"); tick(300)
        handler.confirm("invert")
        P.PdfPaneSelectAppearanceCommand(tab.window()).run(appearance="invert")
        tick(1000)
    finally:
        del PS.set
        V.discover_backend = discover
    check("the key and the selector, each with its callback, redraw the tab "
          "in sight", viewer.appearance == "invert", repr(viewer.appearance))
    check("and never the tab out of sight",
          hidden.appearance == "original"
          and ("invalidate", hidden_tab.id()) not in PUSHED, repr(PUSHED))
    hidden.restyle(); tick(300)                 # what its activation runs
    check("which takes the choice at its activation",
          hidden.appearance == "invert")


LABEL_PREFIX[0] = "[P the settings callback inside the set] "
guarded("in-set callback", the_settings_callback_too)


def retired_generation():
    tab, viewer = start_arm("original", MARIANA)
    handler, items, selected = handler_rows()
    H.retired = True
    try:
        handler.preview("invert"); tick(300)
        P.PdfPaneSelectAppearanceCommand(tab.window()).run(appearance="invert")
        P.PdfPanePageAppearanceCommand(tab.window()).run()
        tick(500)
    finally:
        H.retired = False
    check("a retired generation previews and writes nothing",
          viewer.appearance == "original" and not sublime.SAVED
          and PS.get("page_appearance") == "original", repr(sublime.SAVED))
    check("and says so", BAR.count(H.LATE) == 2, repr(BAR))


LABEL_PREFIX[0] = "[P a retired generation] "
guarded("retired", retired_generation)


# --------------------------------------------- F: the User file

def user_file(raw):
    user = os.path.join(sublime.packages_path(), "User")
    os.makedirs(user, exist_ok=True)
    path = os.path.join(user, "PdfPane.sublime-settings")
    with open(path, "wb") as f:
        f.write(raw)
    return path


def broken_user_file():
    """Measured (hue rev3, L2): over a User settings file with a syntax
    error, save_settings comments out every line he wrote. Not written
    then: the session holds the value, and the bar's LAST line says why
    (rev4, UI A1)."""
    tab, viewer = start_arm("original", MARIANA)
    raw = b'{ "page_gap": 12, "x": }\n'
    path = user_file(raw)
    try:
        key(tab, appearance="scheme")
        check("nothing is saved over it", sublime.SAVED == [], repr(sublime.SAVED))
        check("the file is his, byte for byte", open(path, "rb").read() == raw)
        check("the session shows the value", viewer.appearance == "scheme"
              and PS.get("page_appearance") == "scheme")
        check("and the bar's last line says why",
              BAR[-1].startswith("PdfPane: page appearance: Scheme -- not saved: "
                                 "User/PdfPane.sublime-settings has an error")
              and "holds until Sublime restarts" in BAR[-1], repr(BAR[-1:]))
        del BAR[:]
        P.disable_auto_open()
        check("the auto-open offer's line says it too, last",
              "auto-open is off" in BAR[-1] and "not saved" in BAR[-1],
              repr(BAR[-1:]))
        PS.erase("auto_open_pdfs")
        user_file(b'\xef\xbb\xbf// a BOM, as some editors write it\n'
                  b'{ "page_gap": 12, }\n')
        del sublime.SAVED[:]
        key(tab, appearance="invert")
        check("a file with a BOM parses and is saved",
              sublime.SAVED == ["PdfPane.sublime-settings"], repr(sublime.SAVED))
        user_file(b'{ "page_gap": 12, "name": "caf\xe9" }\n')       # cp1252
        del sublime.SAVED[:], BAR[:]
        key(tab, appearance="original")
        check("a file that is not UTF-8 is not saved over, and says so",
              sublime.SAVED == [] and "it is not UTF-8" in BAR[-1], repr(BAR[-1:]))
    finally:
        os.remove(path)


LABEL_PREFIX[0] = "[F the User file] "
guarded("broken", broken_user_file)


# --------------------------------------------------- O: old keys, bad value

def old_keys():
    tab, viewer = start_arm(None, MARIANA)
    V._said_old_keys[0] = False
    PS.set("invert", "on")
    PS.set("invert_style", "simple")
    said = printed(lambda: (V.appearance_settings_changed(),
                            V.appearance_settings_changed()))
    V.restyle_all(); tick(1000)
    check("invert / invert_style are not read", viewer.appearance == "original"
          and viewer.tint is None, repr(viewer.appearance))
    check("one console line names page_appearance",
          said.count("PdfPane: ") == 1 and '"page_appearance"' in said
          and '"invert" and "invert_style" are no longer read' in said,
          repr(said))
    check("and names the five values",
          "original, scheme, readable, invert or auto" in said, repr(said))


LABEL_PREFIX[0] = "[O the old keys] "
guarded("old", old_keys)


def unknown_value():
    tab, viewer = start_arm("dark", MARIANA)
    check("an unknown value draws the original", viewer.appearance == "original")


LABEL_PREFIX[0] = "[O an unknown value] "
guarded("unknown", unknown_value)


# ------------------------------- A: "auto" follows a scheme switch

PAGES = [0, 1, 2, 3]


def stamp(viewer):
    if viewer.tint is not None:
        return "data:image/png;base64,TINTED%06x" % viewer.tint[1]
    return "data:image/png;base64,%s" % ("INVERTED" if viewer.invert
                                         else "PLAIN")


def auto_follows(begin, end, activate):
    def run():
        tab, viewer = start_arm("auto", begin)
        viewer.invalidate = lambda keep_anchor=True, stretch=False: (
            PUSHED.append(("invalidate", tab.id())),
            STRETCHED.append(stretch),
            V.Viewer.invalidate(viewer, keep_anchor, stretch))
        viewer.inflight.update(PAGES)
        viewer.deliver(viewer.generation, viewer.width, viewer.invert,
                       viewer.tint, PAGES, {p: stamp(viewer) for p in PAGES},
                       None)
        before = viewer.appearance
        del PUSHED[:], STRETCHED[:]
        prefs_set("color_scheme", end)      # the reader switches scheme
        tick(5000)
        if activate:
            viewer.restyle(); tick(1000)
        want = {BREAKERS: "original", MARIANA: "readable"}
        check("auto followed the scheme", (before, viewer.appearance) ==
              (want[begin], want[end]), repr((before, viewer.appearance)))
        check("every page is drawn again", not viewer.cache,
              repr(sorted(viewer.cache)))
        check("by one invalidate, keeping the pages in view up",
              [p[0] for p in PUSHED].count("invalidate") == 1
              and STRETCHED == [True], repr((PUSHED, STRETCHED)))
    LABEL_PREFIX[0] = "[A auto %s->%s%s] " % (
        begin.split(".")[0], end.split(".")[0],
        ", + activation" if activate else "")
    guarded("auto follows", run)


for activate in (False, True):
    auto_follows(MARIANA, BREAKERS, activate)
    auto_follows(BREAKERS, MARIANA, activate)


def auto_follows_the_os_by_activation():
    """Triage 019 (arm 8 of the invert-auto review's rev_invert_probe.py):
    color_scheme "auto" and an OS switch, which sends no settings event --
    only the tab's activation (on_activated_async's restyle) sees it. Every
    arm above has the settings route; this one has the activation alone.
    Plant: on_activated_async without its restyle (the appearance stays
    "readable", nothing drawn again)."""
    OS[0] = "dark"
    tab, viewer = start_arm("auto", "auto")
    viewer.invalidate = lambda keep_anchor=True, stretch=False: (
        PUSHED.append(("invalidate", tab.id())),
        STRETCHED.append(stretch),
        V.Viewer.invalidate(viewer, keep_anchor, stretch))
    viewer.inflight.update(PAGES)
    viewer.deliver(viewer.generation, viewer.width, viewer.invert,
                   viewer.tint, PAGES, {p: stamp(viewer) for p in PAGES},
                   None)
    before = viewer.appearance
    del PUSHED[:], STRETCHED[:]
    OS[0] = "light"                     # no settings event: the OS moved
    tick(5000)
    unseen = viewer.appearance
    listener.on_activated_async(tab)    # he looks at the tab
    tick(1000)
    check("the OS switch alone changes nothing until the activation",
          (before, unseen) == ("readable", "readable"),
          repr((before, unseen)))
    check("the activation alone: auto followed the OS to Breakers",
          viewer.appearance == "original", repr(viewer.appearance))
    check("every page is drawn again", not viewer.cache,
          repr(sorted(viewer.cache)))
    check("by one invalidate, keeping the pages in view up",
          [p[0] for p in PUSHED].count("invalidate") == 1
          and STRETCHED == [True], repr((PUSHED, STRETCHED)))


LABEL_PREFIX[0] = "[A auto, the OS switch, the activation alone] "
guarded("auto follows the OS", auto_follows_the_os_by_activation)


# ------------------------------- T: a new tint swaps the pages in one step
#
# His decision (2026-12-12): "Changing the appearance should behave like
# changing color schemes" -- both swap in one step, no blank. A scheme
# change that moves only the TINT (the appearance stays) keeps the pages in
# view on their old raster until the new one lands, as a new appearance
# does (invalidate's stretch); before it every raster was dropped and each
# page in sight showed blank paper of the new colour first (the dev rig,
# 84-163 ms, vhF). Plant: restyle's tint branch back to a plain
# invalidate().

def tint_swaps(value, begin, end, route):
    def run():
        if route == "os":
            OS[0] = "dark" if begin == MARIANA else "light"
            tab, viewer = start_arm(value, "auto")
        else:
            tab, viewer = start_arm(value, begin)
        viewer.invalidate = lambda keep_anchor=True, stretch=False: (
            PUSHED.append(("invalidate", tab.id())),
            STRETCHED.append(stretch),
            V.Viewer.invalidate(viewer, keep_anchor, stretch))
        viewer.inflight.update(PAGES)
        viewer.deliver(viewer.generation, viewer.width, viewer.invert,
                       viewer.tint, PAGES, {p: stamp(viewer) for p in PAGES},
                       None)
        old = dict(viewer.cache)
        before = (viewer.appearance, viewer.tint)
        viewer._ranges = [(1, 1)]           # p. 2 in sight: pp. 1-3 kept
        del PUSHED[:], STRETCHED[:]
        if route == "os":
            OS[0] = "light" if begin == MARIANA else "dark"
            tick(5000)
            listener.on_activated_async(tab)    # only an activation sees it
            tick(1000)
        else:
            prefs_set("color_scheme", end)      # the reader switches scheme
            tick(5000)
        check("the appearance stays, the tint moves",
              viewer.appearance == before[0] and viewer.tint is not None
              and before[1] is not None and viewer.tint != before[1],
              repr((before, viewer.appearance, viewer.tint)))
        check("by one invalidate, keeping the pages in view up (stretch)",
              [p[0] for p in PUSHED].count("invalidate") == 1
              and STRETCHED == [True], repr((PUSHED, STRETCHED)))
        shown = {p: viewer.sheet(p) for p in PAGES}
        check("pp. 1-3 show their old raster, no page in sight blank",
              all(shown[p] == (old[p], V.SHEET_STRETCHED) for p in (0, 1, 2)),
              repr({p: (s[0][-14:], s[1]) for p, s in shown.items()}))
        check("p. 4, out of sight, goes to the new paper (bounded by the "
              "viewport, as an appearance change)",
              shown[3][1] == V.SHEET_PLACEHOLDER, repr(shown[3][1]))
        check("every page is drawn again", not viewer.cache,
              repr(sorted(viewer.cache)))
        new = {p: stamp(viewer) for p in PAGES}
        viewer.inflight.update(PAGES)
        viewer.deliver(viewer.generation, viewer.width, viewer.invert,
                       viewer.tint, PAGES, new, None)
        check("the new raster lands over the old in one step",
              all(viewer.sheet(p) == (new[p], V.SHEET_RASTER) for p in PAGES)
              and not viewer.stale and all(new[p] != old[p] for p in PAGES),
              repr(sorted(viewer.stale)))
    LABEL_PREFIX[0] = "[T %s, %s->%s, %s] " % (
        value, begin.split(".")[0], end.split(".")[0], route)
    guarded("tint swaps", run)


tint_swaps("scheme", MARIANA, BREAKERS, "prefs")
tint_swaps("scheme", BREAKERS, MARIANA, "prefs")
tint_swaps("readable", MARIANA, SIXTEEN, "prefs")
tint_swaps("scheme", MARIANA, BREAKERS, "os")       # the "auto" reader
OS[0] = "light"


LABEL_PREFIX[0] = ""
print("RESULT: %s" % ("PASS" if not FAIL else "FAIL %d: %s" % (len(FAIL), FAIL)))
sys.exit(1 if FAIL else 0)
