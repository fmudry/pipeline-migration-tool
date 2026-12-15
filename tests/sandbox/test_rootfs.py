import os
import shutil
import stat
import subprocess
import tarfile
from collections.abc import Callable
from pathlib import Path

import pytest

from pipeline_migration.sandbox import image
from pipeline_migration.sandbox.cache import image_cache_dir
from pipeline_migration.sandbox.errors import SandboxError
from pipeline_migration.sandbox.rootfs import _is_ready, _rootfs_filter, ensure_rootfs
from tests.sandbox.utils import RUNNER_IMAGE
from tests.utils import (
    TarEntry,
    dir_entry,
    file_entry,
    hardlink_entry,
    symlink_entry,
    write_tarball,
)


class FakeCrane:
    """Stands in for subprocess.run: "exports" an image by writing a filesystem tarball."""

    def __init__(self, returncode: int = 0, stderr: bytes = b"", entries=None):
        self.returncode = returncode
        self.stderr = stderr
        self.entries = entries or [file_entry("usr/bin/yq", b"yq")]
        self.calls: list[list[str]] = []

    def __call__(self, cmd, **kwargs):
        assert cmd[:2] == ["crane", "export"]
        assert kwargs["timeout"] > 0
        self.calls.append(cmd)
        if self.returncode:
            raise subprocess.CalledProcessError(self.returncode, cmd, b"", self.stderr)
        write_tarball(Path(cmd[-1]), self.entries)
        return subprocess.CompletedProcess(cmd, 0, b"", b"")


class TestEnsureRootfs:

    def test_pull_and_extract(self, monkeypatch):
        crane = FakeCrane()
        monkeypatch.setattr(image.sp, "run", crane)
        monkeypatch.setattr(image.platform, "machine", lambda: "x86_64")
        rootfs = Path(ensure_rootfs(RUNNER_IMAGE))

        assert (rootfs / "usr/bin/yq").read_bytes() == b"yq"
        # The exported tarball is removed
        assert sorted(os.listdir(rootfs.parent)) == [".lock", ".ready", "rootfs"]
        cmd = crane.calls[0]
        assert cmd[-2] == RUNNER_IMAGE
        assert cmd[cmd.index("--platform") + 1] == "linux/amd64"

    def test_cached_rootfs_is_reused(self, monkeypatch):
        crane = FakeCrane()
        monkeypatch.setattr(image.sp, "run", crane)
        ensure_rootfs(RUNNER_IMAGE)
        ensure_rootfs(RUNNER_IMAGE)
        assert len(crane.calls) == 1

    def test_deleted_rootfs_is_rebuilt(self, monkeypatch):
        crane = FakeCrane()
        monkeypatch.setattr(image.sp, "run", crane)
        rootfs = Path(ensure_rootfs(RUNNER_IMAGE))
        shutil.rmtree(rootfs)
        ensure_rootfs(RUNNER_IMAGE)
        assert len(crane.calls) == 2
        assert (rootfs / "usr/bin/yq").exists()

    def test_pull_failure_reports_crane_error(self, monkeypatch):
        monkeypatch.setattr(image.sp, "run", FakeCrane(1, b"MANIFEST_UNKNOWN"))
        with pytest.raises(SandboxError, match="Cannot pull runner image .+: MANIFEST_UNKNOWN"):
            ensure_rootfs(RUNNER_IMAGE)
        assert not _is_ready(image_cache_dir(RUNNER_IMAGE))

    def test_pull_timeout(self, monkeypatch):
        def hang(cmd, **kwargs):
            raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

        monkeypatch.setattr(image.sp, "run", hang)
        with pytest.raises(SandboxError, match="did not finish"):
            ensure_rootfs(RUNNER_IMAGE)

    @pytest.mark.parametrize(
        "error",
        [
            FileNotFoundError(2, "No such file or directory", "crane"),
            PermissionError(13, "Permission denied", "crane"),
        ],
    )
    def test_crane_cannot_run(self, monkeypatch, error):
        def fail(cmd, **kwargs):
            raise error

        monkeypatch.setattr(image.sp, "run", fail)
        with pytest.raises(SandboxError, match="Cannot run crane .+: .+'crane'"):
            ensure_rootfs(RUNNER_IMAGE)
        assert not _is_ready(image_cache_dir(RUNNER_IMAGE))

    def test_extraction_failure(self, monkeypatch):
        crane = FakeCrane(entries=[hardlink_entry("bin/x", "../outside")])
        monkeypatch.setattr(image.sp, "run", crane)
        with pytest.raises(SandboxError, match="Cannot extract runner image"):
            ensure_rootfs(RUNNER_IMAGE)
        cache_dir = image_cache_dir(RUNNER_IMAGE)
        assert not _is_ready(cache_dir)
        assert "rootfs.tar" not in os.listdir(cache_dir)


class TestExtraction:
    """The rootfs filter applied to the tarball exported by crane."""

    @pytest.fixture
    def host_dir(self, tmp_path) -> Path:
        path = tmp_path / "host"
        path.mkdir()
        (path / "secret").write_text("RENOVATE_TOKEN=abc")
        return path

    @pytest.fixture
    def extract(self, tmp_path) -> Callable[[list[TarEntry]], Path]:
        def _extract(entries: list[TarEntry]) -> Path:
            tarball = tmp_path / "rootfs.tar"
            rootfs = tmp_path / "rootfs"
            rootfs.mkdir()
            write_tarball(tarball, entries)
            with tarfile.open(tarball) as tar:
                tar.extractall(rootfs, filter=_rootfs_filter)
            return rootfs

        return _extract

    def test_files_directories_and_links(self, extract):
        rootfs = extract(
            [
                # Upper layers come first in crane's output, so a file may precede its directory
                file_entry("usr/bin/bash", b"bash", 0o755),
                dir_entry("usr/bin", 0o555),
                symlink_entry("bin", "usr/bin"),
                symlink_entry("etc/alternatives/python", "/usr/bin/python3.12"),
                hardlink_entry("usr/bin/sh", "/usr/bin/bash"),
            ]
        )
        assert (rootfs / "bin/bash").read_bytes() == b"bash"
        assert os.readlink(rootfs / "etc/alternatives/python") == "/usr/bin/python3.12"
        assert (rootfs / "usr/bin/sh").stat().st_ino == (rootfs / "usr/bin/bash").stat().st_ino
        # Owner access is added so the cache can be removed
        assert stat.S_IMODE((rootfs / "usr/bin").stat().st_mode) == 0o755

    def test_device_nodes_are_skipped(self, extract):
        rootfs = extract(
            [TarEntry("dev/null", tarfile.CHRTYPE), TarEntry("run/fifo", tarfile.FIFOTYPE)]
        )
        assert not (rootfs / "dev/null").exists()
        assert not (rootfs / "run/fifo").exists()

    def test_privileged_mode_bits_are_cleared(self, extract):
        rootfs = extract([file_entry("usr/bin/su", b"su", 0o4777)])
        assert stat.S_IMODE((rootfs / "usr/bin/su").stat().st_mode) == 0o755

    def test_file_through_absolute_symlink_is_refused(self, extract, host_dir):
        with pytest.raises(tarfile.OutsideDestinationError):
            extract([symlink_entry("home", str(host_dir)), file_entry("home/planted")])
        assert os.listdir(host_dir) == ["secret"]

    @pytest.mark.parametrize("link", ["../host/secret", "/../host/secret"])
    def test_escaping_hard_link_is_refused(self, extract, link):
        with pytest.raises(tarfile.LinkOutsideDestinationError):
            extract([hardlink_entry("stolen", link)])

    def test_hard_link_through_symlink_to_host_is_refused(self, extract, host_dir):
        with pytest.raises(tarfile.LinkOutsideDestinationError):
            extract([symlink_entry("x", str(host_dir)), hardlink_entry("stolen", "x/secret")])

    def test_hard_link_through_relative_symlink_is_refused(self, extract, host_dir):
        with pytest.raises(tarfile.LinkOutsideDestinationError):
            extract([symlink_entry("x", "../host"), hardlink_entry("stolen", "x/secret")])
