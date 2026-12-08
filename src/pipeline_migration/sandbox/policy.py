"""Whether migration scripts run in the sandbox, and the preparation and check of the sandbox."""

import functools
import os
import shutil
import tempfile

from pipeline_migration.sandbox import container, rootfs
from pipeline_migration.sandbox.constants import logger
from pipeline_migration.sandbox.errors import ContainerStartError, SandboxError
from pipeline_migration.sandbox.image import get_runner_image

SANDBOX_MODE_ENV = "PMT_SANDBOX"
_MODE_AUTO = "auto"
_MODE_ON = "on"
_MODE_OFF = "off"

# Starting a no-op container takes well under a second
_CHECK_TIMEOUT_SECONDS = 60


@functools.cache
def enabled() -> bool:
    """Decide whether migration scripts run in the sandbox, and prepare it if so.

    The decision is made once per process. The environment variable PMT_SANDBOX selects the policy:

    - ``auto`` (default): use the sandbox when crun and crane are installed. Otherwise warn and
      run migration scripts directly on the host. For now, the same happens when a sandbox
      container cannot be started (e.g. unprivileged user namespaces denied), until every host
      running PMT allows it.
    - ``on``: require the sandbox.
    - ``off``: never use the sandbox.

    When the sandbox is used, it is prepared and checked by ``prepare``.

    :raises SandboxError: the sandbox is required or crun and crane are installed, but the runner
        image cannot be prepared, or the sandbox is required but does not work.
    """
    mode = os.environ.get(SANDBOX_MODE_ENV, _MODE_AUTO).lower()
    if mode not in (_MODE_AUTO, _MODE_ON, _MODE_OFF):
        raise SandboxError(f"Invalid {SANDBOX_MODE_ENV} value {mode!r}, expected auto, on or off")
    if mode == _MODE_OFF:
        logger.info("Container sandbox disabled by %s=off", SANDBOX_MODE_ENV)
        return False

    if missing_tools := _missing_tools():
        message = _missing_tools_message(missing_tools)
        if mode == _MODE_ON:
            raise SandboxError(message)
        logger.warning("%s. Migration scripts run directly on the host.", message)
        return False

    try:
        prepare()
    except ContainerStartError as e:
        if mode == _MODE_ON:
            raise
        logger.warning("%s. Migration scripts run directly on the host.", e)
        return False
    return True


def prepare() -> None:
    """Prepare the sandbox and check that it works, regardless of PMT_SANDBOX.

    The runner image is pulled and unpacked if needed, then a no-op container is started. A
    container that cannot start (e.g. user namespaces denied by the host) would otherwise make
    every migration script fail with crun's error, as if the scripts were broken.

    :raises SandboxError: crun or crane is missing, the runner image cannot be prepared or a
        container cannot be started.
    """
    if missing_tools := _missing_tools():
        raise SandboxError(_missing_tools_message(missing_tools))
    image = get_runner_image()
    rootfs.ensure_rootfs(image)
    _check_container_starts()
    logger.info("Container sandbox enabled (image: %s)", image)


def _missing_tools() -> list[str]:
    return [tool for tool in ("crun", "crane") if not shutil.which(tool)]


def _missing_tools_message(missing_tools: list[str]) -> str:
    return f"Container sandbox unavailable, {' and '.join(missing_tools)} not found in PATH"


def _check_container_starts() -> None:
    """Run a no-op script in the sandbox, so a broken host setup is reported as such."""
    with tempfile.TemporaryDirectory(prefix="pmt-sandbox-check-") as tmp:
        script = os.path.join(tmp, "check.sh")
        pipeline = os.path.join(tmp, "pipeline.yaml")
        with open(script, "w") as f:
            f.write("exit 0\n")
        with open(pipeline, "w") as f:
            f.write("kind: Pipeline\n")
        try:
            result = container.run_migration(script, pipeline, timeout=_CHECK_TIMEOUT_SECONDS)
        except (OSError, TimeoutError, RuntimeError) as e:
            raise ContainerStartError(f"Cannot start a sandbox container: {e}") from e
    if result.returncode != 0:
        output = result.stdout.decode(errors="replace").strip()
        raise ContainerStartError(
            f"Cannot start a sandbox container, a no-op script exited with code "
            f"{result.returncode}: {output}"
        )
