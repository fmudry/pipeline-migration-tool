"""Container sandbox for running migration scripts via crun.

Migration scripts come from task bundles published in registries. They are normally trusted, but a
compromised or buggy script must not be able to harm the host running PMT. The sandbox runs each
script inside a rootless OCI container built from the runner image, which is the PMT image itself
(bash, pmt, yq, jq, python3).

The runner image is flattened into a single filesystem tarball by ``crane export``
(go-containerregistry), which applies the layers and their whiteouts. The tarball is extracted into
a rootfs cached in a per-user directory under /tmp.

Modules:

- ``rootfs``: the cached rootfs of the runner image.
- ``image``: the runner image reference and its export with crane.
- ``cache``: the per-user cache directory of the runner rootfs.
"""

from pipeline_migration.sandbox.errors import SandboxError
from pipeline_migration.sandbox.image import RUNNER_IMAGE_ENV

__all__ = [
    "RUNNER_IMAGE_ENV",
    "SandboxError",
]
