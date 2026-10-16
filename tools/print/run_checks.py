"""The browser half of Print's checks (T25, T26), in headless Chromium.

    python3 -I run_checks.py [--quick]

Dev-only, never needed by the suite: node, `playwright-core` (npm i in this
folder) and Chromium from Playwright's cache (PDFPANE_CHROMIUM overrides
the path). Every run writes under a temp folder and removes it.

T25  verify.pdf and the 338-page fixture, through make_job.py and
     print.mjs: page boxes within 0.75 pt of the source (compare.py), pixel
     difference below the 3-px-shift control (pixdiff.py), `pdfimages
     -list` showing the backend's image type at print_scale's ppi, and the
     one-size control caught by the same comparison.
T26  the progressive page, 3 runs of each: print() only after every page;
     cancelled, failed and cleared never print.

--quick skips the 338-page fixture and Poppler. Exit 0 when all hold.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
FIX = os.path.join(ROOT, "tests", "fixtures")
sys.path.insert(0, ROOT)
import renderer as R

QUICK = "--quick" in sys.argv
RESULTS = []


def run(argv, **kw):
    return subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          universal_newlines=True, **kw)


def verdict(label, ok, detail=""):
    RESULTS.append((label, ok))
    print("%-62s %s %s" % (label, "PASS" if ok else "FAIL", detail))


def job(pdf, out, backend, *extra):
    done = run([sys.executable, "-I", os.path.join(HERE, "make_job.py"), pdf,
                out, "--backend", backend] + list(extra))
    print("   ", done.stdout.strip().splitlines()[-1] if done.stdout else "")
    return done.returncode == 0


def chromium_pdf(folder, out):
    done = run(["node", os.path.join(HERE, "print.mjs"),
                os.path.join(folder, "print.html"), out], cwd=HERE)
    broken = re.search(r"broken (\d+)", done.stdout)
    return done.returncode == 0 and os.path.exists(out), \
        broken.group(1) if broken else "?"


def ppi_rows(printed):
    out = run(["pdfimages", "-list", printed]).stdout.splitlines()[2:]
    rows = []
    for line in out:
        f = line.split()
        if len(f) >= 14:
            rows.append((int(f[0]), f[2], int(f[3]), int(f[4]), f[8],
                         float(f[12]), float(f[13])))
    return rows


def t25(name, pdf, backend, sample):
    tmp = tempfile.mkdtemp(prefix="pdfpane-t25-")
    try:
        folder = os.path.join(tmp, "job")
        printed = os.path.join(tmp, "printed.pdf")
        if not job(pdf, folder, backend):
            return verdict("T25 %s %s: the job" % (name, backend), False)
        ok, broken = chromium_pdf(folder, printed)
        verdict("T25 %s %s: Chromium printed it, no broken image"
                % (name, backend), ok and broken == "0", "broken %s" % broken)
        cmp = run([sys.executable, "-I", os.path.join(HERE, "compare.py"),
                   pdf, printed, "0.75"])
        verdict("T25 %s %s: boxes within 0.75 pt" % (name, backend),
                cmp.returncode == 0, cmp.stdout.strip().splitlines()[-1])
        pix = run([sys.executable, "-I", os.path.join(HERE, "pixdiff.py"),
                   pdf, printed] + [str(p) for p in sample])
        verdict("T25 %s %s: pixels below the 3-px control on pages %s"
                % (name, backend, sample), pix.returncode == 0,
                " / ".join(re.findall(r"mean\|d\| [\d.]+", pix.stdout))[:120])
        with open(os.path.join(folder, "dpi.txt")) as f:
            dpis = dict((int(a), float(b)) for a, b in
                        (line.split() for line in f))
        drawn = sorted(int(m.group(1)) for m in
                       (re.match(r"page-(\d+)\.", n) for n in
                        os.listdir(folder)) if m)
        rows = ppi_rows(printed)
        kind = {"mupdf": "jpeg", "poppler": "image"}[backend]
        encs = sorted(set(r[4] for r in rows))
        verdict("T25 %s %s: pdfimages lists %s images, one per drawn page"
                % (name, backend, kind),
                encs == [kind] and len(rows) == len(drawn),
                "%s, %d images, %d pages drawn" % (encs, len(rows), len(drawn)))
        # pdfimages numbers pages in the PRINTED file, one per sheet, all of
        # them present: so the printed page is the document page.
        off = [(r[0], r[5], dpis[r[0]]) for r in rows
               if abs(r[5] - dpis[r[0]]) > 1 or abs(r[6] - dpis[r[0]]) > 1]
        verdict("T25 %s %s: each at print_scale's ppi" % (name, backend),
                not off, "%d off %s" % (len(off), off[:4]))
        control = os.path.join(tmp, "control")
        cprinted = os.path.join(tmp, "control.pdf")
        job(pdf, control, backend, "--one-size")
        chromium_pdf(control, cprinted)
        caught = run([sys.executable, "-I", os.path.join(HERE, "compare.py"),
                      pdf, cprinted, "0.75"])
        verdict("T25 %s %s: the one-size control is caught" % (name, backend),
                caught.returncode != 0, caught.stdout.strip().splitlines()[-1]
                [:100])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def t26():
    tmp = tempfile.mkdtemp(prefix="pdfpane-t26-")
    try:
        verify = os.path.join(FIX, "verify.pdf")
        src = os.path.join(tmp, "src")
        job(verify, src, "mupdf")
        says = {"cancel": "note: Printing was cancelled in Sublime Text.",
                "fail": "note: PdfPane could not prepare these pages: "}
        for mode, should in (("done", True), ("fail69", True),
                             ("cancel", False), ("fail", False)):
            for k in range(3):
                out = os.path.join(tmp, "p.pdf")
                done = run(["node", os.path.join(HERE, "prog.mjs"), src,
                            verify, os.path.join(tmp, "job"), mode, "30", out],
                           cwd=HERE)
                lines = done.stdout.strip().splitlines()
                printed = bool(lines) and lines[-1] == "PRINTED"
                at = re.search(r"all written at (\d+) ms; print\(\) at (\w+)",
                               done.stdout)
                after = (at is not None and at.group(2) != "null"
                         and int(at.group(2)) >= int(at.group(1))) \
                    if should else True
                broken = re.search(r"broken (\d+) missing-sheets (\d+)",
                                   done.stdout)
                # Every image with a src was loaded when print() came.
                shown = re.search(r"images with src (\d+)", done.stdout)
                loaded = re.search(r"loaded images at print\(\) (\d+)",
                                   done.stdout)
                full = (loaded is not None and shown is not None
                        and loaded.group(1) == shown.group(1)) \
                    if should else True
                detail = "%s; %s; %s" % (
                    at.group(0) if at else "?",
                    loaded.group(0) if loaded else "no print()",
                    broken.group(0) if broken else "?")
                said = says.get(mode, "")
                verdict("T26 %s run %d: %s" % (mode, k + 1, "prints after the "
                                               "last page" if should else
                                               "says so and never prints"),
                        printed == should and after and full
                        and said in done.stdout
                        and (not broken or broken.group(1) == "0"), detail)
        for k in range(3):
            folder = os.path.join(tmp, "cleared")
            shutil.copytree(src, folder)
            done = run(["node", os.path.join(HERE, "cleared.mjs"), folder],
                       cwd=HERE)
            lines = done.stdout.strip().splitlines()
            verdict("T26 cleared run %d: the line, and never prints" % (k + 1),
                    "These pages were cleared" in done.stdout
                    and lines and lines[-1] == "NOT PRINTED",
                    lines[-2] if len(lines) > 1 else "")
            shutil.rmtree(folder)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


verify = os.path.join(FIX, "verify.pdf")
t25("verify.pdf", verify, "mupdf", [1, 17, 19, 21, 50])
if not QUICK:
    big = os.path.join(FIX, "rotated-and-large.pdf")
    t25("rotated-and-large.pdf", big, "mupdf", [1, 112, 113, 300])
    t25("verify.pdf", verify, "poppler", [1, 17, 19, 21, 50])
    t25("rotated-and-large.pdf", big, "poppler", [1, 112, 113, 300])
t26()
failed = [label for label, ok in RESULTS if not ok]
print()
print("%d of %d hold%s" % (len(RESULTS) - len(failed), len(RESULTS),
                           "" if not failed else "; FAILED: " + ", ".join(failed)))
sys.exit(1 if failed else 0)
