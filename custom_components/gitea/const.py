"""Constants for the Gitea integration."""
from datetime import timedelta

DOMAIN = "gitea"

CONF_REPOSITORIES = "repositories"

DEFAULT_PORT = 3000
DEFAULT_PROTOCOL = "https"

SCAN_INTERVAL = timedelta(seconds=60)

# Legacy YAML keys (kept for import)
CONF_REPOS = "repositories"
CONF_PATH = "path"
CONF_NAME = "name"
