"""Copy > Image's clipboard: where the picture goes, and how (copy-image
design v4 4.4 and 5 step S5, on v3 4 and v2 3.3-4; v4.1 2.3, 2.4, 8 and 9;
10.14 and 10.15 for what S5 holds).

Pure: no Sublime, so every rule here is tested headless (tests/run.py's
PURE_MODULES; tests/test_clipboard.py).

  * route() -- the platform's clipboard route, or None where Copy > Image is
    not offered. Windows only for now (Q13): macOS and Linux answer None
    until they are tested there (M9, M10). The macOS route is built and
    hidden; the Linux route waits for the killable core's detach mode
    (10.15, S5b), so nothing here starts a Linux process.
  * the band reader -- a picture's pixels, read from a file band by band
    (a PAM of the paint on white, bottom-up), never whole (B3), and every
    read made whole however short it comes back (V11).
  * fill_dib -- the CF_DIB: a 32-bpp BI_RGB bitmap, its rows swizzled RGB to
    BGRX with X = 0xFF, written band by band into the block (C4: opaque, on
    white).
  * the Windows route -- what goes on the clipboard and in which order: the
    PNG first (with its alpha), then CF_DIB painted on white; nothing else,
    and never a text format (QN, his form of 2026-11-07; v4.1 9.1).

What is said about a write is the job's (S8); this module answers how the
write went (Result) and the line for each way it could not be made.
"""

import os
import struct
import sys
import threading
import time

try:
    from . import renderer          # inside the package
except ImportError:
    import renderer                 # the headless suite imports us bare


# --------------------------------------------------------------- the source

#: Where the copy's pixels cross from mutool to the plugin host, until J7
#: has measured the sources against each other and picks the final default
#: (v2 3.3; 10.15): "scratch", a PAM in renderer.scratch_folder(), written
#: over 9p in WSL mode and read in place natively. The band reader reads
#: any file, so (b), a WSL /tmp file read through \\wsl.localhost, is only a
#: path more; (c), wsl.exe -e cat, is dropped (10.15).
DEFAULT_SOURCE = "scratch"

#: About how much one band reads (B3: ~1 MB, no full-size Python copy).
BAND_BYTES = 1 << 20


class ShortFile(Exception):
    """A source ended before the picture did: a cut file, a full disk."""


def read_exactly(stream, view):
    """Fill the writable buffer `view` from `stream`, however short each
    read comes back (V11: a read over 9p, or of a pipe, may answer fewer
    bytes than asked). ShortFile when the stream ends first."""
    view = memoryview(view).cast("B")
    done = 0
    while done < len(view):
        got = stream.readinto(view[done:])
        if not got:
            raise ShortFile("the picture's data ended after %d of %d bytes"
                            % (done, len(view)))
        done += got
    return done


class Pam:
    """A PAM's header, read from `stream` (left after ENDHDR): the paint on
    white as _COPY_JS writes it, RGB (DEPTH 3, MAXVAL 255), its rows
    bottom-up as CF_DIB wants them."""

    def __init__(self, stream):
        self.stream = stream
        fields = {}
        magic = self._line()
        if magic != b"P7":
            raise ValueError("not a PAM (%r)" % magic[:16])
        while True:
            line = self._line()
            if line == b"ENDHDR":
                break
            if not line or line.startswith(b"#"):
                continue
            key, _, value = line.partition(b" ")
            fields[key.decode("ascii")] = value.strip().decode("ascii")
        self.width = int(fields["WIDTH"])
        self.height = int(fields["HEIGHT"])
        self.depth = int(fields["DEPTH"])
        if self.depth != 3 or int(fields["MAXVAL"]) != 255:
            raise ValueError("a PAM of depth %d, maxval %s: RGB 255 expected"
                             % (self.depth, fields.get("MAXVAL")))
        if self.width <= 0 or self.height <= 0:
            raise ValueError("an empty PAM (%d x %d)"
                             % (self.width, self.height))

    def _line(self):
        out = bytearray()
        one = bytearray(1)
        while True:
            if not self.stream.readinto(one):
                raise ShortFile("the PAM's header is cut")
            if one == b"\n":
                return bytes(out)
            out += one
            if len(out) > 256:
                raise ValueError("a PAM header line past 256 bytes")

    def bands(self, rows=None):
        """(first row, band of RGB rows) in file order, each band about
        BAND_BYTES, read in full (read_exactly)."""
        stride = self.width * 3
        rows = rows or max(1, BAND_BYTES // stride)
        buf = bytearray(stride * rows)
        row = 0
        while row < self.height:
            count = min(rows, self.height - row)
            view = memoryview(buf)[:stride * count]
            read_exactly(self.stream, view)
            yield row, view
            row += count


# ------------------------------------------------------------------ the DIB

BITMAPINFOHEADER_SIZE = 40
BI_RGB = 0


def dib_header(width, height):
    """A BITMAPINFOHEADER for a 32-bpp BI_RGB bitmap, bottom-up (positive
    height), its image size stated."""
    return struct.pack("<IiiHHIIiiII", BITMAPINFOHEADER_SIZE, width, height,
                       1, 32, BI_RGB, width * height * 4, 0, 0, 0, 0)


def dib_size(width, height):
    return BITMAPINFOHEADER_SIZE + width * height * 4


def fill_dib(pam, write, current=None):
    """Write `pam`'s CF_DIB through `write(offset, bytes)`: the header, then
    each band of rows swizzled RGB to BGRX with X = 0xFF (C4, B3), at its
    place. The PAM's rows are bottom-up already. `current()`, the job's
    token check, is asked between bands: False ends the fill (False)."""
    write(0, dib_header(pam.width, pam.height))
    stride = pam.width * 4
    for row, band in pam.bands():
        if current is not None and not current():
            return False
        pixels = len(band) // 3
        out = bytearray(pixels * 4)
        out[0::4] = band[2::3]
        out[1::4] = band[1::3]
        out[2::4] = band[0::3]
        out[3::4] = b"\xff" * pixels
        write(BITMAPINFOHEADER_SIZE + row * stride, out)
    return True


# --------------------------------------------------------------- the result

class Result:
    """How a write went. `line` is what the job says for every way it was
    not made (v4 4.5, v4.1 8's J9a); a write made says nothing here, since
    the job's line names the size (S8). `detail` is the API and its error,
    for the console only, by print's rule."""

    WRITTEN, PNG_ONLY, OURS_BUSY, HELD, CHANGED, CANCELLED, FAILED = (
        "written", "png only", "ours busy", "held", "changed", "cancelled",
        "failed")

    def __init__(self, kind, holder=None, detail=None):
        self.kind = kind
        self.holder = holder
        self.detail = detail

    @property
    def line(self):
        if self.kind == Result.PNG_ONLY:
            return "PdfPane: copied the image as PNG only -- see the console"
        if self.kind == Result.OURS_BUSY:
            return "PdfPane: the clipboard is busy -- try again"
        if self.kind == Result.HELD:
            return ("PdfPane: %s has the clipboard open -- try again"
                    % (self.holder or "another program"))
        if self.kind == Result.CHANGED:
            return ("PdfPane: the clipboard changed while copying -- nothing "
                    "was copied")
        if self.kind == Result.FAILED:
            return ("PdfPane: could not put the image on the clipboard -- see "
                    "the console")
        return None                 # written; cancelled says nothing

    def __repr__(self):
        return "Result(%s%s%s)" % (
            self.kind, ", %s" % self.holder if self.holder else "",
            ", %r" % self.detail if self.detail else "")


# ------------------------------------------------------------- the routes

#: Our own clipboard writes, one at a time (V9): taken non-blocking, on the
#: job's worker only, so a second job is told "busy", never kept waiting.
_LOCK = threading.Lock()
#: The sequence number our own last write left (V9, J3): a job whose
#: baseline was read before it accepts it. Read and written under _LOCK.
_OURS = [None]


def route(platform=None, load=None):
    """The clipboard route of this platform, or None (Q13: Windows only for
    now). `load()` gives (ctypes, user32, kernel32), private WinDLLs, never
    ctypes.windll (C1): its function objects are shared by every package in
    the host, whose argtypes would bind ours. ctypes is imported inside
    this branch, so a host without it is "no route", not an ImportError
    (C7). Any failure to load is None."""
    platform = platform or sys.platform
    if platform != "win32":
        return None                 # macOS (M9), Linux (M10, S5b) hidden
    try:
        ctypes, user32, kernel32 = (load or _load_windows)()
        return WindowsRoute(ctypes, user32, kernel32)
    except Exception:
        return None


def _load_windows():
    import ctypes
    return (ctypes, ctypes.WinDLL("user32", use_last_error=True),
            ctypes.WinDLL("kernel32", use_last_error=True))


CF_DIB = 8
GMEM_MOVEABLE = 0x0002
HWND_MESSAGE = -3
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
NO_ERROR = 0

#: C3, revised (W15): OpenClipboard is tried this many times, this far
#: apart, before the busy line -- between the browsers' ~9-25 ms (Chromium
#: 5 x 5 ms, Firefox 3 x 3 ms) and .NET's 1 s. J9a: a 25 ms holder is
#: written on try 3 or 4.
OPEN_TRIES = 5
OPEN_GAP = 0.010


class WindowsRoute:
    """The Windows route (v3 4, v4 4.4, v4.1 2.3-2.4 and 8): everything on
    the job's worker thread.

    Before opening (C3): both global blocks allocated, locked, filled and
    unlocked -- the PNG with its bytes, the CF_DIB painted on white. Then,
    in try/finally:
      1. a message-only window (C5, kept on J9a's measurement: with it our
         open section is exclusive against every other opener);
      2. OpenClipboard, tried OPEN_TRIES times OPEN_GAP apart (C3);
      3. the sequence number must be the baseline the press read, or the
         one our own last write left (V9); else close without emptying;
      4. the job's token asked again, just before EmptyClipboard (v4.1 2.4);
      5. EmptyClipboard, the PNG, then CF_DIB -- nothing else (QN, 9.1);
      6. CloseClipboard; our own number read after it (J3: it moves +2 at
         the close, row 5.11);
      7. DestroyWindow, on the same thread.
    C2's conventions: GlobalUnlock answers 0 on success too, so its last
    error decides; GlobalFree answers NULL on success; a handle
    SetClipboardData took is the clipboard's, one it refused is ours to
    free; RegisterClipboardFormatW answers 0 on failure."""

    name = "windows"

    def __init__(self, ctypes, user32, kernel32, sleep=time.sleep):
        self.ctypes = ctypes
        self.user32 = user32
        self.kernel32 = kernel32
        self.sleep = sleep
        self.last_error = getattr(ctypes, "get_last_error", lambda: 0)
        handle, uint, sizet = ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t
        dword_p = ctypes.POINTER(ctypes.c_uint32)
        for function, argtypes, restype in (
                (kernel32.GlobalAlloc, [uint, sizet], handle),
                (kernel32.GlobalLock, [handle], handle),
                (kernel32.GlobalUnlock, [handle], ctypes.c_int),
                (kernel32.GlobalFree, [handle], handle),
                (kernel32.OpenProcess, [ctypes.c_uint32, ctypes.c_int,
                                        ctypes.c_uint32], handle),
                (kernel32.QueryFullProcessImageNameW,
                 [handle, ctypes.c_uint32, ctypes.c_wchar_p, dword_p],
                 ctypes.c_int),
                (kernel32.CloseHandle, [handle], ctypes.c_int),
                (user32.CreateWindowExW,
                 [ctypes.c_uint32, ctypes.c_wchar_p, ctypes.c_wchar_p,
                  ctypes.c_uint32, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                  ctypes.c_int, handle, handle, handle, handle], handle),
                (user32.DestroyWindow, [handle], ctypes.c_int),
                (user32.OpenClipboard, [handle], ctypes.c_int),
                (user32.CloseClipboard, [], ctypes.c_int),
                (user32.EmptyClipboard, [], ctypes.c_int),
                (user32.SetClipboardData, [uint, handle], handle),
                (user32.GetClipboardSequenceNumber, [], ctypes.c_uint32),
                (user32.RegisterClipboardFormatW, [ctypes.c_wchar_p], uint),
                (user32.GetOpenClipboardWindow, [], handle),
                (user32.GetWindowThreadProcessId, [handle, dword_p],
                 ctypes.c_uint32)):
            function.argtypes = argtypes
            function.restype = restype

    def sequence(self):
        """The baseline a press reads (run(), UI thread): a plain call that
        takes no lock."""
        return self.user32.GetClipboardSequenceNumber()

    # -- the blocks, before the open section (C3) --------------------------

    def _block(self, size, fill):
        """A movable global block of `size` bytes, filled through `fill(
        write)` while locked. (handle, None), or (None, detail)."""
        k = self.kernel32
        handle = k.GlobalAlloc(GMEM_MOVEABLE, size)
        if not handle:
            return None, "GlobalAlloc(%d): WinError %d" % (size,
                                                           self.last_error())
        pointer = k.GlobalLock(handle)
        if not pointer:
            detail = "GlobalLock: WinError %d" % self.last_error()
            self._free(handle)
            return None, detail
        try:
            ok = fill(lambda offset, data: self.ctypes.memmove(
                pointer + offset, bytes(data), len(data)))
        except Exception:
            self._unlock(handle)
            self._free(handle)
            raise
        if not self._unlock(handle):
            detail = "GlobalUnlock: WinError %d" % self.last_error()
            self._free(handle)
            return None, detail
        if ok is False:
            self._free(handle)
            return None, None
        return handle, None

    def _unlock(self, handle):
        """GlobalUnlock answers 0 when the block is unlocked AND on failure;
        the last error tells them apart (C2)."""
        if self.kernel32.GlobalUnlock(handle):
            return True
        return self.last_error() == NO_ERROR

    def _free(self, handle):
        """GlobalFree answers NULL on success (C2)."""
        if handle and self.kernel32.GlobalFree(handle):
            print("PdfPane: GlobalFree failed: WinError %d" % self.last_error())

    # -- the write ----------------------------------------------------------

    def write(self, png_path, pam_path, baseline, current=None):
        """Put the picture on the clipboard: the PNG at `png_path` first,
        then the CF_DIB from the PAM at `pam_path`. `baseline` is the
        sequence number the press read; `current()` the job's token check,
        asked after the fill and again just before EmptyClipboard. A
        Result."""
        current = current or (lambda: True)
        if not _LOCK.acquire(False):
            return Result(Result.OURS_BUSY)
        try:
            return self._write(png_path, pam_path, baseline, current)
        finally:
            _LOCK.release()

    def _write(self, png_path, pam_path, baseline, current):
        u = self.user32
        png_format = u.RegisterClipboardFormatW("PNG")
        if not png_format:
            return Result(Result.FAILED, detail=(
                "RegisterClipboardFormatW(PNG): WinError %d"
                % self.last_error()))
        blocks = []
        try:
            with open(png_path, "rb") as f:
                size = os.fstat(f.fileno()).st_size
                png, detail = self._block(size, lambda write: _copy_file(
                    f, size, write))
            if png is None:
                return Result(Result.FAILED, detail=detail)
            blocks.append(png)
            with open(pam_path, "rb") as f:
                pam = Pam(f)
                dib, detail = self._block(
                    dib_size(pam.width, pam.height),
                    lambda write: fill_dib(pam, write, current))
            if dib is None:
                if detail is None:              # the token changed
                    return Result(Result.CANCELLED)
                return Result(Result.FAILED, detail=detail)
            blocks.append(dib)
            if not current():                   # after the fill (2.4)
                return Result(Result.CANCELLED)
            return self._open_and_put(png_format, blocks, baseline, current)
        finally:
            for handle in blocks:
                self._free(handle)

    def _open_and_put(self, png_format, blocks, baseline, current):
        """The open section. Every handle the clipboard takes leaves
        `blocks`, so the caller frees only what is still ours."""
        u = self.user32
        hwnd = u.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0,
                                 HWND_MESSAGE, None, None, None)
        if not hwnd:
            return Result(Result.FAILED, detail=(
                "CreateWindowExW: WinError %d" % self.last_error()))
        try:
            if not self._open(hwnd):
                return Result(Result.HELD, holder=self.holder())
            emptied = False
            try:
                if u.GetClipboardSequenceNumber() not in (baseline, _OURS[0]):
                    return Result(Result.CHANGED)
                if not current():               # inside the section (2.4)
                    return Result(Result.CANCELLED)
                if not u.EmptyClipboard():
                    return Result(Result.FAILED, detail=(
                        "EmptyClipboard: WinError %d" % self.last_error()))
                emptied = True
                png, dib = blocks
                png_on = bool(u.SetClipboardData(png_format, png))
                if png_on:
                    blocks.remove(png)          # the clipboard's now
                png_why = None if png_on else self.last_error()
                dib_on = bool(u.SetClipboardData(CF_DIB, dib))
                if dib_on:
                    blocks.remove(dib)
                dib_why = None if dib_on else self.last_error()
            finally:
                u.CloseClipboard()
                if emptied:
                    _OURS[0] = u.GetClipboardSequenceNumber()   # 5.11, J3
            if png_on and dib_on:
                return Result(Result.WRITTEN)
            detail = "; ".join(
                "SetClipboardData(%s): WinError %d" % (what, why)
                for what, why in (("PNG", png_why), ("CF_DIB", dib_why))
                if why is not None)
            if png_on:
                return Result(Result.PNG_ONLY, detail=detail)
            return Result(Result.FAILED, detail=detail)
        finally:
            u.DestroyWindow(hwnd)

    def _open(self, hwnd):
        for attempt in range(OPEN_TRIES):
            if self.user32.OpenClipboard(hwnd):
                return True
            if attempt + 1 < OPEN_TRIES:
                self.sleep(OPEN_GAP)
        return False

    def holder(self):
        """The program that holds the clipboard open, by its executable's
        name, or None: one that opened it with no window has no name
        (J9a), and so has one that cannot be asked."""
        c, u, k = self.ctypes, self.user32, self.kernel32
        try:
            hwnd = u.GetOpenClipboardWindow()
            if not hwnd:
                return None
            pid = c.c_uint32(0)
            u.GetWindowThreadProcessId(hwnd, c.byref(pid))
            process = k.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0,
                                    pid.value)
            if not process:
                return None
            try:
                size = c.c_uint32(1024)
                name = c.create_unicode_buffer(1024)
                if not k.QueryFullProcessImageNameW(process, 0, name,
                                                    c.byref(size)):
                    return None
                return os.path.basename(name.value.replace("\\", "/")) or None
            finally:
                k.CloseHandle(process)
        except Exception:
            return None


def _copy_file(f, size, write):
    """The whole of `f`, `size` bytes, through write() in bands (the PNG
    into its own block, read in full: read_exactly)."""
    done = 0
    buf = bytearray(min(size, BAND_BYTES) or 1)
    while done < size:
        count = min(len(buf), size - done)
        view = memoryview(buf)[:count]
        read_exactly(f, view)
        write(done, view)
        done += count
    return True


# The macOS route (v2 4; hidden until M9: route() answers None there). One
# `osascript -l JavaScript` run, an ordinary run of the one core (10.15): it
# exits once it has set the pasteboard, with no forked server.
_MACOS_JS = r"""
ObjC.import("AppKit");
function run(argv) {
	var board = $.NSPasteboard.generalPasteboard;
	if (board.changeCount != parseInt(argv[1])) return "CHANGED";
	var data = $.NSData.dataWithContentsOfFile(argv[0]);
	var image = $.NSImage.alloc.initWithData(data);
	board.clearContents;
	board.setDataForType(data, "public.png");
	board.setDataForType(image.TIFFRepresentation, "public.tiff");
	return "WRITTEN " + board.changeCount;
}
"""


class MacRoute:
    """macOS (hidden, M9): the change count read at the press must be the
    pasteboard's still; then clearContents, public.png and public.tiff."""

    name = "macos"

    def __init__(self, run=None):
        self.run = run or renderer.run

    def write(self, png_path, change_count):
        rc, out, err = self.run(["osascript", "-l", "JavaScript", "-e",
                                 _MACOS_JS, png_path, str(change_count)],
                                timeout=30)
        said = (out or "").strip()
        if rc == 0 and said.startswith("WRITTEN"):
            return Result(Result.WRITTEN)
        if rc == 0 and said == "CHANGED":
            return Result(Result.CHANGED)
        return Result(Result.FAILED, detail="osascript: rc %s: %s"
                      % (rc, (err or said).strip()[:200]))
