"""A planted spin: JS that holds a mutool run `ms` milliseconds, for the
tests and probes that need a run to last -- past a kill, a deadline or a
grace (test_timed_save, test_renderer, savenet_probe). Written once here.

The VM's realtime clock steps (J10): back by 2-3 s about every 31.5 s (the
journal up to 2026-12-01), FORWARD by +2.1 to +3.4 s every 32 s since the
reboots of 2026-12-02. mujs has no monotonic clock: Date.now() reads that
one. A spin that counted Date.now's forward steps in full (the product's
renderer._FORWARD_TIME_JS stopwatch, which these spins used until
2026-12-02) ended early by a forward step that fell in it: a "cannot tell"
save then got its SAVED out in time, and the row's premise was gone
(savenet rows 1534, 1535, 1542 and 1550; test_timed_save t4 and t15).

So a spin counts each reading of the clock as at most READING_CAP_MS. A
busy loop reads the clock every few microseconds, so a step in either
direction costs a spin at most the cap: a forward step ends it no more
than READING_CAP_MS early, and a backward one counts 0, which costs one
reading. The cap's other side: a mutool held off the CPU for longer than
the cap between two readings counts only the cap for that gap, so on a
starved machine a spin runs longer than `ms`, by what the starvation took
beyond the cap, and never shorter.

PDFPANE_SPIN_STEP="<after_ms>:<by_ms>" scripts the clock of every spin made
while it is set: from <after_ms> into the spin on, the clock reads <by_ms>
later (negative: earlier). It is how a review injects a J10 step into the
rows' spins; `spin(ms, step=...)` does the same for one spin.

Shared by tests/test_timed_save.py, tests/test_renderer.py and
tools/harness/savenet_probe.py (which appends tests/ to its path).
"""
import os

#: The most one reading of the clock counts (ms): far below the smallest
#: step seen (2 s) and the smallest margin a row's spin has over its kill
#: (~1.5 s, t4), far above the microseconds between a busy loop's readings.
READING_CAP_MS = 50


def _env_step():
    """(after_ms, by_ms) from PDFPANE_SPIN_STEP, or None."""
    value = os.environ.get("PDFPANE_SPIN_STEP")
    if not value:
        return None
    after, by = value.split(":")
    return int(after), int(by)


def spin(ms, step=None):
    """JS that holds the run `ms` ms of its own counted time (each reading
    at most READING_CAP_MS), in its own function, so it can stand in any
    block of a script. `step`: (after_ms, by_ms), a scripted clock that
    reads by_ms later from after_ms into the spin on (the rows of this
    module's own test); else PDFPANE_SPIN_STEP's, else the real clock."""
    step = step or _env_step()
    clock = "Date.now()"
    if step:
        clock = ("(function (d) { return d - T0 >= %d ? d + %d : d; })"
                 "(Date.now())" % step)
    return ("(function () { var T0 = Date.now(); "
            "function now() { return %s; } "
            "var spun = 0, last = now(); "
            "while (spun < %d) { var at = now(); "
            "if (at > last) spun += Math.min(at - last, %d); "
            "last = at; } })();" % (clock, ms, READING_CAP_MS))
