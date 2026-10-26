"""PdfPane's code, every module of it.

Sublime's loader imports only the TOP-LEVEL .py files of a package as
plugins, and re-runs one in place when it is saved. Nothing in this folder is
top level, so Sublime never imports, re-runs or unloads any of it on its own:
boot.py is the package's one plugin module, imports this package at its own
top level, and is the only way code here starts or stops. A whole generation
of these modules is imported together and retired together (boot.py).

Importing this package imports every module (the three below import the
rest; test_wiring pins that none is left out), so an import that succeeds
has compiled and run the top level of all of them.
"""
import sys

import sublime_plugin

from . import pdfpane
from . import printing
from . import selfcheck

#: The modules this package imports itself; they import the rest.
ROOTS = (pdfpane, printing, selfcheck)

#: The modules with plugin_loaded / plugin_unloaded, in the order Sublime
#: called them while they were top level (alphabetical).
HOOKED = (pdfpane, printing)

_BASES = tuple(getattr(sublime_plugin, name) for name in (
    "ApplicationCommand", "WindowCommand", "TextCommand", "EventListener",
    "ViewEventListener", "TextChangeListener")
    if hasattr(sublime_plugin, name))


def plugins():
    """{name: class} of every command and listener defined in ANY module of
    this generation (attack scope S-3: a hardcoded list let a class in
    another module go unregistered), for boot.py to put in its own
    namespace, where Sublime's loader looks for them.

    The loader's own rule (sublime_plugin.load_module): a public class that
    is a subclass of one of the bases. Defined in that module, so an import
    of a class into another module does not list it twice. Two classes of
    one name would be one command in Sublime's registry, chosen by load
    order; here it is an ImportError.

    "This generation" is what sys.modules holds under this package's name
    while it is imported: boot.py imports it, and calls this, only where no
    other generation is there."""
    found = {}
    prefix = __name__ + "."
    modules = sorted((name, module) for name, module in sys.modules.items()
                     if name.startswith(prefix))
    for module_name, module in modules:
        for name, obj in vars(module).items():
            if (name.startswith("_") or not isinstance(obj, type)
                    or obj in _BASES or not issubclass(obj, _BASES)
                    or obj.__module__ != module.__name__):
                continue
            if name in found:
                raise ImportError("PdfPane: two classes named %s (%s, %s)"
                                  % (name, found[name].__module__,
                                     module.__name__))
            found[name] = obj
    return found
