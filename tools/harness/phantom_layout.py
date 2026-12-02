"""A view laid out by its PHANTOMS: what Sublime's layout_extent() and
text_to_layout() answer for the phantoms really pushed (the drawn window's
CM-11).

The harness's other views answer the Layout's own numbers (laid_out.py:
the extent is `Layout.total_height()`, a row is `offsets[row]`), so no probe
on them can see a spacer of the wrong height, a page left without its
phantom, or a window that does not cover the screen: a fake that reads the
product's own numbers agrees with it by construction ("filters fail
flatteringly"). This one reads the BUFFER: each line is as tall as the
tallest phantom on it, or `line_px` with none -- an inline phantom shorter
than its line costs no height (PLAN round 18, item 13) -- and a phantom's
height is what its html declares, read as minihtml flows it:

  * every `padding-top`, every style `height` and every `margin-bottom` of
    the body's elements, summed -- the header (`padding-top` + `height`,
    or the bare header's `padding-top`), a spacer's `padding-top`, and a
    band row's negative `margin-bottom`;
  * every `<img height="...">` -- the page's picture, and each band's,
    which its row's margin gives back.

So a page reads its gap + its picture (the edge and the bands net 0), an
empty spacer its px, a composite spacer its headers and sheets. Unreal by
construction where Sublime is not measured: an inline line of more than one
phantom takes the tallest (side by side, as the one-point state measured);
no line wraps; nothing is laid out late.

Not a probe: it runs nothing on import.
"""
import bisect
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from buffer_view import BufferView

_PAD = re.compile(r"padding-top:\s*(-?[0-9.]+)px")
_HEIGHT = re.compile(r"(?<![-\w])height:\s*(-?[0-9.]+)px")
_MARGIN = re.compile(r"margin-bottom:\s*(-?[0-9.]+)px")
_IMG = re.compile(r"<img\b[^>]*\bheight=\"([0-9.]+)\"")


_DECLARED = {}


def declared_px(html):
    """The height a phantom's html declares, as minihtml flows it (each
    string read once)."""
    total = _DECLARED.get(html)
    if total is None:
        total = 0.0
        for pattern in (_PAD, _HEIGHT, _MARGIN, _IMG):
            total += sum(float(value) for value in pattern.findall(html))
        if len(_DECLARED) > 100000:
            _DECLARED.clear()
        _DECLARED[html] = total
    return total


class PhantomView(BufferView):
    """A BufferView whose geometry is its phantoms' (see the module).
    `layout_extent` is the sum of its lines, `text_to_layout` a line's
    top; every add, erase and edit is seen (`_seen`), so the sums are
    computed once per change."""

    line_px = 18.0

    def __init__(self, buffer=None):
        BufferView.__init__(self, buffer)
        self._cache = None

    def clone(self):
        clone = PhantomView(self.store)
        clone.line_px = self.line_px
        return clone

    def _stamp(self):
        store = self.store.phantoms
        return (getattr(store, "version", 0), len(self.text), self.line_px,
                len(store.at))

    def _seen(self):
        store = self.store.phantoms
        store.version = getattr(store, "version", 0) + 1

    def add_phantom(self, *args, **kwargs):
        self._seen()
        return BufferView.add_phantom(self, *args, **kwargs)

    def erase_phantom_by_id(self, phantom_id):
        self._seen()
        return BufferView.erase_phantom_by_id(self, phantom_id)

    def erase_phantoms(self, key):
        self._seen()
        return BufferView.erase_phantoms(self, key)

    def _edit(self, *args, **kwargs):
        self._seen()
        return BufferView._edit(self, *args, **kwargs)

    def line_heights(self):
        """Every line's height, from the phantoms up now."""
        starts = self.line_starts()
        heights = [None] * len(starts)
        store = self.store.phantoms
        for phantom_id, point in store.at.items():
            info = store.info.get(phantom_id)
            if info is None:
                continue
            line = bisect.bisect_right(starts, point) - 1
            px = declared_px(info[1])
            if heights[line] is None or px > heights[line]:
                heights[line] = px
        return [self.line_px if h is None else max(h, self.line_px)
                for h in heights]

    def _tops(self):
        stamp = self._stamp()
        if self._cache is None or self._cache[0] != stamp:
            tops = [0.0]
            for height in self.line_heights():
                tops.append(tops[-1] + height)
            self._cache = (stamp, tops)
        return self._cache[1]

    def layout_extent(self):
        return (900.0, self._tops()[-1])

    def text_to_layout(self, point):
        starts = self.line_starts()
        row = max(0, bisect.bisect_right(starts, point) - 1)
        return (0.0, self._tops()[row])

    def set_viewport_position(self, p, animate=True):
        top = max(0.0, self.layout_extent()[1] - self.viewport_extent()[1])
        self.x, self.y = float(p[0]), min(max(0.0, float(p[1])), top)
