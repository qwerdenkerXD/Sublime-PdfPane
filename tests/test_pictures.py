"""Copy > Image's scan, the pure half: core/pictures.py, and the fixtures it
is tested on (tests/fixtures/build-picture-fixtures.py).

The fixtures come first, because every later row stands on them: a case
that drifted from its builder would test a document nobody can rebuild.
"""

import importlib.util
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.path.join(HERE, "fixtures")
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core"))


def load_builder():
    """build-picture-fixtures.py as a module (its name has hyphens): the
    page of each case is read from its PAGE, never written twice."""
    path = os.path.join(FIXTURES, "build-picture-fixtures.py")
    spec = importlib.util.spec_from_file_location("build_picture_fixtures",
                                                  path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BUILDER = load_builder()
PAGE = BUILDER.PAGE
PICTURES = os.path.join(FIXTURES, "pictures.pdf")
SLOW = os.path.join(FIXTURES, "slow.pdf")
DEEPARR = os.path.join(FIXTURES, "deeparr.pdf")
PICTURE_FIXTURES = [PICTURES, SLOW, DEEPARR]


class TestPictureFixtures(unittest.TestCase):
    """Row 1.1: the committed fixtures are what their builder writes, byte
    for byte. A builder edited without a rebuild, or a fixture edited by
    hand, fails here."""

    def test_a_rebuild_writes_the_committed_bytes(self):
        folder = tempfile.mkdtemp(prefix="picture fixtures ")
        try:
            built = BUILDER.build_all(folder)
            self.assertEqual(sorted(built), sorted(
                os.path.basename(p) for p in PICTURE_FIXTURES))
            for path in PICTURE_FIXTURES:
                name = os.path.basename(path)
                with open(os.path.join(folder, name), "rb") as f:
                    rebuilt = f.read()
                with open(path, "rb") as f:
                    committed = f.read()
                self.assertTrue(rebuilt == committed,
                                "%s: the rebuild differs from the committed "
                                "file (%d against %d bytes)"
                                % (name, len(rebuilt), len(committed)))
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def test_every_case_has_its_own_page(self):
        pages = sorted(PAGE.values())
        self.assertEqual(pages, list(range(1, len(pages) + 1)))


if __name__ == "__main__":
    unittest.main()
