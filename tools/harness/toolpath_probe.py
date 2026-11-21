"""Explicit tool paths in the viewer (toolpath/design.md, Round 2): rows
tp4 (the viewer's half: _tool_overrides on Windows with a WSL
pdftoppm_path), tp7 (a \\\\wsl.localhost synctex_path asks the default
distribution once), tp14 (a set tool path crosses a vouched reload, review
F-A) and tp15 (that synctex_path while WSL cannot name its distribution
reads "failed", review F-B). The renderer's rows are tests/test_renderer.py's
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

# ------------------------------------------------------------------ tp14

# F-A: a set tool path, found and keyed as discovery does, crosses a vouched
# reload -- natively (the discovery key) and on Windows as a path inside
# WSL (the key, and the argv's "/..." path). A ToolPath in either is no
# plain data, and carry_out drops the backend with a line.
import PdfPane.core.pdfpane as P


def carried(platform_name, path, argv):
    """carry_out(vouched=True) after discovery's key and find_tool's spec
    for mutool_path `path`: (the carry's "backend" or None, its lines).
    The backend is published as discovery publishes it, under the key it
    was found with (tool trouble, R3-10a)."""
    real = (sys.platform, R.run_raw, V._discover, V._backend,
            V._discovery_started, V._discovery_key, V._tool_trouble,
            V._published_key, V._looked_at, V._mutool_why, V._bar_trouble)
    answers = {tuple(argv): (0, b"", b"mutool version 1.23.10\n", None)}
    R.run_raw = lambda argv, timeout=120: answers.get(
        tuple(argv), (None, b"", b"", "could not be started: FileNotFoundError"))
    V._discover = lambda key, preference, overrides: None
    lines = io.StringIO()
    try:
        settings.set("mutool_path", path)
        sys.platform = platform_name
        with contextlib.redirect_stdout(lines):
            V.discover_backend(force=True)       # discovery's own key
            overrides = V._tool_overrides()
            tools = R._gather(R._MUPDF_TOOLS, overrides)
            V._discovered(R.MuPdfBackend(tools) if tools else None, None, [],
                          V._discovery_key)
            out = P.carry_out(vouched=True)
    finally:
        (sys.platform, R.run_raw, V._discover, V._backend,
         V._discovery_started, V._discovery_key, V._tool_trouble,
         V._published_key, V._looked_at, V._mutool_why,
         V._bar_trouble) = real
        settings.erase("mutool_path")
    return out.get("backend"), lines.getvalue()


for platform_name, path, argv in (
        (sys.platform, "/opt/pdfpane-nowhere/mutool",
         ["/opt/pdfpane-nowhere/mutool", "-v"]),
        ("win32", "/usr/bin/mutool", ["wsl.exe", "-e", "/usr/bin/mutool",
                                      "-v"])):
    backend, said = carried(platform_name, path, argv)
    check("tp14 (F-A) mutool_path %s on %s: the backend crosses a vouched "
          "reload" % (path, platform_name),
          backend is not None and "could not carry" not in said
          and backend["backend"]["tools"]["mutool"][0] == argv[:-1]
          and backend["key"][1] == [["mutool", path]],
          repr((backend, said)))

# ------------------------------------------------------------------ tp15

# F-B: a \\wsl.localhost synctex_path while WSL cannot say its default
# distribution is WSL's failure, not the file's: the probe reads "failed",
# with WSL's reason, and is asked again -- never "absent" ("synctex was not
# found") for the session.


def failing_distro(report=None):
    if report is not None:
        report.append("timed out")
    return ""


real_run_raw, real_r_distro, real_v_distro = (R.run_raw, R.wsl_distro,
                                              V.wsl_distro)
R.run_raw = lambda argv, timeout=120: (None, b"", b"", "timed out")
R.wsl_distro = V.wsl_distro = failing_distro
settings.set("synctex_path",
             "\\\\wsl.localhost\\Ubuntu-24.04\\usr\\bin\\synctex")
lines = io.StringIO()
try:
    with windows(), contextlib.redirect_stdout(lines):
        V.forget_synctex()
        result = V.synctex_probe()
        known = V.synctex_known()
finally:
    R.run_raw, R.wsl_distro, V.wsl_distro = (real_run_raw, real_r_distro,
                                             real_v_distro)
    settings.erase("synctex_path")
    V.forget_synctex()
unc = "\\\\wsl.localhost\\Ubuntu-24.04\\usr\\bin\\synctex"
check("tp15 (F-B) a \\\\wsl.localhost synctex_path, WSL not answering: "
      "failed",
      result == ("failed", None, "timed out") and known[0] == "unknown"
      and lines.getvalue() == (
          "PdfPane: synctex_path is set to %r, which names WSL's "
          "Ubuntu-24.04, and the default WSL distribution could not be asked "
          "(timed out).\n" % unc),
      repr((result, known, lines.getvalue())))

# ... and when the distribution ask answers WSL's own UTF-16 diagnostic
# (Re-check R6, tool trouble R3-10a): the same "failed" state, said in WSL's
# words (wsl_said) -- no remedy, no restart.
NODISTRO = open(os.path.join(os.path.dirname(os.path.abspath(
    V.__file__)), os.pardir, "tests", "fixtures", "wsl-nodistro.stdout"),
    "rb").read()


def nodistro_distro(report=None):
    if report is not None:
        report.append(R.wsl_line(NODISTRO))
    return ""


R.run_raw = lambda argv, timeout=120: (None, b"", b"", "timed out")
R.wsl_distro = V.wsl_distro = nodistro_distro
settings.set("synctex_path", unc)
lines = io.StringIO()
try:
    with windows(), contextlib.redirect_stdout(lines):
        V.forget_synctex()
        result = V.synctex_probe()
        known = V.synctex_known()
        refusal = V.synctex_refusal()
finally:
    R.run_raw, R.wsl_distro, V.wsl_distro = (real_run_raw, real_r_distro,
                                             real_v_distro)
    settings.erase("synctex_path")
    V.forget_synctex()
said = ("PdfPane: synctex_path is set to %r, and WSL could not be asked for "
        "it: Es ist keine Distribution mit dem angegebenen Namen vorhanden "
        "(WSL_E_DISTRO_NOT_FOUND).\n" % unc)
check("tp15 ... WSL's own diagnostic: failed, said in WSL's words",
      result[0] == "failed" and known[0] == "unknown"
      and lines.getvalue() == said and refusal is not None
      and refusal[4] == "wsl_said" and refusal[3] + "\n" == said,
      repr((result, known, lines.getvalue(), refusal)))

print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)
