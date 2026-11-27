"""Container sandbox for running migration scripts via crun.

Migration scripts come from task bundles published in registries. They are normally trusted, but a
compromised or buggy script must not be able to harm the host running PMT. When the sandbox is
enabled (see ``enabled``), each script runs inside a rootless OCI container built from the runner
image, which is the PMT image itself (bash, pmt, yq, jq, python3). The container sees no host
files and no host environment. The network is shared with the host so scripts can reach OCI
registries.

The container is built only from operations that an unprivileged process is always allowed to do,
even under SELinux container_t, a masked /proc and the containers/common seccomp profile:
user/mount/pid/ipc/uts namespaces, tmpfs mounts and bind mounts of directories PMT creates itself.
Consequently there is no /proc inside the container, by design and in every environment.

Migration script contract inside the sandbox:

- The script is run as ``bash <script> <pipeline file>``. The pipeline file is a copy with the
  original file name in the private, writable work directory /run/migration, which is also the
  working directory. Any way of rewriting the file works (in place, rename, delete and recreate).
- When the script succeeds, the result is copied back to the original pipeline file. When it
  fails, the original file is left untouched. The result must be a regular file.
- Only PATH, HOME and the variables of ``MIGRATION_SCRIPT_ENV`` (PMT_API_VERSION,
  PMT_IN_MIGRATION) are set. There is no /proc, so /dev/stdin and /dev/fd do not work. The bash
  of the runner image implements process substitution ``<(...)`` with named pipes, so it works.

The runner image is flattened into a single filesystem tarball by ``crane export``
(go-containerregistry), which applies the layers and their whiteouts. The tarball is extracted into
a rootfs cached in a per-user directory under /tmp.

Modules:

- ``policy``: whether the sandbox is used (PMT_SANDBOX) and its preparation and check.
- ``container``: running a migration script in a container.
- ``config``: the OCI runtime config of the container.
- ``result``: copying the migrated pipeline file back from the container.
- ``rootfs``: the cached rootfs of the runner image.
- ``image``: the runner image reference and its export with crane.
- ``cache``: the per-user cache directory of the runner rootfs.
"""

from pipeline_migration.sandbox.container import run_migration
from pipeline_migration.sandbox.errors import SandboxError
from pipeline_migration.sandbox.image import RUNNER_IMAGE_ENV
from pipeline_migration.sandbox.policy import SANDBOX_MODE_ENV, enabled, prepare

__all__ = [
    "RUNNER_IMAGE_ENV",
    "SANDBOX_MODE_ENV",
    "SandboxError",
    "enabled",
    "prepare",
    "run_migration",
]
