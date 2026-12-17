"""Imported first by every test module: the tests use their own settings file, whatever the user saved
(recent projects, editor)."""
import atexit
import os
import shutil
import tempfile

_dir = tempfile.mkdtemp(prefix="mkbus_test_settings_")
atexit.register(shutil.rmtree, _dir, ignore_errors=True)
os.environ["MKBUS_SETTINGS"] = os.path.join(_dir, "settings.json")
