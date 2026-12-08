import tempfile
from pathlib import Path

import pytest

from pipeline_migration import sandbox
from tests.sandbox.utils import RUNNER_IMAGE


@pytest.fixture(autouse=True)
def temp_dir(tmp_path, monkeypatch) -> Path:
    """Private temporary directory, also used for the runner cache."""
    path = tmp_path / "tmp"
    path.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(path))
    monkeypatch.setenv(sandbox.RUNNER_IMAGE_ENV, RUNNER_IMAGE)
    return path


@pytest.fixture
def tools_installed(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda tool: f"/usr/bin/{tool}")
