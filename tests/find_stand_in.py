"""A stand-in for Sublime's find, shared by the tests and the harness.

tests/test_decoys.py makes its landings with it, and
tools/harness/buffer_view.py answers `View.find` with it, so the decoder and
the wiring are held to one emulation rather than two that could drift apart.

UNREAL BY CONSTRUCTION: Python's `re` in place of Sublime's engine. It puts
landings where the probe measured them and says nothing about Sublime's
engine itself, which the probe measured and one editor check after the
wiring step confirms (docs/VERIFY.md).
"""

import re


def search(buffer, pattern, start, literal, ignorecase, whole_word, reverse,
           wrap=True):
    """Sublime's find as the panel runs it, emulated with Python's `re`.

    UNREAL BY CONSTRUCTION. Whole word is "no word character on either
    side", reverse finds the last match ending at or before `start`, wrap
    goes round the buffer once, and empty matches are skipped. That is
    enough to put landings where the probe measured them; it says nothing
    about Sublime's engine itself.
    """
    source = re.escape(pattern) if literal else pattern
    if whole_word:
        source = r"(?<!\w)(?:%s)(?!\w)" % source
    try:
        rx = re.compile(source, re.IGNORECASE if ignorecase else 0)
    except re.error:
        return None
    spans = []
    pos = 0
    while pos <= len(buffer):
        match = rx.search(buffer, pos)
        if match is None:
            break
        if match.end() > match.start():
            spans.append(match.span())
        pos = match.start() + 1
    if reverse:
        before = [span for span in spans if span[1] <= start]
        if before:
            return before[-1]
    else:
        after = [span for span in spans if span[0] >= start]
        if after:
            return after[0]
    return (spans[-1] if reverse else spans[0]) if spans and wrap else None


def view_find(buffer):
    """A stand-in for `View.find` over `buffer`, the `find` decoys.py takes.

    UNREAL BY CONSTRUCTION, as search() is, plus rule 6's quirk: LITERAL
    with WHOLEWORD matches nothing at all.
    """
    def find(pattern, start, call):
        if call.literal and call.whole_word:
            return None
        return search(buffer, pattern, start, call.literal, call.ignorecase,
                      call.whole_word, call.reverse, call.wrap)
    return find
