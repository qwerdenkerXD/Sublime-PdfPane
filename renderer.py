"""Rasterising backends for PdfPane.

Two backends, one interface: MuPDF (`mutool`) and Poppler (`pdftoppm` /
`pdfinfo` / `pdftotext`). Both are driven over stdout only -- no temp
directory, no output-path translation, no stale PNGs on disk.

Nothing here imports `sublime`. The module is pure Python plus subprocess so
that it can be exercised headlessly.

Measured on the reference machine (WSL2, mutool 1.23.10, poppler 24.02.0,
338-page pstricks-doc.pdf on the WSL filesystem, fit-width 800 px, pages
50-70 so the cheap title and contents pages do not flatter anyone):

                        geometry, 338p    1 page    20 pages    marginal
    MuPDF                     20 ms        40 ms      556 ms      27 ms
    Poppler                   32 ms       167 ms     3000 ms     149 ms
    Poppler / MuPDF           1.6x         4.2x        5.4x       5.5x

POPPLER IS ~5.4x SLOWER PER PAGE. The viewer must scale its prefetch window
and batch cap by Backend.speed_factor instead of tuning on MuPDF alone --
the same 20-page prefetch that costs half a second on MuPDF costs three
seconds here.

Geometry is one call for the whole document either way, so it is effectively
free -- unless the PDF lives on /mnt/c, where the 9p mount alone pushes both
backends past 350 ms and every render gains ~200 ms. That, plus the ~130 ms
`wsl.exe -e` adds to each spawn, is why every call in this file is batched.
"""

import base64
import os
import re
import signal
import struct
import subprocess
import sys
import tempfile
import zlib

CREATE_NO_WINDOW = 0x08000000


class RendererError(Exception):
    """Anything that stops us producing pixels."""


class PasswordRequired(RendererError):
    """The document is encrypted and we have no password."""


class DamagedDocument(RendererError):
    """The document's structure cannot be trusted.

    `boxes` carries whatever geometry a repairing backend managed to produce
    and `recoverable` says whether it looked self-consistent, so a caller can
    offer "open anyway" instead of only a dead end. mutool silently repairs a
    truncated file and reports a plausible page count, so the failure has to
    be raised loudly here or it never surfaces at all.
    """

    def __init__(self, message, boxes=None, recoverable=False):
        RendererError.__init__(self, message)
        self.boxes = boxes
        self.recoverable = recoverable


class ToolSpec:
    """One discovered executable and how to invoke it."""

    def __init__(self, name, argv, mode, version):
        self.name = name
        self.argv = argv          # e.g. ['wsl.exe', '-e', 'mutool']
        self.mode = mode          # 'native' | 'wsl'
        self.version = version

    def __repr__(self):
        return "ToolSpec(%r, %r, %r, %r)" % (
            self.name, self.argv, self.mode, self.version)


class PageLink:
    """One clickable rectangle on a page.

    The box is in the same coordinate space as the structured text -- PDF
    points with /Rotate applied, y down from the top -- which was checked
    against the fixtures rather than assumed: on page 1 of the DVI manual
    every link box lands exactly on the words it marks ("PostScript",
    "MetaPost", "annotations"). So the one scale factor that places a search
    highlight places a hotspot too.

    `page` is the 0-based page the link is *on*. `target` is the 0-based page
    it goes to, or None for an external URI.
    """

    __slots__ = ("page", "box", "target", "uri")

    def __init__(self, page, box, target, uri):
        self.page = page
        self.box = box              # (x0, y0, x1, y1)
        self.target = target        # 0-based page, or None
        self.uri = uri

    def is_external(self):
        return self.target is None

    def __repr__(self):
        return "PageLink(p%d, %r, target=%r, uri=%r)" % (
            self.page, self.box, self.target, self.uri)


class PageBox:
    """The geometry of one page.

    w_pt/h_pt are the *rendered* box in PDF points with /Rotate already
    applied -- i.e. exactly what `mutool draw` and `pdftoppm -cropbox`
    rasterise, so a fit-width scale computed from them is exact.

    ox_pt/oy_pt place that box inside the MediaBox: the offset, in points,
    from the MediaBox's top-left corner to the rendered box's top-left
    corner, before rotation. SyncTeX coordinates are MediaBox-relative and
    measured from the top left, so M4 needs this to land on the right spot in
    a document whose CropBox is inset (a trimmed journal preprint, say).
    Measured: skipping the offset puts a forward-search band 200 px out on a
    modestly cropped A4 page -- still on the page, which is the failure mode
    that looks like a rounding error rather than a bug.

    rot is /Rotate, needed for the same reason and only for the same reason:
    the rasteriser has already applied it, but synctex has not, so a record
    has to be rotated into the rendered box's space before it means anything.
    """

    def __init__(self, w_pt, h_pt, ox_pt=0.0, oy_pt=0.0, rot=0):
        self.w_pt = float(w_pt)
        self.h_pt = float(h_pt)
        self.ox_pt = float(ox_pt)
        self.oy_pt = float(oy_pt)
        self.rot = int(rot) % 360

    def __eq__(self, other):
        return (isinstance(other, PageBox) and
                self.as_tuple() == other.as_tuple())

    def as_tuple(self):
        return (self.w_pt, self.h_pt, self.ox_pt, self.oy_pt, self.rot)

    def __repr__(self):
        return "PageBox(%g, %g, %g, %g, rot=%d)" % self.as_tuple()


# ------------------------------------------------------------- subprocesses

def _rmtree(path):
    """Remove a temp directory without ever raising into a render."""
    try:
        for name in os.listdir(path):
            try:
                os.unlink(os.path.join(path, name))
            except OSError:
                pass
        os.rmdir(path)
    except OSError:
        pass


def _hidden():
    """startupinfo/creationflags that keep a console window from flashing.

    Only meaningful on Windows; Popen rejects non-default values elsewhere.
    """
    if sys.platform != "win32":
        return None, 0
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0                                  # SW_HIDE
    return si, CREATE_NO_WINDOW


def _decode(blob):
    """Bytes -> str, tolerating wsl.exe's UTF-16 error output.

    wsl.exe writes its own diagnostics ("no installed distributions") as
    UTF-16LE while the guest's output is UTF-8. Getting this wrong turns an
    actionable message into mojibake in the console.
    """
    if not blob:
        return ""
    if b"\x00" in blob[:64]:
        try:
            return blob.decode("utf-16-le").replace("\x00", "")
        except UnicodeDecodeError:
            pass
    return blob.decode("utf-8", "replace")


def timed_out(err):
    """Did this stderr come from run_bytes giving up on the clock?"""
    return bool(err) and err.startswith("TIMED OUT")


def run_bytes(argv, timeout=120):
    """Run a command silently. Returns (rc, stdout bytes, stderr str).

    stdout stays binary because render() reads PNG from it. stderr is kept
    separate and decoded because both tools write warnings there ("ICC
    support is not available") that would otherwise corrupt every parser
    in this file.
    """
    si, flags = _hidden()
    try:
        p = subprocess.run(argv, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, startupinfo=si,
                           creationflags=flags, timeout=timeout)
        return p.returncode, p.stdout, _decode(p.stderr)
    except subprocess.TimeoutExpired:
        # TIMED OUT is a prefix callers test for. A batch that timed out will
        # not render faster one page at a time, and retrying each page cost
        # (N+1) x the timeout of the single render thread -- thirteen minutes
        # of a dead tab for a batch of six, with the reader watching blank
        # pages the whole time.
        return -1, b"", "TIMED OUT after %gs: %s" % (timeout, argv[0])
    except OSError as e:
        return -1, b"", "%s: %s" % (type(e).__name__, e)


def run(argv, timeout=120):
    """run_bytes() with stdout decoded."""
    rc, out, err = run_bytes(argv, timeout)
    return rc, _decode(out), err


def _run_login_shell(command, timeout=5.0):
    """Run `command` through a login shell and return its stdout.

    Sublime on macOS does not inherit the login shell's PATH, so a Homebrew
    mutool is invisible to a plain exec -- ST's own exec.py works around it
    the same way. subprocess's timeout only kills the direct child (bash),
    leaving whatever it spawned alive, so we start a new session and kill the
    whole process group.
    """
    si, flags = _hidden()
    # The user's own login shell, not bash. macOS has defaulted to zsh since
    # Catalina, and this exists to read the PATH they set in their login
    # profile -- which for a zsh user is ~/.zprofile, a file bash does not
    # read. Falling back to bash keeps it working where SHELL is unset.
    shell = os.environ.get("SHELL") or "/bin/bash"
    try:
        p = subprocess.Popen([shell, "-l", "-c", command],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             startupinfo=si, creationflags=flags,
                             start_new_session=True)
    except OSError:
        return ""
    try:
        out, _ = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(p.pid), signal.SIGKILL)
        except OSError:
            p.kill()
        p.communicate()
        return ""
    if p.returncode != 0:
        return ""
    return _decode(out).strip()


# ---------------------------------------------------------- tool discovery

# rc == 0 alone is not enough and neither is "the name appears in the output":
# `wsl.exe -e mutool` with no mutool installed prints
#     execvpe(mutool) failed: No such file or directory
# which contains "mutool", which is how the prototype's actionable
# not-found message became unreachable on the commonest Windows setup.
# Every one of these tools prints its banner on *stderr* and exits 0, so the
# test is: rc == 0 AND a version string we recognise.
_VERSION_PATTERNS = {
    "mutool": r"mutool\s+version\s+([0-9][^\s]*)",
    "pdftoppm": r"pdftoppm\s+version\s+([0-9][^\s]*)",
    "pdfinfo": r"pdfinfo\s+version\s+([0-9][^\s]*)",
    "pdftotext": r"pdftotext\s+version\s+([0-9][^\s]*)",
    "synctex": r"synctex[^\n]*?version\s+([0-9][^\s,]*)",
}

_CANDIDATE_DIRS = {
    # Homebrew on Apple silicon and on Intel, MacPorts, then the system.
    "darwin": ["/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin",
               "/usr/bin"],
    "linux": ["/usr/local/bin", "/usr/bin", "/bin"],
}


def _version_of(name, argv, timeout=20):
    """Probe `argv -v`; return the version string, or None if it isn't the tool."""
    rc, out, err = run(list(argv) + ["-v"], timeout=timeout)
    if rc != 0:
        return None
    pattern = _VERSION_PATTERNS.get(name, re.escape(name) + r"[^\n]*?version\s+([0-9][^\s,]*)")
    m = re.search(pattern, out + "\n" + err, re.I)
    if not m:
        return None
    return "%s %s" % (name, m.group(1))


def find_tool(name, override_path=None, probe_login_shell=True):
    """Locate `name`, returning a ToolSpec or None.

    Order: an explicit override, the bare name on PATH, the platform's usual
    install dirs, a macOS login shell, then WSL on Windows. Generalised over
    mutool/poppler/synctex because M4 needs exactly the same discovery and
    building it twice is how the two drift apart.
    """
    if override_path:
        version = _version_of(name, [override_path])
        if version:
            return ToolSpec(name, [override_path], "native", version)
        # An explicit path is respected to the letter -- naming one and
        # getting a different binary would be its own surprise -- but it is
        # no longer respected in silence. A typo in "mutool_path" used to
        # demote the whole package to Poppler (slower, no search, no dark
        # mode, no links) with nothing said anywhere, and this is the one
        # discovery failure a user can actually correct.
        print("PdfPane: %s_path is set to %r, which does not run as %s. "
              "Fix or clear that setting; PdfPane will not fall back to a "
              "different %s." % (name, override_path, name, name))
        return None

    version = _version_of(name, [name])
    if version:
        return ToolSpec(name, [name], "native", version)

    for directory in _CANDIDATE_DIRS.get(sys.platform, []):
        path = os.path.join(directory, name)
        if not os.path.isfile(path):
            continue
        version = _version_of(name, [path])
        if version:
            return ToolSpec(name, [path], "native", version)

    if probe_login_shell and sys.platform == "darwin":
        path = _run_login_shell("command -v " + name).splitlines()
        path = path[0].strip() if path else ""
        if path and os.path.isfile(path):
            version = _version_of(name, [path])
            if version:
                return ToolSpec(name, [path], "native", version)

    if sys.platform == "win32":
        argv = ["wsl.exe", "-e", name]
        version = _version_of(name, argv)
        if version:
            return ToolSpec(name, argv, "wsl", version)

    return None


# --------------------------------------------------------- path translation

_DRIVE_RE = re.compile(r"^([A-Za-z]):[\\/](.*)$", re.S)
_WSL_UNC_RE = re.compile(r"^\\\\(?:wsl\$|wsl\.localhost)\\([^\\]+)(?:\\(.*))?$",
                         re.I | re.S)
_MNT_RE = re.compile(r"^/mnt/([A-Za-z])(?:/(.*))?$", re.S)


def _strip_long_prefix(path):
    r"""Drop the \\?\ / \\?\UNC\ escape that makes a path >260 chars legal."""
    if path.startswith("\\\\?\\UNC\\"):
        return "\\\\" + path[8:]
    if path.startswith("\\\\?\\"):
        return path[4:]
    return path


def win_to_wsl(path):
    r"""Translate a host path into something a Linux binary can open.

    Handles the four shapes a Sublime user actually produces:
      C:\Users\x\a.pdf              -> /mnt/c/Users/x/a.pdf
      \\wsl$\Ubuntu\home\x\a.pdf    -> /home/x/a.pdf
      \\wsl.localhost\Ubuntu\...    -> /...
      \\?\C:\very\long\...          -> /mnt/c/very/long/...
    A POSIX path is returned unchanged, so this is safe to call on both
    sides. Anything else UNC is a real share that WSL cannot see without a
    mount, and saying so beats handing mutool a path it will reject.

    The \\wsl$ forms assume the distro in the path is the one our tools run
    in; translating across distros is not something we can do from here.
    """
    if path.startswith("/"):
        return path

    path = _strip_long_prefix(path)

    m = _WSL_UNC_RE.match(path)
    if m:
        rest = (m.group(2) or "").replace("\\", "/")
        return "/" + rest.lstrip("/")

    if path.startswith("\\\\"):
        raise RendererError(
            "cannot use the UNC path %s from WSL: map it to a drive letter, "
            "or copy the PDF somewhere local." % path)

    m = _DRIVE_RE.match(path) or _DRIVE_RE.match(os.path.abspath(path))
    if not m:
        return path.replace("\\", "/")
    return "/mnt/%s/%s" % (m.group(1).lower(), m.group(2).replace("\\", "/"))


def wsl_to_win(path, distro=None):
    r"""Translate a WSL path back for Windows -- M4 needs it for synctex.

      /mnt/c/Users/x/a.tex -> C:\Users\x\a.tex
      /home/x/a.tex        -> \\wsl.localhost\<distro>\home\x\a.tex

    synctex records the path in whatever namespace it compiled in, so a user
    who builds inside WSL gets the second form back and Sublime has to be
    handed a UNC path to open it. Without a distro name that mapping does not
    exist, so we say so rather than return something that silently fails to
    open.
    """
    if not path.startswith("/"):
        return _strip_long_prefix(path)

    m = _MNT_RE.match(path)
    if m:
        rest = (m.group(2) or "").replace("/", "\\")
        return "%s:\\%s" % (m.group(1).upper(), rest)

    if distro:
        return "\\\\wsl.localhost\\%s%s" % (distro, path.replace("/", "\\"))

    raise RendererError(
        "%s lives inside WSL; a distro name is needed to build the "
        "\\\\wsl.localhost path Windows can open." % path)


def wsl_distro():
    """Ask WSL which distro `wsl.exe -e` lands in. '' if we cannot tell."""
    if sys.platform != "win32":
        return os.environ.get("WSL_DISTRO_NAME", "")
    rc, out, _ = run(["wsl.exe", "-e", "printenv", "WSL_DISTRO_NAME"], timeout=20)
    return out.strip() if rc == 0 else ""


# ------------------------------------------------------------- PNG plumbing

_PNG_SIG = b"\x89PNG\r\n\x1a\n"


def png_size(png_bytes):
    """(width, height) from the IHDR chunk."""
    if len(png_bytes) < 24 or not png_bytes.startswith(_PNG_SIG):
        raise RendererError("not a PNG")
    return struct.unpack(">II", png_bytes[16:24])


def split_pngs(blob):
    """Split a stream of concatenated PNGs into a list of PNGs.

    pdftoppm writing to stdout for a page range emits one PNG after another
    with no separator, and so does `mutool draw -o -`. Splitting on the
    signature alone would misfire if those eight bytes turned up inside
    compressed image data, so walk the chunk lengths to the IEND instead.
    """
    out = []
    start = blob.find(_PNG_SIG)
    while start >= 0:
        pos = start + len(_PNG_SIG)
        end = None
        while pos + 8 <= len(blob):
            length = struct.unpack(">I", blob[pos:pos + 4])[0]
            tag = blob[pos + 4:pos + 8]
            pos += 8 + length + 4
            if tag == b"IEND":
                end = pos
                break
        if end is None or end > len(blob):
            break
        out.append(blob[start:end])
        start = blob.find(_PNG_SIG, end)
    return out


def encode_png(png_bytes):
    """PNG bytes -> data: URL. ~0.4 ms for a 75 KB page.

    Phantoms load images from data: URLs only -- file:// and res:// are
    silently ignored -- so this is not an optimisation, it is the only way
    a page reaches the screen.
    """
    return "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii")


def solid_png(rgb):
    """A 1x1 PNG of one colour, as a data: URL.

    Stretched by width/height attributes this becomes a page-sized
    placeholder. minihtml reserves a declared box even for an image it cannot
    decode, so placeholders hold the document's total height constant
    whichever pages happen to be resident, and the scrollbar never jumps.
    """
    raw = bytes([0]) + bytes(rgb)

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    png = (_PNG_SIG +
           chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) +
           chunk(b"IDAT", zlib.compress(raw, 9)) +
           chunk(b"IEND", b""))
    return encode_png(png)


def translucent_png(rgba):
    """A 1x1 RGBA PNG as a data: URL -- the search-highlight band.

    solid_png writes colour type 2, which has no alpha channel, so a
    highlight built from it would hide the words it is meant to mark. Colour
    type 6 is the same file with a fourth byte per pixel.
    """
    raw = bytes([0]) + bytes(rgba)

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    png = (_PNG_SIG +
           chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)) +
           chunk(b"IDAT", zlib.compress(raw, 9)) +
           chunk(b"IEND", b""))
    return encode_png(png)


def parse_color(value, fallback=(48, 56, 65)):
    """'#303841' or [r, g, b] -> (r, g, b).

    The eight-digit form matters: view.style() normalises every colour to
    "#RRGGBB" *or* "#RRGGBBAA", so a viewer that only understood six digits
    would silently fall back for any scheme that carries an alpha channel --
    and the fallback is dark, which would invert the pages of a light theme.
    Alpha is dropped rather than composited; these colours are opaque
    backgrounds in practice.
    """
    if isinstance(value, (list, tuple)) and len(value) >= 3:
        return tuple(int(c) for c in value[:3])
    if isinstance(value, str):
        text = value.strip()
        m = re.match(r"^#?([0-9a-fA-F]{6})(?:[0-9a-fA-F]{2})?$", text)
        if m:
            h = m.group(1)
            return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
        m = re.match(r"^#?([0-9a-fA-F]{3})[0-9a-fA-F]?$", text)
        if m:
            return tuple(int(c * 2, 16) for c in m.group(1))
    return fallback


# --------------------------------------------------------------- page specs

def contiguous_runs(pages):
    """[1,2,3,7,8] -> [(1,3),(7,8)]. Input need not be sorted or unique."""
    runs = []
    start = prev = None
    for p in sorted(set(pages)):
        if start is None:
            start = prev = p
        elif p == prev + 1:
            prev = p
        else:
            runs.append((start, prev))
            start = prev = p
    if start is not None:
        runs.append((start, prev))
    return runs


def page_spec(pages):
    """[1,2,3,7] -> '1-3,7'. mutool takes this in one invocation; pdftoppm
    has no page-list syntax at all and needs one call per run."""
    return ",".join(str(a) if a == b else "%d-%d" % (a, b)
                    for a, b in contiguous_runs(pages))


def clamp_pages(pages, page_count=None):
    """Sorted, unique, in-range page numbers.

    `mutool draw file.pdf 3-999` on a 4-page document silently renders pages
    3 and 4 -- and `... 999` renders page 4 -- so an out-of-range request
    comes back as a real PNG of the wrong page rather than as an error. That
    is one recompile away from happening for real (the .tex shrinks, the
    viewer still holds the old page indices), so callers pass the page count
    from geometry() and we drop anything outside it here.
    """
    pages = sorted(set(p for p in pages if p >= 1))
    if page_count is not None:
        pages = [p for p in pages if p <= page_count]
    return pages


def _split_text_pages(text, count):
    r"""Both tools separate pages with \f and leave a trailing one."""
    chunks = text.split("\f")
    return chunks[:count]


# ------------------------------------------------------- failure signatures

# rc is not a usable signal for encryption: `mutool pages` on an encrypted
# file exits 1 but still writes the filename to stdout, so the prototype's
# "rc != 0 and not out" guard never fired and the user got "no pages found".
_PASSWORD_RE = re.compile(
    r"cannot authenticate password|incorrect password", re.I)

# mutool repairs a broken xref and carries on; poppler refuses. Either way
# the document's page tree is guesswork from here on.
_REPAIR_RE = re.compile(
    r"trying to repair broken xref|repairing PDF document", re.I)
_POPPLER_BROKEN_RE = re.compile(
    r"couldn't read xref table|couldn't find trailer dictionary|"
    r"may not be a pdf file|invalid pdf|document stream is empty", re.I)


def _raise_for_stderr(err, what):
    if _PASSWORD_RE.search(err):
        raise PasswordRequired("%s is encrypted and needs a password" % what)


# ------------------------------------------------------------ page geometry

def _norm(box):
    """(x0, y0, x1, y1) with each pair in ascending order -- PDF rectangles
    are allowed to be written corner-to-corner in any order."""
    x0, y0, x1, y1 = box
    return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)


def _page_box(media, crop, bounds=None, rot=0):
    """Assemble a PageBox from the raw rectangles a probe reported.

    `bounds` is the already-rotated rendered box when the backend can give
    us one (MuPDF's getBounds); otherwise the clipped CropBox stands in and
    the caller applies /Rotate itself.
    """
    mx0, my0, mx1, my1 = _norm(media)
    cx0, cy0, cx1, cy1 = _norm(crop)
    # PDF 1.7 14.11.2: the CropBox is clipped to the MediaBox.
    cx0, cy0 = max(cx0, mx0), max(cy0, my0)
    cx1, cy1 = min(cx1, mx1), min(cy1, my1)
    bx0, by0, bx1, by1 = _norm(bounds) if bounds else (cx0, cy0, cx1, cy1)
    return PageBox(bx1 - bx0, by1 - by0, cx0 - mx0, my1 - cy1, rot)


# ----------------------------------------------------------------- backends

class Backend:
    """Common shape of a rasterising backend.

    Subclasses supply geometry/render/text/outline. `speed_factor` is how
    much slower this backend is than MuPDF per marginal page, so the viewer
    can shrink its prefetch window without knowing which backend it got.

    render() and text() take page numbers 1-based, return {page: result},
    and quietly skip pages they could not produce -- a page that fails once
    will fail again, so the caller should mark it rather than re-request it.
    Both take an optional `page_count`; pass it (see clamp_pages) whenever
    the count is known, which after geometry() it always is.
    """

    name = ""
    mode = "native"
    supports_outline = False
    supports_invert = False
    # Whether stext() returns anything. Without this the only way to learn a
    # backend cannot place a highlight is to spend a subprocess and get None
    # back, which is too late to tell the user search is unavailable.
    supports_stext = False
    # Whether render_tinted() works. Poppler cannot: the remap is a MuPDF
    # pixmap operation with no command-line equivalent.
    supports_tint = False
    # Whether links() can report anything. Poppler's command-line tools have
    # no way to enumerate link annotations, so cross-references are not
    # clickable there -- and that is a gap to announce rather than a failure
    # to log.
    supports_links = False
    speed_factor = 1.0

    def __init__(self, tools):
        self.tools = tools                      # {name: ToolSpec}
        self.mode = list(tools.values())[0].mode

    def __repr__(self):
        versions = ", ".join(sorted(t.version for t in self.tools.values()))
        return "<Backend %s (%s) %s>" % (self.name, self.mode, versions)

    def path(self, p):
        """Translate a host path for whichever side the tool runs on."""
        return win_to_wsl(p) if self.mode == "wsl" else p

    def argv(self, tool, *args):
        return list(self.tools[tool].argv) + [str(a) for a in args]

    def usable(self):
        """Second gate after discovery: the binary is present, but can it do
        what this backend needs? Overridden where a build option can remove a
        capability the version banner still advertises."""
        return True

    def geometry(self, pdf):
        raise NotImplementedError

    def render(self, pdf, pages, width, invert=False, page_count=None):
        raise NotImplementedError

    def text(self, pdf, pages, page_count=None):
        raise NotImplementedError

    def render_tinted(self, pdf, pages, width, ink, paper, page_count=None):
        """Render remapped to two colours, or None where unsupported.

        None rather than an exception, like stext(): a backend that cannot do
        this still renders pages perfectly well, it just cannot offer the
        scheme-matched dark mode.
        """
        return None

    def stext(self, pdf, pages, form="json", page_count=None):
        """Structured text with positions, or None where unsupported.

        None rather than an exception: search highlighting is a feature that
        degrades, not a failure. poppler-utils has no equivalent output --
        `pdftotext -bbox-layout` gives word boxes in an HTML dialect with a
        different model -- so the Poppler backend reads pages fine and simply
        cannot place a highlight on them.
        """
        return None

    def outline(self, pdf):
        return []

    def links(self, pdf):
        """Clickable rectangles, as PageLink, or [] where unsupported."""
        return []


# The geometry probe. It has to be a string written to a temp file at call
# time: once the package is installed as a zipped .sublime-package there is
# no .js file on disk to hand mutool.
#
# `mutool pages` cannot do this job. When a page inherits /MediaBox from
# /Pages it emits an empty <page> element, and the prototype then defaulted
# every page of the document to 612x792 -- silently, on every LaTeX PDF
# produced by dvipdfm and friends. getBounds() resolves inheritance, applies
# /Rotate, and intersects with the CropBox, which is the box `mutool draw`
# actually rasterises.
_GEOMETRY_JS = r"""
var doc = Document.openDocument(scriptArgs[0]);
if (doc.needsPassword()) {
	print("PASSWORD");
} else {
	var n = doc.countPages();
	print("PAGES " + n);
	for (var i = 0; i < n; i++) {
		var pg = doc.loadPage(i);
		var b = pg.getBounds();
		var mx0 = b[0], my0 = b[1], mx1 = b[2], my1 = b[3];
		var cx0 = mx0, cy0 = my0, cx1 = mx1, cy1 = my1;
		var rot = 0;
		try {
			var o = pg.getObject();
			var mb = o.getInheritable("MediaBox");
			if (mb && mb.length === 4) {
				mx0 = mb.get(0).asNumber(); my0 = mb.get(1).asNumber();
				mx1 = mb.get(2).asNumber(); my1 = mb.get(3).asNumber();
				cx0 = mx0; cy0 = my0; cx1 = mx1; cy1 = my1;
			}
			var cb = o.getInheritable("CropBox");
			if (cb && cb.length === 4) {
				cx0 = cb.get(0).asNumber(); cy0 = cb.get(1).asNumber();
				cx1 = cb.get(2).asNumber(); cy1 = cb.get(3).asNumber();
			}
			var r = o.getInheritable("Rotate");
			if (r !== null && r !== undefined) rot = r.asNumber();
		} catch (e) { }
		print("P " + (i + 1) +
			" " + b[0] + " " + b[1] + " " + b[2] + " " + b[3] +
			" " + mx0 + " " + my0 + " " + mx1 + " " + my1 +
			" " + cx0 + " " + cy0 + " " + cx1 + " " + cy1 +
			" " + rot);
	}
}
"""

# doc.resolveLink() turns any destination -- including the named ones every
# hyperref PDF emits -- into a 0-based page, or -1. The prototype matched
# only '#page=N', so the outline of a LaTeX document came back empty; and it
# took depth from line.count("|"), which mutool writes exactly once per line,
# so every outline was flat. loadOutline() gives the real tree.

# Link rectangles. Two traps, both measured on the fixtures:
#
#   doc.resolveLink() must be given the URI *string*. Passing the Link object
#   returns -1 for every named destination -- which is what hyperref emits,
#   so it is every cross-reference in every LaTeX PDF. The outline probe
#   already learned this; the same mistake here would have produced links
#   that are all "external" and none of which go anywhere.
#
#   getLinks() bounds are in the rendered box's space, the same one the
#   structured text uses, so no separate transform is needed.
_LINKS_JS = r"""
var doc = Document.openDocument(scriptArgs[0]);
if (doc.needsPassword()) {
	print("PASSWORD");
} else {
	var n = doc.countPages();
	for (var i = 0; i < n; i++) {
		var page = doc.loadPage(i);
		var links = page.getLinks();
		for (var j = 0; j < links.length; j++) {
			var l = links[j];
			var b = l.getBounds();
			var uri = String(l.getURI());
			var p = -1;
			try { p = doc.resolveLink(uri); } catch (e) { p = -1; }
			print("K\t" + i + "\t" + b[0] + "\t" + b[1] + "\t" + b[2] +
			      "\t" + b[3] + "\t" + p + "\t" +
			      uri.replace(/[\r\n\t]+/g, " "));
		}
	}
}
"""


# Scheme-matched dark mode. mutool draw has -I (invert) and -G (gamma) but no
# tint, so this is the only route: MuPDF's fz_tint_pixmap and
# fz_invert_pixmap_luminance, reached through the JS binding.
#
# Two operations, because one is not enough. tint alone maps black and white
# onto two chosen colours but complements everything in between, exactly as a
# plain inversion does -- measured on a yellow diagram, 177 degrees of hue
# shift, so it comes out blue. invertLuminance flips light and dark and leaves
# hue alone (14 degrees on the same pixel), which is what keeps a red curve
# red; it is what a reader notices on any document with figures.
#
# Polarity is decided per page, from the page already rendered rather than a
# second pass. A slide deck that is already dark would otherwise be turned
# *light* by a fixed mapping -- measured on the fixtures, a text page sits at
# modal luminance band 15/15 and a dark slide at 1/15, so the two are not
# close and a sparse grid settles it. An already-dark page gets the same two
# colours the other way round, which lands its background on the editor's
# instead of on paper white.
#
# The sampling step is coarse on purpose: a few hundred points is plenty for a
# landslide, and every getSample() is a muJS call. Sampling every pixel of a
# 64px thumbnail measured 15 ms per page, five seconds for a 338-page
# document; this way the whole tinted batch costs ~8% more than a plain one.
_TINT_JS = r"""
var doc = Document.openDocument(scriptArgs[0]);
var width = parseInt(scriptArgs[1]);
var outdir = scriptArgs[2];
var ink = parseInt(scriptArgs[3]);
var paper = parseInt(scriptArgs[4]);
var STEP = 24;
if (doc.needsPassword()) {
	print("PASSWORD");
} else {
	var count = doc.countPages();
	for (var i = 5; i < scriptArgs.length; i++) {
		var n = parseInt(scriptArgs[i]);
		if (n < 1 || n > count) continue;
		try {
			var page = doc.loadPage(n - 1);
			var b = page.getBounds();
			var w = b[2] - b[0];
			if (w <= 0) continue;
			var pix = page.toPixmap(Matrix.scale(width / w, width / w),
			                        ColorSpace.DeviceRGB, false);
			var hist = [];
			for (var k = 0; k < 16; k++) hist[k] = 0;
			for (var y = 0; y < pix.getHeight(); y += STEP)
				for (var x = 0; x < pix.getWidth(); x += STEP)
					hist[Math.floor(pix.getSample(x, y, 1) / 16)]++;
			var modal = 0;
			for (var k = 1; k < 16; k++) if (hist[k] > hist[modal]) modal = k;
			// A light page is flipped first, and with invertLuminance rather
			// than invert so that hues survive: measured on a yellow diagram,
			// 14 degrees of hue shift against 177 for a plain tint. A page
			// that is already dark is already the right way round and must
			// not be flipped at all. Both then land on the same two colours.
			if (modal >= 8) pix.invertLuminance();
			pix.tint(paper, ink);
			pix.saveAsPNG(outdir + "/p" + n + ".png");
			print("T " + n + " " + modal);
		} catch (e) {
			print("E " + n + " " + e);
		}
	}
}
"""

_OUTLINE_JS = r"""
var doc = Document.openDocument(scriptArgs[0]);
function walk(items, depth) {
	if (!items) return;
	for (var i = 0; i < items.length; i++) {
		var it = items[i];
		var p = -1;
		if (typeof it.page === "number") p = it.page;
		else if (it.uri) { try { p = doc.resolveLink(it.uri); } catch (e) { p = -1; } }
		print("O " + depth + " " + p + " " + String(it.title).replace(/[\r\n\t]+/g, " "));
		walk(it.down, depth + 1);
	}
}
walk(doc.loadOutline(), 0);
"""


class MuPdfBackend(Backend):

    name = "mupdf"
    supports_outline = True
    supports_invert = True
    supports_links = True
    supports_stext = True
    supports_tint = True
    speed_factor = 1.0

    def usable(self):
        """Reject a mutool built without JavaScript.

        Geometry here is entirely JS -- getBounds() is the only way to get the
        box mutool will actually render, resolving boxes inherited from
        /Pages. A --disable-js build passes the version probe, wins detection,
        then fails every document with "unknown command: run", which surfaces
        to the user as a damaged PDF while Poppler is never tried even when it
        is installed.
        """
        rc, out, err = self._run_js('print("ok")\n', None, timeout=20)
        if rc == 0 and "ok" in out:
            return True
        detail = (err or out or "no output").strip().splitlines()
        print("PdfPane: ignoring a mutool without JavaScript support: %s"
              % (detail[0] if detail else "no output"))
        return False

    def _run_js(self, script, pdf, args=(), timeout=120):
        """`mutool run <script> [pdf]`, with the script materialised on disk.

        The script is written out rather than read from the package because
        the package may be installed zipped as a .sublime-package, where there
        is no real file for mutool to open.
        """
        fd, js_path = tempfile.mkstemp(suffix=".js", prefix="pdfpane-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(script)
            argv = ["run", self.path(js_path)]
            if pdf is not None:
                argv.append(self.path(pdf))
            argv += [str(a) for a in args]
            return run(self.argv("mutool", *argv), timeout=timeout)
        finally:
            try:
                os.unlink(js_path)
            except OSError:
                pass

    def geometry(self, pdf):
        rc, out, err = self._run_js(_GEOMETRY_JS, pdf)
        _raise_for_stderr(err, os.path.basename(pdf))
        if out.startswith("PASSWORD"):
            raise PasswordRequired(
                "%s is encrypted and needs a password" % os.path.basename(pdf))
        if rc != 0 and not out:
            raise DamagedDocument(err.strip() or "mutool run failed on %s"
                                  % os.path.basename(pdf))

        count = None
        boxes = []
        seen = []
        for line in out.splitlines():
            if line.startswith("PAGES "):
                count = int(line.split()[1])
            elif line.startswith("P "):
                f = line.split()
                seen.append(int(f[1]))
                n = [float(x) for x in f[2:15]]
                # n[12] is /Rotate. The probe has always printed it; until
                # M4 nothing read it, because the bounds it also prints are
                # already rotated. SyncTeX is the one thing that is not.
                boxes.append(_page_box(n[4:8], n[8:12], bounds=n[0:4],
                                       rot=int(n[12]) if len(n) > 12 else 0))

        name = os.path.basename(pdf)
        if not boxes or count is None:
            raise DamagedDocument("no pages found in %s" % name)
        if seen != list(range(1, count + 1)):
            raise DamagedDocument(
                "%s reports %d pages but only %d parsed" % (name, count, len(boxes)),
                boxes=boxes)

        if _REPAIR_RE.search(err):
            raise DamagedDocument(
                "%s is damaged (mutool had to repair its xref); page count "
                "and layout may be wrong" % name,
                boxes=boxes, recoverable=self._pages_agree(pdf, count))
        return boxes

    def _pages_agree(self, pdf, count):
        """Second opinion, only ever asked for on a file mutool repaired.

        `mutool pages` emits <page pagenum="0"> when the page tree is
        rubbish, which is the one damage signal the JS probe cannot see.
        Skipping this on healthy documents keeps the common path to one
        subprocess.
        """
        rc, out, err = run(self.argv("mutool", "pages", self.path(pdf)))
        nums = [int(m) for m in re.findall(r'<page\s+pagenum="(\d+)"', out)]
        if not nums or 0 in nums:
            return False
        return nums == list(range(1, count + 1))

    def render(self, pdf, pages, width, invert=False, page_count=None):
        wanted = clamp_pages(pages, page_count)
        if not wanted:
            return {}
        argv = self.argv("mutool", "draw", "-o", "-", "-F", "png",
                         "-w", int(width))
        if invert:
            argv.append("-I")               # exact per-channel inversion
        argv += [self.path(pdf), page_spec(wanted)]
        rc, out, err = run_bytes(argv)
        _raise_for_stderr(err, os.path.basename(pdf))
        pngs = split_pngs(out)
        if len(pngs) == len(wanted):
            return dict(zip(wanted, pngs))
        # A page that fails mid-batch aborts the rest, so the PNGs no longer
        # line up with the request and guessing would put the wrong image on
        # the wrong page. Fall back to one call per page and keep what works
        # -- unless the batch ran out of clock, in which case one call per
        # page runs out of clock N more times and renders nothing but a dead
        # tab. Measured: a batch of six cost seven timeouts, thirteen minutes
        # of the only render thread, with blank pages throughout.
        if timed_out(err):
            raise RendererError(err)
        return self._render_singly(pdf, wanted, width, invert)

    def _render_singly(self, pdf, pages, width, invert):
        found = {}
        for n in pages:
            argv = self.argv("mutool", "draw", "-o", "-", "-F", "png",
                             "-w", int(width))
            if invert:
                argv.append("-I")
            argv += [self.path(pdf), str(n)]
            rc, out, err = run_bytes(argv)
            pngs = split_pngs(out)
            if len(pngs) == 1:
                found[n] = pngs[0]
        return found

    def render_tinted(self, pdf, pages, width, ink, paper, page_count=None):
        """Pages remapped onto two colours. See _TINT_JS.

        This is the one call in the file that cannot use stdout: the JS
        binding's Buffer can only save() to a path, and saveAsPNG unlinks its
        target first, so /dev/stdout is refused. The temp directory is
        created per call and removed in the finally, which keeps the stale-
        output hazard that shaped the rest of this module contained to one
        place -- names are ours, and nothing outlives the call.
        """
        wanted = clamp_pages(pages, page_count)
        if not wanted:
            return {}
        outdir = tempfile.mkdtemp(prefix="pdfpane-tint-")
        try:
            args = [int(width), self.path(outdir), int(ink), int(paper)]
            args += [str(n) for n in wanted]
            rc, out, err = self._run_js(_TINT_JS, pdf, args)
            _raise_for_stderr(err, os.path.basename(pdf))
            if "PASSWORD" in out:
                raise PasswordRequired("%s is password protected"
                                       % os.path.basename(pdf))
            found = {}
            for n in wanted:
                path = os.path.join(outdir, "p%d.png" % n)
                try:
                    with open(path, "rb") as f:
                        data = f.read()
                except OSError:
                    continue            # the page failed; the caller marks it
                if data.startswith(_PNG_SIG):
                    found[n] = data
            return found
        finally:
            _rmtree(outdir)

    def text(self, pdf, pages, page_count=None):
        wanted = clamp_pages(pages, page_count)
        if not wanted:
            return {}
        rc, out, err = run(self.argv("mutool", "draw", "-o", "-", "-F", "txt",
                                     self.path(pdf), page_spec(wanted)))
        _raise_for_stderr(err, os.path.basename(pdf))
        chunks = _split_text_pages(out, len(wanted))
        return dict(zip(wanted, chunks))

    def stext(self, pdf, pages, form="json", page_count=None):
        """Structured text for `pages`, raw. See pdftext for the parsers.

        `form` is "json" for the cheap line-level index (~1.5 KB/page, no
        page size) or "xml" for a quad per character plus the page box
        (~7.5 KB/page). One call for a whole range: a subprocess per page is
        ~130 ms of spawn, which is two minutes for a 1000-page document.
        """
        wanted = clamp_pages(pages, page_count)
        if not wanted:
            return ""
        fmt = "stext.json" if form == "json" else "stext"
        rc, out, err = run(self.argv("mutool", "draw", "-o", "-", "-F", fmt,
                                     self.path(pdf), page_spec(wanted)))
        _raise_for_stderr(err, os.path.basename(pdf))
        return out

    def outline(self, pdf):
        rc, out, err = self._run_js(_OUTLINE_JS, pdf)
        _raise_for_stderr(err, os.path.basename(pdf))
        entries = []
        for line in out.splitlines():
            if not line.startswith("O "):
                continue
            f = line.split(" ", 3)
            if len(f) < 4:
                continue
            page = int(f[2])
            if page < 0:                    # destination we could not resolve
                continue
            entries.append((int(f[1]), f[3].strip(), page + 1))
        return entries

    def links(self, pdf):
        rc, out, err = self._run_js(_LINKS_JS, pdf)
        _raise_for_stderr(err, os.path.basename(pdf))
        links = []
        for line in out.splitlines():
            if not line.startswith("K\t"):
                continue
            fields = line.split("\t")
            if len(fields) < 8:
                continue
            try:
                page = int(fields[1])
                box = tuple(float(v) for v in fields[2:6])
                target = int(fields[6])
            except ValueError:
                continue
            uri = fields[7]
            # -1 is "no page for this URI", which is what an external link
            # resolves to -- and also what a named destination that has been
            # left dangling resolves to. Both are correctly not-a-page.
            links.append(PageLink(page, box,
                                  target if target >= 0 else None, uri))
        return links


class PopplerBackend(Backend):

    name = "poppler"
    # poppler-utils ships no outline dumper, so the sidebar is MuPDF-only
    # and the viewer must ask rather than assume.
    supports_outline = False
    supports_invert = False
    speed_factor = 5.4

    def geometry(self, pdf):
        rc, out, err = run(self.argv("pdfinfo", "-box", "-f", 1,
                                     "-l", 1000000, self.path(pdf)))
        name = os.path.basename(pdf)
        _raise_for_stderr(err, name)
        if rc != 0 or _POPPLER_BROKEN_RE.search(err):
            raise DamagedDocument(err.strip().splitlines()[0] if err.strip()
                                  else "pdfinfo failed on %s" % name)

        m = re.search(r"^Pages:\s+(\d+)", out, re.M)
        count = int(m.group(1)) if m else 0

        sizes, rots, media, crop = {}, {}, {}, {}
        for line in out.splitlines():
            m = re.match(r"^Page\s+(\d+)\s+size:\s+([\d.]+)\s+x\s+([\d.]+)", line)
            if m:
                sizes[int(m.group(1))] = (float(m.group(2)), float(m.group(3)))
                continue
            m = re.match(r"^Page\s+(\d+)\s+rot:\s+(-?\d+)", line)
            if m:
                rots[int(m.group(1))] = int(m.group(2)) % 360
                continue
            m = re.match(r"^Page\s+(\d+)\s+(MediaBox|CropBox):\s+"
                         r"(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)", line)
            if m:
                box = tuple(float(m.group(i)) for i in (3, 4, 5, 6))
                (media if m.group(2) == "MediaBox" else crop)[int(m.group(1))] = box

        if not count or sorted(sizes) != list(range(1, count + 1)):
            raise DamagedDocument(
                "%s reports %d pages but %d parsed" % (name, count, len(sizes)))

        boxes = []
        for n in range(1, count + 1):
            mb = media.get(n)
            cb = crop.get(n) or mb
            rot = rots.get(n, 0)
            if mb and cb:
                # Prefer the box lines over the size line: the latter is
                # rounded to whole points, and a 595.28 pt A4 page reported
                # as 595 drifts visibly once a few hundred page offsets have
                # accumulated.
                box = _page_box(mb, cb, rot=rot)
            else:
                w, h = sizes[n]
                box = PageBox(w, h, rot=rot)
            if rot in (90, 270):
                box.w_pt, box.h_pt = box.h_pt, box.w_pt
            boxes.append(box)
        return boxes

    # -cropbox so both backends rasterise the same box; -scale-to-y -1 to keep
    # the aspect ratio; -scale-dimension-before-rotation because without it a
    # /Rotate 90 page asked for 800 px wide comes back 1036x800 instead of
    # 800x619 (measured on page 112 of the 338-page fixture).
    _DRAW_FLAGS = ["-png", "-cropbox", "-scale-dimension-before-rotation",
                   "-scale-to-y", "-1"]

    def render(self, pdf, pages, width, invert=False, page_count=None):
        wanted = clamp_pages(pages, page_count)
        if not wanted:
            return {}
        if invert:
            raise RendererError("poppler cannot invert; use the MuPDF backend")
        found = {}
        for a, b in contiguous_runs(wanted):
            argv = (self.argv("pdftoppm") + self._DRAW_FLAGS +
                    ["-scale-to-x", str(int(width)), "-f", str(a), "-l", str(b),
                     self.path(pdf)])
            rc, out, err = run_bytes(argv)
            _raise_for_stderr(err, os.path.basename(pdf))
            pngs = split_pngs(out)
            run_pages = list(range(a, b + 1))
            if len(pngs) == len(run_pages):
                found.update(zip(run_pages, pngs))
            elif timed_out(err):
                raise RendererError(err)        # see MuPdfBackend.render
            else:
                found.update(self._render_singly(pdf, run_pages, width))
        return found

    def _render_singly(self, pdf, pages, width):
        found = {}
        for n in pages:
            argv = (self.argv("pdftoppm") + self._DRAW_FLAGS +
                    ["-scale-to-x", str(int(width)), "-f", str(n), "-l", str(n),
                     self.path(pdf)])
            rc, out, err = run_bytes(argv)
            pngs = split_pngs(out)
            if len(pngs) == 1:
                found[n] = pngs[0]
        return found

    def text(self, pdf, pages, page_count=None):
        wanted = clamp_pages(pages, page_count)
        if not wanted:
            return {}
        found = {}
        for a, b in contiguous_runs(wanted):
            rc, out, err = run(self.argv("pdftotext", "-f", a, "-l", b,
                                         self.path(pdf), "-"))
            _raise_for_stderr(err, os.path.basename(pdf))
            run_pages = list(range(a, b + 1))
            found.update(zip(run_pages, _split_text_pages(out, len(run_pages))))
        return found


# --------------------------------------------------------------- detection

_MUPDF_TOOLS = ["mutool"]
_POPPLER_TOOLS = ["pdftoppm", "pdfinfo", "pdftotext"]

_INSTALL_HELP = {
    "win32": ("PdfPane needs MuPDF or Poppler, and Windows ships neither.\n"
              "  In WSL:  wsl sudo apt install mupdf-tools\n"
              "  Or:      install Poppler for Windows (e.g. the "
              "oschwartz10612 release-24.x build) and add its bin\\ to PATH."),
    "darwin": ("PdfPane needs MuPDF or Poppler.\n"
               "  brew install mupdf-tools\n"
               "  or: brew install poppler"),
}
_INSTALL_HELP_DEFAULT = ("PdfPane needs MuPDF or Poppler.\n"
                         "  Debian/Ubuntu:  sudo apt install mupdf-tools\n"
                         "  Fedora:         sudo dnf install mupdf\n"
                         "  Arch:           sudo pacman -S mupdf-tools\n"
                         "  or the equivalent poppler-utils package.")


def _gather(names, overrides):
    """Find every tool in `names`, or None if any is missing."""
    found = {}
    for name in names:
        spec = find_tool(name, override_path=(overrides or {}).get(name))
        if spec is None:
            return None
        found[name] = spec
    # A backend that is half native and half WSL would translate paths for
    # one tool and not the other; refuse rather than debug that later.
    if len(set(s.mode for s in found.values())) != 1:
        return None
    return found


def detect_backend(preference="auto", overrides=None):
    """Return a ready Backend, or raise RendererError with install advice.

    `preference` is 'auto' | 'mupdf' | 'poppler'. Discovery costs several
    subprocesses (and a login shell on macOS), so callers should run this off
    the UI thread once at plugin_loaded() and cache the result.
    """
    order = {"mupdf": [("mupdf", _MUPDF_TOOLS, MuPdfBackend)],
             "poppler": [("poppler", _POPPLER_TOOLS, PopplerBackend)]}.get(
        preference,
        [("mupdf", _MUPDF_TOOLS, MuPdfBackend),
         ("poppler", _POPPLER_TOOLS, PopplerBackend)])

    for _, names, cls in order:
        tools = _gather(names, overrides)
        if not tools:
            continue
        backend = cls(tools)
        if backend.usable():
            return backend

    help_text = _INSTALL_HELP.get(sys.platform, _INSTALL_HELP_DEFAULT)
    if preference != "auto":
        help_text = ("The %s backend was requested but is not installed.\n\n%s"
                     % (preference, help_text))
    raise RendererError(help_text)
