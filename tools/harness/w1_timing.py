"""W1's own steps, timed (step 14; design 14.23.14.1, against W1-H3).

    python3 w1_timing.py <repo> <folder> [MB ...] [--wsl <wsl.exe>]

<folder> is an exact folder of its own, made here and removed at the end
(on /mnt/c for W1-H3's set-up: the 9p copy-in is what is timed). For each
size a PDF is made there (a classic PDF plus one unreferenced stream of
random bytes, W1-H3's big_pdf), and one mark is flushed through W1, three
runs: the clock covers apply_annotations alone -- the hold, the script
through wsl.exe, the checks, the append and fsync -- and no check of this
probe's own. The hold is a plain r+b open here: the Linux side has no
_winapi, and its append goes through 9p, where Windows' own takes
0.06-0.07 s at 50 MB (P27). Every file it made is removed by its exact
path."""
import os
import re
import sys
import time

repo, folder = sys.argv[1], sys.argv[2]
rest = sys.argv[3:]
wsl = "/mnt/c/Windows/System32/wsl.exe"
if "--wsl" in rest:
    wsl = rest[rest.index("--wsl") + 1]
    del rest[rest.index("--wsl"):rest.index("--wsl") + 2]
sizes = [int(mb) for mb in rest] or [1, 10, 50]
sys.path.insert(0, os.path.join(repo, "core"))
import renderer as R                                   # noqa: E402

CLASSIC = os.path.join(repo, "tests", "fixtures", "outline.pdf")


def big_pdf(source, target, mb):
    with open(source, "rb") as f:
        data = f.read()
    start = int(re.findall(rb"startxref\s+(\d+)", data)[-1])
    trailer = re.findall(rb"trailer\s*<<(.*?)>>\s*startxref", data, re.S)[-1]
    size = int(re.search(rb"/Size\s+(\d+)", trailer).group(1))
    root = re.search(rb"/Root\s+\d+\s+\d+\s+R", trailer).group(0)
    n = max(mb * 1024 * 1024 - len(data), 1024)
    with open(target, "wb") as f:
        f.write(data if data.endswith(b"\n") else data + b"\n")
        offset = f.tell()
        f.write(b"%d 0 obj\n<< /Length %d >>\nstream\n" % (size, n))
        left = n
        while left:
            chunk = min(left, 8 << 20)
            f.write(os.urandom(chunk))
            left -= chunk
        f.write(b"\nendstream\nendobj\n")
        xref = f.tell()
        f.write(b"xref\n%d 1\n%010d 00000 n \n" % (size, offset))
        f.write(b"trailer\n<< /Size %d %s /Prev %d >>\nstartxref\n%d\n"
                b"%%%%EOF\n" % (size + 1, root, start, xref))


native = R.detect_backend("mupdf")


def classic(folder):
    """outline.pdf rewritten with a classic xref table, for big_pdf."""
    path = os.path.join(folder, "classic.pdf")
    R.run(native.argv("mutool", "clean", CLASSIC, path))
    return path


spec = native.tools["mutool"]
w1 = R.MuPdfBackend({"mutool": R.ToolSpec(
    "mutool", [wsl, "-e", os.path.basename(spec.argv[-1])], "wsl",
    spec.version)})
w1.w1_applies = lambda pdf: True
w1.hold_for_append = lambda path: open(path, "r+b", buffering=0)
made = []
os.makedirs(folder)
try:
    source = classic(folder)
    made.append(source)
    for mb in sizes:
        pdf = os.path.join(folder, "big-%d.pdf" % mb)
        made.append(pdf)
        big_pdf(source, pdf, mb)
        times = []
        for run in range(3):
            mark = R.PageAnnotation(0, "Highlight",
                                    [(72.0, 72.0 + run * 20, 200.0,
                                      90.0 + run * 20)], "",
                                    (1.0, 1.0, 0.0))
            began = time.monotonic()
            done = w1.apply_annotations(pdf, additions=[mark])
            times.append(time.monotonic() - began)
            if len(done.added) != 1 or done.in_place_fallback:
                raise RuntimeError("W1 did not append the one mark")
        print("%4d MB  %s s  (load %.1f)" % (mb, "  ".join(
            "%.2f" % t for t in times), os.getloadavg()[0]))
finally:
    for path in made:
        try:
            os.unlink(path)
        except OSError:
            pass
    os.rmdir(folder)
