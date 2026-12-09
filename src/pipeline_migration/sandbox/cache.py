"""The per-user cache directory of the runner rootfs."""

import contextlib
import fcntl
import hashlib
import os
import stat
import tempfile
from collections.abc import Generator

from pipeline_migration.sandbox.errors import SandboxError


def image_cache_dir(image: str) -> str:
    """Return the cache directory of a runner image, creating it if needed.

    Keyed by the image reference, so a new PMT version or a PMT_RUNNER_IMAGE override never
    reuses a rootfs unpacked from a different image.
    """
    key = hashlib.sha256(image.encode()).hexdigest()[:16]
    cache_dir = os.path.join(cache_root(), key)
    os.makedirs(cache_dir, exist_ok=True)
    return cache_dir


def cache_root() -> str:
    """Return the per-user cache root, refusing one another user could have tampered with.

    /tmp is shared, so another user could create the directory first and plant a rootfs that every
    migration would then run in. Everything below a directory only the current user can write is
    safe.
    """
    path = os.path.join(tempfile.gettempdir(), f"pmt-runner-{os.getuid()}")
    with contextlib.suppress(FileExistsError):
        os.mkdir(path, 0o700)

    st = os.lstat(path)
    accessible_by_others = st.st_mode & (stat.S_IRWXG | stat.S_IRWXO)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or accessible_by_others:
        raise SandboxError(
            f"Refusing to use the runner cache {path}: it must be a directory owned by the current "
            "user and not accessible by others"
        )
    return path


@contextlib.contextmanager
def locked(lock_file: str) -> Generator[None, None, None]:
    with open(lock_file, "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield
