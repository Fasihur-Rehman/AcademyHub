"""Point every test at a temporary database and a fixed session secret."""

import os
import tempfile

_folder = tempfile.mkdtemp(prefix="academyhub-")
os.environ["ACADEMYHUB_DB"] = os.path.join(_folder, "test.db")
os.environ["ACADEMYHUB_SECRET"] = "test-secret-key"
