"""The OCI runtime config (config.json) of the sandbox container."""

import os

from pipeline_migration.api_version import MIGRATION_SCRIPT_ENV
from pipeline_migration.sandbox.constants import HOST_RESOLV_CONF, SCRIPT_DIR, SCRIPT_NAME, WORK_DIR


def build_config(
    rootfs: str, script_dir: str, work_dir: str, resolv_conf: str | None, pipeline_name: str
) -> dict:
    """Build the OCI runtime config (config.json) of the container."""
    no_capabilities: list[str] = []
    return {
        # Every field used here exists in runtime-spec 1.0.0, which every crun release supports
        "ociVersion": "1.0.0",
        "process": {
            # No pseudo-terminal: the output is captured through the inherited stdout pipe
            "terminal": False,
            "user": {"uid": 0, "gid": 0},
            "args": ["bash", f"{SCRIPT_DIR}/{SCRIPT_NAME}", f"{WORK_DIR}/{pipeline_name}"],
            "env": [
                "PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
                "HOME=/root",
                *(f"{name}={value}" for name, value in MIGRATION_SCRIPT_ENV.items()),
            ],
            "cwd": WORK_DIR,
            # Root inside the container has no capabilities at all, and cannot gain any
            "capabilities": {
                capability_set: no_capabilities
                for capability_set in (
                    "bounding",
                    "effective",
                    "inheritable",
                    "permitted",
                    "ambient",
                )
            },
            "noNewPrivileges": True,
        },
        # Read-only, so a migration cannot tamper with the cached rootfs used by later migrations
        "root": {"path": rootfs, "readonly": True},
        # No "hostname": crun would call sethostname(), which seccomp profiles such as the
        # containers/common default deny without CAP_SYS_ADMIN. The uts namespace stays private.
        "mounts": _build_mounts(script_dir, work_dir, resolv_conf),
        "linux": {
            "uidMappings": [{"containerID": 0, "hostID": os.getuid(), "size": 1}],
            "gidMappings": [{"containerID": 0, "hostID": os.getgid(), "size": 1}],
            "namespaces": [
                {"type": "user"},
                {"type": "mount"},
                {"type": "pid"},
                {"type": "ipc"},
                {"type": "uts"},
            ],
        },
    }


def _tmpfs(destination: str, *options: str) -> dict:
    return {
        "destination": destination,
        "type": "tmpfs",
        "source": "tmpfs",
        "options": list(options),
    }


def _bind(destination: str, source: str, *options: str) -> dict:
    return {
        "destination": destination,
        "type": "bind",
        "source": source,
        "options": ["rbind", *options],
    }


def _build_mounts(script_dir: str, work_dir: str, resolv_conf: str | None) -> list[dict]:
    # No /proc: a fresh procfs mount is refused under SELinux container_t and when the parent
    # /proc has masked paths and bind-mounting the parent /proc would expose the environment
    # (RENOVATE_TOKEN) of the Renovate process, which runs as the same UID.
    #
    # Device nodes (/dev/null, /dev/urandom, ...) are not bind-mounted here: crun creates the
    # default OCI devices itself, while binding host device nodes is denied by SELinux when they
    # carry host labels (e.g. null_device_t) and the caller runs as container_t.
    mounts = [
        _tmpfs("/dev", "nosuid", "strictatime", "mode=755", "size=65536k"),
        # POSIX shared memory (shm_open, Python multiprocessing), part of the default OCI mounts
        _tmpfs("/dev/shm", "nosuid", "nodev", "noexec", "mode=1777", "size=65536k"),
        # Private scratch space, as the rootfs is read-only. Not the host /tmp.
        _tmpfs("/tmp", "nosuid", "nodev", "mode=1777"),
        _tmpfs("/root", "nosuid", "nodev", "mode=700"),
        _bind(SCRIPT_DIR, script_dir, "ro"),
        # A directory, not single-file bind mounts, so scripts can rename or recreate files
        _bind(WORK_DIR, work_dir, "rw"),
    ]
    if resolv_conf:
        mounts.append(_bind(HOST_RESOLV_CONF, resolv_conf, "ro"))
    return mounts
