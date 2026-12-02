"""WSL's interop outage, told from a probe's failure (not a probe).

mutool.exe 1.28.5 -- the exe PDFPANE_MUTOOL_WIN names -- runs through WSL
interop, which on some days fails intermittently, `cmd.exe /c ver` with
it: "<3>WSL (1079880 - ) ERROR: UtilAcceptVsock:281: accept4 failed 110" on
stderr, inside one run as well as across runs (flakes finding #3,
2026-12-01), so no check at a run's start covers it.

A probe's 1.28.5 arm whose exception carries that signature did not run:
it prints NOT RUN (interop down) and its RESULT lists it, so a bad-interop
day reads as "not run" -- the gate counts NOT RUN lines -- never as green,
and never as a failure of the code. Any other error of a 1.28.5 arm, and
any error of another arm, stays a FAIL. Shared by savenet_probe and
bands_probe, each with a positive control of that. In bands_probe a
render's failure is the product's, said on the console, not raised: a
1.28.5 page that failed with the signature there is raised as the arm's
error. (count_probe has no 1.28.5 arm.)
"""

#: What WSL writes when interop fails: the tag of its own error lines and
#: the function that failed.
SIGNATURES = ("UtilAcceptVsock", "<3>WSL (")
#: The line one outage left (decisions2 gate, row 1560), for the controls.
SEEN = ("foreign keep.pdf: <3>WSL (1079880 - ) ERROR: UtilAcceptVsock:281: "
        "accept4 failed 110")


def carries(text):
    """True when `text` carries interop's signature."""
    return any(signature in text for signature in SIGNATURES)


def down(error):
    """True when `error`, or an exception it was raised from or during,
    carries interop's signature."""
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        if carries("%s %r" % (error, error)):
            return True
        error = error.__cause__ or error.__context__
    return False
