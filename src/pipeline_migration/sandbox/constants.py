import logging

logger = logging.getLogger("migrate.sandbox")

# Paths inside the container
HOST_RESOLV_CONF = "/etc/resolv.conf"
WORK_DIR = "/run/migration"
SCRIPT_DIR = "/run/migration-script"
SCRIPT_NAME = "script.sh"
