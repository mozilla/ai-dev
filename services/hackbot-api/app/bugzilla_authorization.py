"""Authorization checks for Bugzilla webhook actors."""

from typing import TYPE_CHECKING

from cachetools import TTLCache

if TYPE_CHECKING:
    from bugzilla_client import BugzillaClient


class BugzillaAuthorizer:
    """Cache-backed per-user authorization checks against a Bugzilla group."""

    def __init__(
        self,
        client: BugzillaClient,
        authorized_group_name: str,
        *,
        cache_ttl_seconds: int = 300,
        cache_maxsize: int = 4096,
    ) -> None:
        self._client = client
        self._authorized_group_name = authorized_group_name
        self._cache: TTLCache[str, str | None] = TTLCache(
            maxsize=cache_maxsize,
            ttl=cache_ttl_seconds,
        )

    async def is_authorized(self, login: str) -> str | None:
        """Return the nickname of a login in the authorized group, else None."""
        login = login.lower()

        if login not in self._cache:
            self._cache[login] = await self._is_user_in_group(
                login, self._authorized_group_name
            )
        return self._cache[login]

    async def _is_user_in_group(self, login: str, group_name: str) -> str | None:
        """Return the nickname of a Bugzilla account in a group, else None."""
        # Permissive reports an unknown login in ``faults`` instead of failing
        # the request, so it maps to "not authorized", not a 500.
        response = await self._client.users.get(
            names=[login], groups=[group_name], permissive=True
        )
        users = response.data.get("users")
        return users[0]["nick"] if users else None
