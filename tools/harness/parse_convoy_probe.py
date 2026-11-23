"""P2: a parse steps aside while a UI thread runs Python (parse-stall round
2, 2026-11-16; design ~/.claude-scratch/pdfpane/parse-stall/design-2.md,
sections 2 and 6).

A sublime_api call gives the GIL up, and a parsing worker waiting for it
takes it; the UI thread then waits a whole switch interval (5 ms) to get it
back, per call -- the convoy: a 20-call poll took ~130 ms beside a parse.
pdftext.courtesy is the worker's answer: at its hand-over points, every
YIELD_EVERY, it sleeps YIELD_SLEEP while a thread of _DEFER_TO is inside
Python, so that thread gets the GIL at once.

verify.pdf's stext JSON, read by the real mutool, is repeated to ~3 MB. A
worker loops the text worker's path on it (stext's page count, then
parse_json) while a Python thread registered with pdftext.defer_to plays the
UI: every 120 ms (the viewport poll's period) 20 `time.sleep(0)` calls, each
a stand-in for an API call that releases the GIL, each timed. Two arms in
one run, on the same input:

  A  _DEFER_TO emptied: the worker never steps aside (the convoy)
  B  as shipped: the main thread, and the UI thread by defer_to

  P2  the per-call MEAN of B < 2.5 ms (half a switch interval), and the
      per-call median of A > 3 ms

A > 3 ms is the instrument's own check: without it, a machine where the
convoy does not form would pass B for nothing (measured here: A ~5.5 ms, one
switch interval). B's calls form TWO groups in every run (2026-11-23,
~/.claude-scratch/pdfpane/convoy/finding.md): ~0.08 ms when the call lands
in the worker's courtesy sleep, ~1.1 ms when the worker takes the GIL during
the call and runs to its next check (YIELD_EVERY, 1 ms, by design). About
half the calls are slow, so B's MEDIAN flips between ~0.1 and ~1.1 ms on a
few tens of microseconds of timer slack -- a median bar fails the product
for nothing. The mean (= a poll's cost / CALLS) measured 0.02-1.25 ms in
every healthy condition tried (quiet, up to 16 CPU burners, 200 us timer
slack) and 5.4-7.6 ms with the courtesy a no-op: about 2x margin on each
side. A Python thread always has a frame, so this
tests the step-aside, not the idle gate; test_pdftext's T5 holds the gate.
Revert courtesy to a no-op and B ~ A: FAIL.

    D=$(mktemp -d); ln -s "$PWD" "$D/PdfPane"; cp tools/harness/*.py "$D/"
    cd "$D" && python3 parse_convoy_probe.py
"""
import json
import os
import statistics
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sublime                                          # noqa: F401
import PdfPane.core.renderer as R
from PdfPane.core import pdftext

FIX = os.path.join(os.path.realpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "PdfPane")), "tests",
    "fixtures")
VERIFY = os.path.join(FIX, "verify.pdf")
JSON_SIZE = 3 * 1000 * 1000     # characters, ~ a 64-page chunk of pgfmanual
POLL = 0.120                    # s: the viewport poll's period (poll_ms)
CALLS = 20                      # API calls per poll
POLLS = 10
FAIL = []


def check(label, ok, detail=""):
    print("%-44s %s %s" % (label, "PASS" if ok else "FAIL", detail))
    if not ok:
        FAIL.append(label)


def repeated_json(raw, size):
    """The document with its pages repeated to about `size` characters,
    written as renderer._join_json writes one."""
    doc = json.loads(raw)
    times = -(-size // len(raw))
    doc["pages"] = doc["pages"] * times
    return json.dumps(doc), len(doc["pages"])


def arm(text, pages, defer):
    """The UI's calls, in ms, while a worker loops count + parse_json.
    `defer(ui_ident)` sets _DEFER_TO for the arm."""
    stop = threading.Event()
    go = threading.Event()
    rounds = []
    calls = []

    def work():
        go.wait()
        while not stop.is_set():
            got = (R._json_page_count(text), len(pdftext.parse_json(text)))
            rounds.append(got == (pages, pages))

    def ui():
        defer(threading.get_ident())
        go.set()
        for _ in range(POLLS):
            time.sleep(POLL)
            for _ in range(CALLS):
                start = time.perf_counter()
                time.sleep(0)
                calls.append((time.perf_counter() - start) * 1000)
        stop.set()

    worker = threading.Thread(target=work)
    player = threading.Thread(target=ui)
    worker.start()
    player.start()
    player.join()
    worker.join()
    return calls, rounds


def main():
    backend = R.detect_backend("mupdf")
    with open(os.path.join(FIX, "verify.json"), encoding="utf-8") as f:
        count = json.load(f)["pages"]
    text, pages = repeated_json(
        backend.stext(VERIFY, list(range(1, count + 1)), "json",
                      page_count=count), JSON_SIZE)
    print("python %s; JSON %d chars, %d pages; %d polls of %d calls every "
          "%d ms; YIELD_EVERY %.4f s, YIELD_SLEEP %.4f s" % (
              sys.version.split()[0], len(text), pages, POLLS, CALLS,
              POLL * 1000, pdftext.YIELD_EVERY, pdftext.YIELD_SLEEP))
    shipped = pdftext._DEFER_TO

    def none(_ident):
        pdftext._DEFER_TO = frozenset()

    def as_shipped(ident):
        pdftext._DEFER_TO = shipped
        pdftext.defer_to(ident)

    medians, means = {}, {}
    try:
        for label, defer in (("A", none), ("B", as_shipped)):
            calls, rounds = arm(text, pages, defer)
            if not rounds or not all(rounds):
                check("P2 arm %s read every page" % label, False,
                      "%d rounds, %d right" % (len(rounds), sum(rounds)))
                return
            ordered = sorted(calls)
            medians[label] = statistics.median(calls)
            means[label] = statistics.fmean(calls)
            slow = sum(1 for c in calls if c >= 0.5)
            print("arm %s: %d calls, per call median %.2f ms, mean %.2f, p95 "
                  "%.2f, max %.1f, %d slow (>= 0.5 ms); the worker parsed %d "
                  "times" % (
                      label, len(calls), medians[label], means[label],
                      ordered[int(0.95 * (len(ordered) - 1))], ordered[-1],
                      slow, len(rounds)))
    finally:
        pdftext._DEFER_TO = shipped     # the UI thread is gone; its id reused
    check("P2 the convoy forms without the courtesy (A)", medians["A"] > 3.0,
          "median %.2f ms, bar > 3 ms" % medians["A"])
    check("P2 and the courtesy dissolves it (B)", means["B"] < 2.5,
          "mean %.2f ms, bar < 2.5 ms" % means["B"])


try:
    main()
except Exception as e:
    import traceback
    traceback.print_exc()
    check("parse_convoy_probe ran to its end", False, repr(e))
print()
print("FAILED: %s" % FAIL if FAIL else "all passed")
sys.exit(1 if FAIL else 0)
