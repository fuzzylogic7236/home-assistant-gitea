"""Sensors for the Gitea integration."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import voluptuous as vol

from homeassistant.components.sensor import (
    PLATFORM_SCHEMA,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import SOURCE_IMPORT, ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_PROTOCOL, CONF_TOKEN
from homeassistant.core import HomeAssistant
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.issue_registry import IssueSeverity, async_create_issue
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_NAME, CONF_PATH, CONF_REPOS, DOMAIN
from .coordinator import GiteaDataUpdateCoordinator

# ---------------------------------------------------------------------------
# Legacy YAML support: the platform schema is still accepted so existing
# configurations keep loading, but the YAML is imported into a config entry
# and a deprecation repair issue is raised. No entities are created from YAML.
# ---------------------------------------------------------------------------

REPO_SCHEMA = vol.Schema(
    {vol.Required(CONF_PATH): cv.string, vol.Optional(CONF_NAME): cv.string}
)

PLATFORM_SCHEMA = PLATFORM_SCHEMA.extend(
    {
        vol.Required(CONF_TOKEN): cv.string,
        vol.Required(CONF_PORT): cv.string,
        vol.Required(CONF_HOST): cv.string,
        vol.Required(CONF_PROTOCOL): cv.string,
        vol.Required(CONF_REPOS): vol.All(cv.ensure_list, [REPO_SCHEMA]),
    }
)


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    """Import legacy YAML configuration into a config entry."""
    async_create_issue(
        hass,
        DOMAIN,
        "yaml_deprecated",
        is_fixable=False,
        severity=IssueSeverity.WARNING,
        translation_key="yaml_deprecated",
    )
    hass.async_create_task(
        hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_IMPORT}, data=config
        )
    )


# ---------------------------------------------------------------------------
# Config entry based sensors
# ---------------------------------------------------------------------------


@dataclass(frozen=True, kw_only=True)
class GiteaSensorEntityDescription(SensorEntityDescription):
    """Describes a Gitea sensor."""

    value_fn: Callable[[dict[str, Any]], Any]
    attributes_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None
    available_fn: Callable[[dict[str, Any]], bool] = lambda data: True


def _repo_attributes(data: dict[str, Any]) -> dict[str, Any]:
    info = data["info"]
    return {
        "description": info.get("description"),
        "owner": (info.get("owner") or {}).get("login"),
        "default_branch": info.get("default_branch"),
        "repository_url": info.get("html_url"),
        "private": info.get("private"),
        "mirror": info.get("mirror"),
        "size_kb": info.get("size"),
        "updated_at": info.get("updated_at"),
    }


def _release_value(data: dict[str, Any]) -> str | None:
    release = data.get("latest_release")
    return release.get("tag_name") if release else None


def _release_attributes(data: dict[str, Any]) -> dict[str, Any]:
    release = data.get("latest_release") or {}
    return {
        "name": release.get("name"),
        "published_at": release.get("published_at"),
        "author": (release.get("author") or {}).get("login"),
        "url": release.get("html_url"),
        "prerelease": release.get("prerelease"),
        "draft": release.get("draft"),
    }


def _commit_value(data: dict[str, Any]) -> str | None:
    commit = data.get("last_commit")
    return (commit.get("sha") or "")[:7] or None if commit else None


def _commit_attributes(data: dict[str, Any]) -> dict[str, Any]:
    commit = data.get("last_commit") or {}
    meta = commit.get("commit") or {}
    author = meta.get("author") or {}
    return {
        "sha": commit.get("sha"),
        "message": (meta.get("message") or "").splitlines()[0]
        if meta.get("message")
        else None,
        "author": author.get("name"),
        "date": author.get("date"),
        "url": commit.get("html_url"),
    }


def _workflow_run_value(data: dict[str, Any]) -> str | None:
    run = data.get("workflow_run")
    if not run:
        return None
    # When the run is finished, the conclusion (success/failure/...) is the
    # interesting state; while running, show the live status instead.
    if run.get("status") in (None, "completed", "success", "failure"):
        return run.get("conclusion") or run.get("status")
    return run.get("status")


def _workflow_run_attributes(data: dict[str, Any]) -> dict[str, Any]:
    run = data.get("workflow_run") or {}
    return {
        "run_number": run.get("run_number"),
        "title": run.get("display_title"),
        "event": run.get("event"),
        "branch": run.get("head_branch"),
        "status": run.get("status"),
        "conclusion": run.get("conclusion"),
        "url": run.get("html_url"),
        "updated_at": run.get("updated_at"),
    }


REPO_SENSORS: tuple[GiteaSensorEntityDescription, ...] = (
    GiteaSensorEntityDescription(
        key="repository",
        translation_key="repository",
        icon="mdi:source-repository",
        value_fn=lambda data: data["info"].get("default_branch"),
        attributes_fn=_repo_attributes,
    ),
    GiteaSensorEntityDescription(
        key="open_issues",
        translation_key="open_issues",
        icon="mdi:alert-circle-outline",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data["info"].get("open_issues_count"),
    ),
    GiteaSensorEntityDescription(
        key="open_pull_requests",
        translation_key="open_pull_requests",
        icon="mdi:source-pull",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.get("open_prs"),
    ),
    GiteaSensorEntityDescription(
        key="stars",
        translation_key="stars",
        icon="mdi:star",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data["info"].get("stars_count"),
    ),
    GiteaSensorEntityDescription(
        key="forks",
        translation_key="forks",
        icon="mdi:source-fork",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data["info"].get("forks_count"),
    ),
    GiteaSensorEntityDescription(
        key="watchers",
        translation_key="watchers",
        icon="mdi:eye",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data["info"].get("watchers_count"),
    ),
    GiteaSensorEntityDescription(
        key="latest_release",
        translation_key="latest_release",
        icon="mdi:tag",
        value_fn=_release_value,
        attributes_fn=_release_attributes,
    ),
    GiteaSensorEntityDescription(
        key="last_commit",
        translation_key="last_commit",
        icon="mdi:source-commit",
        value_fn=_commit_value,
        attributes_fn=_commit_attributes,
    ),
    GiteaSensorEntityDescription(
        key="workflow_run",
        translation_key="workflow_run",
        icon="mdi:run-fast",
        value_fn=_workflow_run_value,
        attributes_fn=_workflow_run_attributes,
        available_fn=lambda data: data.get("workflow_run") is not None,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Gitea sensors from a config entry."""
    coordinator: GiteaDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]

    entities: list[SensorEntity] = [GiteaVersionSensor(coordinator, entry)]
    for repo_path in coordinator.data["repos"]:
        entities.extend(
            GiteaRepoSensor(coordinator, entry, repo_path, description)
            for description in REPO_SENSORS
        )
    async_add_entities(entities)


class GiteaRepoSensor(CoordinatorEntity[GiteaDataUpdateCoordinator], SensorEntity):
    """A sensor exposing one piece of data about a Gitea repository."""

    entity_description: GiteaSensorEntityDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: GiteaDataUpdateCoordinator,
        entry: ConfigEntry,
        repo_path: str,
        description: GiteaSensorEntityDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        self._repo_path = repo_path
        self._attr_unique_id = f"{entry.entry_id}_{repo_path}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry.entry_id}_{repo_path}")},
            name=repo_path,
            manufacturer="Gitea",
            configuration_url=(
                coordinator.data["repos"][repo_path]["info"].get("html_url")
                if coordinator.data
                else None
            ),
            via_device=(DOMAIN, entry.entry_id),
        )

    @property
    def _repo_data(self) -> dict[str, Any]:
        return self.coordinator.data["repos"][self._repo_path]

    @property
    def native_value(self) -> Any:
        """Return the sensor value."""
        return self.entity_description.value_fn(self._repo_data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return additional attributes."""
        if self.entity_description.attributes_fn is None:
            return None
        return self.entity_description.attributes_fn(self._repo_data)

    @property
    def available(self) -> bool:
        """Return whether the sensor is available."""
        return super().available and self.entity_description.available_fn(
            self._repo_data
        )


class GiteaVersionSensor(CoordinatorEntity[GiteaDataUpdateCoordinator], SensorEntity):
    """Sensor exposing the Gitea server version."""

    _attr_has_entity_name = True
    _attr_translation_key = "server_version"
    _attr_icon = "mdi:tea"

    def __init__(
        self, coordinator: GiteaDataUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_version"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=f"Gitea ({entry.data[CONF_HOST]})",
            manufacturer="Gitea",
            configuration_url=coordinator.client.base_url,
        )

    @property
    def native_value(self) -> str:
        """Return the server version."""
        return self.coordinator.data["version"]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return additional attributes."""
        return {"server_url": self.coordinator.client.base_url}
