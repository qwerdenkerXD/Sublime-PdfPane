import importlib
import re
import sys
import traceback


def _command_name(cls):
    """As Sublime derives it (sublime_plugin.Command.name): FooBarCommand
    -> foo_bar."""
    name = re.sub(r"(?<!^)(?=[A-Z])", "_", cls.__name__).lower()
    return name[:-8] if name.endswith("_command") else name


class TextCommand:
    def __init__(self, view=None): self.view = view
    def name(self): return _command_name(type(self))
class WindowCommand:
    def __init__(self, window=None): self.window = window
    def name(self): return _command_name(type(self))
class ApplicationCommand: pass
class CommandInputHandler:
    """As the real one: every hook a no-op until a subclass gives one."""
    def preview(self, value): return None
    def confirm(self, value): pass
    def cancel(self): pass
class ListInputHandler(CommandInputHandler):
    pass
class EventListener: pass
class ViewEventListener:
    def __init__(self, view=None): self.view = view
# As the real module keeps them (sublime_plugin.all_callbacks): every
# EventListener with the handler, in load order -- what the declined-reload
# rule's (b) reads for a saver's place against PdfPane's (design 1.5).
all_callbacks = {"on_deactivated_async": []}
# As the real module: True from on_api_ready on, for every later load. Every
# probe models a host past its start; a row that models a start sets the
# module's own flag (R-START, native_probe's new_start).
api_ready = True
# Every TextCommand class registered, in load order, as the real module
# keeps them: printing.py walks it to find the html_print it hands on to.
# Empty here unless a probe fills it.
text_command_classes = []


# -- the loader: a model of 4213's (sublime_plugin.py, lines 256-440) --------
#
# Its three entry points, enough for boot.py: reload_plugin (Sublime's reload
# of a top-level module: the unload, importlib.reload, the load, with no
# event in between), unload_plugin and load_plugin (an off and an on).
# tools/harness/boot_probe.py runs Sublime's real file instead; this is what
# a probes.sh probe has without it (tools/harness/reloads.py).

application_command_classes = []
window_command_classes = []
listeners = []                  # every EventListener instance registered
#: 4213's py314 unload_plugin pops the module first, then runs its
#: plugin_unloaded; the py33 order is the other way round.
POP_FIRST = [True]
#: Called with a module after its classes are registered and before its
#: plugin_loaded: where a probe puts its patches on a new generation, as it
#: starts (tools/harness/reloads.py). Sublime has no such hook.
BEFORE_LOADED = []


def unload_module(module):
    plugin_unloaded = getattr(module, "plugin_unloaded", None)
    if plugin_unloaded is not None:
        try:
            plugin_unloaded()
        except Exception:
            traceback.print_exc()
    for plugin in module.__dict__.pop("__plugins__", ()):
        for registry in (application_command_classes,
                         window_command_classes, text_command_classes):
            if plugin in registry:
                registry.remove(plugin)
        listeners[:] = [obj for obj in listeners if type(obj) is not plugin]
        for registered in all_callbacks.values():
            registered[:] = [obj for obj in registered
                             if type(obj) is not plugin]


def load_module(module):
    plugins = []
    for name, obj in list(module.__dict__.items()):
        if name.startswith("_") or not isinstance(obj, type):
            continue
        for base, registry in ((ApplicationCommand,
                                application_command_classes),
                               (WindowCommand, window_command_classes),
                               (TextCommand, text_command_classes)):
            if issubclass(obj, base) and obj is not base:
                registry.append(obj)
                plugins.append(obj)
        if issubclass(obj, EventListener) and obj is not EventListener:
            listener = obj()
            listeners.append(listener)
            for name, registered in all_callbacks.items():
                if hasattr(listener, name):
                    registered.append(listener)
            plugins.append(obj)
    if plugins:
        module.__plugins__ = plugins
    for hook in BEFORE_LOADED:
        hook(module)
    plugin_loaded = getattr(module, "plugin_loaded", None)
    if plugin_loaded is not None:
        try:
            plugin_loaded()
        except Exception:
            traceback.print_exc()


def reload_plugin(modulename):
    module = sys.modules.get(modulename)
    if module is not None:
        unload_module(module)
        module = importlib.reload(module)
    else:
        module = importlib.import_module(modulename)
    load_module(module)


def unload_plugin(modulename):
    if modulename not in sys.modules:
        return
    if POP_FIRST[0]:
        unload_module(sys.modules.pop(modulename))
    else:
        unload_module(sys.modules[modulename])
        del sys.modules[modulename]


def load_plugin(modulename):
    load_module(importlib.import_module(modulename))
