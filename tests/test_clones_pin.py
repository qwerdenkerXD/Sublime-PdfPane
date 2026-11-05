"""The clone pin (design v4.3.1, section 2.6c): every place in the package
that may assume "a Viewer is one view" is in tests/clone_inventory.txt with a
class, and the shapes a view's own state must not take are gone.

A clone is a full tab: what belongs to a view (its place, its selection, its
status, its history) lives in a Place per view, inside the buffer's one
Viewer. So:

  A  inside Viewer, no `self.view.<viewport_position, set_viewport_position,
     sel, set_status, erase_status>`: a view's place does that;
  B  anywhere, no per-view field or method read on a Viewer but through
     its place (`viewer.place(view)`, `viewer.tab_place`, a `place`);
  C  no `for_view(` outside the T, B and N rows of the inventory: a view
     finds its Viewer by `viewer_of`;
  D  inside Viewer, `self.view` bare only as an inventoried call's argument
     (no alias, no list, no lambda default).

And every hit of the scan is inventoried by (file, function, kind, what), so
a new reader of a view's state fails here, named, until it is classified.
tests/clone_pending.txt lists the shapes still standing while the build
goes on; it is empty at its end.
"""

import os
import unittest

import clone_scan

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

PLACE_APIS = {"viewport_position", "set_viewport_position", "sel",
              "set_status", "erase_status"}


def violations(hits, rows):
    found = set()
    for path, _line, function, kind, what in hits:
        if kind == "viewer.self.view" and what in PLACE_APIS:
            found.add(("A", path, function, what))
        if kind.startswith("field.on") and "place" not in what:
            found.add(("B", path, function, what))
        if kind == "for_view":
            klass = rows.get((path, function, kind, what), ("?",))[0]
            if klass not in ("T", "B", "N"):
                found.add(("C", path, function, what))
        if kind == "viewer.bare.self.view" and not what.startswith("arg of") \
                and not (function == "Viewer.__init__" and what == "Assign"):
            found.add(("D", path, function, what))
    return found


def pending():
    rows = set()
    with open(os.path.join(HERE, "clone_pending.txt"), encoding="utf-8") as f:
        for line in f:
            if line.startswith("#") or not line.strip():
                continue
            rows.add(tuple(line.rstrip("\n").split("\t")))
    return rows


class TestTheCloneInventory(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.hits = clone_scan.scan(ROOT)
        cls.rows = clone_scan.inventory(os.path.join(HERE,
                                                     "clone_inventory.txt"))

    def test_every_hit_is_classified(self):
        """A new reader of a view's state, an id-keyed record, a setting
        by key or a timer is named until the inventory classes it."""
        missing = sorted({(path, function, kind, what)
                          for path, _line, function, kind, what in self.hits
                          if (path, function, kind, what) not in self.rows})
        self.assertEqual(missing, [], "\n".join(
            "%s  %s  %s  %s" % row for row in missing))

    def test_every_class_is_known(self):
        self.assertEqual(
            sorted({row[0] for row in self.rows.values()} - set("PTBRN")), [])

    def test_the_forbidden_shapes_are_the_pending_ones(self):
        """Each commit of the build takes its sites off the pending list; a
        new one of these shapes fails, and so does a pending one fixed and
        left listed."""
        found = violations(self.hits, self.rows)
        listed = pending()
        self.assertEqual(sorted(found - listed), [],
                         "new forbidden shapes")
        self.assertEqual(sorted(listed - found), [],
                         "gone: take them off tests/clone_pending.txt")
