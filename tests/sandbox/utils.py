import json
import os
import subprocess
from collections.abc import Callable
from pathlib import Path

from pipeline_migration.sandbox.constants import WORK_DIR

RUNNER_IMAGE = "quay.io/konflux-ci/pipeline-migration-tool-runner:v1.0"

Script = Callable[[Path], int]


class FakeCrun:
    """Stands in for subprocess.run: runs ``script`` on the pipeline file in the work directory."""

    def __init__(self, script: Script):
        self.script = script
        self.config: dict = {}
        self.calls: list[list[str]] = []

    def __call__(self, cmd, **kwargs):
        assert cmd[0] == "crun"
        self.calls.append(cmd)
        if "run" not in cmd:
            return subprocess.CompletedProcess(cmd, 0, b"", b"")
        bundle_dir = cmd[cmd.index("--bundle") + 1]
        with open(os.path.join(bundle_dir, "config.json")) as f:
            self.config = json.load(f)
        work_dir = self.mount_source(WORK_DIR)
        pipeline_name = os.path.basename(self.config["process"]["args"][2])
        returncode = self.script(Path(work_dir) / pipeline_name)
        return subprocess.CompletedProcess(cmd, returncode, b"script output")

    def mount_source(self, destination: str) -> str:
        return next(m["source"] for m in self.config["mounts"] if m["destination"] == destination)
