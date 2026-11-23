"""Windows, faked headless: the job API's DLLs and Popen as _Started uses
them, all writing into one call log.

Not a test module. tests/test_killable.py imports it; the harness's
exit_probe.py loads it by path (tests/ is not a package). Neither imports
the renderer here: job_api() takes the renderer module it builds the real
_JobApi from, so a probe's stand-ins are its own renderer's, never a second
copy's.
"""

import ctypes
import subprocess
import threading
import types

#: A job handle that does not fit in 32 bits.
JOB = 0x7FF0_0000_0777


class _Calls(list):
    def names(self):
        return [call[0] for call in self]


class FakeFunction:
    """A ctypes function: records its calls; argtypes and restype are only
    what the code under test sets. A callable `answer` is called with the
    call's arguments (a park can wait in it)."""

    def __init__(self, name, calls, answer):
        self.name, self.calls, self.answer = name, calls, answer

    def __call__(self, *args):
        self.calls.append((self.name,) + args)
        return self.answer(*args) if callable(self.answer) else self.answer


class FakeDLL:
    def __init__(self, calls, answers):
        self._calls = calls
        self._answers = answers
        self._made = {}

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        if name not in self._made:
            if name not in self._answers:
                raise AttributeError("function %r not found" % name)
            self._made[name] = FakeFunction(name, self._calls,
                                            self._answers[name])
        return self._made[name]


def job_api(renderer, calls, **answers):
    """`renderer`'s real _JobApi over a fake kernel32 and ntdll."""
    kernel = {"CreateJobObjectW": JOB, "AssignProcessToJobObject": 1,
              "TerminateJobObject": 1, "CloseHandle": 1}
    nt = {"NtResumeProcess": 0}
    for name, answer in answers.items():
        (kernel if name in kernel else nt)[name] = answer
    return renderer._JobApi(ctypes, FakeDLL(calls, kernel),
                            FakeDLL(calls, nt))


class FakePipe:
    """A pipe whose reads block until `eof` is set: then its data in one
    read, and its end."""

    def __init__(self, eof, data=b""):
        self.eof, self.data, self.closed = eof, data, False

    def read1(self, size=-1):
        self.eof.wait()
        data, self.data = self.data, b""
        return data

    def close(self):
        self.closed = True


class FakePopen:
    """Popen as _Started uses it. `exits` decides when wait() sees the exit,
    `eof` when the pipes end; `reaped` starts it with its returncode set,
    as a root reaped before its tree let go (A2)."""

    def __init__(self, calls, argv, creationflags=0, eof=None, exits=None,
                 code=0, reaped=False, out_eof=None, out=b"out", **kw):
        calls.append(("Popen", list(argv), creationflags))
        self.calls = calls
        self.pid = 4242
        self._handle = 0x7FF0_0000_0123
        self.eof = eof if eof is not None else threading.Event()
        self.exits = exits if exits is not None else threading.Event()
        self.code = code
        self.returncode = code if reaped else None
        self.stdout = FakePipe(out_eof or self.eof, out)
        self.stderr = FakePipe(self.eof)

    def wait(self, timeout=None):
        if self.returncode is None:
            if not self.exits.wait(timeout):
                raise subprocess.TimeoutExpired("fake", timeout)
            self.returncode = self.code
        return self.returncode

    def kill(self):
        self.calls.append(("p.kill",))
        self.exits.set()


def fake_subprocess(popen):
    """A stand-in for the renderer's `subprocess`: `popen` as its Popen."""
    return types.SimpleNamespace(Popen=popen, PIPE=subprocess.PIPE,
                                 TimeoutExpired=subprocess.TimeoutExpired)
