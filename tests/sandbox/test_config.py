from pipeline_migration.api_version import MIGRATION_API_VERSION
from pipeline_migration.sandbox.config import build_config
from pipeline_migration.sandbox.constants import SCRIPT_DIR, WORK_DIR


class TestConfig:

    def test_config(self, tmp_path):
        config = build_config("/rootfs", "/script", "/work", None, "pipeline.yaml")
        assert config["ociVersion"] == "1.0.0"
        assert config["root"] == {"path": "/rootfs", "readonly": True}
        assert config["process"]["noNewPrivileges"]
        assert all(caps == [] for caps in config["process"]["capabilities"].values())
        assert [ns["type"] for ns in config["linux"]["namespaces"]] == [
            "user",
            "mount",
            "pid",
            "ipc",
            "uts",
        ]
        binds = {m["destination"]: m for m in config["mounts"] if m["type"] == "bind"}
        assert binds[SCRIPT_DIR]["options"] == ["rbind", "ro"]
        assert binds[WORK_DIR]["options"] == ["rbind", "rw"]
        assert "/etc/resolv.conf" not in binds
        assert "/proc" not in {m["destination"] for m in config["mounts"]}

    def test_environment(self, monkeypatch):
        monkeypatch.setenv("PMT_API_VERSION", "2")
        monkeypatch.setenv("SECRET_TOKEN", "x")
        config = build_config("/rootfs", "/script", "/work", None, "pipeline.yaml")
        env = dict(item.split("=", 1) for item in config["process"]["env"])
        assert env.keys() == {"PATH", "HOME", "PMT_API_VERSION", "PMT_IN_MIGRATION"}
        assert env["PMT_API_VERSION"] == str(MIGRATION_API_VERSION)
        assert env["PMT_IN_MIGRATION"] == "1"

    def test_resolv_conf_mount(self):
        config = build_config("/rootfs", "/script", "/work", "/b/resolv.conf", "p.yaml")
        resolv = [m for m in config["mounts"] if m["destination"] == "/etc/resolv.conf"]
        assert resolv == [
            {
                "destination": "/etc/resolv.conf",
                "type": "bind",
                "source": "/b/resolv.conf",
                "options": ["rbind", "ro"],
            }
        ]
