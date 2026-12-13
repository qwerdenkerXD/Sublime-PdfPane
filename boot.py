"""PdfPane's one plugin module: the only top-level .py in the package.

Sublime's loader imports every top-level .py of a package as a plugin, and
re-runs one in place when it is saved or changes on disk (reload_plugin ->
importlib.reload). Every other module lives in core/, which the loader never
imports, saved or changed (rig M1, 2026-10-18). So Sublime starts, re-runs
and stops exactly one module, and that module starts and stops the whole of
core/ as one GENERATION:

    plugin_unloaded   every unload: detach every PdfPane tab (unless
                      _vouched() says the same code loads again in this
                      same call), stop the generation, forget it: its
                      modules leave sys.modules by identity.
    top level         import core fresh, and put the classes it defines here,
                      where the loader looks for them. On failure keep
                      nothing and say so.
    plugin_loaded     give every detached tab its name back, then start the
                      generation; with no core, or a start that raises,
                      detach every tab.

At PdfPane's REMOVAL -- Package Control removing a package it installed, or
that package deleted by hand while Sublime runs (_removal) -- the unload
does the same with no hand-over, and then the removal pass (_removal_pass,
the removal design rev 4.2): clean tabs closed, a tab with unsaved marks
kept with a note, the generated colour schemes and (Package Control's
route only) the cache files deleted. Only for an install Package Control
manages (MANAGED_AT_LOAD): a git clone or a folder of his never runs it.

Sublime's exit runs none of these, and no atexit either (4215, Windows, a
normal exit; rig 'Scratch at exit', 2026-11-21). Only the listeners' on_exit
runs: core/pdfpane.py's at_exit.

A DETACHED tab is named nowhere, captioned "<pdf> (PdfPane is off)", in Plain
Text: while no PdfPane listener is registered nothing guards a save, and a
tab named at its PDF would have its page lines written over the document
(rig finding G). The one exception is a tab whose buffer has a save open
(its views carry the open-save mark, core/viewer.py's SAVE_OPEN): Sublime's
write may still be in flight to wherever that save named it, so it keeps
its name, under the off caption only (SUB+ S-3).

Nothing here may depend on core/ importing: this file is what still runs
when core/ does not.
"""
import importlib
import os
import re
import sys
import traceback
import uuid
import zipfile

import sublime
import sublime_plugin

PACKAGE = __package__
CORE = PACKAGE + ".core"
BOOT_FILE = os.path.abspath(__file__)
ROOT = os.path.dirname(BOOT_FILE)
#: Only a folder install has a boot.py whose bytes can be read again.
FOLDER_INSTALL = os.path.isfile(BOOT_FILE) and os.path.isdir(
    os.path.join(ROOT, "core"))
#: A detached tab's mark (a str: the name to give back) and caption, and the
#: caption mark of a nameless tab captioned while off. core/viewer.py holds
#: the same names, pinned equal by tests/test_wiring.py.
DETACHED = "pdf_pane_detached"
OFF = " (PdfPane is off)"
CAPTION_MARK = "pdf_pane_caption"
PLAIN_TEXT = "Packages/Text/Plain text.tmLanguage"
#: The key of a Viewer's PhantomSet, the pages: core/viewer.py's name, pinned
#: equal. The detach erases them before Plain Text (_to_plain_text).
PHANTOM_KEY = "pdfpane"
#: The open-save mark, [process, generation] (S-1), and the attribute of
#: Sublime's sublime_plugin module that holds this process's token: core's
#: names, pinned equal.
SAVE_OPEN = "pdf_pane_save_open"
PROCESS_TOKEN = "_pdfpane_process"
#: The save net's own constants (core/savenet.py, core/viewer.py), for the
#: copies of its tests below: pinned equal.
PDF_HEAD = 1024
#: The package object's record of the last generation stopped: its
#: core/host.py GENERATION (round-2 F7). A load that finds it again, or a
#: retired host, imported none of core/ fresh.
DEAD = "_pdfpane_dead_generation"
#: Where the hand-over waits between an unload and the next load (C-4): on
#: the package object, which survives a re-run of this file, an off/on and
#: an upgrade, not a restart.
HANDOFF = "_pdfpane_handoff"
REFUSAL_FOLDER = "pdfpane-not-saved"
REFUSAL_LEAF = "not-saved"
DECOY_PREFIX = "pdfpane-save-"
COPY_PREFIX = "pdfpane-saveas-"

# The removal's names (the removal design rev 4.2), core's own spelled here
# because the pass runs with no core too: pinned equal by tests/test_wiring.py.
#: What Package Control writes into a package it installs (is_managed).
METADATA = "package-metadata.json"
#: A kept tab's mark (for the reinstall's K6) and caption.
REMOVED_MARK = "pdf_pane_removed"
REMOVED = " (PdfPane removed)"
#: The view setting holding a tab's mirror of its unwritten marks.
MIRROR = "pdf_pane_pending"
#: The tab's pointer to the copy its last Save As kept (viewer.SAVE_AS_KEPT).
SAVE_AS_KEPT = "pdf_pane_saveas_kept"
#: The context menu PdfPane names on its tabs (viewer.VIEW_SETTINGS).
CONTEXT_MENU = ("context_menu", "PdfPane Context.sublime-menu")
#: A kept tab's note wraps (its path line is wider than a half-width pane:
#: the rig's RC-7 look); a give-back puts PdfPane's own value back
#: (viewer.VIEW_SETTINGS).
WORD_WRAP = ("word_wrap", False)
#: Find All's results tab (viewer.RESULTS_TAB_SETTING) and the Report a bug
#: tab still scratch (status.REPORT_WRITTEN).
RESULTS_TAB = "pdf_pane_matches_tab"
REPORT_WRITTEN = "pdfpane_report_written"
#: Every output panel PdfPane makes: status.PANEL, matches.NAME,
#: viewer.ANNOT_PANEL, viewer.SCHEME_PANEL and its two, findui.REGEX_PANEL.
PANELS = ("PdfPane Status", "Find All (PdfPane)", "pdfpane_note",
          "pdfpane_scheme", "pdfpane_scheme_light", "pdfpane_scheme_dark",
          "pdfpane_regex")
#: Every status key PdfPane sets on a view.
STATUS_KEYS = ("pdfpane", "pdfpane_err", "pdfpane_sync", "pdfpane_forward",
               "pdfpane_find", "pdfpane_disk", "pdfpane_findpdf",
               "pdfpane_matches", "pdfpane_save", "pdfpane_saveas",
               "pdf_tool_gone", "pdf_overwritten")
#: The generated colour schemes: their folder under Packages, their resource
#: prefix (viewer._is_pages), the keys a tab wears them by (scheme.
#: SCHEME_KEYS), and the name scheme.file_name gives each, one per pair of
#: #rrggbb or #rrggbbaa colours (scheme._COLOUR).
SCHEME_FOLDER = ("User", "PdfPane")
SCHEME_RESOURCES = "Packages/User/PdfPane/"
SCHEME_EXTENSION = ".hidden-color-scheme"
SCHEME_KEYS = ("color_scheme", "light_color_scheme", "dark_color_scheme")
SCHEME_FILE = re.compile(r"Pages [0-9a-f]{6}(?:[0-9a-f]{2})? "
                         r"[0-9a-f]{6}(?:[0-9a-f]{2})?\.hidden-color-scheme\Z",
                         re.IGNORECASE)
#: PdfPane's cache files, in cache_path()/PdfPane (viewer.PLACES_FILE,
#: OWN_SAVES_FILE, NOTICES_FILE, findpdf.CHOICES_FILE).
CACHE_FOLDER = "PdfPane"
CACHE_FILES = ("places.json", "own-saves.json", "notices.json",
               "pdf-choices.json")

# A re-run of this file is over the same module dict. The classes the last
# run exported must not survive into this run, or a class that is gone from
# core/ would be registered again (load_module reads this dict).
for _name in globals().pop("_exported", ()):
    globals().pop(_name, None)


def _read_self():
    """This file's bytes, or None (a .sublime-package, or unreadable)."""
    try:
        with open(BOOT_FILE, "rb") as f:
            return f.read()
    except OSError:
        return None


#: What this run was loaded from: the same bytes on disk at an unload mean
#: the same code runs again (see _vouched).
_SOURCE = _read_self() if FOLDER_INSTALL else None


# ------------------------------------------------------- telling a removal
#
# The removal design rev 4.2, section 3. The removal logic exists only for an
# install Package Control manages (his: "if it works, our code doesn't need
# to work without package control"): two facts taken here at import, never
# changed after, and at the unload _removal.

def pc_event(kind):
    """Package Control's `kind` event ("remove", "pre_upgrade") for this
    package: the one Package Control touchpoint. Any failure -- no Package
    Control, its injector raising -- is "not a removal", silently."""
    try:
        from package_control import events
        return bool(getattr(events, kind)(PACKAGE))
    except Exception:
        return False


def _managed_at_load():
    """Does ROOT carry Package Control's metadata (detect-1: reading it proves
    ROOT existed)? A folder's file, or a .sublime-package's member. Any
    exception -- a zip Python rejects, a file held -- is False (unmanaged):
    this file must always import (ds-4)."""
    try:
        if os.path.isdir(ROOT):
            return os.path.isfile(os.path.join(ROOT, METADATA))
        with zipfile.ZipFile(ROOT) as packed:
            return METADATA in packed.namelist()
    except Exception:
        return False


#: Installed by Package Control (detect-1): a git clone, a junction or a
#: folder of his has no metadata, so nothing it does is ever a removal.
MANAGED_AT_LOAD = _managed_at_load()
#: A remove event already set at load is stale (detect-5: a deferred
#: removal re-enabled): it never makes a later unload a removal.
REMOVE_AT_LOAD = MANAGED_AT_LOAD and pc_event("remove")


def package_nowhere():
    """Is this package in neither Packages (a folder) nor Installed Packages
    (a zip)? ROOT's own kind is never asked (scope-1): an override folder
    over a zip leaves the zip, and the zip leaves the override."""
    return not os.path.isdir(os.path.join(sublime.packages_path(), PACKAGE)) \
        and not os.path.isfile(os.path.join(
            sublime.installed_packages_path(), PACKAGE + ".sublime-package"))


def _removal(vouched):
    """The removal's route, or None: "event" when Package Control's fresh
    remove event decided it, "nowhere" when package_nowhere() alone did (an
    unload after the event cleared, or the managed zip deleted by hand).
    An unmanaged install is None before Package Control is imported."""
    if vouched or not MANAGED_AT_LOAD or pc_event("pre_upgrade"):
        return None
    if pc_event("remove") and not REMOVE_AT_LOAD:
        return "event"
    if package_nowhere():
        return "nowhere"
    return None


def _package():
    return sys.modules.get(PACKAGE)


def _core_modules():
    """{name: module} of every core module in sys.modules."""
    return {name: module for name, module in list(sys.modules.items())
            if name == CORE or name.startswith(CORE + ".")}


def _check_like_loader(plugins):
    """Raise what sublime_plugin.load_module would raise for these classes,
    BEFORE it sees them (attack S-1, 2026-10-18): load_module reads
    cls.__dict__[name] for every callback hasattr() finds (decorate_handler)
    and builds each EventListener once, and a raise there stops it before
    plugin_loaded. So a class that would raise there is a core that did not
    import."""
    loader = sublime_plugin
    callbacks = getattr(loader, "all_callbacks", {})
    excluded = getattr(loader, "view_event_listener_excluded_callbacks", ())
    text_callbacks = getattr(loader, "text_change_listener_callbacks", ())
    kinds = [(getattr(loader, name, None), names, build)
             for name, names, build in (
                 ("EventListener", callbacks, True),
                 ("ViewEventListener",
                  [n for n in callbacks if n not in excluded], False),
                 ("TextChangeListener", text_callbacks, False))]
    for name, cls in plugins.items():
        for base, names, build in kinds:
            if base is None or not issubclass(cls, base):
                continue
            for method in names:
                if hasattr(cls, method) and method not in cls.__dict__:
                    raise TypeError(
                        "PdfPane: %s.%s is inherited, and Sublime's loader "
                        "reads it from the class itself (decorate_handler)"
                        % (name, method))
            if build:
                cls()
            break


def _host_of(core):
    """The core/host.py a generation runs on: the one its pdfpane imported
    (`core.host` is there only when host.py itself was imported fresh)."""
    return core.pdfpane.sublime


def _import_core():
    """(core, plugins, None), or (None, {}, traceback) with nothing left.

    Runs only where no generation is live (at a start, after an unload), so
    any core module in sys.modules is left over and goes first."""
    try:
        for name in _core_modules():
            sys.modules.pop(name, None)
        core = importlib.import_module(CORE)
        plugins = core.plugins()
        _check_like_loader(plugins)
        host = _host_of(core)
        if host.retired or host.GENERATION == getattr(_package(), DEAD,
                                                      None):
            raise ImportError("PdfPane: core/host.py is a stopped "
                              "generation's -- it was not imported fresh")
        return core, plugins, None
    except Exception:
        error = traceback.format_exc()
        for name in _core_modules():
            sys.modules.pop(name, None)
        return None, {}, error


#: The command Context.sublime-menu names for a .tex's row ("Show this
#: line in main.pdf"): core's class, or boot's stand-in (_forward_stand_in).
FORWARD_COMMAND = "PdfPaneForwardSearchCommand"


def _forward_stand_in():
    """A `PdfPaneForwardSearchCommand` that hides everywhere, for a run whose
    core did not import (openinpdf design rev 3, change 12, S8).

    Context.sublime-menu's entry has no caption (its description() names
    the PDF per file), so with no command behind it Sublime draws a GREYED
    "Pdf Pane Forward Search" as the first row of every text view's menu,
    a .py included (rig RQ11, 4215 + 4213, 2026-12-07); with PdfPane in
    ignored_packages nothing shows. This one answers is_visible False in
    every view, so the menu, the palette and a key all leave it alone.

    Exported only while core gave no command of that name: Sublime resolves
    two classes of one name by load order, so the stand-in and core's
    never stand side by side (`_exported` takes both kinds off at the next
    run and at an unload)."""

    class PdfPaneForwardSearchCommand(sublime_plugin.TextCommand):
        def want_event(self):
            return True

        def is_visible(self, **_args):
            return False

        def is_enabled(self, **_args):
            return False

        def run(self, edit, **_args):
            pass

    return PdfPaneForwardSearchCommand


_core, _plugins, _error = _import_core()
globals().update(_plugins)
_exported = list(_plugins)
if FORWARD_COMMAND not in _plugins:
    globals()[FORWARD_COMMAND] = _forward_stand_in()
    _exported.append(FORWARD_COMMAND)
#: The module objects of this generation, by identity: an unload forgets
#: these and nothing else.
_generation = list(_core_modules().values())


# ------------------------------------------------------------------ detach
#
# The detach and the give back act per BUFFER (D-1''', D-3''): retarget()
# renames the buffer, every view of it at once, so the name is decided and
# changed once per buffer, and the caption and the syntax on each view.
# Whose buffer it is, and whether a save of it is open, is the save guard's
# own judgement (M-1): the live core's while there is one, else boot's copy
# of the two tests that need no state (keyed, and ours_by_content).

def _groups():
    """{buffer id: its views}, over every window, transient views included,
    each buffer's views in window order."""
    groups = {}
    for window in sublime.windows():
        for view in window.views(include_transient=True):
            groups.setdefault(view.buffer_id(), []).append(view)
    return groups


def _keyed(views):
    return [view for view in views if view.settings().get("pdf_pane_path")]


def _marked(view):
    """Does a view of this buffer carry an open-save mark of THIS process
    (S-2)? Anything else in the setting is no mark, and goes."""
    token = sublime_plugin.__dict__.setdefault(PROCESS_TOKEN,
                                               uuid.uuid4().hex)
    found = False
    for other in _buffer_views(view):
        settings = other.settings()
        mark = settings.get(SAVE_OPEN)
        if mark is None:
            continue
        if type(mark) is list and len(mark) in (2, 3) \
                and all(type(part) is str for part in mark) \
                and mark[0] == token:
            found = True
        else:
            settings.erase(SAVE_OPEN)
    return found


def _buffer_views(view):
    """Every view of `view`'s buffer (core/viewer.py's buffer_views)."""
    buffer = getattr(view, "buffer", None)
    views = buffer().views() if buffer is not None else []
    return views or [view]


def _facts(views):
    """M-1: (PdfPane's, a save open) for the buffer these views show."""
    if _core is not None:
        return _core.pdfpane.buffer_facts(views)
    ours = bool(_keyed(views)) or any(ours_by_content(view)
                                      for view in views)
    return ours, ours and _marked(views[0])


def _each(views, act):
    """`act(view)` on every view, each on its own."""
    for view in views:
        try:
            act(view)
        except Exception:
            traceback.print_exc()


def _to_plain_text(views):
    """Plain Text on every view of one buffer, its pages erased FIRST (the
    fold, BS-5). An unvouched unload (a Package Control upgrade, a disable)
    detaches before the core's plugin_unloaded, so the pages are still up;
    Plain Text then changes the font from the page syntax's own (its
    shield, PdfPane Pages.sublime-settings) to his under every page, a full
    re-layout: 4-6 s per big document (the fold's rig, RX; inline pages
    keep the erase, cheap at 0.14-0.17 s, RB-6). erase_phantoms is
    buffer-wide (measured), so one view erases them for all; the Viewer's
    later close erases ids already gone."""
    try:
        views[0].erase_phantoms(PHANTOM_KEY)
    except Exception:
        traceback.print_exc()
    _each(views, lambda view: view.assign_syntax(PLAIN_TEXT))


def _detach_group(views):
    """D-1''', one buffer: take it off its PDF, so that no save can write
    the page lines over the document while no PdfPane listener is
    registered (rig finding G: Save All while PdfPane is off replaced the
    PDF with them). Everything decided once, before any retarget."""
    try:
        ours, saving = _facts(views)
    except Exception:
        traceback.print_exc()           # the guard's own copy, as with no core
        ours = bool(_keyed(views)) or any(ours_by_content(view)
                                          for view in views)
        saving = ours and _marked(views[0])
    if not ours:
        return
    keyed = _keyed(views)
    pdf = keyed[0].settings().get("pdf_pane_path") if keyed else None
    try:
        name = views[0].file_name()
    except Exception:
        traceback.print_exc()
        name = pdf                      # taken as named: the group goes on
    pdf = pdf or name
    try:
        back = give_back_name(name, pdf) if _core is None \
            else _core.pdfpane.give_back_name(name, pdf)
    except Exception:
        traceback.print_exc()
        back = pdf                      # the group goes on (F-D)
    if pdf is None:
        window = views[0].window()
        print("PdfPane: a tab of PdfPane's (view %d, window %s) names no PDF; "
              "it is only shown as off" % (views[0].id(),
                                           window.id() if window else None))
    # The Save As dialog prefills from the caption: never the PDF's name.
    caption = os.path.basename(pdf) + OFF if pdf else OFF.strip()
    if saving:
        # A save of the buffer is open, or it is stuck (S-3'): no retarget,
        # for its write's destination was fixed at its pre (BX-8); Plain
        # Text, so no box asks for the page syntax while PdfPane is off; and
        # no caption (K-CAP: the tab is named). His accepted cost, X-OFF: a
        # Save As it opens while off is prefilled with its PDF's name
        # (RP-1; its source unmeasured).
        _to_plain_text(views)
        return
    if name is not None:
        _each(views, lambda view: view.settings().set(DETACHED, back))
        through = (keyed or views)[0]
        try:
            through.retarget("")
        except Exception:
            traceback.print_exc()
        others = [view for view in views if view is not through]
        if _named(views[0]) and others:
            try:
                others[0].retarget("")
            except Exception:
                traceback.print_exc()
        if _named(views[0]):
            print("PdfPane: could not take %s off its PDF -- a save of it "
                  "while PdfPane is off would write over it" % pdf)
            _to_plain_text(views)
            return
    elif not any(view.settings().get(DETACHED) for view in views):
        # Nothing a save could hit, so no record; the caption's mark, so
        # that the next load gives the caption back (S-6's end). A buffer
        # an earlier unload detached has its record, whose give back is
        # the caption's too: the mark would put the PDF's name on the tab
        # even where that give back fails.
        _each(views, lambda view: view.settings().set(CAPTION_MARK, True))
    # Nameless by now (K-CAP: a view still named gets no caption).
    _each(views, lambda view: caption_if_nameless(view, caption))
    _to_plain_text(views)


def _named(view):
    """Is the buffer still named? A name that cannot be read is taken as
    gone: the detach goes on to its caption and Plain Text."""
    try:
        return view.file_name() is not None
    except Exception:
        traceback.print_exc()
        return False


def _detach_all():
    """Every buffer of PdfPane's, each on its own: one that raises does not
    keep the next one attached."""
    for views in _groups().values():
        try:
            _detach_group(views)
        except Exception:
            traceback.print_exc()


def _give_back_group(views):
    """D-3'', one buffer: a buffer the detach took off its PDF (any of its
    views carries the record; views made while off do not) gets its name
    back, in name_tab's order -- the caption first, while nameless, then
    the name -- then the page syntax, and only once it is named again are
    the records erased. A view left under the off caption gets its PDF's
    name back (K7: through caption_if_nameless, for still-nameless views).
    K6: only a buffer that is nameless or named at its record is
    retargeted; one saved as another file while off is left there, its
    records dropped, with a line. A stuck buffer is left alone (S-4), and
    this, its first meeting with the new generation, gives it S-6's line
    (F24)."""
    if _core.viewer.stuck(views[0]):
        _core.viewer.say_stuck(views[0])
        # A tab a removal left stuck (2.1(c2)) is nameless under "(PdfPane
        # removed)": PdfPane runs again, so the caption goes back to its
        # PDF's name (K-CAP: it is nameless). Nothing else of S-4 changes.
        _each(views, _removed_caption_back)
        return
    marked = [view for view in views
              if view.settings().get(DETACHED) is not None]
    if marked:
        keyed = _keyed(views)
        owner = (keyed or marked)[0]
        name = owner.settings().get(DETACHED)
        if not isinstance(name, str):
            name = keyed[0].settings().get("pdf_pane_path") if keyed \
                else None
        now = views[0].file_name()
        if now is not None and now != name and any(
                view.settings().get(REMOVED_MARK) for view in views):
            # K6 for a tab a removal kept (2.1(b), data-4a): saved as his
            # text file meanwhile, it holds only the note -- his file now,
            # and nothing of PdfPane's stays on it, so no Viewer attaches.
            print(SAVED_NOTE % dict(_held(_mirrored(views), name or ""),
                                    file=os.path.basename(now)))
            _each(views, _forget_pdfpane)
            return
        if now is not None and now != name:
            # K6: saved as another file while off (RS2's Save As dialog):
            # left at his file, never retargeted off it.
            print("PdfPane: %s was saved as %s while PdfPane was off -- "
                  "left as it is" % (os.path.basename(name or ""), now))
            _each(views, lambda view: view.settings().erase(DETACHED))
            _each(views, lambda view: view.settings().erase(CAPTION_MARK))
            return
        _each(views, lambda view: caption_if_nameless(view, ""))
        # F1, before the name comes back: Sublime never re-reads the PDF
        # into a PdfPane buffer (y_everywhere writes it too, later; this is
        # the belt for a buffer that never had it -- one from a session
        # before F1).
        try:
            owner.settings().set("reload_file_on_change", False)
        except Exception:
            traceback.print_exc()
        try:
            owner.retarget(name)
        except Exception:
            traceback.print_exc()
        if name is not None and owner.file_name() == name:
            _each(views, lambda view: view.assign_syntax(
                _core.viewer.page_syntax()))
            _each(views, lambda view: view.settings().erase(DETACHED))
            _each(views, _unwrap_removed)
            _each(views, lambda view: view.settings().erase(REMOVED_MARK))
        else:
            print("PdfPane: could not give %s its name back -- the next "
                  "load tries again" % name)
    _each(views, _core.viewer.give_back_caption)


def _unwrap_removed(view):
    """A kept tab given back: PdfPane's own word_wrap again (the note had
    it on). prepare_view dresses the keyed view again at its attach, but a
    tab asleep until seen has none yet, and its clones never get one
    (y_everywhere dresses a view once)."""
    if view.settings().get(REMOVED_MARK):
        view.settings().set(*WORD_WRAP)


def _removed_caption_back(view):
    """A nameless view still captioned "<pdf> (PdfPane removed)": "<pdf>"."""
    name = view.name()
    if name.endswith(REMOVED):
        caption_if_nameless(view, name[:-len(REMOVED)])


def _forget_pdfpane(view):
    """Every pdf_pane_* key off `view`, its PDF's first."""
    settings = view.settings()
    settings.erase("pdf_pane_path")
    for key in list(settings.to_dict()):
        if key.startswith("pdf_pane_"):
            settings.erase(key)


def _give_back_all():
    """D-3'': every buffer, FIRST in plugin_loaded (the guard is registered
    already), before anything that can return early -- a missing PDF, no
    renderer (J-7)."""
    for views in _groups().values():
        try:
            _give_back_group(views)
        except Exception:
            traceback.print_exc()


# The no-core copies of the save net's tests (core/savenet.py,
# core/viewer.py, core/pdfpane.py), pinned equal by tests/test_wiring.py:
# boot.py cannot import core/, and they must answer as the guard would.

def fold_case(text):
    """savenet.fold_case."""
    return text.casefold().replace("ı", "i").replace("ſ", "s")


def names_a_decoy(name):
    """savenet.names_a_decoy."""
    leaf = fold_case(os.path.basename(name))
    return (leaf.startswith(DECOY_PREFIX) and leaf.endswith(".txt")) or (
        leaf.startswith(COPY_PREFIX) and leaf.endswith(".pdf"))


def names_the_refusal(name):
    """savenet.names_the_refusal."""
    folder, leaf = os.path.split(name)
    return (fold_case(leaf) == fold_case(REFUSAL_LEAF)
            and fold_case(os.path.basename(folder))
            == fold_case(REFUSAL_FOLDER))


def caption_if_nameless(view, text):
    """core/viewer.py's caption_if_nameless."""
    try:
        if view.file_name() is not None:
            return False
    except Exception:
        return False
    view.set_name(text)
    return True


def give_back_name(name, pdf):
    """core/pdfpane.py's give_back_name."""
    if not name or names_the_refusal(name) or names_a_decoy(name):
        return pdf
    return name


def has_pdf_header(head):
    """savenet.has_pdf_header."""
    return b"%pdf" in bytes(head[:PDF_HEAD]).lower()


def is_pdf_file(path):
    """savenet.is_pdf_file."""
    if not path:
        return False
    if path.casefold().endswith(".pdf"):
        return True
    try:
        with open(path, "rb") as fh:
            return has_pdf_header(fh.read(PDF_HEAD))
    except OSError:
        return False


def ours_by_content(view):
    """core/viewer.py's ours_by_content."""
    if not view.is_read_only():
        return False
    first = view.find(r"\S", 0)
    if first is not None and first.begin() >= 0:
        second = view.find(r"\S", view.line(first.begin()).end())
        if second is not None and second.begin() >= 0 \
                and not _pdf_bytes_in(view):
            return False
    return is_pdf_file(view.file_name())


def _pdf_bytes_in(view):
    """core/viewer.py's _pdf_bytes_in."""
    head = view.substr(sublime.Region(0, min(view.size(), PDF_HEAD)))
    first = head.split("\n", 1)[0].lstrip("﻿ \t\r\x00")
    return first.upper().startswith("%PDF")


def _in_reload():
    """Is this call inside Sublime's own reload_plugin of this module? That
    is one call -- unload_module, importlib.reload, load_module,
    plugin_loaded -- with no event in between (py314 309-318)."""
    code = getattr(sublime_plugin.reload_plugin, "__code__", None)
    frame = sys._getframe(1)
    while frame is not None:
        if frame.f_code is code and \
                frame.f_locals.get("modulename") == __name__:
            return True
        frame = frame.f_back
    return False


def _vouched():
    """May this unload skip the detach? Only when the load follows in this
    same call and runs the same code: inside Sublime's own reload_plugin
    of this module, with this file's bytes the ones this run was loaded
    from. A disable is unload_plugin, never reload_plugin, so it is never
    vouched, whichever order the host pops the module in. Whatever fails in
    the load that follows lands in plugin_loaded, which detaches. Computed
    here, never remembered: no flag can outlive its reload."""
    if _SOURCE is None or _read_self() != _SOURCE:
        return False
    return _in_reload()


# ----------------------------------------------------------------- removal
#
# The removal design rev 4.2: what PdfPane does when it is removed while it
# runs. Decided per buffer while core is live (_plan, before the detach),
# done after core stopped (_removal_pass). Every word a tab or the console
# gets is written here, once.

#: A kept tab's note, its buffer text (his decision 2026-12-12: "A note in
#: the tab"): (what, PDF), then the copy line when a Save As kept one.
NOTE = ("PdfPane was removed while this tab held %(what)s not yet saved in\n"
        "%(pdf)s.\n"
        "\n"
        "%(they_are)s kept in this tab only. Install PdfPane again and "
        "%(they_come)s\n"
        "back, ready to save -- before you close this tab, and before you close\n"
        "Sublime unless it keeps unsaved tabs when it closes (hot exit).\n"
        "Closing this tab (its last view) discards %(them)s. %(saving)s writes "
        "only\n"
        "this note to a file -- never save it over %(leaf)s -- and "
        "%(the_marks)s\n"
        "%(do)s not come back after that.\n")
NOTE_COPY = "\nYour annotated PDF from an earlier Save As is kept in %s.\n"
#: The note's sentences its one bar line says: the first, keep, discard.
NOTE_LINE = ("PdfPane was removed while this tab held %(what)s not yet saved "
             "in %(pdf)s. %(they_are)s kept in this tab only. Closing this tab "
             "(its last view) discards %(them)s.")
NOTE_LINE_COPY = " Your annotated PDF from an earlier Save As is kept in %s."
#: A dirty buffer with neither key nor mirror: an orphan clone whose marks
#: only the orphan Viewer held (data-7).
ORPHAN_NOTE = ("PdfPane was removed while this tab held changes that only\n"
               "PdfPane's memory had. They cannot come back. Close this tab\n"
               "without saving.\n")
ORPHAN_LINE = ("PdfPane was removed while this tab held changes that only "
               "PdfPane's memory had. They cannot come back. Close this tab "
               "without saving.")
#: A stuck tab's line (2.1(c2)): say_stuck's cause, and the removal.
STUCK_CAUSE = ("PdfPane: %s was being saved when PdfPane reloaded, and "
               "PdfPane has since been removed. ")
STUCK_COPY = ("PdfPane: a Save As of %s was interrupted when PdfPane "
              "reloaded, and PdfPane has since been removed. Your annotated "
              "PDF is in %s: copy that file over %s. Close this tab without "
              "saving.")
STUCK_MARKS = ("Its %s kept in this tab only; only PdfPane can save %s. "
               "Closing this tab discards %s.")
STUCK_HELD = ("That save still holds %s until Sublime exits: restart Sublime "
              "before another program writes it.")
STUCK_PLAIN = "Close this tab."
#: The reinstall's K6 for a kept tab he saved as a file of his.
SAVED_NOTE = ("PdfPane: %(leaf)s's %(what)s %(were)s in a tab saved as %(file)s "
              "while PdfPane was removed -- %(they_are_not)s not in %(file)s")
#: The console summary, and the hand route's one status line.
SUMMARY = "PdfPane: removed -- closed %s; deleted %s and %s"
HAND_STATUS = "PdfPane removed -- see the console"


def _counted(count, one, many=None):
    return "%d %s" % (count, one if count == 1 else (many or one + "s"))


def _held(count, pdf):
    """The note's and its line's words for `count` marks: one mark is
    "it", anything else (D7's changes too) "they"."""
    one = count == 1
    return {"what": _what(count), "pdf": pdf, "leaf": os.path.basename(pdf),
            "they_are": "It is" if one else "They are",
            "they_come": "it comes" if one else "they come",
            "them": "it" if one else "them",
            "the_marks": "the mark" if one else "the marks",
            "do": "does" if one else "do",
            # "discards it. Saving it" would read as the mark: the tab.
            "saving": "Saving this tab" if one else "Saving it",
            "were": "was" if one else "were",
            "they_are_not": "it is" if one else "they are"}


def _what(count):
    """What a kept tab held: its marks, or D7's changes (dirty, nothing to
    write)."""
    return _counted(count, "mark") if count else "changes"


def _dirty(view):
    try:
        return view.is_dirty()
    except Exception:
        traceback.print_exc()
        return False


def _mirrored(views):
    """N (speccheck 10): the marks the mirror holds, which is what a
    reinstall gives back -- summed over the buffer's distinct keyed views (a
    keyed twin has its own); with no keyed view, over the views carrying
    one."""
    owners = _keyed(views) or [view for view in views
                               if view.settings().get(MIRROR)]
    return sum(len(view.settings().get(MIRROR) or []) for view in owners)


def _kept_copy(views):
    """The copy a Save As of this buffer kept, if the file is still there."""
    for view in views:
        kept = view.settings().get(SAVE_AS_KEPT)
        if isinstance(kept, str) and kept and os.path.exists(kept):
            return kept
    return None


def _bar(core, line, *paths):
    """`line` as the bar says it (core's bar_text: %TEMP% on Windows), or
    as it is with no core."""
    if core is None:
        return line
    try:
        return core.viewer.bar_text(line, *paths)
    except Exception:
        traceback.print_exc()
        return line


def _kept_words(core, entry):
    """2.1(b): a kept buffer's note and bar line, by whether a view of it
    carries a key or a mirror (data-7)."""
    views, pdf = entry["views"], entry["pdf"] or ""
    if not _keyed(views) and not any(view.settings().get(MIRROR)
                                     for view in views):
        entry.update(note=ORPHAN_NOTE, line=ORPHAN_LINE, marks=None)
        return
    marks = _mirrored(views)
    copy = _kept_copy(views)
    note = NOTE % _held(marks, pdf)
    line = NOTE_LINE % _held(marks, pdf)
    if copy:
        note += NOTE_COPY % copy
        line += NOTE_LINE_COPY % copy
    entry.update(note=note, line=_bar(core, line, copy) if copy else line,
                 marks=marks)


def _stuck_words(core, entry):
    """2.1(c2): say_stuck's cause, and the removal; its branches in
    say_stuck's order, each from core's own knowledge. With no core, the
    mirror alone tells marks from none."""
    views, pdf = entry["views"], entry["pdf"] or ""
    leaf = os.path.basename(pdf)
    copy = held = None
    marks = _mirrored(views)
    if core is not None:
        V = core.viewer
        keyed = _keyed(views)
        copy = V.save_as_copy(views[0])
        marks = sum(V.unwritten(view) for view in keyed) if keyed else marks
        held = V._rests_held(views[0])
    if copy is not None:
        line = STUCK_COPY % (leaf, copy[0], copy[1])
        entry.update(line=line, bar=_bar(core, line, copy[0]))
        return
    if marks:
        them = "it" if marks == 1 else "them"
        line = STUCK_CAUSE % leaf + STUCK_MARKS % (
            _counted(marks, "mark is", "marks are"), them, them)
    elif held:
        line = STUCK_CAUSE % leaf + STUCK_HELD % leaf
    else:
        line = STUCK_CAUSE % leaf + STUCK_PLAIN
    entry.update(line=line, bar=line)


def _plan(core):
    """Step 2: each buffer of PdfPane's, decided while core is live --
    "clean" (to close), "kept" (dirty: a note) or "stuck" (a save open or
    stuck: detached nameless). Each live Viewer's mirror is written first,
    synchronously, so N counts every mark (speccheck 10)."""
    if core is not None:
        for viewer in list(core.viewer.VIEWERS.values()):
            _step(viewer._save_pending)
    plan = []
    for views in _groups().values():
        try:
            ours, saving = _facts(views)
        except Exception:
            traceback.print_exc()           # the guard's own copy
            ours = bool(_keyed(views)) or any(ours_by_content(view)
                                              for view in views)
            saving = ours and _marked(views[0])
        if not ours:
            continue
        keyed = _keyed(views)
        entry = {"views": views, "closed": 0, "copy": None,
                 "pdf": (keyed[0].settings().get("pdf_pane_path") if keyed
                         else None) or views[0].file_name()}
        try:
            if saving:
                entry["kind"] = "stuck"
                _stuck_words(core, entry)
            elif any(_dirty(view) for view in views):
                entry["kind"] = "kept"
                _kept_words(core, entry)
            else:
                entry["kind"] = "clean"
                entry["copy"] = _kept_copy(views)
        except Exception:
            traceback.print_exc()
            entry["kind"] = "left"          # today's detach, as it is
        plan.append(entry)
    return plan


def _close_clean(core, entry):
    """2.1(a): a clean buffer closed, its views without pdf_pane_path first
    (data-1: a keyed view closed first hands the tab to its clone), each
    close judged by close()'s return (RC-1: a window's last view still reads
    valid), every view re-checked clean before each close (data-9a): one
    that now reads dirty keeps the rest, with a kept tab's words."""
    views = entry["views"]
    keyed = _keyed(views)
    order = [view for view in views if view not in keyed] + keyed
    for at, view in enumerate(order):
        if any(_dirty(other) for other in order[at:]):
            entry["views"] = order[at:]
            entry["kind"] = "kept"
            _kept_words(core, entry)
            return
        try:
            closed = view.close() is True
        except Exception:
            traceback.print_exc()
            closed = False
        if not closed:
            entry["kind"] = "left"          # detached, as today
            entry["views"] = order[at:]
            return
        entry["closed"] += 1
    entry["kind"] = "closed"


def _all_views():
    return [view for window in sublime.windows()
            for view in window.views(include_transient=True)]


def _close_results():
    """2.5: Find All's results tabs."""
    for view in _all_views():
        if view.settings().get(RESULTS_TAB):
            _step(view.close)


def _report_tabs():
    """2.1(d): a Report a bug tab still scratch is made normal, so closing
    it with his text asks (data-3); nothing of PdfPane notices his first
    edit any more."""
    for view in _all_views():
        settings = view.settings()
        if settings.get(REPORT_WRITTEN) is not None:
            settings.erase(REPORT_WRITTEN)
            view.set_scratch(False)


def _erase_furniture(views):
    """A kept or stuck tab: PdfPane's context menu goes."""
    for view in views:
        if view.settings().get(CONTEXT_MENU[0]) == CONTEXT_MENU[1]:
            view.settings().erase(CONTEXT_MENU[0])


def _dress_kept(core, entry):
    """2.1(b): a kept buffer -- the caption, the mark, the note as its text
    (through a keyed view, read-only lifted around the edit; with no core
    there is no command to write it), and its one line."""
    views = [view for view in entry["views"] if view.is_valid()]
    pdf = entry["pdf"]
    caption = os.path.basename(pdf) + REMOVED if pdf else REMOVED.strip()
    _each(views, lambda view: caption_if_nameless(view, caption))
    _each(views, lambda view: view.settings().set(REMOVED_MARK, True))
    _each(views, lambda view: _erase_furniture([view]))
    if core is not None and views and not _named(views[0]):
        through = (_keyed(views) or views)[0]
        through.set_read_only(False)
        try:
            through.run_command("pdf_pane_replace", {"text": entry["note"]})
        finally:
            through.set_read_only(True)
        _each(views, lambda view: view.settings().set(WORD_WRAP[0], True))
    for view in views:
        for key in STATUS_KEYS:
            view.erase_status(key)
        view.set_status("pdfpane", entry["line"])


def _detach_stuck(entry):
    """2.1(c2), C15: a stuck buffer detached nameless, keeping its open-save
    mark -- the record naming its PDF, then the retarget, then the caption
    (K-CAP) -- and its line on every view (the summary prints it in
    full)."""
    views = [view for view in entry["views"] if view.is_valid()]
    pdf = entry["pdf"]
    if not views:
        return
    if pdf:
        _each(views, lambda view: view.settings().set(DETACHED, pdf))
    if _named(views[0]):
        try:
            (_keyed(views) or views)[0].retarget("")
        except Exception:
            traceback.print_exc()
    caption = os.path.basename(pdf) + REMOVED if pdf else REMOVED.strip()
    _each(views, lambda view: caption_if_nameless(view, caption))
    _erase_furniture(views)
    _each(views, lambda view: view.set_status("pdfpane_err", entry["bar"]))


def _destroy_panels():
    """2.5: every panel of PdfPane's, in every window."""
    for window in sublime.windows():
        for name in PANELS:
            try:
                window.destroy_output_panel(name)
            except Exception:
                traceback.print_exc()


def _erase_status(plan):
    """2.5: every PdfPane status key on every view, but the lines the pass
    set on kept and stuck buffers."""
    own = {}
    for entry in plan:
        key = {"kept": "pdfpane", "stuck": "pdfpane_err"}.get(entry["kind"])
        for view in entry["views"] if key else ():
            own[view.id()] = key
    for view in _all_views():
        for key in STATUS_KEYS:
            if own.get(view.id()) != key:
                try:
                    view.erase_status(key)
                except Exception:
                    traceback.print_exc()


def _is_pages(value):
    """viewer._is_pages."""
    return isinstance(value, str) and value.startswith(SCHEME_RESOURCES) \
        and value.endswith(SCHEME_EXTENSION)


def _drop_schemes():
    """2.2 [his]: the keys first -- every view and output panel of every
    window, transient views included: each scheme key naming one of the
    generated files, and the "auto" PdfPane put beside two of them -- then
    the files, by their name only (one per pair of #rrggbb or #rrggbbaa
    colours), the folder only if empty. The number of files deleted."""
    for window in sublime.windows():
        views = window.views(include_transient=True)
        for name in window.panels():
            if name.startswith("output."):
                panel = window.find_output_panel(name[len("output."):])
                if panel is not None:
                    views.append(panel)
        for view in views:
            try:
                settings = view.settings()
                ours = [key for key in SCHEME_KEYS
                        if _is_pages(settings.get(key))]
                if ours and settings.get(SCHEME_KEYS[0]) == "auto":
                    ours.append(SCHEME_KEYS[0])
                for key in ours:
                    settings.erase(key)
            except Exception:
                traceback.print_exc()
    return _delete_named(os.path.join(sublime.packages_path(),
                                      *SCHEME_FOLDER), SCHEME_FILE.match)


def _cache_name(name):
    return name in CACHE_FILES or any(
        name == file + ".tmp" or (name.startswith(file + ".")
                                  and name.endswith(".tmp"))
        for file in CACHE_FILES)


def _drop_caches():
    """2.3, Package Control's route only: PdfPane's own cache files and
    their temporary files; the folder only if empty (Sublime's caches there
    are Sublime's). The number of files deleted."""
    return _delete_named(os.path.join(sublime.cache_path(), CACHE_FOLDER),
                         _cache_name)


def _delete_named(folder, wanted):
    """Every file in `folder` whose name is `wanted`, then the folder if it
    is empty. How many went."""
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return 0
    gone = 0
    for name in names:
        path = os.path.join(folder, name)
        if wanted(name) and os.path.isfile(path):
            try:
                os.remove(path)
                gone += 1
            except OSError as e:
                print("PdfPane: could not delete %s (%s)" % (path, e))
    try:
        if not os.listdir(folder):
            os.rmdir(folder)
    except OSError:
        pass
    return gone


def _summary(plan, closed, schemes, caches, route):
    """Step 6.10: one console summary -- what was closed and deleted, every
    closed tab's kept Save As copy, every kept or stuck tab -- and on the
    hand route one status line (no Package Control progress owns the bar
    there)."""
    lines = [SUMMARY % (_counted(closed, "PDF tab"),
                        _counted(schemes, "scheme file"),
                        _counted(caches, "cache file"))]
    for entry in plan:
        leaf = os.path.basename(entry["pdf"] or "")
        if entry["kind"] == "closed" and entry["copy"]:
            lines.append("PdfPane: your annotated PDF of %s from an earlier "
                         "Save As is kept in %s" % (leaf, entry["copy"]))
        elif entry["kind"] == "kept":
            lines.append("PdfPane: kept the tab of %s: %s" % (
                leaf, entry["line"]))
        elif entry["kind"] == "stuck":
            lines.append("PdfPane: kept the tab of %s: %s" % (
                leaf, entry["line"]))
    print("\n".join(lines))
    if route == "nowhere":
        sublime.status_message(HAND_STATUS)


def _removal_pass(core, plan, route):
    """Step 6, after core stopped: each step on its own (_step)."""
    if core is not None:
        _step(lambda: core.printing.sweep_now(keep_latest=False, take=False))
    for entry in plan:
        if entry["kind"] == "clean":
            _step(lambda: _close_clean(core, entry))
    _step(_close_results)
    _step(_report_tabs)
    for entry in plan:
        if entry["kind"] == "kept":
            _step(lambda: _dress_kept(core, entry))
        elif entry["kind"] == "stuck":
            _step(lambda: _detach_stuck(entry))
    _step(_destroy_panels)
    _step(lambda: _erase_status(plan))
    schemes = _step(_drop_schemes, 0)
    caches = _step(_drop_caches, 0) if route == "event" else 0
    closed = sum(entry["closed"] for entry in plan)
    _step(lambda: _summary(plan, closed, schemes, caches, route))


# ------------------------------------------------------------------ hooks

def plugin_loaded():
    if _core is None:
        # To him PdfPane is off: no password is held in the hand-over still
        # waiting (L-7''' (1), review F9; his S-7 answer).
        _step(lambda: _strip_passwords(_package().__dict__.get(HANDOFF)))
        print("PdfPane: the code did not import, so every PdfPane tab stays "
              "off its PDF until it does.\n" + _error)
        _detach_all()                       # restored tabs come back named
        sublime.status_message("PdfPane: the code did not import -- see the "
                               "console")
        return
    handoff = _step(_take_handoff)
    _step(_give_back_all)
    try:
        for module in _core.HOOKED:
            if module is _core.pdfpane:
                module.plugin_loaded(handoff)
            else:
                module.plugin_loaded()
    except Exception:
        traceback.print_exc()
        # A start that raised is stopped (round-2 F4): its listeners stay
        # registered until the next unload, and their save hooks still
        # guard, but no timer or panel of it runs, and nothing new opens.
        _step(_core.viewer.shutdown)
        _step(_core.viewer.drop_passwords)      # F9: shown as off
        _detach_all()
        sublime.status_message("PdfPane: the code did not start -- see the "
                               "console")


def _take_handoff():
    """The hand-over waiting on the package object, taken (C-4), if its
    form is this generation's (C-8); else dropped with one line: the
    password is asked and the undo is lost, as at a restart."""
    package = _package()
    handoff = package.__dict__.pop(HANDOFF, None) if package else None
    if handoff is not None and handoff.get("format") \
            != _core.viewer.HANDOFF_FORMAT:
        print("PdfPane: the reload's hand-over is from another version -- "
              "it was dropped")
        return None
    return handoff


def _hand_over(vouched):
    """This generation's carry, onto the package object (C-4) -- never over
    a hand-over still waiting there, which the last load did not take (L-10:
    it is the reader's state, and an empty one from a generation that never
    ran must not replace it). Not vouched: no password is held while PdfPane
    is off, a waiting hand-over's included (his S-7 answer)."""
    package = _package()
    if package is None:
        return
    waiting = package.__dict__.get(HANDOFF)
    if waiting is None:
        if _core is not None:
            setattr(package, HANDOFF, _core.pdfpane.carry_out(vouched))
    elif not vouched:
        _strip_passwords(waiting)


def _drop_handoff():
    """A removal writes no hand-over, and drops one still waiting (2.5)."""
    package = _package()
    if package is not None:
        package.__dict__.pop(HANDOFF, None)


def _strip_passwords(handoff):
    """Every tab's password out of a hand-over (his S-7 answer: never held
    while PdfPane is off)."""
    for carry in ((handoff or {}).get("views") or {}).values():
        carry.pop("password", None)


def _step(work, fallback=None):
    """One step of a hook, on its own: a raise is printed and gives
    `fallback`, and the hook goes on to its next step."""
    try:
        return work()
    except Exception:
        traceback.print_exc()
        return fallback


def plugin_unloaded():
    global _core
    # Each step on its own: a raise in one must not leave the generation
    # running, or unforgotten, beside the next one. A vouch that raises is
    # no vouch.
    vouched = _step(_vouched, False)
    # A removal (section 3's order): its route set on the generation's host
    # before it stops (late lines, the cache files, the five gated hooks),
    # its plan made while core is live, and no hand-over -- a waiting one
    # is dropped.
    route = _step(lambda: _removal(vouched))
    core = _core
    plan = []
    if route:
        if core is not None:
            _step(lambda: setattr(_host_of(core), "removed", route))
        plan = _step(lambda: _plan(core), [])
        _step(_drop_handoff)
    else:
        _step(lambda: _hand_over(vouched))
    if not vouched:
        _step(_detach_all)
    if core is not None:
        for module in reversed(core.HOOKED):
            _step(module.plugin_unloaded)
        _step(core.renderer.release_scratch)        # G-5
        _step(lambda: setattr(_package(), DEAD, _host_of(core).GENERATION))
    # Stopped: a second unload of this dict (a re-run of this file that
    # raised leaves the old one in place for Sublime's next save) must not
    # stop it again.
    _core = None
    if route:
        _step(lambda: _removal_pass(core, plan, route))
    _step(lambda: _forget_generation(_package()))


def _forget_generation(package):
    """sys.modules forgets this generation's modules, by identity, and the
    package object its attribute, whichever order this host's unload_plugin
    pops the entry in."""
    mine = set(map(id, _generation))
    for name, module in _core_modules().items():
        if id(module) in mine:
            sys.modules.pop(name, None)
    if package is not None and id(package.__dict__.get("core")) in mine:
        del package.core
    for name in _exported:
        globals().pop(name, None)
    # Nothing of the stopped generation stays reachable from this dict,
    # which outlives it when a disable pops this module (anything still
    # holding one of its functions holds the dict).
    del _generation[:]
    _plugins.clear()
