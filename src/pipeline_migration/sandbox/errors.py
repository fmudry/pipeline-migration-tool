class SandboxError(Exception):
    """The sandbox is required or detected but cannot be used, e.g. the runner image pull failed.

    This is an infrastructure failure, unrelated to any particular migration script.
    """


class ContainerStartError(SandboxError):
    """A sandbox container cannot be started on this host, e.g. user namespaces are denied."""
