"""Every module of core/ imports (hue rev3, UI attack F1).

The suite never imports viewer.py or pdfpane.py itself (`sublime` must
stay out of its process, run.py), so a name one module reaches in another
and that is not there -- `V.AUTO` once -- failed only in the editor and in
the probes. This imports the whole package in a CHILD process, under the
harness's fake Sublime (tools/harness), the way the probes do.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
HARNESS = os.path.join(REPO, "tools", "harness")
MODULES = sorted(name[:-3] for name in os.listdir(os.path.join(REPO, "core"))
                 if name.endswith(".py") and name != "__init__.py")


class TestEveryModuleImports(unittest.TestCase):

    def test_the_package_imports_under_the_fake_sublime(self):
        folder = tempfile.mkdtemp(prefix="pdfpane imports ")
        try:
            os.symlink(REPO, os.path.join(folder, "PdfPane"))
            for name in os.listdir(HARNESS):    # as a probe is run
                if name.endswith(".py"):
                    shutil.copy(os.path.join(HARNESS, name), folder)
            code = ("import sys; sys.path.insert(0, %r)\n" % folder +
                    "".join("import PdfPane.core.%s\n" % m for m in MODULES) +
                    "print('imported', %d)\n" % len(MODULES))
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
            done = subprocess.run([sys.executable, "-c", code], cwd=folder,
                                  capture_output=True, text=True, env=env,
                                  timeout=120)
        finally:
            shutil.rmtree(folder, True)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        self.assertIn("imported %d" % len(MODULES), done.stdout)


if __name__ == "__main__":
    unittest.main()
