"""Copy > Image's clipboard: where the picture goes, and how (copy-image
design v4 4.4 and 5 step S5, on v3 4 and v2 3.3-4; v4.1 2.3, 2.4, 8 and 9;
10.14 and 10.15 for what S5 and S5b hold).

Pure: no Sublime, so every rule here is tested headless (tests/run.py's
PURE_MODULES; tests/test_clipboard.py).

  * route() -- the platform's clipboard route, or None where Copy > Image is
    not offered: Windows, macOS where osascript exists, and Linux where a
    display and its clipboard tool are found (his decision of 2026-11-12:
    not hidden until tested; 10.13). A route is present only where it can
    run; route_status() says why there is none, for the self-check (10.13).
  * the band reader -- a picture's pixels, read from a file band by band
    (a PAM of the paint on white, bottom-up), never whole (B3), and every
    read made whole however short it comes back (V11).
  * fill_dib -- the CF_DIB: a 32-bpp BI_RGB bitmap, its rows swizzled RGB to
    BGRX with X = 0xFF, written band by band into the block (C4: opaque, on
    white).
  * the Windows route -- what goes on the clipboard and in which order: the
    PNG first (with its alpha), then CF_DIB painted on white; nothing else,
    and never a text format (QN, his form of 2026-11-07; v4.1 9.1).
  * the macOS route -- one osascript run per read and per write, through
    the one core, never stopped and with no runner (10.15 v3); its reason
    line (tool_reason) is the one every tool route says.
  * the Linux route -- xclip or wl-copy, exec'd by /bin/sh with its stdio
    redirected, in a session of its own, never stopped (10.15 v3 (1),
    S5b): _linux_route.

What is said about a write is the job's (S8); this module answers how the
write went (Result) and the line for each way it could not be made.
"""

import collections
import os
import shutil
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

    (WRITTEN, PNG_ONLY, BITMAP_ONLY, OURS_BUSY, HELD, CHANGED, CANCELLED,
     FAILED) = ("written", "png only", "bitmap only", "ours busy", "held",
                "changed", "cancelled", "failed")

    def __init__(self, kind, holder=None, detail=None, reason=None):
        self.kind = kind
        self.holder = holder
        self.detail = detail
        self.reason = reason        # a tool's failure, said in the line

    @property
    def line(self):
        if self.kind == Result.PNG_ONLY:
            return "PdfPane: copied the image as PNG only -- see the console"
        if self.kind == Result.BITMAP_ONLY:
            return ("PdfPane: copied the image as a bitmap only -- see the "
                    "console")
        if self.kind == Result.OURS_BUSY:
            return "PdfPane: the clipboard is busy -- try again"
        if self.kind == Result.HELD:
            return ("PdfPane: %s has the clipboard open -- try again"
                    % (self.holder or "another program"))
        if self.kind == Result.CHANGED:
            return ("PdfPane: the clipboard changed while copying -- nothing "
                    "was copied")
        if self.kind == Result.FAILED and self.reason:
            return ("PdfPane: could not put the image on the clipboard -- %s"
                    % self.reason)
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
#: The sequence number (Windows) or change count (macOS, from the marker)
#: our own last write left (V9, J3; 10.15): a job whose baseline was read
#: before it accepts it. Read and written under _LOCK.
_OURS = [None]


def route(platform=None, load=None, which=None, environ=None):
    """The clipboard route of this platform, or None (route_status)."""
    return route_status(platform, load, which, environ)[0]


def route_status(platform=None, load=None, which=None, environ=None):
    """(route, None), or (None, why) -- the reason the self-check prints as
    "Copy > Image: not available -- <why>" (10.13). A route is present only
    where it can run (10.15):
      * macOS: MacRoute, when `which("osascript")` finds it (always on
        macOS);
      * Windows: `load()` gives (ctypes, user32, kernel32), private
        WinDLLs, never ctypes.windll (C1): its function objects are shared
        by every package in the host, whose argtypes would bind ours.
        ctypes is imported inside this branch, so a host without it has no
        route, not an ImportError (C7);
      * Linux: the tool linux_tool() picks from the session's variables
        and the tools found (`environ`, `which`); elsewhere none."""
    platform = platform or sys.platform
    which = which or shutil.which
    if platform == "darwin":
        if not which(OSASCRIPT):
            return None, NO_OSASCRIPT
        return MacRoute(), None
    if platform.startswith("linux"):
        tool, why = linux_tool(os.environ if environ is None else environ,
                               which)
        if tool == "xclip":
            return XclipRoute(), None
        if tool == "wl-copy":
            return WlCopyRoute(), None
        return None, why
    if platform != "win32":
        return None, "not built for %s" % platform
    try:
        ctypes, user32, kernel32 = (load or _load_windows)()
        return WindowsRoute(ctypes, user32, kernel32), None
    except Exception as e:
        return None, ("the Windows clipboard could not be loaded (%s)"
                      % error_text(e))


def error_text(e):
    """An exception as a reason says it: its name, and ": its message" only
    when it has one -- never a dangling ": " (review 11's R11-8, review
    12's F3)."""
    return type(e).__name__ + (": %s" % e if str(e) else "")


def status_line(route, why, found=None):
    """The self-check's line for Copy > Image's route (design v4 S9, C14;
    v4.1 10.13): which clipboard it writes, and how far that is tested --
    or, with no route, why there is none. The route is found once, at the
    start (C7), when this generation's modules are imported, so a tool
    installed since is seen after a restart of Sublime -- PdfPane: Reload
    re-reads a document and leaves the route as it is (review 11's C1):
    where the reason is a tool not found, the line says so, and `found`, a
    route a look since has found, is named with the restart it needs
    (review 10's F2)."""
    if route is None and found is not None:
        return ("Copy \u25b8 Image: not available -- found %s since the "
                "start: restart Sublime" % _route_name(found))
    if route is None and _a_tool_missing(why):
        return ("Copy \u25b8 Image: not available -- %s (looked for once, at "
                "the start: restart Sublime after installing a tool)" % why)
    if route is None:
        return "Copy \u25b8 Image: not available -- %s" % why
    if route.name == "windows":
        return "Copy \u25b8 Image: Windows clipboard"
    untested = " -- untested so far, please report problems"
    if route.name == "macos":
        return "Copy \u25b8 Image: macOS pasteboard via osascript" + untested
    return "Copy \u25b8 Image: Linux clipboard via %s%s" % (
        _route_name(route), untested)


def _route_name(route):
    """A route as the self-check names it: the Windows clipboard,
    osascript, or the Linux tool and its session."""
    if route.name == "windows":
        return "the Windows clipboard"
    if route.name == "macos":
        return OSASCRIPT
    session = "X11" if LINUX_TOOLS[route.tool].variable == "DISPLAY" \
        else "Wayland"
    return "%s (%s)" % (route.tool, session)


def _a_tool_missing(why):
    """Is `why` a tool not found -- one an install and a restart answer?
    macOS's osascript, or linux_tool's "install ..."; not "no display",
    nor a platform with none built."""
    return why == NO_OSASCRIPT or why.startswith(INSTALL)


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
    #: The baseline is a plain call: the press reads it (design v4 4.4).
    READ_AT_PRESS = True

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
            if dib_on:                          # our bitmap is there (F1)
                return Result(Result.BITMAP_ONLY, detail=detail)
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


#: How long a clipboard tool's run may take (s; 10.15, M6): a bound, as
#: every run has; and the line's "within 10 s".
CLIPBOARD_TOOL_TIMEOUT = 10.0
#: The reason line (10.15, M3/G5/W2/R2): at most this much of a tool's
#: error output is read, and its line is cut to this many characters.
REASON_BYTES = 4096
REASON_CHARS = 200

#: The macOS tool: what is run (a constant, so a test runs a fake one
#: through the real core), and the name its lines say.
OSASCRIPT = MAC_TOOL = "osascript"
#: The two reasons that are a tool not found (status_line's restart tail).
NO_OSASCRIPT = "osascript was not found"
INSTALL = "install "

# The macOS route (v2 4; 10.15 v3). One `osascript -l JavaScript` run
# through the one core with pipes, as any tool, bounded by
# CLIPBOARD_TOOL_TIMEOUT and never stopped: it exits once it has set the
# pasteboard, with no forked server. No arguments: it prints COUNT <n>, the
# change count. A write's arguments are the PNG, the baseline and our own
# last count (or ""): CHANGED when the count is neither, else OK <n> with
# the count the write left. What could not be done is thrown, so osascript
# says it on stderr and exits 1: the line's reason (10.15's table).
_MACOS_JS = r"""
ObjC.import("AppKit");
function run(argv) {
	var board = $.NSPasteboard.generalPasteboard;
	var count = String(board.changeCount);
	if (argv.length < 3) return "COUNT " + count;
	if (count != argv[1] && count != argv[2]) return "CHANGED";
	var data = $.NSData.dataWithContentsOfFile(argv[0]);
	if (data.isNil()) throw new Error("the image file could not be read");
	var image = $.NSImage.alloc.initWithData(data);
	board.clearContents;
	if (!board.setDataForType(data, "public.png"))
		throw new Error("the pasteboard refused the image");
	if (!image.isNil())
		board.setDataForType(image.TIFFRepresentation, "public.tiff");
	return "OK " + board.changeCount;
}
"""


class MacRoute:
    """macOS: the pasteboard's change count, read as the copy job's first
    step on its worker (sequence()), must still be its count -- or our own
    last write's -- at the write; then clearContents, the PNG as public.png
    and its TIFF as public.tiff. "Copied" only on the script's own marker,
    OK <changeCount>, AND rc 0 (row 5.19); every other ending is a failure
    whose line says why (10.15's table).

    No runner, ever (10.15 v3, W3): each run's _Started is made here and is
    only the receiver of its own collect(), so nothing can stop it. A stop
    would turn a copy made into a failure said; a superseded job says
    nothing instead, the job's own rule (S8)."""

    name = "macos"
    #: The baseline is an osascript run: the copy job reads it as its first
    #: step, on its worker, never the press (attack-detach R7).
    READ_AT_PRESS = False

    def sequence(self):
        """The change count; when it cannot be read, a FAILED Result with
        the run's own reason (review 5's F5: "could not start osascript
        (...)", its stderr, its timeout), which write() answers as it is,
        so the job says why. It is an osascript run, so the copy job reads
        it as its first step, on its worker -- never on the UI thread in
        run(), where a run per press would stall the editor
        (attack-detach R7); route() runs nothing. Windows' baseline is a
        plain call and is read at the press."""
        rc, said, why = _osascript([])
        if why is None and said.startswith("COUNT "):
            count = _count(said[len("COUNT "):])
            if count is not None:
                return count
        why = why or "osascript gave no answer"
        return Result(Result.FAILED, reason=why, detail=(
            "the change count: %s (rc %s, said %r)" % (why, rc, said[:80])))

    def write(self, png_path, pam_path, baseline, current=None):
        """As WindowsRoute.write: the PNG (the PAM is Windows' CF_DIB and is
        not read here), `baseline` the change count the job read first
        (sequence()) -- or the Result it answered instead, which is the
        answer -- `current()` the job's token check, asked before the
        run. A write made says nothing here, and the job says no K-8 line
        after it either: the image is on the clipboard (attack-detach R1;
        S8's)."""
        if not _LOCK.acquire(blocking=False):
            return Result(Result.OURS_BUSY)
        try:
            if current is not None and not current():
                return Result(Result.CANCELLED)
            if isinstance(baseline, Result):
                return baseline             # why the count was not read
            if baseline is None:
                return Result(Result.FAILED, reason="the pasteboard's change "
                              "count could not be read")
            ours = "" if _OURS[0] is None else str(_OURS[0])
            rc, said, why = _osascript([png_path, str(baseline), ours])
            if why is None and said.startswith("OK "):
                left = _count(said[len("OK "):])
                if left is not None:
                    _OURS[0] = left         # our own write is not "changed"
                    return Result(Result.WRITTEN)
            if why is None and said == "CHANGED":
                return Result(Result.CHANGED)
            why = why or "osascript gave no answer"
            return Result(Result.FAILED, reason=why, detail=(
                "%s (rc %s, said %r)" % (why, rc, said[:80])))
        finally:
            _LOCK.release()


def _count(text):
    return int(text) if text.isascii() and text.isdigit() else None


def _osascript(args):
    """One run of the macOS script: (rc, what it printed, why), `why` None
    for a run that exited 0, else its reason by 10.15's table."""
    argv = [OSASCRIPT, "-l", "JavaScript", "-e", _MACOS_JS] + args
    try:
        rc, out, err, how, _stuck = renderer._Started(argv).collect(
            CLIPBOARD_TOOL_TIMEOUT)
    except OSError as e:
        return None, "", ("could not start %s (%s)" % (
            MAC_TOOL, _cut(error_text(e))))
    if how == "timeout":
        return rc, "", "%s did not finish within %g s" % (
            MAC_TOOL, CLIPBOARD_TOOL_TIMEOUT)
    if how is not None:             # never: nothing stops these runs
        return rc, "", "%s was stopped" % MAC_TOOL
    said = out.decode("utf-8", "replace").strip()
    if rc == 0:
        return rc, said, None
    return rc, said, tool_reason(MAC_TOOL, rc, err)


def tool_reason(tool, rc, stderr, err_path=None):
    """Why a clipboard tool's run that exited `rc` (not 0) made no copy,
    never invented (10.15, M3/G5/W2/R2): the first non-empty line of its
    error file `err_path`, else of its collected `stderr` -- where the
    shell writes when a redirection fails before that file exists -- a
    leading "<tool>: " stripped, so "xclip: Error: ..." is not said as
    "xclip: xclip: Error: ...". The read is total and capped: a missing
    file reads as empty, at most REASON_BYTES of either, decoded with
    errors="replace", the line cut to REASON_CHARS. Only when both are
    empty: "was not found" for rc 127, else "exited with status N"."""
    line = _first_line(_head(err_path)) or _first_line(
        (stderr or b"")[:REASON_BYTES])
    if line.startswith(tool + ": "):
        line = line[len(tool) + 2:].strip()
    if line:
        return "%s: %s" % (tool, _cut(line))
    if rc == 127:
        return "%s was not found" % tool
    return "%s exited with status %d" % (tool, rc)


def _head(path):
    """The start of a file, or b"" when there is none to read."""
    if path is None:
        return b""
    try:
        with open(path, "rb") as f:
            return f.read(REASON_BYTES)
    except OSError:
        return b""


def _first_line(blob):
    text = blob.decode("utf-8", "replace") if isinstance(blob, bytes) else blob
    return next((line.strip() for line in text.splitlines()
                 if line.strip()), "")


def _cut(line):
    return line[:REASON_CHARS]


# -------------------------------------------------------- the Linux route
#
# 10.15 v3 (1). The tool is exec'd by a shell that first points its stdio
# away from PdfPane's pipes -- stdin its input, stdout /dev/null, stderr the
# copy folder's tool.err -- so the pipes see EOF at the exec and master's
# unchanged collect() waits for the launcher's exit alone, bounded. Both
# tools leave a server behind that serves the selection until another
# program takes it; it lives in the session of its own the run starts
# (`session=True`, master's mode for _run_login_shell), so Sublime's SIGHUP
# never reaches it.
#
# The run is never stopped: its _Started is made in _linux_route and is
# only the receiver of its own collect(), with no runner. A stop between
# the launcher's exit and its reap would answer rc 0 over a killed server
# ("copied", an empty clipboard), and a stop on a hang rc -9, read as the
# tool's failure. The only kill is collect's own timeout kill, on the
# thread that also reaps.
#
# The PNG may be removed once collect returns rc 0 only because both tools
# copy it before they signal success: xclip reads it whole before
# XSetSelectionOwner and its fork (xclip.c doIn); wl-copy cats stdin into
# its own temp file before it sets the selection (wl-copy.c, util/files.c).
# That is a check for M10 on a real desktop, not a guard here.

#: The shell that redirects the tool's stdio and execs it; a constant, so a
#: test makes it fail to start.
SH = "/bin/sh"
#: Its script: the paths are positional parameters, never parsed as code.
_EXEC = 'f=$1 e=$2; shift 2; exec "$@" <"$f" >/dev/null 2>"$e"'

LinuxTool = collections.namedtuple("LinuxTool", "variable install argv by_path")
#: The two tools, what each needs and how it is run (10.15 v3 (1), R3):
#: `variable` the session variable it serves, `install` what the
#: self-check tells a user to install, `argv` the command, and `by_path`
#: whether the PNG is its last argument (stdin /dev/null) or its stdin.
#:   * xclip: -selection clipboard, since its default is PRIMARY; the
#:     target image/png; -i the PNG.
#:   * wl-copy: --type image/png and NO positional argument, which it
#:     would copy as text; the PNG on stdin.
LINUX_TOOLS = {
    "xclip": LinuxTool("DISPLAY", "xclip (X11)",
                       ("xclip", "-selection", "clipboard", "-target",
                        "image/png", "-i"), True),
    "wl-copy": LinuxTool("WAYLAND_DISPLAY", "wl-clipboard (Wayland)",
                         ("wl-copy", "--type", "image/png"), False),
}
#: W1's rule, pending his answer: the first tool whose session variable is
#: set AND which is found. Its order is this one line.
LINUX_ORDER = ("xclip", "wl-copy")


def linux_tool(environ, which):
    """(tool, None), or (None, the self-check's reason): the first tool of
    LINUX_ORDER whose variable is set and which `which` finds -- so the
    fall-through goes by the tool found, not by the variable: a Wayland
    session with only xclip gets xclip, through XWayland. "no display"
    only when no variable is set; else "install ..." names the tools of
    the variables set, none of which was found, so never an installed
    one."""
    wanted = [name for name in LINUX_ORDER
              if environ.get(LINUX_TOOLS[name].variable)]
    for name in wanted:
        if which(name):
            return name, None
    if not wanted:
        return None, "no display"
    return None, INSTALL + " or ".join(LINUX_TOOLS[name].install
                                       for name in wanted)


def _linux_route(tool, png, errfile):
    """One run of a Linux clipboard tool on the PNG at `png`, its stderr
    to `errfile`: (rc, None) when it exited 0 -- it took the selection,
    xclip checks the owner before it forks and wl-copy forks only after
    the selection is set -- else (rc, why), why by 10.15's table. `tool`
    is a key of LINUX_TOOLS, its argv's tail the constant's (R3). Never on
    Windows (G3)."""
    if sys.platform == "win32":
        raise ValueError("the Linux clipboard route on Windows")
    spec = LINUX_TOOLS[tool]
    argv = list(spec.argv) + ([png] if spec.by_path else [])
    stdin = os.devnull if spec.by_path else png
    try:
        rc, _out, err, how, _stuck = renderer._Started(
            [SH, "-c", _EXEC, "sh", stdin, errfile] + argv,
            session=True).collect(CLIPBOARD_TOOL_TIMEOUT)
    except OSError as e:
        return None, "could not start %s (%s)" % (
            tool, _cut(error_text(e)))
    if how == "timeout":
        return rc, "%s did not finish within %g s" % (
            tool, CLIPBOARD_TOOL_TIMEOUT)
    if how is not None:             # never: nothing stops these runs
        return rc, "%s was stopped" % tool
    if rc == 0:
        return rc, None
    return rc, tool_reason(tool, rc, err, errfile)


class LinuxRoute:
    """Linux: the PNG through the session's clipboard tool. X11 and
    Wayland have no sequence number (v2 4), so there is no baseline and no
    "changed" line; the PAM is Windows' and is not read. Its error file is
    the copy folder's tool.err, beside the PNG. A write made says nothing
    here, and the job says no K-8 line after it either (R1, S8's)."""

    tool = None
    #: No sequence number to read (X11 and Wayland have none): nothing runs.
    READ_AT_PRESS = True

    def sequence(self):
        return None

    def write(self, png_path, pam_path, baseline, current=None):
        if not _LOCK.acquire(blocking=False):
            return Result(Result.OURS_BUSY)
        try:
            if current is not None and not current():
                return Result(Result.CANCELLED)
            rc, why = self._run(png_path, os.path.join(
                os.path.dirname(png_path), renderer.COPY_ERR))
            if why is None:
                return Result(Result.WRITTEN)
            return Result(Result.FAILED, reason=why,
                          detail="%s (rc %s)" % (why, rc))
        finally:
            _LOCK.release()


class XclipRoute(LinuxRoute):
    """X11, or XWayland: xclip."""

    tool = name = "xclip"

    def _run(self, png, errfile):
        return _linux_route("xclip", png, errfile)


class WlCopyRoute(LinuxRoute):
    """Wayland: wl-copy."""

    tool = name = "wl-copy"

    def _run(self, png, errfile):
        return _linux_route("wl-copy", png, errfile)
