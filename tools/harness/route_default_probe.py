"""Row 5.14 (copy-image design v4.1 10.14, G3): the harness's default
clipboard route is a fake PRESENT one (sublime.py's ROUTE, which never
touches a clipboard), so master's probes that drive the viewer still run
real scan jobs beside their own scenarios -- the suite's only incidental
evidence that the scan lives beside scrolling, SyncTeX, find and its UI
(at 5bea892: 1, 4, 4 and 2 jobs).

Each of scroll_probe, synctex_probe, hits_probe and findui_probe runs
unchanged in a child, here, with PDFPANE_COUNT_SCANS set: sublime.py then
counts the viewer's scan jobs and prints the count at exit. Each must pass
and run at least one. The children run with DISPLAY and WAYLAND_DISPLAY
cleared, so that the real route() is None there, as on any headless host:
where a display is set (WSLg sets both) the real route is present, and the
revert below would pass unseen.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 route_default_probe.py [PROBE ...]

Revert: the harness default left at the real route() (None with no
display) -> 0 scan jobs in all four.
"""
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PROBES = ("scroll_probe", "synctex_probe", "hits_probe", "findui_probe")

FAIL = []


def check(label, ok, detail=""):
    print("%-70s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


def run(name):
    tmp = tempfile.mkdtemp(prefix="route default %s " % name)
    env = dict(os.environ, PDFPANE_COUNT_SCANS="1", TMPDIR=tmp)
    for variable in ("DISPLAY", "WAYLAND_DISPLAY"):
        env.pop(variable, None)
    try:
        done = subprocess.run([sys.executable, name + ".py"], cwd=HERE,
                              env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=1500)
    except subprocess.TimeoutExpired:
        return None, -1, ""
    finally:
        let_go(name, tmp)
    out = done.stdout.decode("utf-8", "replace")
    found = re.findall(r"^harness: (\d+) scan job\(s\)$", out, re.M)
    return (int(found[-1]) if found else None), done.returncode, out


def let_go(name, tmp):
    """The child's temp folder goes once the child has ended, but only when
    the child left it empty: whatever a child leaves there (PdfPane's
    scratch folder kept, a file of the probe's) stays for the gate's "tmp
    left" to count, and is named here."""
    try:
        os.rmdir(tmp)
    except OSError:
        left = []
        for top, dirs, files in os.walk(tmp):
            left += [os.path.relpath(os.path.join(top, entry), tmp)
                     for entry in dirs + files]
        print("route_default: %s left in its temp folder: %s"
              % (name, sorted(left)))


wanted = [a for a in sys.argv[1:] if a in PROBES] or list(PROBES)
for name in wanted:
    jobs, rc, out = run(name)
    check("row 5.14 %s passes" % name, rc == 0,
          "rc %s; %s" % (rc, out.strip().splitlines()[-1:] if out else ""))
    check("row 5.14 %s runs >= 1 scan job beside its scenario" % name,
          jobs is not None and jobs >= 1, "%r job(s)" % jobs)
print()
print("RESULT:", "PASS" if not FAIL else "FAIL -- %s" % ", ".join(FAIL))
sys.exit(1 if FAIL else 0)
