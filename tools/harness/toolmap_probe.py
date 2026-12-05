"""The tool map's viewer half (design rev 10.1, step 4: ~/.claude-scratch/
pdfpane/tool-map/design.md and the revs it keeps): each PDF's tools are its
location's, looked up per location, and read by every reader. Rows R8
(R-LOOK's keys), R9 (W4: the hand-over inline or deferred), R12 (W8:
rebuild_views per tab), R13 and T34'' (W9a, RL3: a wake waiting for its
location), T3/T22/T55 (R-READERS), T10 (the carry), T23 (R-VALID), T39 (one
hop: X's native candidates), T58 (a share's answer). The renderer's rows are
tests/test_renderer.py's TestToolMap; the save's savenet_probe's T14.

The fake Sublime is matches_probe's, as sleep_probe's. A WSL distribution is
faked at renderer.location -- a file named "deb-..." lies inside WSL's
Debian, "arch-..." inside Arch -- and a lookup at viewer.resolve (renderer's, by name), which
answers per distribution with a fake backend, or holds until released.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 toolmap_probe.py
"""
import contextlib
import io
import os
import shutil
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
_src = open(os.path.join(HERE, "matches_probe.py")).read()
_src = _src[:_src.index('@row("L1")')]
sys.argv[1:] = []                       # matches_probe's ONLY: none
exec(compile(_src, "matches_probe_head", "exec"))

FAIL = []
FakeWindow.project_data = lambda self: None


def _select_sheets(self, sheets):
    ids = {sheet.id() for sheet in sheets}
    for group, views in self.groups.items():
        self.selected[group] = {v.id() for v in views if v.id() in ids}


if not hasattr(FakeWindow, "select_sheets"):
    FakeWindow.select_sheets = _select_sheets


def check(label, ok, detail=""):
    print("%-72s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


def wait(until, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        sublime.drain()
        if until():
            return True
        time.sleep(0.005)
    sublime.drain()
    return until()


class Tool(GeometryBackend):
    """A location's backend, named for its place; its geometry reads
    counted."""

    def __init__(self, place, n=6):
        GeometryBackend.__init__(self, n=n)
        self.place = place
        self.read = []
        self.tools = {"mutool": R.ToolSpec(
            "mutool", R.wsl_argv(place, "mutool") if place != "native"
            else ["mutool"], "wsl" if place != "native" else "native",
            "mutool 1.23.10")}

    def geometry(self, path, password=None, progress=None):
        self.read.append(os.path.basename(path))
        return GeometryBackend.geometry(self, path, password, progress)


def fake_location(path):
    name = os.path.basename(path or "")
    if name.startswith("deb-"):
        return "debian", "Debian"
    if name.startswith("arch-"):
        return "arch", "Arch"
    return R.NATIVE, ""


class Lookups:
    """renderer.resolve, faked: each run recorded by its plan's distro
    (None: this system's), answered with TOOLS[distro]; a distro in
    `held` waits until released."""

    def __init__(self):
        self.runs = []
        self.held = {}
        self.tools = {}

    def __call__(self, plan):
        distro = plan.get("distro")
        self.runs.append(distro)
        gate = self.held.get(distro)
        if gate is not None:
            gate.wait(10)
        backend = self.tools.get(distro)
        return R.Resolution(backend, None if backend else "none here", [], [])

    def hold(self, distro):
        self.held[distro] = threading.Event()

    def release(self, distro):
        self.held.pop(distro).set()


LOOKUPS = Lookups()
R.location = fake_location
V.resolve = LOOKUPS


def fresh_world(native=None):
    """No Viewer, no location looked up but this system's (answered with
    `native`), nothing tried."""
    for v in list(V.VIEWERS.values()):
        try:
            v.close()
        except Exception:
            pass
    V.VIEWERS.clear()
    V._tried.clear()
    V._carried.clear()
    V._tried_before.clear()
    V._viewed_before.clear()
    V.CLOSED.clear()
    sublime._windows[:] = []
    sublime._made[:] = []
    sublime._pending[:] = []
    del sublime._delayed[:]
    V._ticking = False
    V._LOCATIONS.clear()
    V._backend, V._backend_error = native, None if native else "none here"
    V._discovery_started, V._discovery_key = True, None
    V._share, V._cross_distro = None, None
    LOOKUPS.runs[:] = []
    LOOKUPS.held.clear()
    LOOKUPS.tools = {"Debian": Tool("Debian"), "Arch": Tool("Arch")}


def asleep(view):
    v = V.for_view(view)
    return v is not None and bool(getattr(v, "asleep", None))


def loaded(view):
    v = V.for_view(view)
    return v is not None and v.layout is not None


def window_of(names, front):
    window = FakeWindow()
    views = {}
    for name in names:
        view, _path = pdf_view(name)
        window.add(view, select=(name == front))
        views[name] = view
    sublime._made[:] = []
    if front is not None:
        window._front = views[front]
        window._focused = views[front]
    return window, views


@contextlib.contextmanager
def windows():
    real = sys.platform
    sys.platform = "win32"
    try:
        yield
    finally:
        sys.platform = real


settings = V.settings()


# ======================================================================= R8
fresh_world(Tool("native"))
debian = V.location_named("debian", "Debian")
seen = []
V.with_backend_for(os.path.join(TMP, "deb-a.pdf"), lambda: seen.append(1))
wait(lambda: seen)
V.with_backend_for(os.path.join(TMP, "deb-b.pdf"), lambda: seen.append(2))
wait(lambda: len(seen) == 2)
check("R8 Debian looked up at its first need, once; this system's never",
      LOOKUPS.runs == ["Debian"] and debian.backend is not None,
      repr(LOOKUPS.runs))
with windows():
    V._discovery_started = False
    V.discover_backend()                # this system's own run, its key
    wait(lambda: len(LOOKUPS.runs) == 2)
    V._cross_distro = "Debian"          # its cross step named Debian
    V._discovery_key = V._plan(V._NATIVE)[1]
    del LOOKUPS.runs[:]
    V.discover_all(force=True)          # nothing changed
    sublime.drain()
    unchanged = list(LOOKUPS.runs)
    settings.set("wsl_mutool_paths", {"Debian": "/opt/m/mutool"})
    try:
        V.discover_all(force=True)
        wait(lambda: len(LOOKUPS.runs) >= 2)
        sublime.drain()
        both = sorted(str(r) for r in LOOKUPS.runs)
        del LOOKUPS.runs[:]
        settings.set("wsl_mutool_paths", {"Debian": "/opt/m/mutool",
                                          "Arch": "/opt/a/mutool"})
        V.discover_all(force=True)
        sublime.drain()
        arch = list(LOOKUPS.runs)
    finally:
        settings.erase("wsl_mutool_paths")
check("R8 an unchanged key starts no run (master's guard, per location)",
      unchanged == [], repr(unchanged))
check("R8 Debian's entry changed: Debian and this system's side (its cross "
      "step read it) look again",
      both == ["Debian", "None"], repr(both))
check("R8 Arch's entry, never looked up and not read: nothing runs",
      arch == [], repr(arch))


# ======================================================================= R9
def hand_over(answered, close_heir=False):
    """A Debian tab with its clone; the tab closes and the hand-over gives
    the clone the keys: finish_hand_over with Debian answered or not."""
    fresh_world(Tool("native"))
    window, views = window_of(["deb-h.pdf"], "deb-h.pdf")
    tab = views["deb-h.pdf"]
    heir = tab.clone()
    window.add(heir, 0, False)
    V._give_keys(heir, tab.settings().get("pdf_pane_path"), tab.settings(),
                 None)
    if answered:
        V.with_backend_for(tab.settings().get("pdf_pane_path"),
                           lambda: None)
        wait(lambda: V.answered(V.location_named("debian")))
    else:
        LOOKUPS.hold("Debian")
    V.finish_hand_over(heir, None)
    inline = V.for_view(heir) is not None
    if not answered:
        if close_heir:
            V.CLOSED.add(heir.id())
        LOOKUPS.release("Debian")
        wait(lambda: V.answered(V.location_named("debian")))
        sublime.drain()
    return inline, V.for_view(heir)


inline, viewer = hand_over(True)
check("R9 (W4) a heir whose location answered attaches inline, in "
      "on_pre_close, with its location's tool",
      inline and viewer is not None and viewer.backend.place == "Debian",
      repr((inline, viewer)))
inline, viewer = hand_over(False)
check("R9 ... unanswered: deferred, attached at the answer",
      not inline and viewer is not None, repr((inline, viewer)))
inline, viewer = hand_over(False, close_heir=True)
check("R9 ... a heir closed meanwhile (CLOSED, is_valid True) gets no "
      "Viewer", not inline and viewer is None, repr(viewer))


# ====================================================================== R12
fresh_world(Tool("native"))
LOOKUPS.hold("Debian")
window, views = window_of(["c.pdf", "deb-c.pdf", "arch-c.pdf"], "c.pdf")
window.selected[0] = {views["c.pdf"].id(), views["deb-c.pdf"].id()}
said = io.StringIO()
with contextlib.redirect_stdout(said):
    V.rebuild_views()
    sublime.drain()
native_now = loaded(views["c.pdf"]) or V.for_view(views["c.pdf"]) is not None
debian_waits = V.for_view(views["deb-c.pdf"]) is None
arch_sleeps = asleep(views["arch-c.pdf"])
LOOKUPS.release("Debian")
wait(lambda: V.for_view(views["deb-c.pdf"]) is not None)
check("R12 (W8) rebuild_views: this system's tab attaches at once, the "
      "Debian tab waits for Debian's lookup, then attaches",
      native_now and debian_waits
      and V.for_view(views["deb-c.pdf"]) is not None
      and V.for_view(views["deb-c.pdf"]).backend.place == "Debian",
      repr((native_now, debian_waits)))
check("R12 a tab that sleeps (Arch, hidden) neither waits nor starts a "
      "lookup", arch_sleeps and "Arch" not in LOOKUPS.runs,
      repr((arch_sleeps, LOOKUPS.runs)))


# ===================================================== R13, T34'' (W9a, RL3)
def asleep_debian_open(missing=False):
    fresh_world(Tool("native"))
    window, views = window_of(["a.pdf", "deb-s.pdf"], "a.pdf")
    view = views["deb-s.pdf"]
    path = view.settings().get("pdf_pane_path")
    V.rebuild_views()
    sublime.drain()
    was_asleep = asleep(view) and V.for_view(view).backend is V.UNANSWERED
    LOOKUPS.hold("Debian")
    ready = []
    V._open_pdf(window, path, False, lambda: ready.append(loaded(view)))
    V._open_pdf(window, path, False, lambda: ready.append(loaded(view)))
    sublime.drain()
    before = list(ready)
    if missing:
        os.rename(path, path + ".gone")
    try:
        LOOKUPS.release("Debian")
        wait(lambda: len(ready) >= 2)
        sublime.drain()
    finally:
        if missing:
            os.rename(path + ".gone", path)
    return was_asleep, before, list(ready), view


was_asleep, before, ready, view = asleep_debian_open()
check("T34'' (RL3) two opens of an asleep Debian tab, Debian unanswered: "
      "one lookup, each open's ending once, after the landing",
      was_asleep and before == [] and ready == [True, True]
      and LOOKUPS.runs == ["Debian"] and loaded(view),
      repr((was_asleep, before, ready, LOOKUPS.runs)))
was_asleep, before, ready, view = asleep_debian_open(missing=True)
check("R13 (W9a) the wake's attach returns None (file missing): the queued "
      "opens are told, each once",
      was_asleep and before == [] and ready == [False, False],
      repr((was_asleep, before, ready)))


# ============================================== T3, T22, T55 (R-READERS)
fresh_world(None)                      # this system's side: no renderer
LOOKUPS.tools["Debian"] = Tool("Debian")
window, views = window_of(["deb-r.pdf"], "deb-r.pdf")
view = views["deb-r.pdf"]
path = view.settings().get("pdf_pane_path")
V.with_backend_for(path, lambda: None)
wait(lambda: V.answered(V.location_named("debian")))
check("T22 reader_state of a Debian tab with no Viewer: its location "
      "answered, so 'not open' -- never 'no renderer' from this system's",
      V.reader_state(view) == "not open", repr(V.reader_state(view)))
check("T22 no_renderer_for a Debian PDF is False while this system's side "
      "has none", not V.no_renderer_for(path) and V.no_renderer(),
      repr((V.no_renderer_for(path), V.no_renderer())))
V.attach(view, on_error=V._kept)
wait(lambda: loaded(view))
check("T3 the Debian tab's Viewer is made on Debian's tool",
      loaded(view) and V.for_view(view).backend.place == "Debian",
      repr(V.for_view(view)))
probed = []
real = P._check_password


def check_password(window, path, back, password, proceed, acted=False):
    probed.append(getattr(back, "place", back))


P._check_password = check_password
try:
    encrypted = os.path.join(TMP, "deb-locked.pdf")
    with open(encrypted, "wb") as f:
        f.write(b"%PDF-1.4\n/Encrypt 5 0 R\n%%EOF\n")
    P.unlock(window, encrypted, lambda password: None)
    wait(lambda: probed)
finally:
    P._check_password = real
check("T55 (RL7) unlock probes a Debian PDF with Debian's tool",
      probed == ["Debian"], repr(probed))


# ===================================================================== T10
fresh_world(Tool("native"))
V._discovery_key = ("auto", ())
V.with_backend_for(os.path.join(TMP, "deb-t.pdf"), lambda: None)
wait(lambda: V.answered(V.location_named("debian")))
LOOKUPS.tools["Debian"] = None
real_stamp = V.RENDERER_STAMP
V.RENDERER_STAMP = ("stamp",)
try:
    carry = V._require_plain(V.carry_backend(), "backend")
    V._LOCATIONS.clear()
    V._backend = None
    V.take_backend(carry)
finally:
    V.RENDERER_STAMP = real_stamp
back = V.location_named("debian").backend
check("T10 a vouched reload carries each location's tool: Debian's with "
      "its -d, no lookup after",
      back is not None and back.tools["mutool"].argv[:3]
      == ["wsl.exe", "-d", "Debian"]
      and back.tools["mutool"].distro == "Debian"
      and V._backend is not None and LOOKUPS.runs == ["Debian"],
      repr((carry, LOOKUPS.runs)))


# ===================================================================== T23
lines = io.StringIO()
V._MAP_SAID.clear()
with windows(), contextlib.redirect_stdout(lines):
    settings.set("wsl_mutool_paths", "/usr/bin/mutool")
    as_string = V.wsl_map("wsl_mutool_paths")
    settings.set("wsl_mutool_paths", {"Debian": 5, "Arch": "/a",
                                      "ARCH": "/b"})
    members = V.wsl_map("wsl_mutool_paths")
    again = V.wsl_map("wsl_mutool_paths")
settings.erase("wsl_mutool_paths")
said = lines.getvalue()
check("T23 (R-VALID) a map that is not an object: ignored, one line",
      as_string == {} and "wsl_mutool_paths must be an object" in said,
      repr((as_string, said)))
check("T23 a member that is not a string ignored; two keys differing in "
      "case: the first wins; each said once",
      members == {"arch": ("Arch", "/a")} == again
      and said.count("that is not a string") == 1
      and said.count("names arch twice") == 1, repr((members, said)))
lines = io.StringIO()
V._MAP_SAID.clear()
with contextlib.redirect_stdout(lines):
    settings.set("wsl_mutool_paths", {"Debian": "/opt/m/mutool"})
    off = V.wsl_map("wsl_mutool_paths")
    V.wsl_map("wsl_mutool_paths")
settings.erase("wsl_mutool_paths")
check("T12 off Windows a set map is ignored, with one line",
      off == {} and lines.getvalue().count("Windows only") == 1,
      repr((off, lines.getvalue())))


# ===================================================================== T39
with windows():
    settings.set("mutool_path", "\\\\wsl.localhost\\Ubuntu\\usr\\bin\\mutool")
    settings.set("pdftoppm_path", "C:\\Poppler\\pdftoppm.exe")
    try:
        plan, key = V._plan(V.location_named("debian", "Debian"))
    finally:
        settings.erase("mutool_path")
        settings.erase("pdftoppm_path")
check("T39 (one hop, cand F1) a Debian PDF's native candidates: a WSL-shaped "
      "mutool_path is never taken; a Windows pdftoppm_path is",
      "mutool" not in plan["cross"] and "pdftoppm" in plan["cross"]
      and plan["distro"] == "Debian", repr(plan["cross"]))


# ===================================================================== T58
fresh_world(Tool("D"))
V._share = (Tool("native"), None)
with windows():
    share = V.backend_for("\\\\server\\share\\a.pdf")
    drive = V.backend_for("C:\\x\\a.pdf")
check("T58 (RL4) a PDF on a network share gets the share's answer, a drive "
      "PDF the location's", share.place == "native" and drive.place == "D",
      repr((share, drive)))


# ============================================================= T18, T13u
deb = R.ToolSpec("synctex", R.wsl_argv("Debian", "synctex"), "wsl",
                 "synctex 1.5")
native = R.ToolSpec("synctex", ["synctex"], "native", "synctex 1.5")
drive_pdf = "C:\\work\\a.pdf"
deb_pdf = "\\\\wsl.localhost\\Debian\\home\\u\\b.pdf"
with windows():
    got = [V.from_tool(deb, "/home/u/a.tex", drive_pdf),
           V.from_tool(deb, "/mnt/c/work/a.tex", drive_pdf),
           V.from_tool(deb, "//wsl.localhost/Arch/home/u/a.tex", drive_pdf),
           V.from_tool(native, "/home/u/a.tex", deb_pdf)]
check("T18 (R-MAP) /home/... maps by the tool's -d (a drive PDF run in "
      "Debian), /mnt/<l> to its drive, a printed UNC as it is; a native "
      "synctex on a Debian PDF by the PDF (R-SYNCMAP)",
      got == ["\\\\wsl.localhost\\Debian\\home\\u\\a.tex",
              "C:\\work\\a.tex", "//wsl.localhost/Arch/home/u/a.tex",
              "\\\\wsl.localhost\\Debian\\home\\u\\a.tex"], repr(got))
tex = "\\\\wsl.localhost\\Ubuntu\\home\\u\\a.tex"
with windows():
    try:
        V.to_tool(deb, tex, deb_pdf)
        said = None
    except Exception as e:
        said = (str(e), getattr(e, "said", False))
    passes = V.to_tool(deb, "\\\\wsl.localhost\\debian\\home\\u\\c.tex",
                       deb_pdf)
check("T13u (R-GUARD) a .tex outside the synctex's distribution: its own "
      "true sentence, PdfPane's (said); one inside passes",
      said == ("a.tex is inside WSL's Ubuntu, and the synctex for b.pdf runs "
               "in Debian, which cannot read it: keep the PDF and its "
               "sources in one place, or set wsl_synctex_paths' Debian entry "
               "to a Windows synctex", True)
      and passes == "/home/u/c.tex", repr((said, passes)))


fresh_world(None)
shutil.rmtree(TMP, ignore_errors=True)  # its files, as sleep_probe's
print("\n%d failing" % len(FAIL))
sys.exit(1 if FAIL else 0)
