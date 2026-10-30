"""The reload's routes, for probes that run the save net's model across a
generation of core/ (SUB+, tools/harness/savenet_probe.py).

boot.py is loaded through the harness's model of Sublime's loader
(sublime_plugin.py: reload_plugin, unload_plugin, load_plugin), so its
_vouched() finds the reload_plugin frame as it does in Sublime:

    start()     boot.py's first load
    vouched()   Sublime's reload of boot.py with its bytes unchanged
    off_on()    PdfPane disabled and enabled: unload_plugin, load_plugin

`order` is the unload's: "314" (the module popped first, 4213's py314) or
"33" (its plugin_unloaded first). After a route the probe's names point at
the new generation's modules only once install() has rebound them, with the
probe's patches on them again.
"""
import sys

import sublime_plugin

PKG = "PdfPane"
BOOT = PKG + ".boot"
NAMES = ("viewer", "pdfpane", "renderer", "savenet")


def live():
    """(viewer, pdfpane, renderer, savenet) of the live generation."""
    return tuple(sys.modules["%s.core.%s" % (PKG, name)] for name in NAMES)


def start():
    sublime_plugin.load_plugin(BOOT)
    return live()


def _in_order(order, route):
    sublime_plugin.POP_FIRST[0] = order == "314"
    try:
        route()
    finally:
        sublime_plugin.POP_FIRST[0] = True


def vouched(order="314"):
    _in_order(order, lambda: sublime_plugin.reload_plugin(BOOT))


def off_on(order="314"):
    def route():
        sublime_plugin.unload_plugin(BOOT)
        sublime_plugin.load_plugin(BOOT)
    _in_order(order, route)


ROUTES = {"vouched": vouched, "off/on": off_on}


def install(ns):
    """Every module-level patch of the probe whose namespace is `ns`, on the
    live generation, and its names rebound to it: V, P, R, savenet and the
    listener instance L. Now, and on every later generation as it starts,
    before its plugin_loaded (sublime_plugin.BEFORE_LOADED): it then finds
    the probe's backend there, as the probe's own Viewers do, and starts
    no discovery."""
    def starting(module):
        if module.__name__ == BOOT and getattr(module, "_core", None):
            _install(ns)
    sublime_plugin.BEFORE_LOADED[:] = [starting]
    _install(ns)


def _install(ns):
    V, P, R, savenet = live()
    ns.update(V=V, P=P, R=R, savenet=savenet)
    # The probe's backend wraps a real one, whose errors (PasswordRequired,
    # DamagedDocument) the new generation catches by its own classes: the
    # real one is made anew by its renderer.
    backend = ns["BACKEND"]
    if type(backend.real) is not R.MuPdfBackend:
        backend.real = ns["REAL"] = R.detect_backend("mupdf")
    V._backend = backend
    V.sync_scheme = lambda view: None       # the colour scheme: not the net
    V.on_windows = lambda: ns["WINDOWS"][0]
    start_viewer = V.Viewer.start

    def counting_start(self, *args, **kwargs):
        ns["STARTS"].append(self.view.id())
        return start_viewer(self, *args, **kwargs)
    V.Viewer.start = counting_start
    savenet.why_unwritable = ns["why_unwritable"]
    savenet.hold = ns["_hold_in_model"]
    savenet.holds = ns["_holds_in_model"]
    savenet.release = ns["_release_in_model"]
    savenet.hold_for_append = ns["_hold_for_append_in_model"]
    savenet.on_local_fixed_volume = ns["_local_in_model"]
    if getattr(savenet, "writes_denied", None) is not None:  # 15b's revert
        savenet.writes_denied = ns["_writes_denied_in_model"]
    savenet.names_the_pdf = ns["_names_in_model"]
    savenet.identity_answer = ns["_identity_in_model"]
    ns["L"] = P.PdfPaneListener()


def restart():
    """A Sublime restart: no unload comes at an exit (P-7), and the new
    plugin host imports everything fresh, its sublime_plugin knowing
    nothing of the last one (_views_seen, the process token, every
    registered class). The old host's Viewers die with it: its generation is
    shut down, so no worker of it runs on."""
    old = sys.modules.get(PKG + ".core.viewer")
    if old is not None:
        old.shutdown()
    for name in [n for n in sys.modules
                 if n == BOOT or n == PKG + ".core"
                 or n.startswith(PKG + ".core.")]:
        sys.modules.pop(name)
    package = sys.modules.get(PKG)
    if package is not None:
        for name in [n for n in vars(package)
                     if n == "core" or n.startswith("_pdfpane")]:
            delattr(package, name)
    for name in [n for n in vars(sublime_plugin)
                 if n.startswith("_pdfpane")]:
        delattr(sublime_plugin, name)
    for registry in (sublime_plugin.application_command_classes,
                     sublime_plugin.window_command_classes,
                     sublime_plugin.text_command_classes,
                     sublime_plugin.listeners):
        del registry[:]
    sublime_plugin.load_plugin(BOOT)
