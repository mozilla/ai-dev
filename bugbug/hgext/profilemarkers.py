# -*- coding: utf-8 -*-
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this file,
# You can obtain one at http://mozilla.org/MPL/2.0/.

"""Mercurial extension recording the requests to remote repositories and the steps of pulls as profile markers.

The markers are forwarded to the profile of the process which started Mercurial (see
bugbug.profiling), when there is one.
"""

import os
import time

from mercurial import bundle2, exchange, extensions, httppeer

testedwith = b"7.2"

PULL_STEPS = {
    "_pulldiscovery": "discovery",
    "_pullbundle2": "bundle",
    "_pullphase": "phases",
    "_pullobsolete": "obsolescence markers and pushlog",
}


def _forward_marker(name, start, text):
    from mozsystemmonitor.basemonitor import BaseResourceMonitor

    BaseResourceMonitor.forward_marker(
        name, start, time.monotonic(), {"type": "Text", "text": text}
    )


def _wrap(name, text):
    def wrapper(orig, *args, **kwargs):
        start = time.monotonic()
        try:
            return orig(*args, **kwargs)
        finally:
            _forward_marker(name, start, text(*args) if callable(text) else text)

    return wrapper


def uisetup(ui):
    from mozsystemmonitor.basemonitor import FORWARD_ENV

    if FORWARD_ENV not in os.environ:
        return

    extensions.wrapfunction(
        httppeer.httppeer,
        "_callstream",
        _wrap(
            "hg request",
            lambda peer, cmd, *args: f"{cmd.decode()} {peer.url().decode()}",
        ),
    )
    extensions.wrapfunction(
        httppeer,
        "performhandshake",
        _wrap("hg request", lambda ui, url, *args: f"capabilities {url.decode()}"),
    )
    for function, step in PULL_STEPS.items():
        extensions.wrapfunction(exchange, function, _wrap("hg pull", step))
    extensions.wrapfunction(bundle2, "applybundle", _wrap("hg pull", "apply bundle"))
