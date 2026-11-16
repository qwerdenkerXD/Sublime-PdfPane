"""P1: the text worker's parses leave the UI thread its turn (parse-stall,
2026-11-16; design ~/.claude-scratch/pdfpane/parse-stall/design.md, 5).

A single C call holds the GIL for its whole run. A plain json.loads or
ET.fromstring of one stext chunk was one, and every Sublime callback that
arrived meanwhile waited for its rest. pdftext.load_json and
pdftext._xml_tree hand the GIL over inside the parse; this probe times it.

verify.pdf's stext JSON and XML, read by the real mutool, are repeated to
~3 MB and ~4 MB. In the same run, plain json.loads and ET.fromstring on them
are timed alone (D_json, D_xml: how long one C call would hold the GIL).
Then the worker's path -- stext's page count, then the parse -- runs on a
thread while the main thread ticks every 10 ms (the stand-in for the plugin
host's UI thread, R7i's meter); the work starts after a go-event, since
Thread.start() waits for the thread and would hide its first C call. A gap
is the time between two ticks.

  P1-json  worst gap < 15 ms + D_json / 2
  P1-xml   worst gap < 15 ms + D_xml / 2

15 ms is the meter's own 10 ms tick plus one 5 ms switch interval. The worst
gap is the median of ROUNDS runs' worst gaps, so one stray pause elsewhere
in the machine does not decide. The bar is a ratio against D measured in the
same run, so a uniformly slower machine moves both sides alike. Load is not
symmetric: D is the best of three plain parses and the gap a median, so
competing work raises the gap more than D and tightens the bar (the margin
seen on JSON is ~20 ms) -- on a heavily loaded machine a FAIL may be the
load's; rerun it idle before believing it. The probe refuses to
judge (FAIL "input too small") if either D is under 40 ms: the gap a revert
leaves would then be too close to the meter's own.

Revert either swap -- parse_json or renderer._json_page_count back to
json.loads, parse_xml back to ET.fromstring -- and its row's worst gap is
about D + 10 ms: FAIL.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 parse_stall_probe.py
"""
import json
import os
import statistics
import sys
import threading
import time
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime                                          # noqa: F401
import PdfPane.core.renderer as R
from PdfPane.core import pdftext

FIX = os.path.join(os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane")), "tests",
    "fixtures")
VERIFY = os.path.join(FIX, "verify.pdf")
JSON_SIZE = 3 * 1000 * 1000     # characters, ~ a 64-page chunk of pgfmanual
XML_SIZE = 4 * 1000 * 1000      # ~ an 8-page batch of it
FLOOR = 40.0                    # ms: D under this is too small to judge
BASE = 15.0                     # ms: the meter's tick + one switch interval
TICK = 0.010
ROUNDS = 3
FAIL = []


def check(label, ok, detail=""):
    print("%-40s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


def alone(fn, reps=3):
    """The shortest of `reps` runs of fn(), in ms, nothing beside it."""
    best = None
    for _ in range(reps):
        start = time.perf_counter()
        fn()
        took = (time.perf_counter() - start) * 1000
        best = took if best is None else min(best, took)
    return best


def meter(work):
    """work() on a thread while this one ticks every TICK -> (result, gaps
    in ms)."""
    box = {}
    done = threading.Event()
    go = threading.Event()

    def run():
        go.wait()
        box["result"] = work()
        done.set()

    gaps = []
    worker = threading.Thread(target=run)
    worker.start()
    last = time.perf_counter()
    go.set()
    while not done.is_set():
        time.sleep(TICK)
        now = time.perf_counter()
        gaps.append((now - last) * 1000)
        last = now
    worker.join()
    return box["result"], gaps


def repeated_json(raw, size):
    """The document with its pages repeated to about `size` characters,
    written as renderer._join_json writes one."""
    doc = json.loads(raw)
    times = -(-size // len(raw))
    doc["pages"] = doc["pages"] * times
    return json.dumps(doc), len(doc["pages"])


def repeated_xml(raw, size, pages):
    """The document with its <page> elements repeated to about `size`."""
    first = raw.index("<page")
    end = raw.rindex("</page>") + len("</page>")
    times = -(-size // len(raw))
    return (raw[:first] + "\n".join([raw[first:end]] * times) + raw[end:],
            pages * times)


def json_path(text):
    """What the text worker does with an index chunk: stext's count
    (renderer._json_page_count, in _resume_short), then parse_json."""
    return R._json_page_count(text), len(pdftext.parse_json(text))


def xml_path(text):
    """The same for an XML batch: stext's count (MuPdfBackend.stext's own
    lambda), then parse_xml."""
    return (len(R._XML_PAGE.findall(pdftext.without_names(text))),
            len(pdftext.parse_xml(text)))


def judge(label, work, text, pages, held):
    worst = []
    over50 = []
    for _ in range(ROUNDS):
        result, gaps = meter(lambda: work(text))
        if result != (pages, pages):
            check(label + " read every page", False,
                  "%r, expected %d twice" % (result, pages))
            return
        worst.append(max(gaps))
        over50.append(sum(g > 50 for g in gaps))
    bar = BASE + held / 2
    median = statistics.median(worst)
    check(label, median < bar,
          "worst gap %.1f ms (rounds %s; gaps > 50 ms: %s), bar %.1f ms "
          "= %.0f + D %.1f / 2" % (
              median, ", ".join("%.1f" % w for w in worst),
              ", ".join(str(n) for n in over50), bar, BASE, held))


def main():
    backend = R.detect_backend("mupdf")
    with open(os.path.join(FIX, "verify.json"), encoding="utf-8") as f:
        count = json.load(f)["pages"]
    numbers = list(range(1, count + 1))
    big_json, json_pages = repeated_json(
        backend.stext(VERIFY, numbers, "json", page_count=count), JSON_SIZE)
    big_xml, xml_pages = repeated_xml(
        backend.stext(VERIFY, numbers, "xml", page_count=count), XML_SIZE,
        count)
    plain_xml = pdftext.well_formed(big_xml)
    d_json = alone(lambda: json.loads(big_json))
    d_xml = alone(lambda: ET.fromstring(plain_xml))
    print("python %s; JSON %d chars, %d pages, D_json %.1f ms; XML %d chars, "
          "%d pages, D_xml %.1f ms" % (
              sys.version.split()[0], len(big_json), json_pages, d_json,
              len(big_xml), xml_pages, d_xml))
    if d_json < FLOOR or d_xml < FLOOR:
        check("input too small", False,
              "D_json %.1f ms, D_xml %.1f ms: both must be >= %.0f ms to "
              "tell a hold from the meter's own gaps" % (d_json, d_xml,
                                                          FLOOR))
        return
    judge("P1-json count + parse_json", json_path, big_json, json_pages,
          d_json)
    judge("P1-xml count + parse_xml", xml_path, big_xml, xml_pages, d_xml)


try:
    main()
except Exception as e:
    import traceback
    traceback.print_exc()
    check("parse_stall_probe ran to its end", False, repr(e))
print()
print("FAILED: %s" % FAIL if FAIL else "all passed")
sys.exit(1 if FAIL else 0)
