"""Container sandbox for running migration scripts via crun.

Migration scripts come from task bundles published in registries. They are normally trusted, but a
compromised script must not be able to harm the host running PMT. The sandbox runs each
script inside a rootless OCI container built from the runner image, which is the PMT image itself.

Modules:

- ``image``: the runner image reference.
- ``cache``: the per-user cache directory of the runner rootfs.
"""

from pipeline_migration.sandbox.errors import SandboxError
from pipeline_migration.sandbox.image import RUNNER_IMAGE_ENV

__all__ = [
    "RUNNER_IMAGE_ENV",
    "SandboxError",
]
