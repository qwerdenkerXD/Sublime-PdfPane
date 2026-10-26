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
import sys
import tempfile
import traceback
import uuid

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
#: caption mark of a tab left named (S-3). core/viewer.py holds the same
#: names, pinned equal by tests/test_wiring.py.
DETACHED = "pdf_pane_detached"
OFF = " (PdfPane is off)"
CAPTION_MARK = "pdf_pane_caption"
PLAIN_TEXT = "Packages/Text/Plain text.tmLanguage"
#: The open-save mark, [process, generation] (S-1), and the attribute of
#: Sublime's sublime_plugin module that holds this process's token: core's
#: names, pinned equal.
SAVE_OPEN = "pdf_pane_save_open"
PROCESS_TOKEN = "_pdfpane_process"
#: Where a refused save is pointed (core/savenet.py's refusal_path under
#: this folder), and the temp files a save makes (core/pdfpane.py): names
#: no tab is given back to. Pinned equal.
REFUSAL = os.path.join(ROOT, "pdfpane-not-saved", "not-saved")
TEMP_PREFIXES = ("pdfpane-save-", "pdfpane-saveas-")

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
        return core, plugins, None
    except Exception:
        error = traceback.format_exc()
        for name in _core_modules():
            sys.modules.pop(name, None)
        return None, {}, error


_core, _plugins, _error = _import_core()
globals().update(_plugins)
_exported = list(_plugins)
#: The module objects of this generation, by identity: an unload forgets
#: these and nothing else.
_generation = list(_core_modules().values())


# ------------------------------------------------------------------ detach

def _keyed_views():
    """Every PdfPane tab of every window, transient ones included."""
    for window in sublime.windows():
        for view in window.views(include_transient=True):
            if view.settings().get("pdf_pane_path"):
                yield view


def _buffer_views(view):
    """Every view of `view`'s buffer (core/viewer.py's buffer_views)."""
    buffer = getattr(view, "buffer", None)
    views = buffer().views() if buffer is not None else []
    return views or [view]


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
        if type(mark) is list and len(mark) == 2 \
                and all(type(part) is str for part in mark) \
                and mark[0] == token:
            found = True
        else:
            settings.erase(SAVE_OPEN)
    return found


def _detach(view, name):
    """Take a PdfPane tab off its PDF, so that no save can write the page
    lines over the document while no PdfPane listener is registered (rig
    finding G: Save All while PdfPane is off replaced the PDF with them).
    `name` is what the give back retargets it to, recorded first, so that
    a raise later still leaves the tab marked. Each step on its own."""
    settings = view.settings()
    path = settings.get("pdf_pane_path")
    # The Save As dialog prefills from the caption: never the PDF's name.
    caption = os.path.basename(path) + OFF
    if _marked(view):
        # A save of its buffer is open (S-3): it keeps its name, wherever
        # that save put it.
        steps = (lambda: view.set_name(caption),
                 lambda: settings.set(CAPTION_MARK, True))
    elif view.file_name() is None:
        return                          # nothing a save could hit
    else:
        steps = (lambda: settings.set(DETACHED, name or path),
                 lambda: view.retarget(""),
                 lambda: view.set_name(caption),
                 lambda: view.assign_syntax(PLAIN_TEXT))
    for step in steps:
        try:
            step()
        except Exception:
            traceback.print_exc()


def _detach_all(names):
    """Every tab, each on its own: one that raises does not keep the next
    one attached."""
    for view in list(_keyed_views()):
        try:
            _detach(view, names.get(view.id()))
        except Exception:
            traceback.print_exc()


def _give_back_name(view):
    """core/pdfpane.py's give_back_name, for a load with no core to ask:
    the tab's own name, unless that names no document (no name, REFUSAL, a
    save's temp file), and then its PDF."""
    name = view.file_name()
    if not name or name == REFUSAL or (
            os.path.dirname(name) == tempfile.gettempdir()
            and os.path.basename(name).startswith(TEMP_PREFIXES)):
        return view.settings().get("pdf_pane_path")
    return name


def _give_back_names():
    """{view id: the name to give back}, asked of the live core while it
    lives (D-2'), and before anything of it stops; with none, by its rule
    here."""
    ask = _core.pdfpane.give_back_name if _core is not None \
        else _give_back_name
    names = {}
    for view in _keyed_views():
        try:
            names[view.id()] = ask(view)
        except Exception:
            traceback.print_exc()
            names[view.id()] = view.settings().get("pdf_pane_path")
    return names


def _give_back_all():
    """D-3: every detached tab gets its name back, its caption and its
    syntax, FIRST in plugin_loaded (the guard is registered already), before
    anything that can return early -- a missing PDF, no renderer (J-7). A
    tab left named under the off caption gets its PDF's name, unless it is
    stuck (S-6)."""
    for view in list(_keyed_views()):
        settings = view.settings()
        mark = settings.get(DETACHED)
        if mark is None:
            steps = (lambda: _core.viewer.give_back_caption(view),)
        else:
            name = mark if isinstance(mark, str) \
                else settings.get("pdf_pane_path")
            steps = (lambda: view.retarget(name),
                     lambda: view.set_name(""),
                     lambda: view.assign_syntax(_core.viewer.page_syntax()),
                     lambda: settings.erase(DETACHED))
        for step in steps:
            try:
                step()
            except Exception:
                traceback.print_exc()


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


# ------------------------------------------------------------------ hooks

def plugin_loaded():
    if _core is None:
        print("PdfPane: the code did not import, so every PdfPane tab stays "
              "off its PDF until it does.\n" + _error)
        _detach_all(_give_back_names())     # restored tabs come back named
        sublime.status_message("PdfPane: the code did not import -- see the "
                               "console")
        return
    _step(_give_back_all)
    try:
        for module in _core.HOOKED:
            module.plugin_loaded()
    except Exception:
        traceback.print_exc()
        _detach_all(_give_back_names())
        sublime.status_message("PdfPane: the code did not start -- see the "
                               "console")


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
    if not _step(_vouched, False):
        names = _step(_give_back_names, {})
        _step(lambda: _detach_all(names))
    if _core is not None:
        for module in reversed(_core.HOOKED):
            _step(module.plugin_unloaded)
    # Stopped: a second unload of this dict (a re-run of this file that
    # raised leaves the old one in place for Sublime's next save) must not
    # stop it again.
    _core = None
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
