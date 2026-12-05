"""What PdfPane would actually run on Windows, printed and checked.

Every SyncTeX path crosses a boundary on Windows: Sublime hands over
`C:\\Users\\x\\doc\\main.tex`, the binary is `wsl.exe -e synctex`, and what
the binary must receive is `/mnt/c/Users/x/doc/main.tex`. Two things make
that fragile from here:

  - `os.path` is `ntpath` there and `posixpath` here, so a normpath applied
    to an already-translated path is a no-op on this machine and mangles it
    on his. That shipped: `-i` went out as `\\mnt\\c\\Users\\...`, synctex
    answered "No tag for" with exit 0, and a forward search did nothing at
    all, with no error anywhere.
  - the whole WSL branch is unreachable here, because find_tool() reports
    "native".

So this probe fakes both: `os.path` becomes `ntpath`, the tool becomes a
wsl-mode ToolSpec, and `run_synctex` records the argv instead of running it.
Nothing touches the filesystem while `os.path` is lying.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 windows_probe.py
"""
import ntpath
import os
import sys
import unittest.mock as mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime
import PdfPane.core.viewer as V
import PdfPane.core.synctex as synctex
import PdfPane.core.renderer as R
from PdfPane.core.renderer import ToolSpec

TEX = r"C:\Users\Franz-Eric Sill\Documents\Git Repos\project\misc\guide.tex"
PDF = r"C:\Users\Franz-Eric Sill\Documents\Git Repos\project\misc\guide.pdf"
WSL_TEX = "/mnt/c/Users/Franz-Eric Sill/Documents/Git Repos/project/misc/guide.tex"
WSL_PDF = "/mnt/c/Users/Franz-Eric Sill/Documents/Git Repos/project/misc/guide.pdf"

# The tool map: every WSL argv names its distribution (-d), a name no
# machine has.
SPEC = ToolSpec("synctex", ["wsl.exe", "-d", "NoSuchDistro-F15", "-e",
                            "synctex"], "wsl", "synctex 1.5")
FAILURES = []
CAPTURED = []


def check(label, ok, detail=""):
    print("%-52s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAILURES.append(label)


class FakeView(sublime.ViewPhantoms):  # the buffer's phantoms (harness)
    def line_height(self): return 18.0      # what round 18 measured at
    def __init__(self):
        self._status = {}
        self._settings = sublime._Settings()

    def id(self): return 1
    def buffer_id(self): return 1
    def is_valid(self): return True
    def window(self): return None
    def settings(self): return self._settings
    def set_status(self, k, v): self._status[k] = v
    def erase_status(self, k): self._status.pop(k, None)
    def style(self): return {"background": "#303841"}
    def em_width(self): return 8.25  # the shield's 11 (Consolas, rig RI-4)
    def viewport_extent(self): return (900.0, 800.0)
    def viewport_position(self): return (0.0, 0.0)
    def set_viewport_position(self, p, a): pass
    def text_point(self, r, c): return r


class Box:
    w_pt, h_pt, ox_pt, oy_pt, rot = 595.276, 841.89, 0.0, 0.0, 0


def fake_run(spec, args, timeout=20):
    CAPTURED.append(list(args))
    return "", None


viewer = V.Viewer(FakeView(), PDF, mock.Mock(supports_stext=True))
viewer.layout = mock.Mock(boxes=[Box()])
V.run_synctex = fake_run
V._synctex_spec, V._synctex_probed = SPEC, True

# From here to the end of the block, os.path answers as it does on Windows.
# Nothing inside may touch the filesystem, so the two things that would are
# replaced with what they would return there.
with mock.patch.object(V.os, "path", ntpath), \
        mock.patch.object(synctex, "newest_sidecar",
                          lambda p: ntpath.splitext(p)[0] + ".synctex.gz"), \
        mock.patch.object(synctex, "build_facts", lambda p, claim: None), \
        mock.patch.object(synctex, "verdict",
                          lambda *a, **k: (False, "", False)), \
        mock.patch.object(V.sys, "platform", "win32"):
    viewer._run_forward(viewer.doc_gen, TEX, 951, 1, retry=False)
    viewer._run_inverse(viewer.doc_gen, 0, 106.15, 114.60)

print("The command lines PdfPane builds on Windows:")
for args in CAPTURED:
    print("  $ %s %s" % (" ".join(SPEC.argv), " ".join(args)))
print("")

forward = CAPTURED[0] if CAPTURED else []
inverse = CAPTURED[1] if len(CAPTURED) > 1 else []

check("a forward search was attempted at all", len(CAPTURED) >= 1)
if forward:
    check("the -i path is the WSL one, unmangled",
          forward[2] == "951:1:" + WSL_TEX, forward[2])
    check("the -o path is the WSL one", forward[4] == WSL_PDF, forward[4])
    check("no backslash reaches the binary",
          "\\" not in " ".join(forward), " ".join(forward))
if inverse:
    check("the edit argument carries the WSL pdf",
          inverse[2].endswith(":" + WSL_PDF), inverse[2])
    check("no backslash reaches the binary either",
          "\\" not in " ".join(inverse), " ".join(inverse))

# And the way back: what synctex reports is a path Sublime has to open.
with mock.patch.object(V.os, "path", ntpath):
    back = V.from_tool(SPEC, "/mnt/c/Users/x/doc/guide.tex")
check("a reported path comes back as a Windows path",
      back == r"C:\Users\x\doc\guide.tex", back)


# R-SYNCMAP (tool-map design rev 7 §5.1, attack6-cross C4; row T53): a
# NATIVE (Windows) synctex -- MiKTeX or TeX Live for Windows on PATH, found
# first -- serving a PDF built inside WSL's Debian and opened as
# \\wsl.localhost\Debian\.... synctex prints the path TeX recorded,
# /home/u/proj/./chapters/one.tex; master handed it on unchanged and the
# click said "... is not on this machine". It maps by the PDF's own
# distribution; a /mnt/<l> path to its drive; a printed UNC path, and any
# path of a PDF that is not inside WSL, stay as printed; nothing raises
# before input_path's sibling fallback. A WSL synctex as before. Each click
# runs the real _lookup_source and _inverse_done, on Windows' os.path and a
# fake file system; run_synctex answers what synctex prints. Revert:
# from_tool without the PDF (the call in _lookup_source).
NATIVE = ToolSpec("synctex", ["synctex"], "native", "synctex 1.5")
WSL_PDF_UNC = r"\\wsl.localhost\Debian\home\u\proj\build\main.pdf"
DEFAULT_PDF_UNC = r"\\wsl.localhost\NoSuchDistro-F15\home\u\proj\build\main.pdf"
DEBIAN_FILES = {
    WSL_PDF_UNC,
    r"\\wsl.localhost\Debian\home\u\proj\main.tex",
    r"\\wsl.localhost\Debian\home\u\proj\chapters\one.tex",
    DEFAULT_PDF_UNC,
    r"\\wsl.localhost\NoSuchDistro-F15\home\u\proj\main.tex",
    r"C:\Users\x\notes\a.tex",
    r"C:\Users\x\doc\guide.pdf",
}
windows_path = type(ntpath)("windows_path")
windows_path.__dict__.update({k: v for k, v in vars(ntpath).items()
                              if not k.startswith("__")})
windows_path.isfile = lambda p: ntpath.normcase(ntpath.normpath(p)) in {
    ntpath.normcase(f) for f in DEBIAN_FILES}


def edit_output(recorded):
    """What `synctex edit` prints for one hit in `recorded`, line 12."""
    return ("This is SyncTeX command line utility, version 1.5\n"
            "SyncTeX result begin\nOutput:x.pdf\nInput:%s\nLine:12\n"
            "Column:-1\nOffset:0\nContext:\nSyncTeX result end\n" % recorded)


def click(spec, pdf, recorded):
    """One inverse search on `pdf` with `spec`, synctex printing
    `recorded`: (the file it opens or None, the bar's line) -- or, when
    the lookup raises, ("raised", its text)."""
    opened, said = [], []
    clicked = V.Viewer(FakeView(), pdf, mock.Mock(supports_stext=True))
    clicked.layout = mock.Mock(boxes=[Box()])
    clicked._set_sync_status = lambda text, *a, **k: said.append(text)
    V._synctex_spec, V._synctex_probed = spec, True
    with mock.patch.object(V.os, "path", windows_path), \
            mock.patch.object(V, "run_synctex",
                              lambda s, a, timeout=20:
                              (edit_output(recorded), None)), \
            mock.patch.object(V, "open_source",
                              lambda w, path, *a: opened.append(path)), \
            mock.patch.object(V.sublime, "active_window", lambda: object()), \
            mock.patch.object(V.sys, "platform", "win32"), \
            mock.patch.object(synctex, "newest_sidecar",
                              lambda p: ntpath.splitext(p)[0]
                              + ".synctex.gz"), \
            mock.patch.object(synctex, "build_facts", lambda p, c: None), \
            mock.patch.object(synctex, "verdict",
                              lambda *a, **k: (False, "", False)):
        # The PDF's location's synctex (the tool map).
        state = V._sync_state(pdf)
        state.sync_spec, state.sync_probed = spec, True
        try:
            _kind, hit, path, error, stale, verdict_said = \
                clicked._lookup_source(0, 106.15, 114.60)
        except Exception as e:
            return "raised", str(e)
        clicked._inverse_done(hit, path, error, stale, verdict_said)
    return (opened[0] if opened else None), (said[-1] if said else None)


SYNCMAP = [
    # (label, spec, pdf, what synctex printed, the file it opens, the line)
    ("a chapter one folder over", NATIVE, WSL_PDF_UNC,
     "/home/u/proj/./chapters/one.tex",
     r"\\wsl.localhost\Debian\home\u\proj\chapters\one.tex",
     "PdfPane: one.tex:12"),
    ("main.tex one folder up", NATIVE, WSL_PDF_UNC,
     "/home/u/proj/./main.tex",
     r"\\wsl.localhost\Debian\home\u\proj\main.tex",
     "PdfPane: main.tex:12"),
    ("a /mnt/c path, to its drive", NATIVE, WSL_PDF_UNC,
     "/mnt/c/Users/x/notes/./a.tex", r"C:\Users\x\notes\a.tex",
     "PdfPane: a.tex:12"),
    ("a printed UNC path, as printed", NATIVE, WSL_PDF_UNC,
     r"\\wsl.localhost\Debian\home\u\proj\.\main.tex",
     r"\\wsl.localhost\Debian\home\u\proj\main.tex",
     "PdfPane: main.tex:12"),
    ("a printed //wsl.localhost path, as printed", NATIVE, WSL_PDF_UNC,
     "//wsl.localhost/Debian/home/u/proj/main.tex",
     r"\\wsl.localhost\Debian\home\u\proj\main.tex",
     "PdfPane: main.tex:12"),
    ("a drive PDF: /home/... as printed, no raise", NATIVE,
     r"C:\Users\x\doc\guide.pdf", "/home/u/proj/./main.tex", None,
     "PdfPane: /home/u/proj/./main.tex is not on this machine"),
    ("a WSL synctex: by its -d (the tool map's R-MAP)", SPEC,
     DEFAULT_PDF_UNC,
     "/home/u/proj/./main.tex",
     r"\\wsl.localhost\NoSuchDistro-F15\home\u\proj\main.tex",
     "PdfPane: main.tex:12"),
    # The review's arms (premaster/review.md B.2, F-B1): a /mnt/<l> path
    # from a native synctex is its drive whatever the PDF is.
    ("a drive PDF built in WSL: a /mnt/c sibling", NATIVE,
     r"C:\Users\x\doc\guide.pdf", "/mnt/c/Users/x/doc/./guide.tex",
     r"C:\Users\x\doc\guide.tex", "PdfPane: guide.tex:12"),
    ("a drive PDF built in WSL: /mnt/c elsewhere (F-B1)", NATIVE,
     r"C:\Users\x\doc\guide.pdf", "/mnt/c/Users/x/notes/./a.tex",
     r"C:\Users\x\notes\a.tex", "PdfPane: a.tex:12"),
    ("a \\wsl$ PDF", NATIVE,
     r"\\wsl$\Debian\home\u\proj\build\main.pdf",
     "/home/u/proj/./chapters/one.tex",
     r"\\wsl.localhost\Debian\home\u\proj\chapters\one.tex",
     "PdfPane: one.tex:12"),
    ("a long-prefix UNC PDF", NATIVE,
     r"\\?\UNC\wsl.localhost\Debian\home\u\proj\build\main.pdf",
     "/home/u/proj/./chapters/one.tex",
     r"\\wsl.localhost\Debian\home\u\proj\chapters\one.tex",
     "PdfPane: one.tex:12"),
]
DEBIAN_FILES |= {r"\\wsl$\Debian\home\u\proj\build\main.pdf",
                 r"C:\Users\x\doc\guide.tex"}
real_spec = V._synctex_spec, V._synctex_probed
try:
    for label, spec, pdf, recorded, want_open, want_line in SYNCMAP:
        got = click(spec, pdf, recorded)
        check("R-SYNCMAP %s synctex, %s" % (spec.mode, label),
              got == (want_open, want_line), repr(got))
finally:
    V._synctex_spec, V._synctex_probed = real_spec
# Off Windows (Linux, or Sublime inside WSL) /mnt/c/... is a path of this
# system: a native synctex's stays as printed. Revert: F-B1's map with no
# platform test.
with mock.patch.object(V.sys, "platform", "linux"):
    linux = V.from_tool(NATIVE, "/mnt/c/x/notes/a.tex", "/mnt/c/x/doc.pdf")
check("R-SYNCMAP off Windows a native synctex's /mnt/c path stays",
      linux == "/mnt/c/x/notes/a.tex", repr(linux))

print("")
print("RESULT:", "PASS" if not FAILURES else "FAIL -- %s" % ", ".join(FAILURES))
sys.exit(1 if FAILURES else 0)
