# -*- coding: utf-8 -*-
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this file,
# You can obtain one at http://mozilla.org/MPL/2.0/.

from datetime import datetime, timezone

import responses

from scripts import retrieve_ci_failures


@responses.activate
def test_query_last_push_id_before():
    responses.add(
        responses.GET,
        "https://treeherder.mozilla.org/api/project/autoland/push/",
        match=[
            responses.matchers.query_param_matcher(
                {"push_timestamp__lt": "1798070400", "count": "1"}
            )
        ],
        json={"results": [{"id": 2158064}]},
    )

    assert (
        retrieve_ci_failures.query_last_push_id_before(
            datetime(2026, 12, 24, tzinfo=timezone.utc)
        )
        == 2158064
    )
