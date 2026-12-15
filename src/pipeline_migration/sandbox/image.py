"""The runner image reference and the export of its filesystem with crane."""

import os
import platform
import subprocess as sp

from pipeline_migration import __version__
from pipeline_migration.sandbox.errors import SandboxError

RUNNER_IMAGE_ENV = "PMT_RUNNER_IMAGE"

_DEFAULT_RUNNER_REPO = "quay.io/konflux-ci/pipeline-migration-tool-runner"
_PULL_TIMEOUT_SECONDS = 600
# platform.machine() values that differ from the OCI architecture names
_OCI_ARCHITECTURES = {"x86_64": "amd64", "aarch64": "arm64"}


def get_runner_image() -> str:
    """Determine the runner image reference."""
    return os.environ.get(RUNNER_IMAGE_ENV) or f"{_DEFAULT_RUNNER_REPO}:{__version__}"


def export_image(image: str, tarball: str) -> None:
    """Write the flattened filesystem of the runner image to ``tarball`` with crane."""
    machine = platform.machine()
    cmd = [
        "crane",
        "export",
        "--platform",
        f"linux/{_OCI_ARCHITECTURES.get(machine, machine)}",
        image,
        tarball,
    ]
    try:
        sp.run(cmd, check=True, capture_output=True, timeout=_PULL_TIMEOUT_SECONDS)
    except sp.CalledProcessError as e:
        stderr = e.stderr.decode(errors="replace").strip()
        raise SandboxError(f"Cannot pull runner image {image}: {stderr}") from e
    except sp.TimeoutExpired as e:
        raise SandboxError(
            f"Pulling runner image {image} did not finish within {_PULL_TIMEOUT_SECONDS} seconds"
        ) from e
    except OSError as e:
        # crane is missing or cannot be executed
        raise SandboxError(f"Cannot run crane to pull runner image {image}: {e}") from e
