"""Copy > Image's clipboard (core/clipboard.py; design v4 step S5, on v3
step 8): the band reader, fill_dib and the Windows route on fake user32 and
kernel32 -- headless, never a real clipboard.

The fakes record every call in order, so a row can read what happened in
which section; their memory is a bytearray per global block, which the
route's memmove writes into, so a row reads back the very bytes the
clipboard would have been handed.
"""

import ctypes
import io
import os
import shutil
import struct
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core"))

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
    CloseClipboard), and a holder with or without a window (J9a)."""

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
        self.next = 1
        self.user32 = FakeDLL(self.calls, {
            "CreateWindowExW": 0x42, "DestroyWindow": 1,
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
        raise AssertionError("memmove outside every block")

    def open_clipboard(self, hwnd):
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
    the reason the self-check prints. Linux has no route yet (S5b), and no
    Linux process is started. And v3 step 8: private WinDLLs, ctypes.windll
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

    def test_linux_not_built_yet(self):
        """Even where everything would load and every tool be found."""
        m = Machine()
        load = lambda: (m.ctypes, m.user32, m.kernel32)    # noqa: E731
        found, why = C.route_status("linux", load, lambda n: "/usr/bin/" + n)
        self.assertIsNone(found)
        self.assertEqual(why, "not built for Linux yet")
        self.assertEqual(m.calls, [])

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
            f.write('#!/bin/sh\n[ "$1 $2 $3" = "-l JavaScript -e" ] || '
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
        self.assertIsNone(C.MacRoute().sequence())
        FakeOsascript(self, "echo COUNT x")
        self.assertIsNone(C.MacRoute().sequence())

    def test_no_count_no_run(self):
        result, fake = self.write("echo OK 9", baseline=None)
        self.assertEqual(result.kind, C.Result.FAILED)
        self.assertEqual(fake.runs(), [])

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


class TestNoRunner(unittest.TestCase):
    """10.15 v3 (G1 = M1, W3): the macOS route takes no runner, and every
    _Started this module makes is only the receiver of its own collect():
    never passed, returned or stored, so nothing can stop it."""

    def test_read_from_the_code(self):
        import ast
        import inspect
        tree = ast.parse(inspect.getsource(C))
        parents = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                parents[child] = node
        mentions = [n for n in ast.walk(tree)
                    if (isinstance(n, ast.Name) and n.id == "_Started")
                    or (isinstance(n, ast.Attribute) and n.attr == "_Started")]
        self.assertTrue(mentions)
        for n in mentions:
            call = parents.get(n)
            receiver = parents.get(call)
            outer = parents.get(receiver)
            self.assertTrue(isinstance(call, ast.Call) and call.func is n
                            and isinstance(receiver, ast.Attribute)
                            and receiver.attr == "collect"
                            and isinstance(outer, ast.Call)
                            and outer.func is receiver, ast.dump(call or n))
        params = [a.arg for f in ast.walk(tree)
                  if isinstance(f, (ast.FunctionDef, ast.Lambda))
                  for a in f.args.args + f.args.kwonlyargs]
        self.assertFalse([a for a in params if "run" in a], params)
        mac = next(n for n in tree.body if isinstance(n, ast.ClassDef)
                   and n.name == "MacRoute")
        self.assertFalse([f for f in mac.body if isinstance(f, ast.FunctionDef)
                          and f.name == "__init__"])


class TestTheDefaultSource(unittest.TestCase):
    """10.15 (3): the default transfer source is (a), named once, until J7
    picks."""

    def test_scratch(self):
        self.assertEqual(C.DEFAULT_SOURCE, "scratch")


if __name__ == "__main__":
    unittest.main()
