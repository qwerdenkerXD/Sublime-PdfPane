"""A real failure of MuPDF's JS render path, and where it is safe to cause.

render_tinted rasterises through toPixmap, which never counts separations,
so verify.pdf's page 69 draws there. What does fail it is a width no pixmap
can have: slides.pdf page 1 at ABSURD_WIDTH px with no pixel bound asks
malloc for 6.75 TB, and the script prints "E 1 Error: malloc of ... bytes
failed" -- in under 10 ms, WHERE the allocation is refused outright.

That is not everywhere. A kernel that promises any allocation hands the
6.75 TB over and kills whoever then clears it, so this runs only where the
refusal is certain:

  Linux with vm.overcommit_memory 0 (heuristic: an allocation beyond RAM
  plus swap is refused) or 2 (strict accounting);
  Windows with a NATIVE mutool, which commits against RAM plus page file
  and refuses the rest.

macOS overcommits by design, 1 on Linux promises everything, and a setting
that cannot be read is a setting that cannot be trusted: all skipped. So is
a mutool reached through wsl.exe, on any host: the allocation then happens
in the WSL kernel, under whatever overcommit the distro has, which is
neither the host's rule nor one this file can read.

Shared by tests/test_renderer.py and tools/harness/render_fail_probe.py, so
the rule is written once.
"""
import re
import sys

ABSURD_WIDTH = 2000000

# "malloc" and a byte count, in either of MuPDF's wordings:
# "malloc of 6750000000000 bytes failed" (1.23) and
# "malloc (6750000000000 bytes) failed".
MALLOC_REFUSED = re.compile(r"\bmalloc\b\D*\d+ bytes\b")


def refusal_guaranteed(mode):
    """(True, "") where a 6.75 TB malloc is refused, else (False, why).

    `mode` is the mupdf backend's, "native" or "wsl" (Backend.mode).
    """
    if mode == "wsl":
        return False, ("mutool runs through wsl.exe: the allocation is the "
                       "WSL kernel's, under the distro's overcommit")
    if sys.platform == "win32":
        return True, ""
    if not sys.platform.startswith("linux"):
        return False, ("%s may grant a 6.75 TB allocation" % sys.platform)
    try:
        with open("/proc/sys/vm/overcommit_memory") as f:
            mode = f.read().strip()
    except OSError as e:
        return False, "vm.overcommit_memory cannot be read: %s" % e
    if mode in ("0", "2"):
        return True, ""
    return False, "vm.overcommit_memory=%s would grant the 6.75 TB" % mode
