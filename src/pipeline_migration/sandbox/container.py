"""Running a migration script on a pipeline file in a crun container."""

import json
import os
import shutil
import subprocess as sp
import tempfile
import time
import uuid

from pipeline_migration.sandbox import rootfs
from pipeline_migration.sandbox.config import build_config
from pipeline_migration.sandbox.constants import HOST_RESOLV_CONF, SCRIPT_NAME, logger
from pipeline_migration.sandbox.image import get_runner_image
from pipeline_migration.sandbox.result import copy_result_back


def run_migration(
    migration_file: str, pipeline_file: str, timeout: float
) -> sp.CompletedProcess[bytes]:
    """Run a migration script on a pipeline file inside an isolated crun container.

    :raises TimeoutError: the script did not finish within ``timeout`` seconds.
    :raises RuntimeError: the script succeeded but left no usable pipeline file.
    """
    started = time.monotonic()
    rootfs_dir = rootfs.ensure_rootfs(get_runner_image())
    container_id = f"pmt-{uuid.uuid4().hex[:12]}"
    pipeline_name = os.path.basename(pipeline_file)

    with tempfile.TemporaryDirectory(prefix="pmt-sandbox-", ignore_cleanup_errors=True) as tmp:
        bundle_dir, state_dir, script_dir, work_dir = (
            _make_subdir(tmp, name) for name in ("bundle", "state", "script", "work")
        )
        shutil.copyfile(migration_file, os.path.join(script_dir, SCRIPT_NAME))
        work_pipeline = os.path.join(work_dir, pipeline_name)
        shutil.copyfile(pipeline_file, work_pipeline)

        resolv_conf = None
        if os.path.isfile(HOST_RESOLV_CONF):
            # Copied rather than bind-mounted: the host file may carry an SELinux label that a
            # container_t process is not allowed to mount.
            resolv_conf = os.path.join(bundle_dir, "resolv.conf")
            shutil.copyfile(HOST_RESOLV_CONF, resolv_conf)

        config = build_config(rootfs_dir, script_dir, work_dir, resolv_conf, pipeline_name)
        with open(os.path.join(bundle_dir, "config.json"), "w") as f:
            json.dump(config, f)

        result = _run_container(container_id, bundle_dir, state_dir, timeout)
        logger.debug(
            "Container %s finished in %.0fms (rc=%d)",
            container_id,
            (time.monotonic() - started) * 1000,
            result.returncode,
        )
        if result.returncode == 0:
            copy_result_back(work_pipeline, pipeline_file)
        return result


def _run_container(
    container_id: str, bundle_dir: str, state_dir: str, timeout: float
) -> sp.CompletedProcess[bytes]:
    crun = ["crun", "--root", state_dir]
    try:
        return sp.run(
            [*crun, "run", "--bundle", bundle_dir, container_id],
            stderr=sp.STDOUT,
            stdout=sp.PIPE,
            timeout=timeout,
        )
    except sp.TimeoutExpired:
        # sp.run kills crun, but the container keeps running until crun deletes it
        sp.run([*crun, "delete", "--force", container_id], capture_output=True)
        raise TimeoutError(f"Migration script did not finish within {timeout:.0f} seconds")


def _make_subdir(parent: str, name: str) -> str:
    path = os.path.join(parent, name)
    os.mkdir(path)
    return path
