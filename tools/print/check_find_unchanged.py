"""T23: print left find unchanged by construction.

    python3 -I check_find_unchanged.py [BASE]

BASE is the commit print was built on (default 0ea7950). findui.py must be
byte-identical to BASE's, and in pdfpane.py the four find entry points --
_find_applies, _find_instead, _replace_instead, _find_passing -- must read
exactly as they did there. Run it, with findui_probe.py, for any change
that claims not to touch find. Exit 0 when both hold.
"""
import ast
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
BASE = sys.argv[1] if len(sys.argv) > 1 else "0ea7950"
FIND = ("_find_applies", "_find_instead", "_replace_instead", "_find_passing")


def git(*args):
    return subprocess.run(["git", "-C", ROOT] + list(args),
                          stdout=subprocess.PIPE, check=True).stdout.decode()


def functions(source):
    tree = ast.parse(source)
    return dict((node.name, ast.get_source_segment(source, node))
                for node in ast.walk(tree)
                if isinstance(node, ast.FunctionDef) and node.name in FIND)


ok = True
diff = git("diff", BASE, "--", "findui.py")
print("findui.py against %s: %s" % (BASE, "unchanged" if not diff
                                     else "CHANGED"))
ok = ok and not diff
with open(os.path.join(ROOT, "pdfpane.py"), encoding="utf-8") as f:
    now = functions(f.read())
then = functions(git("show", "%s:pdfpane.py" % BASE))
for name in FIND:
    same = name in now and now.get(name) == then.get(name)
    print("pdfpane.py %-18s %s" % (name, "unchanged" if same else "CHANGED"))
    ok = ok and same
sys.exit(0 if ok else 1)
