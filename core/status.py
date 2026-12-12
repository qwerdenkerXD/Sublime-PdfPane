"""PdfPane: Status and PdfPane: Report a bug -- what PdfPane knows now.

Design status-report rev 3.1 (~/.claude-scratch/pdfpane/status-report/
design-rev3.md), his decision 2026-12-11, "Simplify all": Status is a
snapshot of what is known now, in PdfPane's existing lines word for word,
with no second wording and no filling in later; the Report is that snapshot
with Sublime's build, the OS, PdfPane's version, the display lines, the find
log and a slot for the console lines he chooses to paste.

So everything here reads memory: no thread, no timer, no subprocess, no
lookup, no probe, no stat of a PDF, a .tex or a WSL path (tests/test_wiring
W5; tools/harness/report_probe.py P-7). A state not known yet says so, in
the two words for it: `being looked up` while a lookup or probe runs, `not
looked up yet` before one started. The one file read is the version's, once,
at import (_version).

The commands are pdfpane.py's (PdfPaneStatusCommand, PdfPaneReportBugCommand),
since pdfpane imports this module and not the other way round.
"""

import json
import os
import platform
import sys
import time
import zipfile

from . import host as sublime
from . import clipboard
from . import declined
from . import findpdf
from . import findui
from . import keys
from . import printing
from . import renderer as R
from . import viewer as V

#: The bottom panel Status writes (his decision): `output.` + this.
PANEL = "PdfPane Status"
#: The status-bar keys of a PDF tab, PdfPane's every one (Sublime lists no
#: view's keys, so they are written once here; test_wiring W13 holds this
#: list to every set_status and say in core). Sorted, so their order is
#: fixed and claims nothing (design 1.2, M4).
BAR_KEYS = tuple(sorted((V.TOOL_GONE_STATUS, V.OVERWRITTEN, "pdfpane",
                         declined.DISK_STATUS, "pdfpane_err",
                         V.FIND_STATUS_KEY, V.SAVE_STATUS, V.SAVE_AS_KEY,
                         "pdfpane_sync")))
#: And a .tex's (forward search, finding a chapter's PDF). Find All's
#: results tab has its own (matches.TAB_STATUS), which Status does not list.
TEX_BAR_KEYS = (V.FORWARD_STATUS_KEY, findpdf.STATUS_KEY)
#: The two words for "not known yet" (design 1.3, F-A).
LOOKING = "being looked up"
NOT_YET = "not looked up yet"
#: The Report's size line, past this many characters (P9: an issue holds
#: 65,536).
REPORT_SIZE_LINE_AT = 50000
ISSUES = "https://github.com/qwerdenkerXD/sublime-pdfpane/issues/new"
#: The setting that marks a Report tab with the change count of PdfPane's
#: own write: his first edit after it makes the tab a normal one, so a
#: close asks Sublime's Save Changes box only once he typed (design §10,
#: N1, settled by the coordinator).
REPORT_WRITTEN = "pdfpane_report_written"
TEX_SUFFIXES = (".tex", ".ltx", ".latex", ".rnw", ".dtx")


# ------------------------------------------------- moved from selfcheck.py

def _yn(value):
    return "yes" if value else "no"


def print_lines(back=None):
    """What printing will use (docs/PLAN.md, print): pdftocairo, which
    html_print Sublime runs now, and whether PdfPane defined its own.

    The winner is the LAST html_print registered: a package whose
    html_print loads after PdfPane's takes Print from every tab until
    PdfPane reloads (README, R2), and this is where that shows.
    """
    lines = []
    if back is not None:
        cairo = back.tools.get("pdftocairo")
        if cairo is not None:
            found = cairo.version
        elif back.name == "poppler":
            found = "NOT FOUND -- Poppler cannot print without it"
        else:
            found = "not looked for: %s prints by itself" % back.name
        lines.append("pdftocairo        %s" % found)
    winner = printing.winning_html_print()
    lines.append("html_print        %s" % (
        "%s (module %s)" % (winner.__name__, winner.__module__)
        if winner is not None else "none registered"))
    lines.append("PdfPane's Print   %s" % (
        "defined: File > Print in a PDF tab prints its pages"
        if printing.html_print_defined() else
        "not defined (no html_print to hand on to when it loaded): File > "
        "Print prints the page lines, PdfPane: Print prints the pages"))
    return lines


def clipboard_lines():
    """Copy > Image's route and its status (design v4 S9, C14; v4.1 10.13):
    the one the tabs use -- found once, cached, with its reason -- and with
    none, why. Then a look now: a route found since the start is said, as
    the tabs see it only after a restart (review 10's F2). A look that
    raises changes nothing."""
    route, why = V.clipboard_route_status()
    found = None
    if route is None:
        try:
            found = clipboard.route_status()[0]
        except Exception:
            pass
    return [clipboard.status_line(route, why, found)]


def find_ui(windows=None):
    """Which find UI the PDF tabs use, and why (docs/PLAN.md, item 1, step
    7): (a short label for the one-liner, the report's lines).

    Sublime's find panel over a PDF was measured on Windows, build 4200,
    only, so a report from anywhere else most needs to say whether a tab
    fell back to the prompt and on what evidence. All of it is findui's
    own state: the standing reasons (the build, a vim mode), and each tab
    a signal sent to the prompt, with that signal's own evidence.
    `windows` defaults to every window.
    """
    standing = findui.standing_reason()
    if standing is not None:
        return "prompt", ["find UI           PdfPane's find prompt, in every "
                          "PDF tab: %s" % standing]
    lines = ["find UI           Sublime's find panel"]
    fallen = [view for window in (sublime.windows() if windows is None
                                  else windows)
              for view in window.views()
              if V.for_view(view) is not None and findui.fell_back(view)]
    for view in fallen:
        name = os.path.basename(view.settings().get("pdf_pane_path") or "")
        lines.append("  but %s uses PdfPane's find prompt: %s"
                     % (name or "view %d" % view.id(),
                        findui.fallback_reason(view)))
        lines.append("    its evidence: %s" % findui.fallback_evidence(view))
    if fallen:
        return "panel,%d-on-prompt" % len(fallen), lines
    return "panel", lines


# ------------------------------------------------------------------ Tools

def _capitalised(text):
    return text[:1].upper() + text[1:]


def _place_heading(state):
    """"Windows PDFs", "Debian's PDFs" -- V.place_phrase, capitalised."""
    return _capitalised(V.place_phrase(state.key, state.name))


def _backend_lines(back, error, trouble=(), looked_at=None):
    """A place's renderer, as the self-check's environment section said
    this system's (step_env), from the published answer `back` / `error`
    and what discovery said beside it."""
    lines = []
    if back is not None:
        # ToolSpec.version already carries the tool's name ("mutool
        # 1.23.10"), so do not print it twice.
        versions = ", ".join(spec.version
                             for _, spec in sorted(back.tools.items()))
        lines.append("backend           %s (%s)" % (back.name, back.mode))
        lines.append("tools             %s" % versions)
        lines.append("argv prefix       %s"
                     % " ".join(list(back.tools.values())[0].argv))
        lines.append("outline / invert  %s / %s"
                     % (_yn(back.supports_outline),
                        _yn(back.supports_invert)))
        lines.append("cost per page     %.1fx MuPDF" % back.speed_factor)
        # What discovery did not use, and why (R3-9 row 7).
        for entry in trouble:
            lines.append("not used          %s" % R.trouble_lines([entry]))
    else:
        lines.append("backend           NONE FOUND")
        for line in (error or "").splitlines():
            lines.append("  " + line)
    # When discovery looked, and when it looks again (R3-6), only where a
    # setting or a probe that a new look can change is named.
    if R.look_again_said(trouble):
        lines.append("looked for at %s; %s" % (
            time.strftime("%H:%M", time.localtime(looked_at)),
            R.look_again()))
    return lines


def _place_lines(state):
    """One place's renderer lines: its answer, or the words for an answer
    not known yet -- `being looked up` while its lookup runs, a re-lookup
    of an answered place included (its old answer stands until the new one
    publishes), `not looked up yet` before one started (F-A)."""
    with V._discovery_lock:
        started = state.started
        answered = V.answered(state)
        rerun = state.run_gen > state.published_gen
        back, error = state.backend, state.error
        trouble, looked_at = state.trouble, state.looked_at
        share = state.share
    if (started and not answered) or (answered and rerun):
        return ["backend           " + LOOKING], None
    if not answered:
        return ["backend           " + NOT_YET], None
    return _backend_lines(back, error, trouble, looked_at), share


def _synctex_part(state):
    """A place's synctex lines (V.synctex_binary_lines) under a `synctex`
    label: the two short words on its line, anything else beneath it."""
    said = V.synctex_binary_lines(state)
    if said in (["  " + LOOKING], ["  " + NOT_YET]):
        return ["synctex           " + said[0].strip()]
    return ["synctex"] + said


def tools_lines():
    """Every place's tools: this system's first, then each WSL
    distribution made so far, started or not -- one block each, headed by
    its place (design 1.2). On Windows, the network shares' answer under
    this system's block when it differs from the drive PDFs' (r3a1 #2):
    its synctex is this system's."""
    lines = []
    for state in V.all_locations():
        lines.append("  " + _place_heading(state))
        said, share = _place_lines(state)
        lines.extend("    " + line for line in said)
        lines.extend("    " + line for line in _synctex_part(state))
        if share is not None:
            lines.append("  " + _place_heading(state) + " on a network share")
            lines.extend("    " + line for line in _backend_lines(*share))
    return lines


# --------------------------------------------------------------- the tabs

def _tab_values(view):
    """The tab's own status-bar values, every PdfPane key in BAR_KEYS
    order, each non-empty value once (design 1.2, r3a1 #1)."""
    values = []
    for key in BAR_KEYS:
        value = view.get_status(key)
        if value and value not in values:
            values.append(value)
    return values


def _tab_lines(view):
    """A keyed tab's line: its name, then what its bar says -- asleep,
    `sleeps until seen` first (the words of the console line _sleep
    prints); waking, its place's `being looked up` (F-D). Nothing wakes:
    V.asleep_of only."""
    path = view.settings().get("pdf_pane_path") or ""
    name = os.path.basename(path)
    first = []
    asleep = V.asleep_of(view)
    if asleep is not None:
        if V.waking(asleep):
            key, place = R.location(path)
            first = ["%s: %s" % (_capitalised(V.place_phrase(key, place)),
                                 LOOKING)]
        else:
            first = ["sleeps until seen"]
    values = first + [value for value in _tab_values(view)
                      if value not in first]
    if not values:
        return ["  " + name]
    return (["  %-17s %s" % (name, values[0])]
            + ["  %-17s %s" % ("", value) for value in values[1:]])


def tabs_lines(windows):
    """Every keyed tab (`pdf_pane_path` set; a clone carries none), in
    window and tab order; `(none)` with none."""
    lines = []
    for window in windows:
        for view in window.views():
            if view.settings().get("pdf_pane_path"):
                lines.extend(_tab_lines(view))
    return lines or ["  (none)"]


# --------------------------------------------- SyncTeX, for the file in front

def why_not(viewer, settings):
    """Why inverse search is not usable in `viewer`'s tab, as the SyncTeX
    part's `because:` says it: the setting, the backend, the sidecar --
    before the binary, since a PDF with no sidecar is never probed -- then
    the place's synctex by its one decider (design 1.3, F-E)."""
    if not settings.get("synctex", True):
        return "\"synctex\" is false"
    if not viewer.backend.supports_stext:
        clause = V.backend_clause(viewer,
                                  lambda backend: backend.supports_stext)
        return ("the %s backend has no structured text -- inverse search "
                "needs MuPDF%s" % (viewer.backend.name,
                                   "; " + clause if clause else ""))
    if viewer.sync_sidecar is None:
        return "there is no .synctex.gz beside the PDF"
    kind, _spec, _failure, refusal = V.synctex_cache_state(viewer.path)
    if kind == "refused":
        return "%s (see Tools above)" % R.tool_trouble([refusal])
    if kind == "absent":
        return "the synctex binary was not found"
    if kind == "probing":
        return "synctex " + LOOKING
    if kind == "failed":
        return "the synctex probe failed (see Tools above)"
    if kind == "unasked":
        return "synctex " + NOT_YET
    return "unknown -- please report this line"


def _viewer_lines(view, viewer, settings):
    """A loaded PDF tab's block: the document, the tab, the census of the
    pages on screen and whether inverse search is usable here."""
    lines = ["This tab is a PdfPane view of",
             "  %s" % viewer.path,
             "  pages          %s" % viewer.n_pages(),
             "  index          %s" % viewer.index_state,
             "  line boxes     %d page(s), %d span(s)"
             % (len(viewer.line_boxes),
                sum(len(b) // 4 for b in viewer.line_boxes.values())),
             # The tab itself, because every hotspot measurement so far was
             # made in a scratch view and the differences live here.
             "  file_name()    %s" % (view.file_name() or "None"),
             "  read only      %s   scratch %s"
             % (view.is_read_only(), view.is_scratch()),
             "  phantoms       %d in the set"
             % len(viewer.page_record() or ())]
    for phantom in (viewer.page_record() or ())[:1]:
        lines.append("  on_navigate    %r" % (phantom.on_navigate,))
    # Usable only when its place's synctex is known to be there: never
    # "ready" under a NOT FOUND, FAILED or refusal line (the rig's
    # tool-trouble run, 9a).
    usable = viewer.sync_usable() and \
        V.synctex_cache_state(viewer.path)[0] == "present"
    lines.append("  usable here    %s" % usable)
    # What is actually in the phantoms on screen, rather than what the code
    # thinks it would build. The two came apart once already: a page
    # memoised before the index arrived kept a target-free phantom, and
    # every click on it did nothing.
    first, last = viewer.tab_place.visible
    for page in range(first, last + 1):
        html = viewer._html.get(page)
        if html is None:
            continue
        # The spans are what a press is RESOLVED against, not what is
        # drawn: the page draws anchors only for the document's own links
        # and the focus strip. A page with many spans and two anchors is
        # healthy.
        spans = len(viewer.line_boxes.get(page, ())) // 4
        links = viewer.links_by_page.get(page) or []
        box = viewer.layout.boxes[page]
        area = sum(abs((b[2] - b[0]) * (b[3] - b[1]))
                   for b in (link.box for link in links))
        page_area = box.w_pt * box.h_pt or 1.0
        lines.append("  page %-4d      %d anchor(s) on screen, %d span(s) "
                     "known, %d link(s) covering %.1f%% of the page%s"
                     % (page + 1, html.count('<a href="%s"' % V.CLICK_HREF),
                        spans, len(links), 100.0 * area / page_area,
                        viewer.sheet_note(page)))
    if not usable:
        lines.append("    because: %s" % why_not(viewer, settings))
    elif viewer.index_state == "complete" and viewer.line_boxes:
        lines += ["",
                  "  Inverse search is ready: RIGHT-CLICK a line of",
                  "  text and choose \"Open the source of this line\".",
                  "  It resolves to the nearest line of text, so blank",
                  "  paper, margins and figures do nothing.",
                  "  (Example.sublime-mousemap has %s for"
                  % keys.name(keys.SOURCE_CLICK),
                  "  the same thing in one step.)"]
    elif viewer.index_state in ("building", "absent", "failed"):
        # It answers per page, on the pages with line boxes, which is what
        # N counts: after a Save As (C-11) all of them, after a failed
        # reload none, while building the chunks read (A10).
        lines.append("    the text index is %s -- inverse search answers on "
                     "%d of %d pages now" % (viewer.index_state,
                                             len(viewer.line_boxes),
                                             viewer.n_pages()))
    return lines


def _tex_lines(view, path):
    """A .tex's block: its magic lines, pdf_pane_pdf, and its own bar
    values (forward search, finding its PDF) while they stand (M7)."""
    lines = ["This tab is a LaTeX source file", "  %s" % path]
    head = view.substr(sublime.Region(0, min(view.size(), 4096)))
    root, out_dir = V.synctex.resolve_magic(path, head)
    lines.append("  %%!TEX root              %s" % (root or "(none declared)"))
    lines.append("  %%!TEX output_directory  %s" % (out_dir or "(none)"))
    override = view.settings().get("pdf_pane_pdf")
    anchor = findpdf.anchor_of(view, override)
    lines.append("  pdf_pane_pdf            %s%s" % (
        override or "(unset)",
        "   (taken from the project file's folder, %s)" % anchor
        if anchor else ""))
    for key in TEX_BAR_KEYS:
        value = view.get_status(key)
        if value:
            lines.append("  %-24s%s" % (key, value))
    return lines


def synctex_lines(view):
    """The SyncTeX part for `view` (the tab in front, a clone's tab): the
    settings, then the PDF tab's block, the .tex's, or why there is
    nothing to check. A keyed tab with no loaded Viewer -- kept, asleep,
    waking or not laid out yet -- gets its tab line only."""
    settings = V.settings()
    lines = ["Settings"]
    keys = ("synctex", "synctex_path")
    if sys.platform == "win32":
        keys += ("wsl_synctex_paths",)
    for key in keys:
        lines.append("  %-18s %r" % (key, settings.get(key)))
    if view is not None and view.settings().get("pdf_pane_path"):
        viewer = V.for_view(view)
        if viewer is None or V.sleeping(viewer) or viewer.layout is None:
            return lines + _tab_lines(view)
        return lines + _viewer_lines(view, viewer, settings)
    path = (view.file_name() or "") if view is not None else ""
    if path.lower().endswith(TEX_SUFFIXES):
        return lines + _tex_lines(view, path)
    return lines + ["This tab is neither a PDF nor a .tex, so there is "
                    "nothing to check. Open one and run this again."]


# --------------------------------------------------------------- Status

def subject_of(window):
    """The file Status is about: the view in front of `window` (V.front_view,
    the one notion of "in front"), a clone's tab for a clone; None when no
    view is in front (an image sheet)."""
    view = V.front_view(window)
    return V.tab_of(view) if view is not None else None


def status_lines(window, subject, header=True):
    """The whole of Status, its parts in order; the dated header only in
    the panel (the Report has its own Written line)."""
    lines = []
    if header:
        lines += ["PdfPane status, %s -- \"PdfPane: Report a bug\" puts it in "
                  "a tab, with what an issue needs." % time.strftime(
                      "%H:%M:%S"), ""]
    windows = sublime.windows()
    lines.append("Tools")
    lines.extend(tools_lines())
    lines.extend(print_lines(V.all_locations()[0].backend))
    lines.extend(clipboard_lines())
    lines.extend(find_ui(windows)[1])
    lines += ["", "Open PDF tabs"]
    lines.extend(tabs_lines(windows))
    lines += ["", "SyncTeX"]
    lines.extend(synctex_lines(subject))
    return lines


# ------------------------------------------------------- Report a bug

def _sublime_line():
    channel = getattr(sublime, "channel", None)
    return "%s %s, %s %s, plugin host Python %s" % (
        sublime.version(), channel() if channel is not None
        else "unknown channel", sublime.platform(), sublime.arch(),
        sys.version.split()[0])


#: Where Windows keeps its build (the registry's own record of it).
_VERSION_KEY = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"


def _windows_build():
    """(build, update) of the running Windows: the registry's CurrentBuild
    and UBR under HKLM's `_VERSION_KEY`, one winreg read -- no COM query,
    no subprocess (platform.version() makes one of those). The dev rig's
    machine, 2026-12-11: CurrentBuild 26300 and UBR 10251, as `cmd ver`'s
    10.0.26300.10251, where getwindowsversion's platform_version (kernel32's
    file version on an enablement-package build) says 26100 and its `.build`
    9200. On any error those two, in that order, with no update."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _VERSION_KEY) as key:
            build = int(winreg.QueryValueEx(key, "CurrentBuild")[0])
            try:
                update = int(winreg.QueryValueEx(key, "UBR")[0])
            except Exception:
                update = None
        return build, update
    except Exception:
        info = sys.getwindowsversion()
        version = getattr(info, "platform_version", None)
        return (version[2] if version else info.build), None


def _os_line():
    """The OS by its build (r3a1 #7; P12 measured): Windows 11 from build
    22000 on."""
    name = sublime.platform()
    if name == "windows":
        build, update = _windows_build()
        return "Windows %s (build %d%s)" % (
            "11" if build >= 22000 else "10", build,
            ".%d" % update if update is not None else "")
    if name == "osx":
        return "macOS %s" % platform.mac_ver()[0]
    uname = os.uname()
    return "%s %s" % (uname.sysname, uname.release)


def display_lines(window, subject):
    """What the pages are drawn at, from the existing display writers
    (design §2, C3): the display scale and ui_scale; for a loaded PDF tab
    in front, the scale and width its rasters are drawn at; the viewport,
    em and line height of the view (step_env's lines)."""
    view = subject if subject is not None else window.active_view()
    scale = V.read_scale(view) if view is not None else None
    lines = ["display scale  %s for this window (Preferences' ui_scale %s)"
             % (scale if scale is not None else "not readable now",
                V.ui_scale())]
    viewer = V.for_view(subject) if subject is not None else None
    if viewer is not None and not V.sleeping(viewer) \
            and viewer.layout is not None:
        lines.append("tab in front   drawn at scale %s, %d layout units wide "
                     "(%d device px)" % (viewer.scale, viewer.width,
                                         viewer.render_width))
    if view is not None:
        width, height = view.viewport_extent()
        lines.append("viewport_extent   %.1f x %.1f layout units"
                     % (width, height))
        lines.append("em_width          %.3f" % view.em_width())
        lines.append("line_height       %.3f" % view.line_height())
    return lines


def _fenced(lines):
    return ["````text"] + list(lines) + ["````"]


def report_text(window, subject):
    """The Report's Markdown (design §2), with the offset of the slot under
    "What happened" where the cursor goes."""
    head = ["## PdfPane bug report", ""]
    notice = [
        "<!-- Read this before you paste it. It carries the names of your "
        "open PDFs;",
        "your user name inside file paths; the full path of every file you "
        "switched to",
        "lately (the Find log's trace); the search you have up in each PDF "
        "(its tab line);",
        "and the section titles of your open PDFs (in their tab lines). "
        "Delete what you",
        "would rather not share.",
        "New issue: %s -->" % ISSUES, "",
        "**What happened** (what you did, what you expected, what you saw):",
        ""]
    slot = [""]
    rest = ["", "### Environment"]
    rest += _fenced(["Written        %s" % time.strftime("%Y-%m-%d %H:%M:%S"),
                     "Sublime Text   %s" % _sublime_line(),
                     "OS             %s" % _os_line(),
                     "PdfPane        %s" % LOADED]
                    + display_lines(window, subject))
    rest += ["", "### Status"]
    rest += _fenced(status_lines(window, subject, header=False))
    rest += ["", "### Find log"]
    rest += _fenced(findui.diagnostics(window).splitlines())
    rest += ["", "### Console",
             "Paste the console here (View › Show Console), the lines "
             "from when it happened. Check what you",
             "paste: the console holds every package's lines, and PdfPane's "
             "can quote your note texts."]
    rest += _fenced([""])
    body = notice + slot + rest
    base = len("\n".join(head + body) + "\n")
    if base > REPORT_SIZE_LINE_AT:
        line = ("This report is %d characters before your additions; a "
                "GitHub issue holds at most 65,536 -- shorten it before you "
                "paste it.")
        # The count includes its own line: settled in a step or two, as
        # only its digits can move it.
        size = base
        while base + len(line % size) + 2 != size:
            size = base + len(line % size) + 2
        head += [line % size, ""]
    before = "\n".join(head + notice) + "\n"
    return "\n".join(head + body) + "\n", len(before)


# ---------------------------------------------------------- the version

def _version():
    """The version line's start, read once, at import, so it names the
    code that runs (core/ does not reload on an upgrade, rig M1): Package
    Control's metadata (a folder, or a .sublime-package zip), else the git
    HEAD (its names kept as bytes for the lookup, decoded only to be
    shown), else `unknown`; then when it loaded and the root it read."""
    root = os.path.dirname(os.path.dirname(__file__))

    def metadata():
        name = "package-metadata.json"
        try:
            if root.endswith(".sublime-package"):
                with zipfile.ZipFile(root) as packed:
                    data = packed.read(name)
            else:
                with open(os.path.join(root, name), "rb") as f:
                    data = f.read()
        except (KeyError, FileNotFoundError, NotADirectoryError):
            return None
        version = json.loads(data.decode("utf-8", errors="replace")) \
            .get("version")
        return "%s (Package Control)" % version if version else None

    def shown(name):
        return name.decode("ascii", "replace").replace("�", "?")

    def hex_of(text):
        text = text.strip()
        return text if len(text) >= 7 and all(
            c in b"0123456789abcdef" for c in text) else None

    def git():
        dot_git = os.path.join(os.fsencode(root), b".git")
        if not os.path.isdir(dot_git):
            return None
        with open(os.path.join(dot_git, b"HEAD"), "rb") as f:
            head = f.read().strip()
        if not head.startswith(b"ref: "):
            commit = hex_of(head)
            return "git %s" % shown(commit[:7]) if commit else None
        ref = head[len(b"ref: "):].strip()
        branch = ref[len(b"refs/heads/"):] \
            if ref.startswith(b"refs/heads/") else ref
        commit = None
        try:
            with open(os.path.join(dot_git, *ref.split(b"/")), "rb") as f:
                commit = hex_of(f.read())
        except OSError:
            try:
                with open(os.path.join(dot_git, b"packed-refs"), "rb") as f:
                    for line in f.read().splitlines():
                        parts = line.split(b" ", 1)
                        if len(parts) == 2 and parts[1].strip() == ref:
                            commit = hex_of(parts[0])
                            break
            except OSError:
                return None
        if commit is None:
            return None
        return "git %s (%s)" % (shown(commit[:7]), shown(branch))

    try:
        said = metadata() or git() or "unknown"
    except Exception:
        said = "unknown"
    return "%s, loaded at %s -- %s" % (said, time.strftime("%H:%M:%S"), root)


#: The version line, read at import (design §2).
LOADED = _version()
