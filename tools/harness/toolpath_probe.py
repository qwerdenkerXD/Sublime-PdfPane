"""Explicit tool paths in the viewer (toolpath/design.md, Round 2): rows
tp4 (the viewer's half: _tool_overrides on Windows with a WSL
pdftoppm_path) and tp7 (a \\\\wsl.localhost synctex_path asks the default
distribution once). The renderer's rows are tests/test_renderer.py's
TestToolPaths. Windows is sys.platform patched; WSL is a faked run_raw;
nothing runs.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 toolpath_probe.py
"""
import contextlib
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import PdfPane.core.viewer as V
import PdfPane.core.renderer as R

FAIL = []


def check(label, ok, detail=""):
    print("%-72s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


@contextlib.contextmanager
def windows():
    """sys.platform as win32 for the block, put back after."""
    real = sys.platform
    sys.platform = "win32"
    try:
        yield
    finally:
        sys.platform = real


# ------------------------------------------------------------------ tp4

# On the UI thread (the settings callback): a WSL pdftoppm_path's siblings
# are derived inside WSL, each naming pdftoppm_path, and no file is looked
# for (no 9p touch, F13).
looked = []
real_isfile = os.path.isfile
os.path.isfile = lambda path: looked.append(path) or False
settings = V.settings()
written = "//wsl.localhost/Ubuntu-24.04/opt/pdfpane-nowhere/pdftoppm"
try:
    settings.set("pdftoppm_path", written)
    settings.set("mutool_path", "/usr/bin/mutool")
    with windows():
        overrides = V._tool_overrides()
finally:
    os.path.isfile = real_isfile
    settings.erase("pdftoppm_path")
    settings.erase("mutool_path")
siblings = {name: (str(overrides.get(name)),
                   getattr(overrides.get(name), "setting", None),
                   getattr(overrides.get(name), "written", None))
            for name in ("pdfinfo", "pdftotext", "pdftocairo")}
check("tp4 a WSL pdftoppm_path: its siblings inside WSL, each naming it",
      siblings == {name: ("/opt/pdfpane-nowhere/" + name, "pdftoppm_path",
                          written)
                   for name in ("pdfinfo", "pdftotext", "pdftocairo")},
      repr(siblings))
check("tp4 ... and nothing looked for on the UI thread", looked == [],
      repr(looked))
check("tp4 ... mutool_path and pdftoppm_path name their own settings",
      getattr(overrides.get("mutool"), "setting", None) == "mutool_path"
      and getattr(overrides.get("pdftoppm"), "setting", None)
      == "pdftoppm_path", repr(overrides))

# ------------------------------------------------------------------ tp7

# A \\wsl.localhost synctex_path: find_tool asks the default distribution to
# compare it, and the probe takes that answer instead of asking again --
# one cold wsl.exe spawn fewer (R2-5).
asked = []


def wsl_distro(report=None):
    asked.append(1)
    return "Ubuntu-24.04"


answers = {("wsl.exe", "-e", "/usr/bin/synctex", "-v"): (
    0, b"This is SyncTeX command line utility, version 1.5\n", b"", None)}
real_run_raw, real_r_distro, real_v_distro = (R.run_raw, R.wsl_distro,
                                              V.wsl_distro)
R.run_raw = lambda argv, timeout=120: answers.get(
    tuple(argv), (None, b"", b"", "could not be started: FileNotFoundError"))
R.wsl_distro = V.wsl_distro = wsl_distro
settings.set("synctex_path",
             "\\\\wsl.localhost\\Ubuntu-24.04\\usr\\bin\\synctex")
lines = io.StringIO()
try:
    with windows(), contextlib.redirect_stdout(lines):
        V.forget_synctex()
        state, spec, reason = V.synctex_probe()
finally:
    R.run_raw, R.wsl_distro, V.wsl_distro = (real_run_raw, real_r_distro,
                                             real_v_distro)
    settings.erase("synctex_path")
    V.forget_synctex()
check("tp7 a \\\\wsl.localhost synctex_path: found inside WSL",
      state == "present" and spec is not None and spec.mode == "wsl"
      and spec.argv == ["wsl.exe", "-e", "/usr/bin/synctex"],
      repr((state, spec, reason, lines.getvalue())))
check("tp7 ... its distribution asked once in all", len(asked) == 1,
      repr(asked))

print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)
