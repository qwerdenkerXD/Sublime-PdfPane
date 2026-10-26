"""PdfPane's one plugin module: the only top-level .py in the package.

Sublime's loader imports every top-level .py of a package as a plugin, and
re-runs one in place when it is saved or changes on disk (reload_plugin ->
importlib.reload). Every other module lives in core/, which the loader never
imports, saved or changed (rig M1, 2026-10-18). So Sublime starts, re-runs
and stops exactly one module, and that module starts and stops the whole of
core/ as one GENERATION:

    top level         import core fresh, and put the classes it defines here,
                      where the loader looks for them. On failure keep
                      nothing and say so.
    plugin_loaded     start the generation.
    plugin_unloaded   stop the generation, then forget it: its modules leave
                      sys.modules by identity, so the next import is whole.

Nothing here may depend on core/ importing: this file is what still runs
when core/ does not.
"""
import importlib
import sys
import traceback

import sublime
import sublime_plugin

PACKAGE = __package__
CORE = PACKAGE + ".core"

# A re-run of this file is over the same module dict. The classes the last
# run exported must not survive into this run, or a class that is gone from
# core/ would be registered again (load_module reads this dict).
for _name in globals().pop("_exported", ()):
    globals().pop(_name, None)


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


def plugin_loaded():
    if _core is None:
        print("PdfPane: the code did not import.\n" + _error)
        sublime.status_message("PdfPane: the code did not import -- see the "
                               "console")
        return
    try:
        for module in _core.HOOKED:
            module.plugin_loaded()
    except Exception:
        traceback.print_exc()
        sublime.status_message("PdfPane: the code did not start -- see the "
                               "console")


def plugin_unloaded():
    global _core
    if _core is not None:
        for module in reversed(_core.HOOKED):
            try:
                module.plugin_unloaded()
            except Exception:
                traceback.print_exc()
    # Stopped: a second unload of this dict (a re-run of this file that
    # raised leaves the old one in place for Sublime's next save) must not
    # stop it again.
    _core = None
    _forget_generation(_package())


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
