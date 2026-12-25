from fastapi import Request
from phabricator_client import PhabricatorClient


def get_phabricator_client(request: Request) -> PhabricatorClient:
    """Dependency: the app-scoped Conduit client, closed when the app shuts down."""
    return request.state.phabricator_client
