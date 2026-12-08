"""Copying the migrated pipeline file back from the work directory of the container."""

import errno
import os
import stat

_MAX_PIPELINE_SIZE = 10 * 1024 * 1024


def copy_result_back(work_pipeline: str, pipeline_file: str) -> None:
    """Copy the migrated pipeline file from the work directory to the original file.

    The work directory is writable by the container, so its content is untrusted: the script could
    have replaced the pipeline file with a symlink to a host file (e.g. /proc/self/environ), whose
    content would otherwise end up in the pipeline file. Only a regular file is accepted, opened
    without following symlinks. A hard link to a host file cannot exist: nothing else on the work
    directory's file system is visible in the container.
    """
    try:
        # O_NONBLOCK: opening a FIFO must not block
        fd = os.open(work_pipeline, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        raise RuntimeError(f"Migration script removed the pipeline file {pipeline_file}")
    except OSError as e:
        if e.errno == errno.ELOOP:
            raise RuntimeError("Migration script replaced the pipeline file by a symlink") from e
        raise RuntimeError(f"Migration script left an unusable pipeline file: {e}") from e

    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise RuntimeError("Migration script replaced the pipeline file by a non-regular file")
        content = _read_up_to(fd, _MAX_PIPELINE_SIZE + 1)
    finally:
        os.close(fd)
    if len(content) > _MAX_PIPELINE_SIZE:
        raise RuntimeError(f"Migrated pipeline file exceeds {_MAX_PIPELINE_SIZE} bytes")

    # Writing into the existing file keeps its inode, ownership and permissions
    with open(pipeline_file, "wb") as f:
        f.write(content)


def _read_up_to(fd: int, limit: int) -> bytes:
    chunks = []
    size = 0
    while size < limit and (chunk := os.read(fd, limit - size)):
        chunks.append(chunk)
        size += len(chunk)
    return b"".join(chunks)
