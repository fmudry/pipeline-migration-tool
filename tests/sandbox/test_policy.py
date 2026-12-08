import logging
import subprocess
from pathlib import Path

import pytest

from pipeline_migration import sandbox
from pipeline_migration.sandbox import container, policy
from pipeline_migration.sandbox.constants import WORK_DIR
from pipeline_migration.sandbox.errors import ContainerStartError, SandboxError
from tests.sandbox.utils import RUNNER_IMAGE, FakeCrun

ENSURE_ROOTFS = "pipeline_migration.sandbox.rootfs.ensure_rootfs"


class TestEnabled:

    def test_off(self, monkeypatch):
        monkeypatch.setenv(sandbox.SANDBOX_MODE_ENV, "off")
        assert not sandbox.enabled()

    def test_invalid_mode(self, monkeypatch):
        monkeypatch.setenv(sandbox.SANDBOX_MODE_ENV, "yes")
        with pytest.raises(SandboxError, match="Invalid PMT_SANDBOX"):
            sandbox.enabled()

    def test_auto_warns_when_tools_are_missing(self, monkeypatch, caplog):
        monkeypatch.setenv(sandbox.SANDBOX_MODE_ENV, "auto")
        monkeypatch.setattr("shutil.which", lambda tool: None if tool == "crun" else "/bin/x")
        with caplog.at_level(logging.WARNING):
            assert not sandbox.enabled()
        assert "crun not found in PATH" in caplog.text
        assert "run directly on the host" in caplog.text

    def test_on_requires_tools(self, monkeypatch):
        monkeypatch.setenv(sandbox.SANDBOX_MODE_ENV, "on")
        monkeypatch.setattr("shutil.which", lambda tool: None)
        with pytest.raises(SandboxError, match="crun and crane not found"):
            sandbox.enabled()

    @pytest.mark.parametrize("mode", ["auto", "on"])
    def test_prepares_and_checks_once(self, monkeypatch, tools_installed, mode):
        monkeypatch.setenv(sandbox.SANDBOX_MODE_ENV, mode)
        prepared = []
        monkeypatch.setattr(ENSURE_ROOTFS, prepared.append)
        monkeypatch.setattr(policy, "_check_container_starts", lambda: prepared.append("check"))
        assert sandbox.enabled()
        assert sandbox.enabled()
        assert prepared == [RUNNER_IMAGE, "check"]

    @pytest.fixture
    def container_cannot_start(self, monkeypatch):
        monkeypatch.setattr(ENSURE_ROOTFS, lambda image: None)

        def fail():
            raise ContainerStartError("Cannot start a sandbox container: user namespaces denied")

        monkeypatch.setattr(policy, "_check_container_starts", fail)

    def test_auto_falls_back_when_container_cannot_start(
        self, monkeypatch, tools_installed, container_cannot_start, caplog
    ):
        monkeypatch.setenv(sandbox.SANDBOX_MODE_ENV, "auto")
        with caplog.at_level(logging.WARNING):
            assert not sandbox.enabled()
        assert "user namespaces denied" in caplog.text
        assert "run directly on the host" in caplog.text

    def test_on_requires_container_to_start(
        self, monkeypatch, tools_installed, container_cannot_start
    ):
        monkeypatch.setenv(sandbox.SANDBOX_MODE_ENV, "on")
        with pytest.raises(ContainerStartError, match="user namespaces denied"):
            sandbox.enabled()

    def test_preparation_failure_does_not_fall_back(self, monkeypatch, tools_installed):
        monkeypatch.setenv(sandbox.SANDBOX_MODE_ENV, "auto")

        def fail(image):
            raise SandboxError("pull failed")

        monkeypatch.setattr(ENSURE_ROOTFS, fail)
        with pytest.raises(SandboxError, match="pull failed"):
            sandbox.enabled()


class TestPrepare:
    """prepare() is for callers that always need the sandbox, whatever PMT_SANDBOX is set to."""

    @pytest.fixture
    def rootfs(self, tmp_path, monkeypatch) -> Path:
        path = tmp_path / "rootfs"
        path.mkdir()
        monkeypatch.setattr(ENSURE_ROOTFS, lambda image: str(path))
        return path

    def test_ignores_sandbox_mode(self, monkeypatch, tools_installed, rootfs):
        monkeypatch.setenv(sandbox.SANDBOX_MODE_ENV, "off")
        crun = FakeCrun(lambda path: 0)
        monkeypatch.setattr(container.sp, "run", crun)
        sandbox.prepare()
        # The check runs a no-op script on a throwaway pipeline file
        assert len(crun.calls) == 1
        assert crun.config["process"]["args"][2] == f"{WORK_DIR}/pipeline.yaml"

    def test_requires_tools(self, monkeypatch):
        monkeypatch.setattr("shutil.which", lambda tool: None if tool == "crane" else "/bin/x")
        with pytest.raises(SandboxError, match="crane not found in PATH"):
            sandbox.prepare()

    def test_container_that_cannot_start(self, monkeypatch, tools_installed, rootfs):
        def crun(cmd, **kwargs):
            # crun reports its own failures like a failing container process would
            return subprocess.CompletedProcess(cmd, 1, b"unshare: Operation not permitted", b"")

        monkeypatch.setattr(container.sp, "run", crun)
        with pytest.raises(
            SandboxError, match="no-op script exited with code 1: unshare: Operation not permitted"
        ):
            sandbox.prepare()

    @pytest.mark.parametrize(
        "error",
        [PermissionError(13, "Permission denied"), subprocess.TimeoutExpired("crun", 60)],
        ids=["crun-not-executable", "timeout"],
    )
    def test_container_run_error(self, monkeypatch, tools_installed, rootfs, error):
        def crun(cmd, **kwargs):
            if "run" in cmd:
                raise error
            return subprocess.CompletedProcess(cmd, 0, b"", b"")

        monkeypatch.setattr(container.sp, "run", crun)
        with pytest.raises(SandboxError, match="Cannot start a sandbox container"):
            sandbox.prepare()
