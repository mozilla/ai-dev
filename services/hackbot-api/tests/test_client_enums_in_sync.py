"""The API and the Hackbot client must define the same shared enums.

`app.schemas` and `hackbot_client.models` each declare their own copy of these
enums. These tests fail when one copy gains, loses or renames a member and the
other does not.
"""

import pytest
from app import schemas
from hackbot_client import models


@pytest.mark.parametrize("enum_name", ["RunStatus", "Source", "IdentityProvider"])
def test_enum_matches_client(enum_name):
    api_enum = getattr(schemas, enum_name)
    client_enum = getattr(models, enum_name)

    assert {member.name: member.value for member in api_enum} == {
        member.name: member.value for member in client_enum
    }
