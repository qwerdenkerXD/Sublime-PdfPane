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

A save of a .py under core/ reloads by itself (folder installs only, T-1 to
T-10): once no save is in flight, the next UI tick imports the new
generation BESIDE the live one. If that fails, nothing changes and a status
line says why. If it succeeds, the generation is staged, this file's
modification time is moved (os.utime: its bytes never change), and
Sublime's own reload of it follows and uses the stage. Only Sublime's own
reload refreshes the command instances its C++ side holds:
sublime_plugin.reload_plugin called from Python leaves the palette, the
menus and the keys on the stopped generation (rig M2, 2026-10-18).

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
import time
import traceback
import uuid

import sublime
import sublime_plugin

PACKAGE = __package__
CORE = PACKAGE + ".core"
BOOT_FILE = os.path.abspath(__file__)
ROOT = os.path.dirname(BOOT_FILE)
CORE_DIR = os.path.join(ROOT, "core")
#: Only a folder install has a boot.py whose bytes can be read again, and a
#: file under core/ to save; a .sublime-package has neither.
FOLDER_INSTALL = os.path.isfile(BOOT_FILE) and os.path.isdir(CORE_DIR)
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
#: On the package object too: a trial import's generation, staged for the
#: reload its touch asks for (T-4, T-7); the load count when this file was
#: last touched, and how many times plugin_loaded has run (T-3).
STAGED = "_pdfpane_staged"
TOUCHED = "_pdfpane_touched"
LOADS = "_pdfpane_loads"
#: The least a touch moves the time by (T-6): a filesystem with 2 s
#: resolution (FAT) would otherwise round a touch inside the same 2 s to no
#: change.
TOUCH_STEP_NS = 2 * 10 ** 9
REFUSAL_FOLDER = "pdfpane-not-saved"
REFUSAL_LEAF = "not-saved"
DECOY_PREFIX = "pdfpane-save-"
COPY_PREFIX = "pdfpane-saveas-"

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
#: The saves in flight (T-2'): view ids with an on_pre_save and no
#: on_post_save yet; and whether a save under core/ has asked for a reload
#: that has not run. Kept across a re-run of this file (the same dict) ONLY
#: after a vouched unload that is the first since a load (T-2''): there a
#: save can be in flight across the re-run (rig M2'); after any other
#: unload a counted save whose on_post_save never reached this dict would
#: stall every core save for good (attack S-7).
_keep = globals().pop("_keep_saving", False)
_saving = globals().get("_saving", set()) if _keep else set()
_wanted = globals().get("_wanted", False) if _keep else False
_queued = False


def _package():
    return sys.modules.get(PACKAGE)


def _core_modules():
    """{name: module} of every core module in sys.modules."""
    return {name: module for name, module in list(sys.modules.items())
            if name == CORE or name.startswith(CORE + ".")}


def _core_files():
    """What an import of core/ reads: (path, mtime_ns, size) of each .py,
    its path relative to core/."""
    found = []
    for root, dirs, files in os.walk(CORE_DIR):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in files:
            if name.endswith(".py"):
                st = os.stat(os.path.join(root, name))
                found.append((os.path.relpath(os.path.join(root, name),
                                              CORE_DIR),
                              st.st_mtime_ns, st.st_size))
    return sorted(found)


def _stage_is_current(package):
    """Is there a staged generation of exactly what core/ holds now, its
    modules still the ones in sys.modules?"""
    staged = package.__dict__.get(STAGED) if package is not None else None
    if staged is None or not FOLDER_INSTALL:
        return False
    try:
        same = staged["files"] == _core_files()
    except OSError:
        return False
    return same and all(sys.modules.get(name) is module
                        for name, module in staged["modules"].items())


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


def _same_files(staged):
    try:
        return staged["files"] == _core_files()
    except OSError:
        return False


def _host_of(core):
    """The core/host.py a generation runs on: the one its pdfpane imported
    (`core.host` is there only when host.py itself was imported fresh)."""
    return core.pdfpane.sublime


def _import_core():
    """(core, plugins, None), or (None, {}, traceback) with nothing left.

    Runs only where no generation is live (at a start, after an unload).
    The generation a trial import staged is used if core/ is still exactly
    what it read and its modules are still in sys.modules (T-7): the code
    that was tested, imported once. Otherwise every core module there is
    left over and goes, and core/ is imported fresh; and if that fails while
    a stage exists, the stage runs -- tested code, whole as of its files --
    rather than detach after "the running code stays" was said (T-7'). The
    stage's record is taken either way."""
    package = _package()
    staged = package.__dict__.pop(STAGED, None) if package else None
    stage = dict(staged["modules"]) if staged else {}
    current = staged is not None and FOLDER_INSTALL and _same_files(
        staged) and all(sys.modules.get(name) is module
                        for name, module in stage.items())
    try:
        if current:
            core = stage[CORE]
        else:
            for name in _core_modules():
                sys.modules.pop(name, None)
            try:
                core = importlib.import_module(CORE)
            except Exception:
                if not stage:
                    raise
                print("PdfPane: the files changed after the last good save "
                      "and do not import; running that save's code.\n"
                      + traceback.format_exc())
                for name in _core_modules():
                    sys.modules.pop(name, None)
                sys.modules.update(stage)
                core = stage[CORE]
                setattr(package, "core", core)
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


_core, _plugins, _error = _import_core()
globals().update(_plugins)
_exported = list(_plugins)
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
        # for its write's destination was fixed at its pre (BX-8); the off
        # caption and Plain Text, so no box asks for the page syntax while
        # PdfPane is off. The caption may clear the name (SG R-12: on 4213
        # a changed caption cleared file_name()), which is safe: a nameless
        # tab is nothing a save could hit.
        # A plain set_name: viewer.caption's keep_name=False (K-2), which
        # boot.py has to say itself, for it runs with no core too.
        _each(views, lambda view: view.set_name(caption))
        _each(views, lambda view: view.settings().set(CAPTION_MARK, True))
        _each(views, lambda view: view.assign_syntax(PLAIN_TEXT))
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
            _each(views, lambda view: view.assign_syntax(PLAIN_TEXT))
            return
    elif not any(view.settings().get(DETACHED) for view in views):
        # Nothing a save could hit, so no record; the caption's mark, so
        # that the next load gives the caption back (S-6's end). A buffer
        # an earlier unload detached has its record, whose give back is
        # the caption's too: the mark would put the PDF's name on the tab
        # even where that give back fails.
        _each(views, lambda view: view.settings().set(CAPTION_MARK, True))
    _each(views, lambda view: view.set_name(caption))
    _each(views, lambda view: view.assign_syntax(PLAIN_TEXT))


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
    back, in name_tab's order -- the caption first, then the name -- then
    the page syntax, and only once it is named again are the records
    erased. A view left under the off caption gets its PDF's name back.
    A stuck buffer is left alone (S-4), and this, its first meeting with the
    new generation, gives it the stuck caption and line (S-6, F24)."""
    if _core.viewer.stuck(views[0]):
        _core.viewer.say_stuck(views[0])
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
        _each(views, lambda view: view.set_name(""))
        try:
            owner.retarget(name)
        except Exception:
            traceback.print_exc()
        if name is not None and owner.file_name() == name:
            _each(views, lambda view: view.assign_syntax(
                _core.viewer.page_syntax()))
            _each(views, lambda view: view.settings().erase(DETACHED))
        else:
            print("PdfPane: could not give %s its name back -- the next "
                  "load tries again" % name)
    _each(views, _core.viewer.give_back_caption)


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


# ------------------------------------------------------------------ hooks

def plugin_loaded():
    globals()["_unloaded_since_load"] = False
    package = _package()
    answered = False
    if package is not None:
        loads = getattr(package, LOADS, 0)
        # The load a touch asked for: the one after the count it recorded.
        answered = package.__dict__.pop(TOUCHED, None) == loads
        setattr(package, LOADS, loads + 1)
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
        if answered:
            sublime.status_message("PdfPane: the new code runs")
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
    # T-2'': the saves in flight cross the re-run only after a vouched
    # reload that is the first unload since a load; a second unload without
    # a load means no PdfPaneCodeSaved was registered meanwhile, and an
    # on_post_save may have gone uncounted (attack S-7).
    globals()["_keep_saving"] = vouched and not globals().get(
        "_unloaded_since_load", False)
    globals()["_unloaded_since_load"] = True
    _step(lambda: _hand_over(vouched))
    if not vouched:
        _step(_detach_all)
    if _core is not None:
        for module in reversed(_core.HOOKED):
            _step(module.plugin_unloaded)
        _step(_core.renderer.release_scratch)       # G-5
        _step(lambda: setattr(_package(), DEAD, _host_of(_core).GENERATION))
    # Stopped: a second unload of this dict (a re-run of this file that
    # raised leaves the old one in place for Sublime's next save) must not
    # stop it again.
    _core = None
    _step(lambda: _forget_generation(_package()))
    if not vouched:
        _step(lambda: _forget_staged(_package()))       # T-9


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


def _forget_staged(package):
    """T-9: an unload that is not the touch's reload (a disable, a removal,
    an edit of this file) leaves no staged generation behind: while PdfPane
    is off, no core module stays in sys.modules."""
    staged = package.__dict__.pop(STAGED, None) if package else None
    if staged is None:
        return
    for name, module in staged["modules"].items():
        if sys.modules.get(name) is module:
            sys.modules.pop(name, None)
    if package.__dict__.get("core") is staged["modules"].get(CORE):
        del package.core


# ------------------------------------------------------ the automatic reload

def _is_core_source(path):
    """T-1: a .py whose real path is under core/'s, in a folder install."""
    if not FOLDER_INSTALL or not path or not path.endswith(".py"):
        return False
    real = os.path.normcase(os.path.realpath(path))
    root = os.path.normcase(os.path.realpath(CORE_DIR))
    return real.startswith(root + os.sep)


def _boot_is_dirty():
    """Is this file open with unsaved changes? Moving its time then would
    meet his edit with Sublime's "changed on disk" question; his own save
    of it reloads everything anyway (T-3 (b))."""
    mine = os.path.normcase(os.path.realpath(BOOT_FILE))
    for window in sublime.windows():
        for view in window.views():
            name = view.file_name()
            if name and view.is_dirty() and \
                    os.path.normcase(os.path.realpath(name)) == mine:
                return True
    return False


class PdfPaneCodeSaved(sublime_plugin.EventListener):
    """A save of a .py under core/ reloads PdfPane: the developer's only
    reload short of a restart (there is no command, by his decision).

    THE ORDER, measured on 4213 (rig M2', 2026-10-18): Save All's
    on_post_window_command returns BEFORE any save; then each buffer's
    on_pre_save and on_post_save come as separate UI events, and a
    set_timeout(..., 0) queued in one buffer's on_post_save runs between
    the NEXT buffer's on_pre_save and on_post_save. So no tick is "after
    the Save All", and no event says a Save All has ended. What is
    knowable is whether a save is in flight: the reload is asked for only
    when none is (T-2'), and is idempotent when it runs again (T-3'). It
    counts saves and guards none."""

    def on_pre_save(self, view):
        _saving.add(view.id())

    def on_post_save(self, view):
        global _wanted
        _saving.discard(view.id())
        if _is_core_source(view.file_name()):
            _wanted = True
        if _wanted and not _saving:
            _queue_tick()

    def on_close(self, view):
        # A view that goes with its save unfinished must not hold the
        # reload back for good (not observed: every pre has its post).
        _saving.discard(view.id())
        if _wanted and not _saving:
            _queue_tick()


def _queue_tick():
    """T-2: the next UI tick, the one deferral -- not a timer: it waits for
    no duration. It leaves the save's own callback loop, which Sublime's
    reload would edit."""
    global _queued
    if not _queued:
        _queued = True
        sublime.set_timeout(_tick, 0)


def _tick():
    global _queued, _wanted
    _queued = False
    if globals().get("_unloaded_since_load", False):
        # A tick queued before an off runs on this dead dict: it must not
        # trial-import, stage or touch while PdfPane is off (T-9). A vouched
        # reload re-runs this dict and its plugin_loaded clears the flag.
        return
    if _saving or not _wanted:
        # A save began in between (the next buffer of a Save All): its own
        # on_post_save asks again when it ends.
        return
    _wanted = False
    _reload()


def _say(message, detail=""):
    print(message + ("\n" + detail if detail else ""))
    sublime.status_message(message)


def _reload():
    """T-3: the trial import first (T-3'': a broken core is said as such
    even while this file is dirty); then no touch while this file has
    unsaved changes; then the touch. Idempotent (T-3'): a stage of exactly
    what core/ holds now means its touch is on its way."""
    package = _package()
    if package is None or _stage_is_current(package):
        return
    error = _trial_import()
    if error is not None:
        _say("PdfPane: the new code did not load -- the running code stays "
             "(see the console)", error)
        return
    if _boot_is_dirty():
        _say("PdfPane: boot.py has unsaved changes -- save it to run the new "
             "code")
        return
    try:
        _touch_self()
    except OSError as e:
        _say("PdfPane: could not touch boot.py (%s) -- restart Sublime to "
             "run the new code" % e)
        return
    package.__dict__[TOUCHED] = getattr(package, LOADS, 0)
    # Said now and answered by the load ("the new code runs"); a watcher
    # that misses the touch leaves this line unanswered, and nothing claims
    # more than that (no wait, no judgement at a later event).
    sublime.status_message("PdfPane: loading the new code...")


def _trial_import():
    """T-4: import a new generation beside the live one, check its classes
    as the loader will (L-9), and stage it for the reload that follows.
    None when it imported, else the traceback, with sys.modules, the
    package's core and any earlier stage as they were. The live generation
    keeps running meanwhile: none of its code finds a sibling through
    sys.modules (pinned), so the stage is unreachable from it (T-5)."""
    package = _package()
    old = _core_modules()
    old_attr = package.__dict__.get("core")
    old_staged = package.__dict__.get(STAGED)
    for name in old:
        sys.modules.pop(name)
    try:
        files = _core_files()               # before the import reads them
        _check_like_loader(importlib.import_module(CORE).plugins())
    except Exception:
        error = traceback.format_exc()
        for name in _core_modules():
            sys.modules.pop(name)
        sys.modules.update(old)
        if old_attr is None:
            package.__dict__.pop("core", None)
        else:
            package.core = old_attr
        if old_staged is not None:
            package.__dict__[STAGED] = old_staged
        return error
    package.__dict__[STAGED] = {"modules": _core_modules(), "files": files}
    return None


def _touch_self():
    """T-6: move this file's modification time forward, never its bytes, so
    that Sublime's watcher reloads it (rig M1: a change on disk reloads a
    top-level plugin in about 0.11 s; M2' B: an mtime-only change too).
    Raises OSError when it cannot, or when the filesystem kept the old
    time."""
    before = os.stat(BOOT_FILE).st_mtime_ns
    when = max(time.time_ns(), before + TOUCH_STEP_NS)
    os.utime(BOOT_FILE, ns=(os.stat(BOOT_FILE).st_atime_ns, when))
    if os.stat(BOOT_FILE).st_mtime_ns == before:
        raise OSError("its time did not change")

