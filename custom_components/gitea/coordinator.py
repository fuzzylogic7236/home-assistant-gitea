"""API client and data update coordinator for the Gitea integration."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import CONF_REPOSITORIES, SCAN_INTERVAL

_LOGGER = logging.getLogger(__name__)

REQUEST_TIMEOUT = 15


class GiteaAuthError(Exception):
    """Raised when the token is rejected by the server."""


class GiteaConnectionError(Exception):
    """Raised when the server cannot be reached or returns an error."""


class GiteaClient:
    """Small async wrapper around the Gitea REST API."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        protocol: str,
        host: str,
        port: int | str,
        token: str,
    ) -> None:
        """Initialize the client."""
        self._session = session
        self.base_url = f"{protocol}://{host}:{port}"
        self._api_url = f"{self.base_url}/api/v1"
        self._headers = {
            "Accept": "application/json",
            "Authorization": f"Bearer {token}",
        }

    async def _get(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        allow_404: bool = False,
    ) -> tuple[Any, aiohttp.typedefs.LooseHeaders]:
        """Perform a GET request and return (json, headers)."""
        url = f"{self._api_url}{path}"
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT):
                resp = await self._session.get(
                    url, headers=self._headers, params=params
                )
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise GiteaConnectionError(f"Error communicating with Gitea: {err}") from err

        if resp.status in (401, 403):
            raise GiteaAuthError("Gitea rejected the access token")
        if resp.status == 404 and allow_404:
            return None, resp.headers
        if resp.status != 200:
            raise GiteaConnectionError(
                f"Gitea returned HTTP {resp.status} for {path}"
            )
        try:
            return await resp.json(), resp.headers
        except (aiohttp.ClientError, ValueError) as err:
            raise GiteaConnectionError(
                f"Invalid JSON returned by Gitea for {path}: {err}"
            ) from err

    async def get_version(self) -> str:
        """Return the server version."""
        data, _ = await self._get("/version")
        return data.get("version", "unknown")

    async def get_user_repos(self) -> list[dict[str, Any]]:
        """Return every repository the token can access (owned, org, collab)."""
        repos: list[dict[str, Any]] = []
        page = 1
        while True:
            data, _ = await self._get(
                "/user/repos", params={"limit": 50, "page": page}
            )
            if not isinstance(data, list) or not data:
                break
            repos.extend(data)
            if len(data) < 50:
                break
            page += 1
        return repos

    async def get_repo(self, owner: str, repo: str) -> dict[str, Any]:
        """Return repository information."""
        data, _ = await self._get(f"/repos/{owner}/{repo}")
        return data

    async def get_open_pull_requests_count(self, owner: str, repo: str) -> int:
        """Return the number of open pull requests."""
        data, headers = await self._get(
            f"/repos/{owner}/{repo}/pulls", params={"state": "open", "limit": 1}
        )
        total = headers.get("X-Total-Count")
        if total is not None:
            try:
                return int(total)
            except ValueError:
                pass
        return len(data) if isinstance(data, list) else 0

    async def get_latest_release(
        self, owner: str, repo: str
    ) -> dict[str, Any] | None:
        """Return the latest release, or None when the repo has none."""
        data, _ = await self._get(
            f"/repos/{owner}/{repo}/releases/latest", allow_404=True
        )
        return data

    async def get_last_commit(
        self, owner: str, repo: str, branch: str
    ) -> dict[str, Any] | None:
        """Return the latest commit on the given branch, or None."""
        data, _ = await self._get(
            f"/repos/{owner}/{repo}/commits",
            params={"limit": 1, "sha": branch},
            allow_404=True,
        )
        if isinstance(data, list) and data:
            return data[0]
        return None

    async def get_latest_workflow_run(
        self, owner: str, repo: str
    ) -> dict[str, Any] | None:
        """Return the latest Gitea Actions workflow run.

        Returns None when Actions is disabled/unavailable on the repo (404)
        or when no run exists yet.
        """
        data, _ = await self._get(
            f"/repos/{owner}/{repo}/actions/runs",
            params={"limit": 1},
            allow_404=True,
        )
        if isinstance(data, dict):
            runs = data.get("workflow_runs") or []
            if runs:
                return runs[0]
        return None


class GiteaDataUpdateCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinator polling one Gitea server for all configured repositories."""

    def __init__(
        self, hass: HomeAssistant, client: GiteaClient, entry: ConfigEntry
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"Gitea {client.base_url}",
            update_interval=SCAN_INTERVAL,
        )
        self.client = client
        self.entry = entry

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch data for every configured repository."""
        try:
            version = await self.client.get_version()
            repos: dict[str, dict[str, Any]] = {}
            for repo_path in self.entry.data[CONF_REPOSITORIES]:
                owner, _, name = repo_path.partition("/")
                info = await self.client.get_repo(owner, name)
                open_prs = await self.client.get_open_pull_requests_count(owner, name)
                release = await self.client.get_latest_release(owner, name)
                commit = await self.client.get_last_commit(
                    owner, name, info.get("default_branch", "master")
                )
                workflow_run = await self.client.get_latest_workflow_run(owner, name)
                repos[repo_path] = {
                    "info": info,
                    "open_prs": open_prs,
                    "latest_release": release,
                    "last_commit": commit,
                    "workflow_run": workflow_run,
                    # The Actions endpoint 404s when disabled; None means
                    # either disabled or no run yet, both map to unavailable.
                    "actions_enabled": workflow_run is not None,
                }
        except GiteaAuthError:
            raise
        except GiteaConnectionError as err:
            raise UpdateFailed(str(err)) from err

        return {"version": version, "repos": repos}
