"""Authorization checks for Bugzilla webhook actors."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from cachetools import TTLCache

if TYPE_CHECKING:
    from bugzilla_client import BugzillaClient


@dataclass(frozen=True)
class BugzillaUser:
    """A Bugzilla user, and whether they may start runs.

    `nick` is only known for authorized users: Bugzilla leaves everyone else out
    of the group lookup.
    """

    login: str
    is_authorized: bool
    nick: str | None = None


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
        self._cache: TTLCache[str, BugzillaUser] = TTLCache(
            maxsize=cache_maxsize,
            ttl=cache_ttl_seconds,
        )

    async def get_user(self, login: str) -> BugzillaUser:
        """Return the user with this login, authorized if they are in the group."""
        login = login.lower()

        user = self._cache.get(login)
        if user is None:
            user = await self._look_up_user(login)
            self._cache[login] = user
        return user

    async def _look_up_user(self, login: str) -> BugzillaUser:
        # Permissive reports an unknown login in ``faults`` instead of failing
        # the request, so it maps to "not authorized", not a 500.
        response = await self._client.users.get(
            names=[login], groups=[self._authorized_group_name], permissive=True
        )
        members = response.data.get("users")
        if not members:
            return BugzillaUser(login=login, is_authorized=False)
        return BugzillaUser(login=login, is_authorized=True, nick=members[0]["nick"])
