"""A fake Linux clipboard tool, for tests/test_clipboard.py's Linux rows
-- PdfPane test fake: never the real tool (the mark clipboard_guard.py
looks for; without it the suite refuses to run a file of this name).
(copy-image design v4.1 10.15 v3, 5.15-5.17). The test copies this file
into a folder of its own as `xclip` and as `wl-copy`, and that folder is
the whole PATH of the run, so the real tools are never found: under WSLg
they would reach his Windows clipboard.

It models each real tool's input rule, as the row asks:
  * xclip: -selection (its default is PRIMARY), -target (default a text
    target), -i, then the files it reads whole; stdin when there are none.
  * wl-copy: --type, --primary; a positional argument is copied AS TEXT;
    else stdin is the data.
Then it forks a server that keeps its inherited stdio, logs what it serves
-- the sha256 of the data, the selection, the target, its pid, group and
session -- and lives FAKE_SERVE s (the test kills it by pid). The launcher
waits until that line is written, as the real tools take the selection
before they signal success, and exits 0. The wl-copy server ignores SIGHUP,
as the real one does (wl-copy.c); the xclip server does not.

FAKE_MODE: ok (default); hang (before any fork); fork-hang (the server
forked, then the launcher hangs); fail (FAKE_STDERR on stderr, exit
FAKE_RC). FAKE_DELAY: seconds the launcher takes before its fork (a slow
tool). Every process logs its own line to FAKE_LOG first.
"""
import hashlib
import json
import os
import signal
import sys
import time

TOOL = os.path.basename(sys.argv[0])
LOG = os.environ["FAKE_LOG"]
MODE = os.environ.get("FAKE_MODE", "ok")
SERVE = float(os.environ.get("FAKE_SERVE", "30"))


def log(role, **fields):
    record = dict(role=role, tool=TOOL, pid=os.getpid(), pgid=os.getpgrp(),
                  sid=os.getsid(0), **fields)
    with open(LOG, "a") as f:
        f.write(json.dumps(record) + "\n")


def what_it_takes(args):
    """(selection, target, data) by the tool's own rule."""
    if TOOL == "xclip":
        selection, target, files = "primary", "UTF8_STRING", []
        i = 0
        while i < len(args):
            if args[i] in ("-selection", "-sel") and i + 1 < len(args):
                selection, i = args[i + 1], i + 2
            elif args[i] in ("-target", "-t") and i + 1 < len(args):
                target, i = args[i + 1], i + 2
            elif args[i] in ("-i", "-in"):
                i += 1
            else:
                files.append(args[i])
                i += 1
        if not files:
            return selection, target, sys.stdin.buffer.read()
        data = b""
        for name in files:
            try:
                with open(name, "rb") as f:
                    data += f.read()
            except OSError as e:
                sys.stderr.write("xclip: %s: %s\n" % (name, e.strerror))
                sys.exit(1)
        return selection, target, data
    selection, target, text = "clipboard", None, []
    i = 0
    while i < len(args):
        if args[i] in ("--type", "-t") and i + 1 < len(args):
            target, i = args[i + 1], i + 2
        elif args[i] in ("--primary", "-p"):
            selection, i = "primary", i + 1
        else:
            text.append(args[i])
            i += 1
    if text:
        return selection, "text/plain;charset=utf-8", " ".join(text).encode()
    return selection, target, sys.stdin.buffer.read()


def fork_server(selection, target, data):
    """The server, forked; returns in the launcher once it serves."""
    ready, told = os.pipe()
    if os.fork():
        os.close(told)
        os.read(ready, 1)
        return
    os.close(ready)
    if TOOL == "wl-copy":
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
    log("server", sha=hashlib.sha256(data).hexdigest(), selection=selection,
        target=target)
    os.write(told, b"!")
    time.sleep(SERVE)
    os._exit(0)


log("launcher", mode=MODE)
if MODE == "hang":
    time.sleep(10 ** 6)
if MODE == "fail":
    sys.stderr.write(os.environ.get("FAKE_STDERR", ""))
    sys.stderr.flush()
    sys.exit(int(os.environ.get("FAKE_RC", "1")))
taken = what_it_takes(sys.argv[1:])
time.sleep(float(os.environ.get("FAKE_DELAY", "0")))
fork_server(*taken)
if MODE == "fork-hang":
    time.sleep(10 ** 6)
os._exit(0)
