"""The cached rootfs of the runner image: pulled with crane, extracted without privileges."""

import contextlib
import os
import shutil
import stat
import tarfile
import time

from pipeline_migration.sandbox.cache import image_cache_dir, locked
from pipeline_migration.sandbox.constants import logger
from pipeline_migration.sandbox.errors import SandboxError
from pipeline_migration.sandbox.image import export_image

_READY_MARKER = ".ready"


def ensure_rootfs(image: str) -> str:
    """Return the cached rootfs of the runner image, pulling and unpacking it if needed."""
    cache_dir = image_cache_dir(image)
    rootfs = os.path.join(cache_dir, "rootfs")
    if _is_ready(cache_dir):
        return rootfs

    # Another PMT process may be building the same rootfs
    with locked(os.path.join(cache_dir, ".lock")):
        if not _is_ready(cache_dir):
            _build_rootfs(image, cache_dir)
    return rootfs


def _is_ready(cache_dir: str) -> bool:
    marker = os.path.join(cache_dir, _READY_MARKER)
    return os.path.isfile(marker) and os.path.isdir(os.path.join(cache_dir, "rootfs"))


def _build_rootfs(image: str, cache_dir: str) -> None:
    """Pull and extract the runner image. The caller holds the cache lock."""
    tarball = os.path.join(cache_dir, "rootfs.tar")
    unpack_dir = os.path.join(cache_dir, "rootfs.tmp")
    rootfs = os.path.join(cache_dir, "rootfs")

    # Leftovers of an interrupted build, or a rootfs whose marker or content is missing
    for leftover in (unpack_dir, rootfs):
        shutil.rmtree(leftover, ignore_errors=True)
    for leftover in (tarball, os.path.join(cache_dir, _READY_MARKER)):
        with contextlib.suppress(FileNotFoundError):
            os.unlink(leftover)

    started = time.monotonic()
    logger.info("Pulling runner image %s", image)
    try:
        export_image(image, tarball)
        pulled = time.monotonic()

        logger.info("Extracting runner image")
        os.mkdir(unpack_dir)
        try:
            with tarfile.open(tarball) as tar:
                tar.extractall(unpack_dir, filter=_rootfs_filter)
        except (OSError, tarfile.TarError) as e:
            raise SandboxError(f"Cannot extract runner image {image}: {e}") from e
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tarball)

    # Renamed into place only when complete, so an interrupted extraction is never used as a rootfs
    os.rename(unpack_dir, rootfs)
    open(os.path.join(cache_dir, _READY_MARKER), "w").close()
    logger.info(
        "Runner rootfs ready (pull: %.0fms, extract: %.0fms)",
        (pulled - started) * 1000,
        (time.monotonic() - pulled) * 1000,
    )


def _rootfs_filter(member: tarfile.TarInfo, dest_path: str) -> tarfile.TarInfo | None:
    """Extract the runner image without privileges and never outside the rootfs.

    The "tar" filter refuses entries resolving outside ``dest_path`` (also through symlinks
    extracted before) and clears setuid/setgid/sticky bits. The stricter "data" filter cannot be
    used: it refuses absolute symlinks, which every distribution rootfs has.
    """
    if member.ischr() or member.isblk() or member.isfifo():
        # Creating device nodes needs CAP_MKNOD. crun creates the devices the container needs.
        return None
    if member.islnk():
        # The "tar" filter checks only the member's own path, never link targets. Tarfile links
        # to os.path.join(dest, linkname): an absolute target is a host path, a relative one
        # may escape by ".." or through a symlink extracted before. Rebase the target into the
        # rootfs and refuse it if it resolves outside.
        dest_path = os.path.realpath(dest_path)
        linkname = member.linkname.lstrip("/")
        target = os.path.realpath(os.path.join(dest_path, linkname))
        if os.path.commonpath([target, dest_path]) != dest_path:
            raise tarfile.LinkOutsideDestinationError(member, target)
        member = member.replace(linkname=linkname, deep=False)

    member = tarfile.tar_filter(member, dest_path)
    # Owned by the current user, as if extracted with tar --no-same-owner
    attributes: dict = {"uid": None, "gid": None, "uname": None, "gname": None}
    if member.isdir() and member.mode is not None:
        # Owner access lets cache cleanup remove the directory
        attributes["mode"] = member.mode | stat.S_IRWXU
    return member.replace(**attributes, deep=False)
