import os
import stat
from pathlib import Path

import pytest

from pipeline_migration.sandbox.cache import cache_root, image_cache_dir
from pipeline_migration.sandbox.errors import SandboxError


class TestCache:

    def test_cache_root_is_private(self, temp_dir):
        root = Path(cache_root())
        assert root.parent == temp_dir
        assert stat.S_IMODE(root.stat().st_mode) == 0o700

    def test_cache_root_accessible_by_others_is_refused(self, temp_dir):
        root = temp_dir / f"pmt-runner-{os.getuid()}"
        root.mkdir(mode=0o777)
        root.chmod(0o777)
        with pytest.raises(SandboxError, match="Refusing to use the runner cache"):
            cache_root()

    def test_cache_root_symlink_is_refused(self, temp_dir, tmp_path):
        (tmp_path / "elsewhere").mkdir(mode=0o700)
        (temp_dir / f"pmt-runner-{os.getuid()}").symlink_to(tmp_path / "elsewhere")
        with pytest.raises(SandboxError, match="Refusing to use the runner cache"):
            cache_root()

    def test_cache_dir_is_keyed_by_image(self):
        assert image_cache_dir("a:v1") != image_cache_dir("a:v2")
