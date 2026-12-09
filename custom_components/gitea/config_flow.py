"""Config flow for the Gitea integration."""
from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_PROTOCOL, CONF_TOKEN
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


def _valid_repo_path(path: str) -> bool:
    """Return True when the path looks like 'owner/repo'."""
    owner, sep, name = path.partition("/")
    return bool(sep) and bool(owner) and bool(name) and "/" not in name


class GiteaConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Gitea."""

    VERSION = 1

    def _client(self, data: dict[str, Any]) -> GiteaClient:
        """Build an API client from flow input."""
        return GiteaClient(
            async_get_clientsession(self.hass),
            data[CONF_PROTOCOL],
            data[CONF_HOST],
            data[CONF_PORT],
            data[CONF_TOKEN],
        )

    async def _validate(
        self, data: dict[str, Any], repositories: list[str]
    ) -> None:
        """Validate credentials and repositories against the server."""
        client = self._client(data)
        await client.get_version()
        for repo_path in repositories:
            owner, _, name = repo_path.partition("/")
            await client.get_repo(owner, name)

    @staticmethod
    def _unique_id(data: dict[str, Any]) -> str:
        """Build a unique ID for a server."""
        host = str(data[CONF_HOST]).lower().strip("/")
        return f"{data[CONF_PROTOCOL]}://{host}:{data[CONF_PORT]}"

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            repositories = _parse_repositories(user_input.get(CONF_REPOSITORIES))
            invalid = [r for r in repositories if not _valid_repo_path(r)]
            if not repositories or invalid:
                errors[CONF_REPOSITORIES] = "invalid_repositories"
            else:
                try:
                    await self._validate(user_input, repositories)
                except GiteaAuthError:
                    errors["base"] = "invalid_auth"
                except GiteaConnectionError:
                    errors["base"] = "cannot_connect"
                except Exception as err:  # noqa: BLE001
                    _LOGGER.exception("Unexpected error validating Gitea: %s", err)
                    errors["base"] = "unknown"
                else:
                    await self.async_set_unique_id(self._unique_id(user_input))
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(
                        title=str(user_input[CONF_HOST]),
                        data={
                            CONF_HOST: user_input[CONF_HOST],
                            CONF_PORT: user_input[CONF_PORT],
                            CONF_PROTOCOL: user_input[CONF_PROTOCOL],
                            CONF_TOKEN: user_input[CONF_TOKEN],
                            CONF_REPOSITORIES: repositories,
                        },
                    )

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
                        vol.Required(CONF_REPOSITORIES): selector.TextSelector(
                            selector.TextSelectorConfig(multiline=True)
                        ),
                    }
                ),
                user_input or {},
            ),
            errors=errors,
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
            try:
                await self._validate(data, data[CONF_REPOSITORIES])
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
