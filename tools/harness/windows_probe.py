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

SPEC = ToolSpec("synctex", ["wsl.exe", "-e", "synctex"], "wsl", "synctex 1.5")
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
# The default distribution is renderer's one cache (F15); faked to a name no
# machine has, so nothing here reads this box's $WSL_DISTRO_NAME.
R.wsl_distro = lambda report=None: "NoSuchDistro-F15"
R.forget_default()

# From here to the end of the block, os.path answers as it does on Windows.
# Nothing inside may touch the filesystem, so the two things that would are
# replaced with what they would return there.
with mock.patch.object(V.os, "path", ntpath), \
        mock.patch.object(synctex, "newest_sidecar",
                          lambda p: ntpath.splitext(p)[0] + ".synctex.gz"), \
        mock.patch.object(synctex, "build_facts", lambda p, claim: None), \
        mock.patch.object(synctex, "verdict",
                          lambda *a, **k: (False, "", False)):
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

print("")
print("RESULT:", "PASS" if not FAILURES else "FAIL -- %s" % ", ".join(FAILURES))
sys.exit(1 if FAILURES else 0)
