"""D38: the replay. RJ16e's own runs -- the probe loaded as a normal package,
Default's save_on_focus_lost listener before it, 4215 and 4213 -- replayed
through the declined-reload rule's state (core/declined.py: Asks,
Deactivations, answered_tag), as the design's replay
(changed-on-disk/v9-replay/v9_replay.py) reads them, three runs per arm
(tests/fixtures/rj16e: the first three by time, the earlier probe's pilot
085256 excluded, trimmed to the events and fields read here).

What the recordings give and the rule decides:
  (a) a pre whose own stack held the probe's dialog call is ours when the
      save's buffer is that call's and save_on_focus_lost is on;
  (b) a pre the async thread made from Default's on_deactivated_async
      through run_command('save') is ours when the deactivation it answers
      -- the head of that view's FIFO, PdfPane's listener coming after
      Default's (RJ16e: 126/126) -- came while the call was out;
  everything else is his, and asks: absorbed under the call about its
  buffer, pending while focus is None, a close scope is open, the call is
  out or a save of its buffer is open, shown otherwise; released at
  on_activated, a close command's post hook and the call's return.

The accounting of the rig that is not the rule's is the design replay's,
verbatim: a save at the unregistered copy's nag box (R26) and Default's save
of a deactivation held behind a probe box the rule would not have shown
("merged") are counted apart; the re-activation of such a box is skipped.
The oracle is the design replay's own count for each of these runs (its -v
detail over this fixture: one ask per completed user action, 24 for each
setting-off run's eight actions).
"""

import collections
import glob
import gzip
import json
import os
import unittest

import declined

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURE = os.path.join(HERE, "fixtures", "rj16e")
CLOSE = set(declined.CLOSE_COMMANDS)
WINDOW = 1                      # the rig's one window

#: The design replay's v9 asks for each fixture run (v9_replay.py -v).
ORACLE = {
    "20261110-085635-rj16e-menusave-on": 1,
    "20261110-090033-rj16e-seq-off": 8,
    "20261110-090423-rj16e-ctrlw-on": 1,
    "20261110-090749-rj16e-appswitch-on": 1,
    "20261110-090938-rj16e-seq-off": 8,
    "20261110-091316-rj16e-seq-off": 8,
    "20261110-091643-rj16e-ctrls-on": 1,
    "20261110-091823-rj16e-ctrls-on": 1,
    "20261110-091937-rj16e-menusave-on": 1,
    "20261110-092114-rj16e-menusave-on": 1,
    "20261110-092224-rj16e-saveall-on": 1,
    "20261110-092359-rj16e-saveall-on": 1,
    "20261110-092508-rj16e-build-on": 1,
    "20261110-092632-rj16e-build-on": 1,
    "20261110-092726-rj16e-tabswitch-on": 1,
    "20261110-092831-rj16e-tabswitch-on": 1,
    "20261110-092907-rj16e-ctrlw-on": 1,
    "20261110-093032-rj16e-ctrlw-on": 1,
    "20261110-093127-rj16e-tabx-on": 0,         # stopped before S's answer
    "20261110-093217-rj16e-tabx-on": 1,
    "20261110-093340-rj16e-tabx-on": 1,
    "20261110-093438-rj16e-middle-on": 1,
    "20261110-093558-rj16e-middle-on": 1,
    "20261110-093652-rj16e-appswitch-on": 1,
    "20261110-093815-rj16e-appswitch-on": 1,
    "20261110-093915-rj16e-clone-on": 1,
    "20261110-094035-rj16e-clone-on": 1,
    "20261110-094129-rj16e-menusave-on-notruth": 1,
    "20261110-094901-rj16e-ctrls-on": 1,
    "20261110-095412-rj16e-saveall-on": 1,
    "20261110-095710-rj16e-build-on": 1,
    "20261110-100000-rj16e-tabswitch-on": 1,
    "20261110-100637-rj16e-middle-on": 1,
    "20261110-101117-rj16e-clone-on": 1,
    "20261110-101346-rj16e-menusave-on-notruth": 1,
    "20261110-104657-rj16e-menusave-on-notruth": 1,
}


def rows_of(name):
    with gzip.open(os.path.join(FIXTURE, name + ".jsonl.gz"), "rt",
                   encoding="utf-8") as fh:
        rows = [json.loads(line) for line in fh]
    rows.sort(key=lambda r: r["t"])
    return rows


def replay(name, use_a=True, use_b=True):
    """The asks the rule shows over one recorded run: [(buffer, seq)]."""
    rows = rows_of(name)
    asks = declined.Asks()
    fifo = declined.Deactivations()
    taker = {}                      # (view, n) -> what took the focus
    saves = {}                      # seq -> {"ours", "buffer", "open", ...}
    shown = []
    call = [None]                   # (buffer, answered at)
    probe_calls = []                # the probe's own dialogs, by buffer
    posted_buf = {}
    probe_answer = {}
    for r in rows:
        if r["kind"] == "ask-answer":
            probe_answer.setdefault(r.get("seq"), r["t"])
    answers = sorted(r["t"] for r in rows if r["kind"] == "ask-answer")
    pushed = collections.Counter()

    def box_after(t):
        for x in rows:
            if x["t"] >= t and x["t"] - t < 400e6 and x["kind"] in (
                    "box-up", "switch", "other-created"):
                if x["kind"] == "box-up":
                    return (x.get("title", "") + " "
                            + " ".join(x.get("texts", [])))[:28]
                return x["kind"]
        return "-"

    def save_open(record):
        return any(s["open"] and s["buffer"] == record.buffer_id
                   for s in saves.values())

    def release(t):
        while call[0] is None:
            record = asks.release(lambda rec: WINDOW, save_open)
            if record is None:
                return
            show(record, t)

    def show(record, t):
        shown.append((record.buffer_id, record.claim_gen, t))
        answer = probe_answer.get(record.claim_gen)
        if not (answer and answer >= t):
            answer = next((a for a in answers if a >= t), None)
        if answer:
            asks.enter(record.buffer_id, reload_ask=True)
            call[0] = (record.buffer_id, answer)

    for r in rows:
        kind, t = r["kind"], r["t"]
        if call[0] is not None and t >= call[0][1]:
            call[0] = None
            asks.leave()
            release(t)              # the call's return (F5)
        if kind == "ask-posted":
            posted_buf[r.get("seq")] = r.get("buffer")
        elif kind == "ask-show":
            probe_calls.append(posted_buf.get(r.get("seq")))
        elif kind == "ask-answer" and probe_calls:
            probe_calls.pop()
        if kind == "on_deactivated":
            view = r["view"]
            fifo.push(view, bool(r.get("modal_out")))
            taker[(view, pushed[view])] = (box_after(t), t)
            pushed[view] += 1
            for s in saves.values():
                if s["open"] and not r.get("modal_out") \
                        and s["why"] == "his":
                    s["taker"] = box_after(t)
            if not r.get("modal_out"):
                asks.deactivated(view)
        elif kind == "on_deactivated_async":
            fifo.pop(r["view"])
        elif kind == "on_activated":
            if call[0] is None and any(0 <= t - g < 150e6 for g in answers):
                continue            # a probe box the rule did not show
            asks.activated(r["view"])
            release(t)
        elif kind == "on_close":
            fifo.drop(r.get("view"))
        elif kind in ("on_window_command", "on_text_command") \
                and r.get("command") in CLOSE:
            asks.close_hook(WINDOW, r["command"])
        elif kind in ("on_post_window_command", "on_post_text_command") \
                and r.get("command") in CLOSE:
            if asks.close_post(WINDOW, r["command"]):
                release(t)
        elif kind == "on_pre_save":
            seq = r["seq"]
            if seq in saves:
                continue
            sig = r["sig"]
            stack = sig["stack"]
            asking = probe_calls[-1] if probe_calls else None
            ours, why = False, "his"
            if stack.get("own_ok_cancel"):
                ours = (use_a and bool(sig.get("sofl"))
                        and sig.get("buffer") == asking)
                why = "a" if ours else "his-in-call"
            elif stack.get("sofl_rc"):
                view = (stack.get("sofl_rc_view") or [None])[0]
                tag = declined.answered_tag(fifo, view, False)
                ours = use_b and tag is True
                why = "b" if ours else "his-default"
                if not ours:
                    # The design replay's accounting: the nag (R26), and a
                    # save of his held behind a probe box the rule would
                    # not have shown, merged into the record already there.
                    took, td = taker.get(
                        (view, pushed[view] - len(_fifo_left(fifo, view))),
                        ("?", None))
                    if "unregistered" in took:
                        why = "nag"
                    elif td is not None and any(
                            td <= when <= t for b, _s, when in shown
                            if b == sig.get("buffer")):
                        why = "merged"
            saves[seq] = {"ours": ours, "why": why, "open": True,
                          "buffer": sig.get("buffer"), "taker": ""}
        elif kind == "on_post_save" and r.get("entries") == 0 \
                and r.get("seq") in saves:
            saves[r["seq"]]["open"] = False
        elif kind in ("ask-run", "ask-capped") and r.get("seq") in saves \
                and not saves[r["seq"]].get("decided"):
            s = saves[r["seq"]]
            s["decided"] = True
            if s["why"] == "his" and "unregistered" in s.get("taker", ""):
                s["why"] = "nag"
            if s["ours"] or s["why"] in ("nag", "merged"):
                continue
            record = declined.Record(0, s["buffer"], r["seq"], "save")
            placed = asks.place(record, WINDOW, save_open(record))
            if placed == declined.SHOWN and call[0] is None:
                show(record, t)
            elif placed == declined.SHOWN:
                asks.pending[record.buffer_id] = record
            release(t)
    return shown


def _fifo_left(fifo, view):
    """What is left in a view's FIFO (the head first)."""
    with fifo._lock:
        return list(fifo._fifo.get(view) or ())


class TestTheReplay(unittest.TestCase):

    def runs(self):
        names = sorted(os.path.basename(p)[:-len(".jsonl.gz")]
                       for p in glob.glob(os.path.join(FIXTURE, "*.gz")))
        self.assertEqual(sorted(names), sorted(ORACLE))
        return names

    def test_every_run_asks_as_the_design_s_replay(self):
        """D38: section 1.6's table for these runs -- one ask per completed
        user action, setting on and off."""
        for name in self.runs():
            self.assertEqual(len(replay(name)), ORACLE[name], name)

    def test_without_a_the_cascade_s_count(self):
        """The revert D38 names: signature (a) removed, the saves our own
        box caused ask -- more asks on every setting-on arm with a box."""
        more = [name for name in self.runs()
                if len(replay(name, use_a=False)) > ORACLE[name]]
        self.assertTrue(more)
        self.assertTrue(all(len(replay(name, use_a=False)) >= ORACLE[name]
                            for name in self.runs()))
        for name in self.runs():
            if name.endswith("-seq-off"):
                self.assertEqual(len(replay(name, use_a=False)),
                                 ORACLE[name], name)     # (a) never fires

    def test_without_b_the_cascade_s_count(self):
        """And (b) removed: Default's held saves of our box's deactivation
        ask too."""
        more = [name for name in self.runs()
                if len(replay(name, use_b=False)) > ORACLE[name]]
        self.assertTrue(more)


if __name__ == "__main__":
    unittest.main()
