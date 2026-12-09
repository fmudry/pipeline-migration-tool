from pipeline_migration import __version__, sandbox
from pipeline_migration.sandbox.image import get_runner_image
from tests.sandbox.utils import RUNNER_IMAGE


class TestRunnerImage:

    def test_default_follows_pmt_version(self, monkeypatch):
        monkeypatch.delenv(sandbox.RUNNER_IMAGE_ENV, raising=False)
        assert get_runner_image().endswith(f":{__version__}")

    def test_override(self, monkeypatch):
        monkeypatch.setenv(sandbox.RUNNER_IMAGE_ENV, RUNNER_IMAGE)
        assert get_runner_image() == RUNNER_IMAGE
