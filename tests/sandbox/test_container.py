import os
import subprocess
from pathlib import Path

import pytest

from pipeline_migration import sandbox
from pipeline_migration.sandbox import container
from pipeline_migration.sandbox import result as sandbox_result
from pipeline_migration.sandbox.constants import SCRIPT_DIR, SCRIPT_NAME, WORK_DIR
from tests.sandbox.utils import FakeCrun, Script


class TestRunMigration:

    @pytest.fixture
    def pipeline_file(self, tmp_path) -> Path:
        path = tmp_path / "repo" / "component-pull-request.yaml"
        path.parent.mkdir()
        path.write_text("original")
        return path

    @pytest.fixture
    def run(self, tmp_path, monkeypatch, pipeline_file):
        rootfs = tmp_path / "rootfs"
        rootfs.mkdir()
        monkeypatch.setattr(
            "pipeline_migration.sandbox.rootfs.ensure_rootfs", lambda image: str(rootfs)
        )
        script_file = tmp_path / "migration.sh"
        script_file.write_text("echo migrate")

        def _run(script: Script, crun=None) -> tuple[subprocess.CompletedProcess, FakeCrun]:
            fake_crun = FakeCrun(script)
            monkeypatch.setattr(container.sp, "run", crun or fake_crun)
            result = sandbox.run_migration(str(script_file), str(pipeline_file), timeout=10)
            return result, fake_crun

        return _run

    def test_result_is_copied_back(self, run, pipeline_file, temp_dir):
        inode = pipeline_file.stat().st_ino

        def migrate(path: Path) -> int:
            path.unlink()  # Recreating the file must work
            path.write_text("migrated")
            return 0

        result, crun = run(migrate)
        assert result.returncode == 0
        assert pipeline_file.read_text() == "migrated"
        assert pipeline_file.stat().st_ino == inode
        assert os.listdir(temp_dir) == []  # Temporary directories are removed

    def test_script_and_original_file_name_are_passed(self, run):
        _, crun = run(lambda path: 0)
        assert crun.config["process"]["args"] == [
            "bash",
            f"{SCRIPT_DIR}/{SCRIPT_NAME}",
            f"{WORK_DIR}/component-pull-request.yaml",
        ]
        assert crun.config["process"]["cwd"] == WORK_DIR

    def test_failed_migration_leaves_file_untouched(self, run, pipeline_file):
        def fail(path: Path) -> int:
            path.write_text("half migrated")
            return 1

        result, _ = run(fail)
        assert result.returncode == 1
        assert pipeline_file.read_text() == "original"

    def test_symlink_to_host_file_is_refused(self, run, pipeline_file, tmp_path):
        secret = tmp_path / "secret"
        secret.write_text("RENOVATE_TOKEN=abc")

        def leak(path: Path) -> int:
            path.unlink()
            path.symlink_to(secret)
            return 0

        with pytest.raises(RuntimeError, match="by a symlink"):
            run(leak)
        assert pipeline_file.read_text() == "original"

    @pytest.mark.parametrize("make", [os.mkfifo, os.mkdir], ids=["fifo", "directory"])
    def test_non_regular_file_is_refused(self, run, pipeline_file, make):
        def replace(path: Path) -> int:
            path.unlink()
            make(path)
            return 0

        with pytest.raises(RuntimeError, match="non-regular file"):
            run(replace)
        assert pipeline_file.read_text() == "original"

    def test_removed_file_is_reported(self, run, pipeline_file):
        def remove(path: Path) -> int:
            path.unlink()
            return 0

        with pytest.raises(RuntimeError, match="removed the pipeline file"):
            run(remove)
        assert pipeline_file.read_text() == "original"

    def test_oversized_file_is_refused(self, run, pipeline_file, monkeypatch):
        monkeypatch.setattr(sandbox_result, "_MAX_PIPELINE_SIZE", 10)

        def grow(path: Path) -> int:
            path.write_text("x" * 11)
            return 0

        with pytest.raises(RuntimeError, match="exceeds 10 bytes"):
            run(grow)
        assert pipeline_file.read_text() == "original"

    def test_timeout_deletes_container(self, run, monkeypatch):
        crun_calls: list[list[str]] = []

        def crun(cmd, **kwargs):
            crun_calls.append(cmd)
            if "run" in cmd:
                raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])
            return subprocess.CompletedProcess(cmd, 0, b"", b"")

        with pytest.raises(TimeoutError, match="did not finish within 10 seconds"):
            run(lambda path: 0, crun=crun)
        container_id = crun_calls[0][-1]
        assert crun_calls[1][-3:] == ["delete", "--force", container_id]
