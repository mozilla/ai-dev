# -*- coding: utf-8 -*-
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this file,
# You can obtain one at http://mozilla.org/MPL/2.0/.

from bugbug.models import get_model_class


def test_browsername_labels(monkeypatch):
    model = get_model_class("browsername")()
    issues = [
        {"number": 1, "labels": [{"name": "browser-firefox"}]},
        {"number": 2, "labels": [{"name": "browser-chrome"}]},
    ]
    monkeypatch.setattr(model.github, "get_issues", lambda: iter(issues))

    assert model.get_labels() == ({1: 1, 2: 0}, [0, 1])
