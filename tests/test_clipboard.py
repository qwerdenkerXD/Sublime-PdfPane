"""Copy > Image's clipboard (core/clipboard.py; design v4 step S5, on v3
step 8): the band reader, fill_dib and the Windows route on fake user32 and
kernel32 -- headless, never a real clipboard.

The fakes record every call in order, so a row can read what happened in
which section; their memory is a bytearray per global block, which the
route's memmove writes into, so a row reads back the very bytes the
clipboard would have been handed.
"""

import contextlib
import ctypes
import hashlib
import io
import itertools
import json
import os
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
CORE = os.path.join(os.path.dirname(HERE), "core")
HARNESS = os.path.join(os.path.dirname(HERE), "tools", "harness")
sys.path.insert(0, CORE)
sys.path.insert(0, HERE)

# Before clipboard is imported, and whether or not tests/run.py runs this
# module: its routes start tools (review 7's (2)).
import clipboard_guard_arm                      # noqa: E402
clipboard_guard_arm.arm()

import clipboard as C                   # noqa: E402


def pam_bytes(width, height, rgb_rows):
    """A PAM as _COPY_JS writes the paint on white: RGB, bottom-up rows."""
    head = ("P7\nWIDTH %d\nHEIGHT %d\nDEPTH 3\nMAXVAL 255\nTUPLTYPE RGB\n"
            "ENDHDR\n" % (width, height)).encode("ascii")
    return head + b"".join(rgb_rows)


def pixels(width, height):
    """Rows of distinct pixels, so a swapped channel or row shows."""
    return [bytes(v for x in range(width)
                  for v in ((x * 7 + y) % 256, (y * 13) % 256,
                            (x + 2 * y) % 256))
            for y in range(height)]


def reference_dib(width, height, rows):
    """The CF_DIB, by hand: BITMAPINFOHEADER, 32 bpp, BI_RGB, bottom-up
    (positive height), then each row's pixels as B, G, R, 0xFF."""
    head = struct.pack("<IiiHHIIiiII", 40, width, height, 1, 32, 0,
                       width * height * 4, 0, 0, 0, 0)
    body = b"".join(bytes(v for i in range(0, len(row), 3)
                          for v in (row[i + 2], row[i + 1], row[i], 0xFF))
                    for row in rows)
    return head + body


class Trickle(io.RawIOBase):
    """A source that answers every read with at most `most` bytes (V11)."""

    def __init__(self, data, most):
        self.data, self.most, self.at = data, most, 0

    def readable(self):
        return True

    def readinto(self, buf):
        count = min(self.most, len(buf), len(self.data) - self.at)
        buf[:count] = self.data[self.at:self.at + count]
        self.at += count
        return count


# ------------------------------------------------------ the band reader

class TestTheDib(unittest.TestCase):
    """v3 step 8: the DIB equals a reference built by hand, X = 0xFF (C4,
    B3), band by band at any band height."""

    def check(self, width, height, band_rows=None):
        rows = pixels(width, height)
        pam = C.Pam(io.BytesIO(pam_bytes(width, height, rows)))
        out = bytearray(C.dib_size(width, height))

        def write(offset, data):
            out[offset:offset + len(data)] = data
        saved = C.BAND_BYTES
        if band_rows:
            C.BAND_BYTES = band_rows * width * 3
        try:
            self.assertTrue(C.fill_dib(pam, write))
        finally:
            C.BAND_BYTES = saved
        self.assertEqual(bytes(out), reference_dib(width, height, rows))

    def test_one_band(self):
        self.check(37, 11)

    def test_many_bands_and_a_short_last_one(self):
        self.check(37, 11, band_rows=3)

    def test_one_pixel(self):
        self.check(1, 1)

    def test_a_token_change_between_bands_ends_the_fill(self):
        rows = pixels(8, 9)
        pam = C.Pam(io.BytesIO(pam_bytes(8, 9, rows)))
        asked = []
        saved, C.BAND_BYTES = C.BAND_BYTES, 3 * 8 * 3
        try:
            done = C.fill_dib(pam, lambda o, d: None,
                              lambda: asked.append(1) or len(asked) < 2)
        finally:
            C.BAND_BYTES = saved
        self.assertFalse(done)


class TestShortReads(unittest.TestCase):
    """v3 step 8, V11: a source may answer fewer bytes than asked, a byte at
    a time even, and the picture still comes out whole; a source that ends
    early is a ShortFile, never a picture cut short. Source (a), a file,
    is the only one S5 builds (10.15)."""

    def test_a_trickling_source(self):
        rows = pixels(13, 7)
        data = pam_bytes(13, 7, rows)
        for most in (1, 2, 5, 64):
            pam = C.Pam(Trickle(data, most))
            out = bytearray(C.dib_size(13, 7))
            C.fill_dib(pam, lambda o, d: out.__setitem__(
                slice(o, o + len(d)), d))
            self.assertEqual(bytes(out), reference_dib(13, 7, rows), most)

    def test_a_cut_source_is_a_short_file(self):
        data = pam_bytes(13, 7, pixels(13, 7))
        for cut in (len(data) - 1, len(data) - 13 * 3, 40, 3):
            with self.assertRaises(C.ShortFile, msg=cut):
                C.fill_dib(C.Pam(Trickle(data[:cut], 4)), lambda o, d: None)

    def test_read_exactly(self):
        buf = bytearray(10)
        self.assertEqual(C.read_exactly(Trickle(b"0123456789xyz", 3), buf),
                         10)
        self.assertEqual(bytes(buf), b"0123456789")

    def test_not_a_pam(self):
        with self.assertRaises(ValueError):
            C.Pam(io.BytesIO(b"P6\n3 3\n255\n" + bytes(27)))
        with self.assertRaises(ValueError):
            C.Pam(io.BytesIO(b"P7\nWIDTH 2\nHEIGHT 2\nDEPTH 4\nMAXVAL 255\n"
                             b"ENDHDR\n" + bytes(16)))


# ------------------------------------------------------- the Windows fakes

class FakeFunction:
    def __init__(self, name, calls, answer):
        self.name, self.calls, self.answer = name, calls, answer

    def __call__(self, *args):
        self.calls.append((self.name,) + args)
        return self.answer(*args) if callable(self.answer) else self.answer


class FakeDLL:
    """A WinDLL: each function records its call and answers as told."""

    def __init__(self, calls, answers):
        self._calls, self._answers, self._made = calls, answers, {}

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        if name not in self._made:
            if name not in self._answers:
                raise AttributeError("function %r not found" % name)
            self._made[name] = FakeFunction(name, self._calls,
                                            self._answers[name])
        return self._made[name]


class FakeCtypes:
    """ctypes as the route uses it, its memmove writing into the fake
    blocks. `windll` raises: the route must never touch it (C1)."""

    def __init__(self, machine):
        self.machine = machine
        for name in ("c_void_p", "c_uint", "c_size_t", "c_uint32", "c_int",
                     "c_wchar_p", "POINTER", "byref",
                     "create_unicode_buffer"):
            setattr(self, name, getattr(ctypes, name))

    def get_last_error(self):
        return self.machine.last_error

    def memmove(self, dst, src, count):
        self.machine.poke(dst, src[:count])

    @property
    def windll(self):
        raise AssertionError("ctypes.windll touched (C1)")


class Machine:
    """A Windows clipboard, faked: global blocks, a clipboard that may be
    held by another program for some tries, a sequence number that moves
    as J3 measured (+1 at EmptyClipboard, +1 per SetClipboardData, +2 at
    CloseClipboard), and a holder with or without a window (J9a).

    Strict where the route could be wrong unseen (review 5's F2, F4): a
    block is written only while it is locked -- GlobalUnlock takes its
    address away -- and OpenClipboard opens only for the window the route
    made and has not destroyed; any other owner, NULL included, is
    refused."""

    WINDOW = 0x42

    BASE = 0x7FF0_0000_0000     # addresses past 32 bits

    def __init__(self, held_tries=0, holder="notepad.exe", window=True,
                 refuse=(), seq=100):
        self.calls = []
        self.blocks = {}            # handle -> bytearray
        self.addresses = {}         # address -> handle
        self.freed = []
        self.data = {}              # format -> handle, on the clipboard
        self.seq = seq
        self.held_tries = held_tries
        self.holder_name, self.holder_window = holder, window
        self.refuse = set(refuse)   # formats SetClipboardData refuses
        self.last_error = 0
        self.open = False
        self.window = None          # the live window the route made
        self.next = 1
        self.user32 = FakeDLL(self.calls, {
            "CreateWindowExW": self.create_window,
            "DestroyWindow": self.destroy_window,
            "OpenClipboard": self.open_clipboard,
            "CloseClipboard": self.close_clipboard,
            "EmptyClipboard": self.empty,
            "SetClipboardData": self.set_data,
            "GetClipboardSequenceNumber": lambda: self.seq,
            "RegisterClipboardFormatW": lambda name: 0xC0DE,
            "GetOpenClipboardWindow": lambda: 0x99 if self.holder_window
            else None,
            "GetWindowThreadProcessId": self.thread_process,
        })
        self.kernel32 = FakeDLL(self.calls, {
            "GlobalAlloc": self.alloc, "GlobalLock": self.lock,
            "GlobalUnlock": self.unlock, "GlobalFree": self.free,
            "OpenProcess": lambda access, inherit, pid: 0x77,
            "QueryFullProcessImageNameW": self.image_name,
            "CloseHandle": 1,
        })
        self.ctypes = FakeCtypes(self)

    def alloc(self, flags, size):
        handle = self.BASE + (self.next << 32)
        self.next += 1
        self.blocks[handle] = bytearray(size)
        return handle

    def lock(self, handle):
        self.addresses[handle + 0x10] = handle
        return handle + 0x10

    def unlock(self, handle):
        for address in [a for a, h in self.addresses.items() if h == handle]:
            del self.addresses[address]     # no write after this (F4)
        self.last_error = 0         # unlocked: 0, and no error (C2)
        return 0

    def free(self, handle):
        self.freed.append(handle)
        return None                 # NULL on success (C2)

    def poke(self, address, data):
        for base, handle in self.addresses.items():
            block = self.blocks[handle]
            if base <= address < base + len(block):
                offset = address - base
                block[offset:offset + len(data)] = data
                return
        raise AssertionError("memmove outside every locked block")

    def create_window(self, *args):
        self.window = self.WINDOW
        return self.WINDOW

    def destroy_window(self, hwnd):
        if hwnd == self.window:
            self.window = None
        return 1

    def open_clipboard(self, hwnd):
        if not hwnd or hwnd != self.window:     # never NULL (F2)
            self.last_error = 1400              # ERROR_INVALID_WINDOW_HANDLE
            return 0
        if self.held_tries:
            self.held_tries -= 1
            return 0
        self.open = True
        return 1

    def close_clipboard(self):
        self.open = False
        self.seq += 2
        return 1

    def empty(self):
        self.data.clear()
        self.seq += 1
        return 1

    def set_data(self, fmt, handle):
        if fmt in self.refuse:
            self.last_error = 5
            return None
        self.data[fmt] = handle
        self.seq += 1
        return handle

    def thread_process(self, hwnd, pid):
        pid._obj.value = 4242
        return 1

    def image_name(self, process, flags, buf, size):
        buf.value = "C:\\Windows\\System32\\" + self.holder_name
        return 1

    def route(self, sleep=None):
        return C.WindowsRoute(self.ctypes, self.user32, self.kernel32,
                              sleep=sleep or (lambda s: None))

    def names(self):
        return [call[0] for call in self.calls]


class _Route(unittest.TestCase):

    W, H = 21, 9

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="clipboard test ")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.rows = pixels(self.W, self.H)
        self.pam = os.path.join(self.dir, "copy.pam")
        with open(self.pam, "wb") as f:
            f.write(pam_bytes(self.W, self.H, self.rows))
        self.png = os.path.join(self.dir, "copy.png")
        self.png_bytes = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 3
        with open(self.png, "wb") as f:
            f.write(self.png_bytes)
        C._OURS[0] = None
        self.addCleanup(C._OURS.__setitem__, 0, None)

    def write(self, machine, baseline=None, current=None, sleep=None):
        return machine.route(sleep).write(
            self.png, self.pam, machine.seq if baseline is None else baseline,
            current)


class TestWhatGoesOn(_Route):
    """QN (his form, 2026-11-07: "PNG first + bitmap on white"; v4.1 2.3,
    9.1): the PNG first, then CF_DIB painted on white, and nothing else --
    no text format, no CF_DIBV5. Both blocks hold the exact bytes."""

    def test_the_png_first_then_the_dib(self):
        m = Machine()
        result = self.write(m)
        self.assertEqual(result.kind, C.Result.WRITTEN, result)
        sets = [call[1] for call in m.calls if call[0] == "SetClipboardData"]
        self.assertEqual(sets, [0xC0DE, C.CF_DIB])
        self.assertEqual(sorted(m.data), sorted([0xC0DE, C.CF_DIB]))
        self.assertEqual(bytes(m.blocks[m.data[0xC0DE]]), self.png_bytes)
        self.assertEqual(bytes(m.blocks[m.data[C.CF_DIB]]),
                         reference_dib(self.W, self.H, self.rows))
        self.assertIsNone(result.line)
        register = [call for call in m.calls
                    if call[0] == "RegisterClipboardFormatW"]
        self.assertEqual(register, [("RegisterClipboardFormatW", "PNG")])


class TestTheOpenSection(_Route):
    """v3 step 8, C3: every allocation, lock, fill and unlock before
    OpenClipboard; inside the section only the clipboard's own calls; the
    message-only window around it (C5, J9a), destroyed after the close."""

    INSIDE = {"GetClipboardSequenceNumber", "EmptyClipboard",
              "SetClipboardData", "CloseClipboard"}

    def test_no_alloc_inside(self):
        m = Machine()
        self.write(m)
        names = m.names()
        opened = names.index("OpenClipboard")
        closed = names.index("CloseClipboard")
        self.assertEqual(set(names[opened + 1:closed]) - self.INSIDE, set(),
                         names[opened:closed + 1])
        for name in ("GlobalAlloc", "GlobalLock", "GlobalUnlock"):
            self.assertTrue(all(k < opened for k, n in enumerate(names)
                                if n == name), name)
        create = [c for c in m.calls if c[0] == "CreateWindowExW"][0]
        self.assertEqual(create[9], C.HWND_MESSAGE)
        self.assertLess(names.index("CreateWindowExW"), opened)
        self.assertGreater(names.index("DestroyWindow"), closed)


class TestTheOpener(_Route):
    """Review 5's F2 and F4, on the strict fakes: the clipboard is opened
    for the message-only window the route made, never NULL, on every try;
    and no block is written once it is unlocked."""

    def test_opened_for_our_window(self):
        m = Machine(held_tries=2)
        self.assertEqual(self.write(m).kind, C.Result.WRITTEN)
        opens = [c for c in m.calls if c[0] == "OpenClipboard"]
        self.assertEqual(opens, [("OpenClipboard", Machine.WINDOW)] * 3)
        names = m.names()
        self.assertLess(names.index("CreateWindowExW"),
                        names.index("OpenClipboard"))
        self.assertEqual(m.calls[-1], ("DestroyWindow", Machine.WINDOW))

    def test_the_fake_refuses_another_opener(self):
        """The instrument could see it: NULL is refused."""
        m = Machine()
        self.assertEqual(m.open_clipboard(None), 0)
        self.assertRaises(AssertionError, m.poke, 0x10, b"x")

    def test_every_write_lands_while_locked(self):
        m = Machine()
        self.assertEqual(self.write(m).kind, C.Result.WRITTEN)
        self.assertEqual(m.addresses, {})       # every block unlocked


class TestTheSequenceGuard(_Route):
    """v3 step 8, B2 and V9: the clipboard changed since the press read its
    number -> closed without emptying, nothing written; but a number our
    own last write left is accepted, so a job never blames our own write."""

    def test_a_changed_sequence_closes_without_emptying(self):
        m = Machine()
        result = self.write(m, baseline=m.seq - 1)
        self.assertEqual(result.kind, C.Result.CHANGED)
        self.assertNotIn("EmptyClipboard", m.names())
        self.assertNotIn("SetClipboardData", m.names())
        self.assertIn("CloseClipboard", m.names())
        self.assertEqual(result.line, "PdfPane: the clipboard changed while "
                         "copying -- nothing was copied")
        self.assertEqual(m.data, {})

    def test_our_own_last_number_is_accepted(self):
        m = Machine()
        baseline = m.seq
        self.assertEqual(self.write(m, baseline).kind, C.Result.WRITTEN)
        # A second job whose press read the number before our first write.
        self.assertEqual(self.write(m, baseline).kind, C.Result.WRITTEN)


class TestOurNumberAfterTheClose(_Route):
    """Row 5.11 (J3): the sequence number moves +2 at CloseClipboard, so
    our own number is read after the close; read inside, a later job would
    blame our own write."""

    def test_after_the_close(self):
        m = Machine(seq=500)
        self.write(m)
        # +1 empty, +1 PNG, +1 DIB, +2 close
        self.assertEqual(C._OURS[0], 505)
        self.assertEqual(C._OURS[0], m.seq)


class TestTheConventions(_Route):
    """v3 step 8, C2: GlobalUnlock answers 0 on success too, and its last
    error decides; GlobalFree answers NULL on success; a handle the
    clipboard took is never freed, one it refused is ours to free;
    RegisterClipboardFormatW answers 0 on failure."""

    def test_taken_handles_are_not_freed(self):
        m = Machine()
        self.write(m)
        self.assertEqual(m.freed, [])

    def test_a_refused_handle_is_freed_and_png_only_said(self):
        m = Machine(refuse=[C.CF_DIB])
        result = self.write(m)
        self.assertEqual(result.kind, C.Result.PNG_ONLY)
        self.assertEqual(result.line, "PdfPane: copied the image as PNG "
                         "only -- see the console")
        self.assertIn("CF_DIB", result.detail)
        dib = [c for c in m.calls if c[0] == "SetClipboardData"
               and c[1] == C.CF_DIB][0][2]
        self.assertEqual(m.freed, [dib])

    def test_the_png_refused_is_bitmap_only(self):
        """Review 5's F1: the PNG refused but CF_DIB taken -- the clipboard
        holds our bitmap, so it is said as PNG_ONLY is, never as a
        failure."""
        m = Machine(refuse=[0xC0DE])
        result = self.write(m)
        self.assertEqual(result.kind, C.Result.BITMAP_ONLY)
        self.assertEqual(result.line, "PdfPane: copied the image as a "
                         "bitmap only -- see the console")
        self.assertIn("SetClipboardData(PNG): WinError 5", result.detail)
        self.assertEqual(sorted(m.data), [C.CF_DIB])
        png = [c for c in m.calls if c[0] == "SetClipboardData"
               and c[1] == 0xC0DE][0][2]
        self.assertEqual(m.freed, [png])
        self.assertEqual(C._OURS[0], m.seq)

    def test_both_refused_is_a_failure(self):
        m = Machine(refuse=[C.CF_DIB, 0xC0DE])
        result = self.write(m)
        self.assertEqual(result.kind, C.Result.FAILED)
        self.assertEqual(len(m.freed), 2)

    def test_an_unlock_that_failed(self):
        m = Machine()

        def unlock(handle):
            m.last_error = 158          # ERROR_NOT_LOCKED
            return 0
        m.kernel32._answers["GlobalUnlock"] = unlock
        result = self.write(m)
        self.assertEqual(result.kind, C.Result.FAILED)
        self.assertIn("GlobalUnlock", result.detail)
        self.assertNotIn("OpenClipboard", m.names())

    def test_no_png_format(self):
        m = Machine()
        m.user32._answers["RegisterClipboardFormatW"] = lambda name: 0
        result = self.write(m)
        self.assertEqual(result.kind, C.Result.FAILED)
        self.assertNotIn("GlobalAlloc", m.names())
        self.assertNotIn("OpenClipboard", m.names())


class TestTheToken(_Route):
    """v4.1 2.4: the job's token is asked after the fill and again inside
    the open section, just before EmptyClipboard. A newer press there
    writes nothing and says nothing."""

    def test_after_the_fill(self):
        # The PAM is one band: the fill asks once, then the check after it.
        m = Machine()
        asked = []
        result = self.write(m, current=lambda: asked.append(1) or
                            len(asked) < 2)
        self.assertEqual(result.kind, C.Result.CANCELLED)
        self.assertIsNone(result.line)
        self.assertEqual(len(asked), 2)
        self.assertNotIn("OpenClipboard", m.names())
        self.assertEqual(len(m.freed), 2)

    def test_between_the_bands(self):
        m = Machine()
        saved, C.BAND_BYTES = C.BAND_BYTES, self.W * 3 * 2
        try:
            result = self.write(m, current=lambda: False)
        finally:
            C.BAND_BYTES = saved
        self.assertEqual(result.kind, C.Result.CANCELLED)
        self.assertNotIn("OpenClipboard", m.names())

    def test_inside_the_section(self):
        m = Machine()
        answers = iter([True] * 20)
        opened = []

        def current():
            if m.open:
                opened.append(1)
                return False
            return next(answers)
        result = self.write(m, current=current)
        self.assertEqual(result.kind, C.Result.CANCELLED)
        self.assertEqual(opened, [1])
        self.assertNotIn("EmptyClipboard", m.names())
        self.assertIn("CloseClipboard", m.names())


class TestABriefHolder(_Route):
    """Row 5.9 (C3 revised, J9a: a 25 ms holder is written on try 3 or 4):
    OpenClipboard tried OPEN_TRIES times OPEN_GAP apart; a holder that lets
    go within them -> written, no busy line."""

    def test_written_on_the_fourth_try(self):
        m = Machine(held_tries=3)
        slept = []
        result = self.write(m, sleep=slept.append)
        self.assertEqual(result.kind, C.Result.WRITTEN)
        self.assertIsNone(result.line)
        self.assertEqual(m.names().count("OpenClipboard"), 4)
        self.assertEqual(slept, [C.OPEN_GAP] * 3)
        self.assertEqual((C.OPEN_TRIES, C.OPEN_GAP), (5, 0.010))


class TestAHolderThatStays(_Route):
    """Row 5.10 (J9a): a holder for 1 s outlasts the tries -> the busy line
    naming it from its window's process; one that opened with no window has
    no name, and the line says "another program". Nothing is written, both
    blocks are freed, and the window is destroyed."""

    def test_the_holder_named(self):
        m = Machine(held_tries=100)
        result = self.write(m)
        self.assertEqual(result.kind, C.Result.HELD)
        self.assertEqual(result.line, "PdfPane: notepad.exe has the "
                         "clipboard open -- try again")
        self.assertEqual(m.names().count("OpenClipboard"), C.OPEN_TRIES)
        self.assertNotIn("EmptyClipboard", m.names())
        self.assertEqual(len(m.freed), 2)
        self.assertIn("DestroyWindow", m.names())

    def test_a_holder_with_no_window(self):
        m = Machine(held_tries=100, window=False)
        self.assertEqual(self.write(m).line, "PdfPane: another program has "
                         "the clipboard open -- try again")


class TestOurOwnLock(_Route):
    """V9: our own writes, one at a time, the lock taken non-blocking: a
    second job while one writes is "busy" at once, never kept waiting."""

    def test_busy(self):
        self.assertTrue(C._LOCK.acquire(False))
        try:
            m = Machine()
            result = self.write(m)
        finally:
            C._LOCK.release()
        self.assertEqual(result.kind, C.Result.OURS_BUSY)
        self.assertEqual(result.line, "PdfPane: the clipboard is busy -- "
                         "try again")
        self.assertEqual(m.calls, [])


class TestTheRoute(unittest.TestCase):
    """Row 5.20, its Windows and macOS half (10.13, 10.15): a route is
    present only where it can run -- Windows' when its libraries load,
    macOS's when osascript is found -- and otherwise route() is None with
    the reason PdfPane: Status prints. Linux's half is TestTheLinuxRule
    (S5b). And v3 step 8: private WinDLLs, ctypes.windll
    never touched (C1); a host where ctypes cannot be imported has no route
    (C7); 64-bit handles (c_void_p)."""

    def test_macos_where_osascript_is(self):
        found, why = C.route_status("darwin", which=lambda name:
                                    "/usr/bin/" + name)
        self.assertIsInstance(found, C.MacRoute)
        self.assertIsNone(why)

    def test_macos_without_osascript(self):
        found, why = C.route_status("darwin", which=lambda name: None)
        self.assertIsNone(found)
        self.assertEqual(why, "osascript was not found")

    def test_elsewhere(self):
        self.assertEqual(C.route_status("freebsd12"),
                         (None, "not built for freebsd12"))

    def test_windows_that_cannot_load(self):
        def broken():
            raise OSError("[WinError 126] user32 not found")
        found, why = C.route_status("win32", broken)
        self.assertIsNone(found)
        self.assertIn("could not be loaded", why)
        self.assertIn("WinError 126", why)

    def test_windows_through_private_dlls(self):
        m = Machine()
        found = C.route("win32", lambda: (m.ctypes, m.user32, m.kernel32))
        self.assertIsInstance(found, C.WindowsRoute)
        self.assertIs(m.user32.SetClipboardData.restype, ctypes.c_void_p)
        self.assertEqual(m.user32.SetClipboardData.argtypes,
                         [ctypes.c_uint, ctypes.c_void_p])
        self.assertIs(m.kernel32.GlobalAlloc.restype, ctypes.c_void_p)

    def test_no_ctypes_no_route(self):
        """C7: with ctypes unimportable the module still imports, and the
        Windows route is None -- through the real loader."""
        import importlib
        saved = sys.modules.get("ctypes")
        sys.modules["ctypes"] = None            # import ctypes raises
        try:
            fresh = importlib.reload(C)
            self.assertIsNone(fresh.route("win32"))
        finally:
            if saved is None:
                del sys.modules["ctypes"]
            else:
                sys.modules["ctypes"] = saved
            importlib.reload(C)

    def test_the_real_loader_uses_windll_never(self):
        """C1, C7, read from the code: no `.windll` anywhere, the two
        private WinDLLs with their last error, and ctypes imported only
        inside the loader's function, never at the module's top."""
        import ast
        import inspect
        tree = ast.parse(inspect.getsource(C))
        self.assertFalse([n for n in ast.walk(tree)
                          if isinstance(n, ast.Attribute)
                          and n.attr == "windll"])
        top = [n for n in tree.body if isinstance(n, (ast.Import,
                                                       ast.ImportFrom))]
        self.assertFalse([n for n in top for a in n.names
                          if a.name == "ctypes"])
        loads = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                 and isinstance(n.func, ast.Attribute)
                 and n.func.attr == "WinDLL"]
        self.assertEqual(sorted(n.args[0].value for n in loads),
                         ["kernel32", "user32"])
        self.assertTrue(all(any(k.arg == "use_last_error" and k.value.value
                                for k in n.keywords) for n in loads))


class FakeOsascript:
    """A fake osascript, a real executable run through the real core: it
    logs its arguments after the script (png, baseline, ours) and then runs
    `body`, a shell script."""

    def __init__(self, test, body):
        self.folder = tempfile.mkdtemp(prefix="fake osascript ")
        test.addCleanup(shutil.rmtree, self.folder, True)
        self.log = os.path.join(self.folder, "runs")
        self.path = os.path.join(self.folder, "osascript")
        with open(self.path, "w") as f:
            f.write('#!/bin/sh\n# PdfPane test fake: never the real tool\n'
                    '[ "$1 $2 $3" = "-l JavaScript -e" ] || '
                    'exit 99\nshift 4\necho "$# $*" >> "%s"\n%s\n'
                    % (self.log, body))
        os.chmod(self.path, 0o755)
        saved = C.OSASCRIPT
        C.OSASCRIPT = self.path
        test.addCleanup(setattr, C, "OSASCRIPT", saved)
        ours = C._OURS[0]
        test.addCleanup(C._OURS.__setitem__, 0, ours)

    def runs(self):
        try:
            with open(self.log) as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []


class TestTheMacRoute(unittest.TestCase):
    """Row 5.19 (10.15 v3): the macOS route with a fake osascript -- one
    run through the one core, bounded by CLIPBOARD_TOOL_TIMEOUT, never
    stopped, the baseline the job read and our own last count passed in.
    "Copied" only on the script's marker `OK <changeCount>` AND rc 0, and
    that count is then our own (_OURS); rc 0 with no marker is "osascript
    gave no answer"; the count moved is "the clipboard changed while
    copying"; every other failure is 10.15's line, its reason said."""

    def setUp(self):
        C._OURS[0] = None

    def write(self, body, baseline=7):
        fake = FakeOsascript(self, body)
        return C.MacRoute().write("/x y/a.png", "/x y/a.pam", baseline), fake

    def line(self, body):
        return self.write(body)[0].line

    def test_its_run(self):
        result, fake = self.write("echo OK 8")
        self.assertEqual(result.kind, C.Result.WRITTEN)
        self.assertIsNone(result.line)
        self.assertEqual(fake.runs(), ["3 /x y/a.png 7 "])
        self.assertEqual(C._OURS[0], 8)
        self.assertEqual(C.CLIPBOARD_TOOL_TIMEOUT, 10.0)
        self.assertIn("changeCount", C._MACOS_JS)

    def test_our_own_count_goes_in(self):
        """Our last write's count is passed, so the script reads it as
        ours, never as "changed" (10.15: `_OURS` from the marker)."""
        _first, fake = self.write("echo OK 8")
        C.MacRoute().write("/x y/a.png", None, 7)
        self.assertEqual(fake.runs(), ["3 /x y/a.png 7 ", "3 /x y/a.png 7 8"])

    def test_the_script_accepts_ours(self):
        """The script's own guard, read from its text: neither the baseline
        nor ours is "changed"."""
        self.assertIn('if (count != argv[1] && count != argv[2]) return '
                      '"CHANGED";', C._MACOS_JS)

    def test_rc_0_with_no_marker(self):
        for out in ("", "something else", "WRITTEN 9", "OK", "OK x", "OK ²"):
            self.assertEqual(self.line("echo '%s'" % out), "PdfPane: could "
                             "not put the image on the clipboard -- "
                             "osascript gave no answer", out)
            self.assertIsNone(C._OURS[0], out)

    def test_the_marker_without_rc_0(self):
        self.assertEqual(self.line("echo OK 9; exit 1"), "PdfPane: could not "
                         "put the image on the clipboard -- osascript exited "
                         "with status 1")
        self.assertIsNone(C._OURS[0])

    def test_the_count_moved(self):
        self.assertEqual(self.line("echo CHANGED"), "PdfPane: the clipboard "
                         "changed while copying -- nothing was copied")

    def test_a_non_zero_exit_says_its_stderr(self):
        self.assertEqual(
            self.line("printf '\\n  \\nexecution error: Error: the "
                      "pasteboard refused the image (-2700)\\nmore\\n' >&2; "
                      "exit 1"),
            "PdfPane: could not put the image on the clipboard -- "
            "osascript: execution error: Error: the pasteboard refused the "
            "image (-2700)")

    def test_not_found_at_the_run(self):
        self.assertEqual(self.line("exit 127"), "PdfPane: could not put the "
                         "image on the clipboard -- osascript was not found")

    def test_it_does_not_start(self):
        fake = FakeOsascript(self, "")
        C.OSASCRIPT = os.path.join(fake.folder, "missing")
        line = C.MacRoute().write("/tmp/x.png", None, 7).line
        self.assertTrue(line.startswith(
            "PdfPane: could not put the image on the clipboard -- could not "
            "start osascript (FileNotFoundError: "), line)
        self.assertIn(C.OSASCRIPT, line)

    def test_out_of_clock(self):
        saved = C.CLIPBOARD_TOOL_TIMEOUT
        C.CLIPBOARD_TOOL_TIMEOUT = 0.3
        self.addCleanup(setattr, C, "CLIPBOARD_TOOL_TIMEOUT", saved)
        began = time.monotonic()
        result, fake = self.write("exec sleep 30")
        # Its own bound, the shared one: 0.3 s and the kill, never longer.
        self.assertLess(time.monotonic() - began, 2.0)
        self.assertEqual(result.line, "PdfPane: could not put the image on "
                         "the clipboard -- osascript did not finish within "
                         "0.3 s")

    def test_the_count_first(self):
        fake = FakeOsascript(self, "echo COUNT 41")
        self.assertEqual(C.MacRoute().sequence(), 41)
        self.assertEqual(fake.runs(), ["0 "])
        FakeOsascript(self, "echo boom >&2; exit 1")
        self.assertEqual(C.MacRoute().sequence().reason, "osascript: boom")
        FakeOsascript(self, "echo COUNT x")
        self.assertEqual(C.MacRoute().sequence().reason,
                         "osascript gave no answer")

    def test_the_counts_reason_is_said(self):
        """Review 5's F5: a baseline run that failed keeps its reason, and
        the write answers it -- so 10.15's "could not start osascript
        (<the error>)" can be said -- and runs nothing more."""
        fake = FakeOsascript(self, "echo OK 9")
        C.OSASCRIPT = os.path.join(fake.folder, "missing")
        baseline = C.MacRoute().sequence()
        self.assertEqual(baseline.kind, C.Result.FAILED)
        C.OSASCRIPT = fake.path
        line = C.MacRoute().write("/tmp/x.png", None, baseline).line
        self.assertTrue(line.startswith(
            "PdfPane: could not put the image on the clipboard -- could not "
            "start osascript (FileNotFoundError: "), line)
        self.assertEqual(fake.runs(), [])
        self.assertIsNone(C._OURS[0])

    def test_no_count_no_run(self):
        result, fake = self.write("echo OK 9", baseline=None)
        self.assertEqual(result.kind, C.Result.FAILED)
        self.assertEqual(fake.runs(), [])

    def test_a_superseded_job_writes_nothing(self):
        """Review 5's F3: the newer press's job writes first; the older
        job, superseded, reaches its write after it and must not write --
        no run, our own count left as the newer write set it."""
        fake = FakeOsascript(self, "echo OK 9")
        tokens = {"older": 1, "newer": 2}
        current = [2]
        newer = C.MacRoute().write("/x y/b.png", None, 7,
                                   lambda: current[0] == tokens["newer"])
        older = C.MacRoute().write("/x y/a.png", None, 7,
                                   lambda: current[0] == tokens["older"])
        self.assertEqual(newer.kind, C.Result.WRITTEN)
        self.assertEqual(older.kind, C.Result.CANCELLED)
        self.assertIsNone(older.line)
        self.assertEqual(fake.runs(), ["3 /x y/b.png 7 "])
        self.assertEqual(C._OURS[0], 9)

    def test_one_write_at_a_time(self):
        """The clipboard slot (10.15's class 3): a second write while ours
        runs is told busy, and runs nothing."""
        fake = FakeOsascript(self, "echo OK 8")
        self.assertTrue(C._LOCK.acquire(blocking=False))
        try:
            result = C.MacRoute().write("/tmp/x.png", None, 7)
        finally:
            C._LOCK.release()
        self.assertEqual(result.kind, C.Result.OURS_BUSY)
        self.assertEqual(fake.runs(), [])

    def test_route_runs_nothing(self):
        """5.19's "the UI thread never runs osascript", its S5 half:
        route() -- asked by pictures_possible() from sync_wanted, on the UI
        thread -- only looks the tool up. The job's half (the baseline read
        first on its worker, never in run()) is S8's."""
        fake = FakeOsascript(self, "echo COUNT 1")
        found = C.route("darwin", which=lambda name: name)
        self.assertIsInstance(found, C.MacRoute)
        self.assertEqual(fake.runs(), [])


class TestTheReasonLine(unittest.TestCase):
    """10.15 v3's reason line (M3, G5, W2, R2), never invented: the first
    non-empty line of the error file, else of the collected stderr; a
    leading "<tool>: " stripped; total and capped."""

    def file(self, blob):
        folder = tempfile.mkdtemp(prefix="reason ")
        self.addCleanup(shutil.rmtree, folder, True)
        path = os.path.join(folder, "tool.err")
        with open(path, "wb") as f:
            f.write(blob)
        return path

    def test_the_file_first(self):
        path = self.file(b"\n\nError: Can't open display: :0\n")
        self.assertEqual(C.tool_reason("xclip", 1, b"from the pipe", path),
                         "xclip: Error: Can't open display: :0")

    def test_the_pipe_when_the_file_says_nothing(self):
        for path in (self.file(b"  \n"), "/no/such/tool.err", None):
            self.assertEqual(
                C.tool_reason("sh", 2, b"sh: 1: cannot open /x/image.png: "
                              b"No such file\n", path),
                "sh: 1: cannot open /x/image.png: No such file", path)

    def test_its_own_name_stripped(self):
        self.assertEqual(
            C.tool_reason("xclip", 1, b"xclip: Error: Can't open display"),
            "xclip: Error: Can't open display")

    def test_status_only_when_both_are_empty(self):
        self.assertEqual(C.tool_reason("xclip", 127, b""), "xclip was not "
                         "found")
        self.assertEqual(C.tool_reason("xclip", 2, b"\n"), "xclip exited "
                         "with status 2")
        self.assertEqual(
            C.tool_reason("xclip", 127, b"xclip: error while loading shared "
                          b"libraries: libXmu.so.6"),
            "xclip: error while loading shared libraries: libXmu.so.6")

    def test_capped(self):
        self.assertEqual(C.tool_reason("t", 1, b"x" * 500),
                         "t: " + "x" * C.REASON_CHARS)
        late = b"\n" * C.REASON_BYTES + b"too late"
        self.assertEqual(C.tool_reason("t", 1, late), "t exited with status 1")
        self.assertEqual(C.tool_reason("t", 1, b"", self.file(late)),
                         "t exited with status 1")
        self.assertEqual(C.tool_reason("t", 1, b"caf\xe9 \xff"),
                         "t: caf� �")


class TestTheLinuxRule(unittest.TestCase):
    """Row 5.20, its Linux half (10.15 v3, W1, pending his answer): xclip
    when DISPLAY is set and xclip is found, else wl-copy when
    WAYLAND_DISPLAY is set and wl-copy is found, else no route -- the
    fall-through by the tool found, not by the variable. With no route, the
    reason Status prints: "no display" only with neither variable set, and
    "install ..." never names a tool that is installed. Nothing is run."""

    TOOLS = ("xclip", "wl-copy")
    VARIABLES = ("DISPLAY", "WAYLAND_DISPLAY")

    def status(self, variables, tools):
        environ = {name: ":0" for name in variables}
        return C.route_status("linux", which=lambda name: (
            "/usr/bin/" + name if name in tools else None), environ=environ)

    def tool(self, variables, tools):
        found, why = self.status(variables, tools)
        return found.tool if found else why

    def test_x11_only(self):
        self.assertEqual(self.tool(["DISPLAY"], self.TOOLS), "xclip")
        self.assertIsInstance(self.status(["DISPLAY"], self.TOOLS)[0],
                              C.XclipRoute)

    def test_wayland_only(self):
        self.assertEqual(self.tool(["WAYLAND_DISPLAY"], self.TOOLS),
                         "wl-copy")
        self.assertIsInstance(self.status(["WAYLAND_DISPLAY"],
                                          self.TOOLS)[0], C.WlCopyRoute)

    def test_both_set(self):
        both = self.VARIABLES
        self.assertEqual(self.tool(both, self.TOOLS), "xclip")
        self.assertEqual(self.tool(both, ["xclip"]), "xclip")
        self.assertEqual(self.tool(both, ["wl-copy"]), "wl-copy")
        self.assertEqual(self.tool(both, []), "install xclip (X11) or "
                         "wl-clipboard (Wayland)")

    def test_neither(self):
        self.assertEqual(self.status([], self.TOOLS), (None, "no display"))
        self.assertEqual(C.route_status("linux", which=lambda n: n,
                                        environ={"DISPLAY": ""}),
                         (None, "no display"))

    def test_a_variable_with_its_tool_missing(self):
        self.assertEqual(self.tool(["DISPLAY"], ["wl-copy"]),
                         "install xclip (X11)")
        self.assertEqual(self.tool(["WAYLAND_DISPLAY"], ["xclip"]),
                         "install wl-clipboard (Wayland)")

    def test_every_case(self):
        """A route only where its tool can run; "install" never names an
        installed tool; "no display" only with neither variable."""
        for n in range(3):
            for variables in itertools.combinations(self.VARIABLES, n):
                for m in range(3):
                    for tools in itertools.combinations(self.TOOLS, m):
                        found, why = self.status(variables, tools)
                        case = (variables, tools, why)
                        runnable = [t for t in self.TOOLS if t in tools and
                                    C.LINUX_TOOLS[t].variable in variables]
                        self.assertEqual(found is not None, bool(runnable),
                                         case)
                        if found:
                            self.assertIn(found.tool, runnable, case)
                            continue
                        self.assertEqual(why == "no display", not variables,
                                         case)
                        for t in tools:
                            self.assertNotIn(C.LINUX_TOOLS[t].install, why,
                                             case)

    def test_the_order_is_one_line(self):
        self.assertEqual(C.LINUX_ORDER, ("xclip", "wl-copy"))

    def test_the_real_environment_is_read(self):
        with mock.patch.dict(os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY":
                                          ""}):
            self.assertEqual(C.route_status("linux", which=lambda n: n),
                             (None, "no display"))


class TestWhereTheBaselineIsRead(unittest.TestCase):
    """Review 9's T1: each real route says where the copy job reads its
    baseline (design v4 4.4; attack-detach R7): Windows' sequence number is
    a plain call, read at the press; macOS's change count is an osascript
    run, read on the job's worker, never on the UI thread; Linux has none
    to read."""

    def test_the_flags(self):
        self.assertIs(C.WindowsRoute.READ_AT_PRESS, True)
        self.assertIs(C.MacRoute.READ_AT_PRESS, False)
        self.assertIs(C.XclipRoute.READ_AT_PRESS, True)
        self.assertIs(C.WlCopyRoute.READ_AT_PRESS, True)
        self.assertIsNone(C.XclipRoute().sequence())


class TestAnErrorWithNoMessage(unittest.TestCase):
    """Review 12's F3: an exception with no message is said by its name
    alone, never with a dangling ": " -- the Windows load, and a macOS or
    Linux tool that cannot start (its _Started raising, so nothing runs)."""

    def test_the_text(self):
        self.assertEqual(C.error_text(OSError()), "OSError")
        self.assertEqual(C.error_text(OSError("gone")), "OSError: gone")

    def test_windows_cannot_load(self):
        def broken():
            raise OSError()
        self.assertEqual(C.route_status("win32", broken)[1],
                         "the Windows clipboard could not be loaded "
                         "(OSError)")

    def test_a_tool_that_cannot_start(self):
        with mock.patch.object(C.renderer, "_Started",
                               side_effect=OSError()):
            self.assertEqual(C._osascript([])[2],
                             "could not start osascript (OSError)")
            if sys.platform != "win32":
                self.assertEqual(C._linux_route("xclip", "/x.png", "/x.err"),
                                 (None, "could not start xclip (OSError)"))


class TestTheStatusLine(unittest.TestCase):
    """Design v4 S9 (C14), v4.1 10.13: PdfPane: Status prints the route and
    its status -- Windows' as tested, macOS's and Linux's as untested so
    far with a request to report, and with no route the reason, and that a
    tool installed since needs PdfPane reloaded (C7)."""

    def line(self, platform, variables=(), tools=()):
        environ = {name: ":0" for name in variables}
        m = Machine()
        found, why = C.route_status(
            platform, lambda: (m.ctypes, m.user32, m.kernel32),
            lambda name: "/usr/bin/" + name if name in tools else None,
            environ)
        return C.status_line(found, why)

    def test_each(self):
        self.assertEqual(self.line("win32"),
                         "Copy \u25b8 Image: Windows clipboard")
        self.assertEqual(self.line("darwin", tools=["osascript"]),
                         "Copy \u25b8 Image: macOS pasteboard via osascript "
                         "-- untested so far, please report problems")
        self.assertEqual(self.line("linux", ["DISPLAY"], ["xclip"]),
                         "Copy \u25b8 Image: Linux clipboard via xclip (X11) "
                         "-- untested so far, please report problems")
        self.assertEqual(self.line("linux", ["WAYLAND_DISPLAY"], ["wl-copy"]),
                         "Copy \u25b8 Image: Linux clipboard via wl-copy "
                         "(Wayland) -- untested so far, please report "
                         "problems")

    def test_none_says_why(self):
        """A tool not found asks for a reload after installing one; no
        display, or no route built, does not (review 10's F2)."""
        for args, why in (((("linux", ["DISPLAY"]), "install xclip (X11)")),
                          (("darwin",), "osascript was not found")):
            self.assertEqual(
                self.line(*args), "Copy \u25b8 Image: not available -- %s "
                "(looked for once, at the start: restart Sublime after "
                "installing a tool)" % why)
        self.assertEqual(self.line("linux"),
                         "Copy \u25b8 Image: not available -- no display")
        self.assertEqual(self.line("sunos5"), "Copy \u25b8 Image: not "
                         "available -- not built for sunos5")

    def test_found_since_the_start(self):
        """Review 10's F2: none at the start, one found since -- named,
        with the reload the tabs need to use it."""
        for tool, variable, session in (("xclip", "DISPLAY", "X11"),
                                        ("wl-copy", "WAYLAND_DISPLAY",
                                         "Wayland")):
            found = C.route_status("linux", which=lambda name: name,
                                   environ={variable: ":0"})[0]
            self.assertEqual(
                C.status_line(None, "install whatever", found),
                "Copy \u25b8 Image: not available -- found %s (%s) since "
                "the start: restart Sublime" % (tool, session))


class FakeTools:
    """The fake xclip and wl-copy (fake_clipboard_tool.py) in a folder of
    their own (with a space), which is the WHOLE PATH while a test runs:
    the real tools are never found, so never run. Every process they start
    is killed by its pid, checked to be one of theirs, at the test's end.
    The copy folder is copy-XXXXXXXX with its PNG (random bytes, so a
    served sha is this PNG's)."""

    def __init__(self, test, mode="ok", **env):
        self.test = test
        self.bin = tempfile.mkdtemp(prefix="fake tools ")
        test.addCleanup(shutil.rmtree, self.bin, True)
        with open(os.path.join(HERE, "fake_clipboard_tool.py")) as f:
            source = f.read()
        for name in ("xclip", "wl-copy"):
            path = os.path.join(self.bin, name)
            with open(path, "w") as f:
                f.write("#!%s -SE\n%s" % (sys.executable, source))
            os.chmod(path, 0o755)
        self.log = os.path.join(self.bin, "log")
        values = dict(PATH=self.bin, FAKE_LOG=self.log, FAKE_MODE=mode)
        values.update(env)
        patch = mock.patch.dict(os.environ, values)
        patch.start()
        test.addCleanup(patch.stop)
        test.addCleanup(self.kill)
        for name in ("xclip", "wl-copy"):
            test.assertEqual(shutil.which(name), os.path.join(self.bin, name))
        self.folder = os.path.join(tempfile.mkdtemp(prefix="copy root "),
                                   "copy-abcd1234")
        os.mkdir(self.folder)
        test.addCleanup(shutil.rmtree, os.path.dirname(self.folder), True)
        self.png = os.path.join(self.folder, "image.png")
        self.data = os.urandom(5000)
        with open(self.png, "wb") as f:
            f.write(self.data)
        self.sha = hashlib.sha256(self.data).hexdigest()
        self.err = os.path.join(self.folder, "tool.err")

    def records(self, role=None):
        try:
            with open(self.log) as f:
                found = [json.loads(line) for line in f]
        except FileNotFoundError:
            return []
        return [r for r in found if role is None or r["role"] == role]

    def servers(self):
        return self.records("server")

    def ours(self, pid):
        try:
            with open("/proc/%d/cmdline" % pid, "rb") as f:
                return self.bin.encode() in f.read()
        except OSError:
            return False

    def kill(self):
        for record in self.records():
            if alive(record["pid"]) and self.ours(record["pid"]):
                os.kill(record["pid"], signal.SIGKILL)

    def gone(self, pid, within=2.0):
        """Gone or a zombie -- an orphan's reaper may be a moment late."""
        end = time.monotonic() + within
        while alive(pid) and time.monotonic() < end:
            time.sleep(0.01)
        return not alive(pid)


def state(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            return f.read().rsplit(")", 1)[1].split()[0]
    except OSError:
        return "gone"


def alive(pid):
    return state(pid) not in ("gone", "Z")


@unittest.skipIf(os.name == "nt", "POSIX sessions and signals")
class _Linux(unittest.TestCase):

    def setUp(self):
        saved = C.CLIPBOARD_TOOL_TIMEOUT
        self.addCleanup(setattr, C, "CLIPBOARD_TOOL_TIMEOUT", saved)

    def write(self, route, tools):
        began = time.monotonic()
        with contextlib.redirect_stdout(io.StringIO()) as said:
            result = route.write(tools.png, None, None)
        return result, time.monotonic() - began, said.getvalue()


class TestTheLinuxCopy(_Linux):
    """Row 5.15 (10.15 v3 (1)): through the sh-exec fit on master's
    unchanged session mode, each tool takes the PNG by its own input rule
    -- xclip `-selection clipboard -target image/png -i <png>`, wl-copy
    `--type image/png` with the PNG on stdin and no positional -- and its
    server serves it, alive afterwards in a session of its own; rc 0 within
    0.5 s, and no console line."""

    def check(self, route, tool):
        tools = FakeTools(self)
        result, took, said = self.write(route, tools)
        self.assertEqual(result.kind, C.Result.WRITTEN, result)
        self.assertIsNone(result.line)
        self.assertLess(took, 0.5)
        self.assertEqual(said, "")
        [server] = tools.servers()
        self.assertEqual(server["tool"], tool)
        self.assertEqual(server["sha"], tools.sha)
        self.assertEqual(server["selection"], "clipboard")
        self.assertEqual(server["target"], "image/png")
        self.assertTrue(alive(server["pid"]))
        self.assertNotEqual(server["sid"], os.getsid(0))
        self.assertEqual(server["sid"], server["pgid"])
        return tools

    def test_xclip(self):
        self.check(C.XclipRoute(), "xclip")

    def test_wl_copy(self):
        self.check(C.WlCopyRoute(), "wl-copy")

    def test_the_paths_are_never_code(self):
        """A folder with a space, quotes, $( ), a backtick and a leading
        dash in it."""
        tools = FakeTools(self)
        odd = os.path.join(os.path.dirname(tools.folder),
                           "-q'uo\"te $(touch PWNED) `touch PWNED` *")
        os.mkdir(odd)
        png = os.path.join(odd, "image.png")
        shutil.copy(tools.png, png)
        for route in (C.XclipRoute(), C.WlCopyRoute()):
            self.assertEqual(route.write(png, None, None).kind,
                             C.Result.WRITTEN)
        self.assertEqual([s["sha"] for s in tools.servers()], [tools.sha] * 2)
        self.assertFalse(os.path.exists("PWNED"))
        self.assertFalse(os.path.exists(os.path.join(odd, "PWNED")))

    def test_the_server_outlives_a_hangup_of_the_host(self):
        """The SIGHUP arm, xclip's model only (the wl-copy model ignores
        SIGHUP, as the real one does): the copy is made from a child host
        in a group of its own, standing for Sublime's plugin host, and that
        group -- never the test's -- is hung up. The server lives on.

        The child puts SIGHUP back to its default first: a suite started
        under nohup hands its children SIGHUP ignored, and the host then
        never died (review F8; Sublime's plugin host has the default)."""
        tools = FakeTools(self)
        host = subprocess.Popen(
            [sys.executable, "-c", "import signal\n"
             "signal.signal(signal.SIGHUP, signal.SIG_DFL)\n"
             "import sys, time; sys.path.insert(0, %r)"
             "\nsys.path.insert(0, %r)\nimport clipboard_guard\n"
             "clipboard_guard.install()\nimport clipboard\n"
             "print(clipboard.XclipRoute().write(%r, None, None).kind, "
             "flush=True)\ntime.sleep(60)" % (CORE, HARNESS, tools.png)],
            stdout=subprocess.PIPE, start_new_session=True)
        self.addCleanup(lambda: host.poll() is None and host.kill())
        self.addCleanup(host.stdout.close)
        self.assertEqual(host.stdout.readline().strip(), b"written")
        group = os.getpgid(host.pid)
        self.assertEqual(group, host.pid)
        self.assertNotEqual(group, os.getpgrp())
        [server] = tools.servers()
        self.assertTrue(alive(server["pid"]))
        os.killpg(group, signal.SIGHUP)
        host.wait(5)
        self.assertEqual(host.returncode, -signal.SIGHUP)
        time.sleep(0.3)
        self.assertTrue(alive(server["pid"]), state(server["pid"]))
        self.assertEqual(server["sha"], tools.sha)

    def test_a_superseded_job_writes_nothing(self):
        """Review 5's F3, on Linux's twin of the check: the older job,
        superseded, reaches its write after the newer one's and runs
        nothing."""
        tools = FakeTools(self)
        newer = C.XclipRoute().write(tools.png, None, None, lambda: True)
        older = C.XclipRoute().write(tools.png, None, None, lambda: False)
        self.assertEqual(newer.kind, C.Result.WRITTEN)
        self.assertEqual(older.kind, C.Result.CANCELLED)
        self.assertEqual(len(tools.records("launcher")), 1)

    def test_never_on_windows(self):
        """G3: the Linux route refuses to run on win32."""
        tools = FakeTools(self)
        with mock.patch.object(sys, "platform", "win32"):
            with self.assertRaises(ValueError):
                C._linux_route("xclip", tools.png, tools.err)
        self.assertEqual(tools.records(), [])


class TestTheLinuxBounds(_Linux):
    """Row 5.16 (10.15 v3, M1, W4): a launcher that hangs before its fork,
    and one that forks then hangs, return within the timeout + 0.5 s with
    the timeout line and no server left; and at the edge -- the timeout
    while the launcher is a zombie after exit 0, held there by a hook at
    the reap -- the answer is rc 0 with the server alive and its sha
    right, or the timeout with no server: never rc 0 with no server. The
    timeout is 1 s here, not 10, for the suite's time; its line says 1 s."""

    TIMEOUT = 1.0

    def setUp(self):
        _Linux.setUp(self)
        C.CLIPBOARD_TOOL_TIMEOUT = self.TIMEOUT

    def hang(self, mode):
        tools = FakeTools(self, mode)
        result, took, _said = self.write(C.XclipRoute(), tools)
        self.assertEqual(result.line, "PdfPane: could not put the image on "
                         "the clipboard -- xclip did not finish within 1 s")
        self.assertLess(took, self.TIMEOUT + 0.5)
        launchers = tools.records("launcher")
        self.assertEqual(len(launchers), 1)
        for record in tools.records():
            self.assertTrue(tools.gone(record["pid"]), record)
        return tools

    def test_a_hang_before_the_fork(self):
        self.assertEqual(self.hang("hang").servers(), [])

    def test_a_hang_after_the_fork(self):
        self.assertEqual(len(self.hang("fork-hang").servers()), 1)

    def test_the_edge_at_the_reap(self):
        tools = FakeTools(self)
        renderer = C.renderer
        original = renderer._Started._exited
        seen = []
        began = [None]

        def held(started, end):
            renderer._Started._exited = original            # one shot
            stop = time.monotonic() + 5
            while time.monotonic() < stop and not (
                    state(started.p.pid) == "Z" and tools.servers()):
                time.sleep(0.002)
            seen.append(state(started.p.pid))
            # The reap held past the run's own bound: the timeout's moment
            # falls while the launcher is an unreaped zombie after exit 0.
            time.sleep(max(0.0, began[0] + self.TIMEOUT + 0.3
                           - time.monotonic()))
            return original(started, end)

        renderer._Started._exited = held
        self.addCleanup(setattr, renderer._Started, "_exited", original)
        began[0] = time.monotonic()
        result, _took, _said = self.write(C.XclipRoute(), tools)
        self.assertEqual(seen, ["Z"])           # the instrument saw the edge
        [server] = tools.servers()
        time.sleep(0.2)
        if result.kind == C.Result.WRITTEN:
            self.assertTrue(alive(server["pid"]), "rc 0 with no server")
            self.assertEqual(server["sha"], tools.sha)
        else:
            self.assertIn("did not finish", result.line)
            self.assertTrue(tools.gone(server["pid"]))


    def test_the_timeout_at_the_zombie(self):
        """Review 6's C2: the timeout itself while the launcher is an
        unreaped zombie after exit 0 -- _exited answers False once (the
        deadline passed) when the launcher is a zombie and its server is
        logged. The kill then takes the group, the server with it: the
        timeout line AND no server, never a failure said while the server
        serves the image."""
        tools = FakeTools(self)
        renderer = C.renderer
        original = renderer._Started._exited
        seen = []

        def timed_out(started, end):
            renderer._Started._exited = original            # one shot
            stop = time.monotonic() + 5
            while time.monotonic() < stop and not (
                    state(started.p.pid) == "Z" and tools.servers()):
                time.sleep(0.002)
            seen.append(state(started.p.pid))
            return False

        renderer._Started._exited = timed_out
        self.addCleanup(setattr, renderer._Started, "_exited", original)
        result, _took, _said = self.write(C.XclipRoute(), tools)
        self.assertEqual(seen, ["Z"])           # the instrument saw the edge
        self.assertEqual(result.line, "PdfPane: could not put the image on "
                         "the clipboard -- xclip did not finish within 1 s")
        [server] = tools.servers()
        self.assertTrue(tools.gone(server["pid"]), state(server["pid"]))


class TestTheLinuxLines(_Linux):
    """Row 5.17 (10.15 v3's table, W2): each failure says its own reason,
    the tool's leading name stripped; "was not found" only for an empty
    127; "could not start" when the shell cannot; none says "copied"; a
    missing tool.err raises nothing."""

    def line(self, route=None, tools=None, png=None, **env):
        tools = tools or FakeTools(self, "fail", **env)
        result = (route or C.XclipRoute()).write(png or tools.png, None,
                                                 None)
        self.assertEqual(result.kind, C.Result.FAILED, result)
        return result.line

    PREFIX = "PdfPane: could not put the image on the clipboard -- "

    def test_the_shell_does_not_start(self):
        tools = FakeTools(self)
        with mock.patch.object(C, "SH", os.path.join(tools.bin, "no sh")):
            line = self.line(tools=tools)
        self.assertTrue(line.startswith(self.PREFIX + "could not start xclip "
                                        "(FileNotFoundError: "), line)
        self.assertEqual(tools.records(), [])

    def test_its_own_error(self):
        self.assertEqual(
            self.line(FAKE_STDERR="xclip: Error: Can't open display: :0\n"),
            self.PREFIX + "xclip: Error: Can't open display: :0")

    def test_an_empty_127(self):
        self.assertEqual(self.line(FAKE_RC="127"),
                         self.PREFIX + "xclip was not found")

    def test_the_loaders_127(self):
        self.assertEqual(
            self.line(FAKE_RC="127", FAKE_STDERR="xclip: error while loading "
                      "shared libraries: libXmu.so.6: cannot open shared "
                      "object file: No such file or directory\n"),
            self.PREFIX + "xclip: error while loading shared libraries: "
            "libXmu.so.6: cannot open shared object file: No such file or "
            "directory")

    def test_another_status(self):
        self.assertEqual(self.line(FAKE_RC="3"),
                         self.PREFIX + "xclip exited with status 3")

    def test_the_png_removed_before_the_run(self):
        """A redirection fails (wl-copy's stdin): the shell says it on the
        pipe, and no tool.err is made."""
        tools = FakeTools(self)
        os.unlink(tools.png)
        line = self.line(C.WlCopyRoute(), tools)
        self.assertTrue(line.startswith(self.PREFIX + "wl-copy: sh: "), line)
        self.assertIn("image.png", line)
        self.assertFalse(os.path.exists(tools.err))
        self.assertEqual(tools.records(), [])

    def test_the_folder_removed_before_the_run(self):
        """The copy folder gone under the run (an unload, R2): tool.err
        cannot be made, and the shell says so on the pipe."""
        tools = FakeTools(self)
        shutil.rmtree(tools.folder)
        line = self.line(C.XclipRoute(), tools)
        self.assertTrue(line.startswith(self.PREFIX + "xclip: sh: "), line)
        self.assertIn("tool.err", line)
        self.assertEqual(tools.records(), [])

    def test_a_tool_not_there(self):
        """Nothing called xclip on the PATH: the shell's own words, from
        tool.err."""
        tools = FakeTools(self)
        os.unlink(os.path.join(tools.bin, "xclip"))
        line = self.line(tools=tools)
        self.assertTrue(line.startswith(self.PREFIX + "xclip: sh: "), line)
        self.assertIn("not found", line)


@unittest.skipIf(os.name == "nt", "POSIX tools")
class TestTheGuard(unittest.TestCase):
    """Review 6's C4: the real clipboard tools can never run from the
    suite. tests/run.py arms clipboard_guard for this process, so a start
    naming xclip, wl-copy or osascript whose file is not one of the tests'
    fakes is refused before anything runs. The stand-ins below are
    canaries of our own -- never the real tools -- that would leave a file
    if they ran."""

    def canary(self, name):
        folder = tempfile.mkdtemp(prefix="not a fake ")
        self.addCleanup(shutil.rmtree, folder, True)
        canary = os.path.join(folder, "it ran")
        path = os.path.join(folder, name)
        with open(path, "w") as f:
            f.write('#!/bin/sh\ntouch "%s"\n' % canary)
        os.chmod(path, 0o755)
        return folder, path, canary

    def test_armed_in_the_suite(self):
        import clipboard_guard
        self.assertTrue(clipboard_guard.guarded(C.renderer))

    def test_a_tool_that_is_no_fake_is_refused(self):
        import clipboard_guard
        folder, _path, canary = self.canary("xclip")
        png = os.path.join(folder, "image.png")
        with open(png, "wb") as f:
            f.write(b"png")
        with mock.patch.dict(os.environ, {"PATH": folder}):
            with self.assertRaises(clipboard_guard.ToolRefused):
                C.XclipRoute().write(png, None, None)
        self.assertFalse(os.path.exists(canary))

    def test_and_on_macos_too(self):
        import clipboard_guard
        _folder, path, canary = self.canary("osascript")
        with mock.patch.object(C, "OSASCRIPT", path):
            with self.assertRaises(clipboard_guard.ToolRefused):
                C.MacRoute().sequence()
        self.assertFalse(os.path.exists(canary))

    def test_a_patched_which_cannot_steer_it(self):
        """Review 7's (2): a test that patched shutil.which -- to answer
        nothing, or a fake's path -- cannot make a tool that is no fake
        look like none, or like a fake."""
        import clipboard_guard
        folder, _path, canary = self.canary("xclip")
        png = os.path.join(folder, "image.png")
        with open(png, "wb") as f:
            f.write(b"png")
        fake = os.path.join(HERE, "fake_clipboard_tool.py")
        for answer in (None, fake):
            with mock.patch.dict(os.environ, {"PATH": folder}), \
                    mock.patch("shutil.which", return_value=answer):
                with self.assertRaises(clipboard_guard.ToolRefused):
                    C.XclipRoute().write(png, None, None)
            self.assertFalse(os.path.exists(canary), answer)

    def test_armed_when_run_directly(self):
        """Review 7's (2): `python3 tests/test_clipboard.py` skips
        tests/run.py, and is guarded all the same."""
        done = subprocess.run(
            [sys.executable, os.path.join(HERE, "test_clipboard.py"),
             "TestTheGuard.test_armed_in_the_suite",
             "TestTheGuard.test_a_tool_that_is_no_fake_is_refused"],
            cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout.decode()[-2000:])

    def test_the_runner_arms_it(self):
        """tests/run.py arms it for every module of the suite, at its top,
        before any test module is imported."""
        import ast
        with open(os.path.join(HERE, "run.py"), encoding="utf-8") as f:
            tree = ast.parse(f.read())
        calls = [node for node in tree.body if isinstance(node, ast.Expr)
                 and isinstance(node.value, ast.Call)
                 and ast.unparse(node.value.func)
                 == "clipboard_guard_arm.arm"]
        self.assertEqual(len(calls), 1)

    def test_a_renderer_under_any_name(self):
        """Review 8's F5: renderer.py loaded as the package's `core.renderer`
        or under a name of its own is guarded all the same: the guard
        knows it by its file."""
        import clipboard_guard
        import importlib.util
        for name in ("core.renderer", "a renderer elsewhere"):
            spec = importlib.util.spec_from_file_location(
                name, os.path.join(CORE, "renderer.py"))
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            self.assertTrue(clipboard_guard.guarded(module), name)
            folder, _path, canary = self.canary("xclip")
            with mock.patch.dict(os.environ, {"PATH": folder}):
                with self.assertRaises(clipboard_guard.ToolRefused):
                    module._Started(["xclip", "-i"])
            self.assertFalse(os.path.exists(canary), name)

    def test_the_fakes_pass(self):
        import clipboard_guard
        fake = os.path.join(HERE, "fake_clipboard_tool.py")
        clipboard_guard.check([fake.replace("fake_clipboard_tool.py",
                                            "xclip")])     # not there: let be
        FakeTools(self)                                     # on the PATH
        clipboard_guard.check(["xclip", "wl-copy"])         # the fakes


class TestTheDefaultSource(unittest.TestCase):
    """10.15 (3): the default transfer source is (a), named once, until J7
    picks."""

    def test_scratch(self):
        self.assertEqual(C.DEFAULT_SOURCE, "scratch")


if __name__ == "__main__":
    unittest.main()
