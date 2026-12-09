"""The runner image reference."""

import os

from pipeline_migration import __version__

RUNNER_IMAGE_ENV = "PMT_RUNNER_IMAGE"

_DEFAULT_RUNNER_REPO = "quay.io/konflux-ci/pipeline-migration-tool-runner"


def get_runner_image() -> str:
    """Determine the runner image reference."""
    return os.environ.get(RUNNER_IMAGE_ENV) or f"{_DEFAULT_RUNNER_REPO}:{__version__}"
