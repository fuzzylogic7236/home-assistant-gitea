"""Config flow for the Gitea integration."""
from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_PROTOCOL, CONF_TOKEN
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CONF_PATH,
    CONF_REPOS,
    CONF_REPOSITORIES,
    DEFAULT_PORT,
    DEFAULT_PROTOCOL,
    DOMAIN,
)
from .coordinator import (
    GiteaAuthError,
    GiteaClient,
    GiteaConnectionError,
)

_LOGGER = logging.getLogger(__name__)

PROTOCOLS = ["https", "http"]


def _parse_repositories(raw: Any) -> list[str]:
    """Parse a comma/newline separated string or a list into owner/repo paths."""
    if isinstance(raw, str):
        items = raw.replace("\n", ",").split(",")
    elif isinstance(raw, list):
        items = raw
    else:
        items = []
    repos: list[str] = []
    for item in items:
        item = str(item).strip().strip("/")
        if item:
            repos.append(item)
    return repos


class GiteaConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Gitea."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> GiteaOptionsFlow:
        """Return the options flow handler."""
        return GiteaOptionsFlow(config_entry)

    def __init__(self) -> None:
        """Initialize the flow."""
        self._server_data: dict[str, Any] = {}
        self._repo_options: list[dict[str, str]] = []

    def _client(self, data: dict[str, Any]) -> GiteaClient:
        """Build an API client from flow input."""
        return GiteaClient(
            async_get_clientsession(self.hass),
            data[CONF_PROTOCOL],
            data[CONF_HOST],
            data[CONF_PORT],
            data[CONF_TOKEN],
        )

    @staticmethod
    def _unique_id(data: dict[str, Any]) -> str:
        """Build a unique ID for a server."""
        host = str(data[CONF_HOST]).lower().strip("/")
        return f"{data[CONF_PROTOCOL]}://{host}:{data[CONF_PORT]}"

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the credentials step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            client = self._client(user_input)
            try:
                await client.get_version()
                repos = await client.get_user_repos()
            except GiteaAuthError:
                errors["base"] = "invalid_auth"
            except GiteaConnectionError:
                errors["base"] = "cannot_connect"
            except Exception as err:  # noqa: BLE001
                _LOGGER.exception("Unexpected error validating Gitea: %s", err)
                errors["base"] = "unknown"
            else:
                if not repos:
                    errors["base"] = "no_repositories_found"
                else:
                    self._server_data = {
                        CONF_HOST: user_input[CONF_HOST],
                        CONF_PORT: user_input[CONF_PORT],
                        CONF_PROTOCOL: user_input[CONF_PROTOCOL],
                        CONF_TOKEN: user_input[CONF_TOKEN],
                    }
                    self._repo_options = [
                        {
                            "value": repo["full_name"],
                            "label": repo["full_name"]
                            + (f" - {repo['description']}" if repo.get("description") else ""),
                        }
                        for repo in sorted(
                            repos, key=lambda r: r["full_name"].lower()
                        )
                    ]
                    await self.async_set_unique_id(
                        self._unique_id(user_input)
                    )
                    self._abort_if_unique_id_configured()
                    return await self.async_step_repositories()

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required(CONF_HOST): selector.TextSelector(),
                        vol.Required(CONF_PORT, default=DEFAULT_PORT): vol.Coerce(int),
                        vol.Required(CONF_PROTOCOL, default=DEFAULT_PROTOCOL): vol.In(
                            PROTOCOLS
                        ),
                        vol.Required(CONF_TOKEN): selector.TextSelector(
                            selector.TextSelectorConfig(
                                type=selector.TextSelectorType.PASSWORD
                            )
                        ),
                    }
                ),
                user_input or {},
            ),
            errors=errors,
        )

    async def async_step_repositories(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user pick which accessible repositories to track."""
        errors: dict[str, str] = {}

        if user_input is not None:
            repositories = list(user_input.get(CONF_REPOSITORIES) or [])
            if not repositories:
                errors[CONF_REPOSITORIES] = "no_repositories"
            else:
                return self.async_create_entry(
                    title=str(self._server_data[CONF_HOST]),
                    data={
                        **self._server_data,
                        CONF_REPOSITORIES: repositories,
                    },
                )

        return self.async_show_form(
            step_id="repositories",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required(CONF_REPOSITORIES): selector.SelectSelector(
                            selector.SelectSelectorConfig(
                                options=self._repo_options,
                                multiple=True,
                                mode=selector.SelectSelectorMode.LIST,
                                sort=True,
                            )
                        )
                    }
                ),
                user_input,
            ),
            errors=errors,
            description_placeholders={"host": str(self._server_data[CONF_HOST])},
        )

    async def async_step_import(self, import_data: dict[str, Any]) -> ConfigFlowResult:
        """Import a legacy YAML configuration."""
        repositories = _parse_repositories(
            [repo[CONF_PATH] for repo in import_data.get(CONF_REPOS, [])]
        )
        data = {
            CONF_HOST: import_data[CONF_HOST],
            CONF_PORT: import_data[CONF_PORT],
            CONF_PROTOCOL: import_data[CONF_PROTOCOL],
            CONF_TOKEN: import_data[CONF_TOKEN],
            CONF_REPOSITORIES: repositories,
        }
        await self.async_set_unique_id(self._unique_id(data))
        self._abort_if_unique_id_configured()
        return self.async_create_entry(title=str(data[CONF_HOST]), data=data)

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        """Handle re-authentication when the token is rejected."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask the user for a new token."""
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()

        if user_input is not None:
            data = {**entry.data, CONF_TOKEN: user_input[CONF_TOKEN]}
            client = self._client(data)
            try:
                await client.get_version()
            except GiteaAuthError:
                errors["base"] = "invalid_auth"
            except GiteaConnectionError:
                errors["base"] = "cannot_connect"
            except Exception as err:  # noqa: BLE001
                _LOGGER.exception("Unexpected error during Gitea reauth: %s", err)
                errors["base"] = "unknown"
            else:
                return self.async_update_reload_and_abort(entry, data=data)

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_TOKEN): selector.TextSelector(
                        selector.TextSelectorConfig(
                            type=selector.TextSelectorType.PASSWORD
                        )
                    )
                }
            ),
            errors=errors,
            description_placeholders={"host": str(entry.data[CONF_HOST])},
        )


class GiteaOptionsFlow(OptionsFlow):
    """Let users change the tracked repositories without re-adding the entry."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        """Initialize the options flow."""
        self._config_entry = config_entry
        self._repo_options: list[dict[str, str]] = []

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Re-fetch accessible repositories and show the picker."""
        errors: dict[str, str] = {}
        entry = self._config_entry

        client = GiteaClient(
            async_get_clientsession(self.hass),
            entry.data[CONF_PROTOCOL],
            entry.data[CONF_HOST],
            entry.data[CONF_PORT],
            entry.data[CONF_TOKEN],
        )

        if user_input is not None:
            repositories = list(user_input.get(CONF_REPOSITORIES) or [])
            if not repositories:
                errors[CONF_REPOSITORIES] = "no_repositories"
            else:
                # Update entry data and reload so entities for removed repos
                # are unloaded and new repos get their sensors.
                self.hass.config_entries.async_update_entry(
                    entry, data={**entry.data, CONF_REPOSITORIES: repositories}
                )
                await self.hass.config_entries.async_reload(entry.entry_id)
                return self.async_create_entry(data={})

        try:
            repos = await client.get_user_repos()
        except GiteaAuthError:
            return self.async_abort(reason="invalid_auth")
        except GiteaConnectionError:
            return self.async_abort(reason="cannot_connect")
        except Exception as err:  # noqa: BLE001
            _LOGGER.exception("Unexpected error fetching Gitea repos: %s", err)
            return self.async_abort(reason="unknown")

        if not repos:
            return self.async_abort(reason="no_repositories_found")

        self._repo_options = [
            {
                "value": repo["full_name"],
                "label": repo["full_name"]
                + (f" - {repo['description']}" if repo.get("description") else ""),
            }
            for repo in sorted(repos, key=lambda r: r["full_name"].lower())
        ]

        current: list[str] = entry.data.get(CONF_REPOSITORIES, [])
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_REPOSITORIES, default=current
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=self._repo_options,
                            multiple=True,
                            mode=selector.SelectSelectorMode.LIST,
                            sort=True,
                        )
                    )
                }
            ),
            errors=errors,
            description_placeholders={"host": str(entry.data[CONF_HOST])},
        )
