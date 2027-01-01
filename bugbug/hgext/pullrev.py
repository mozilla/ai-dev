# -*- coding: utf-8 -*-
# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this file,
# You can obtain one at http://mozilla.org/MPL/2.0/.

"""Mercurial extension pulling a changeset of try and its missing ancestors with one getbundle request.

Each request to try takes about 5 seconds on hg.mozilla.org, so `hg pull` takes 40 to 60 seconds.
This sends the getbundle request of `hg pull` and skips its other requests:
- The changeset is given as a full node, so it isn't looked up on the server.
- There is no discovery. The local public changesets are sampled as the common changesets
  instead. The server ignores the ones it doesn't know and sends all the ancestors of the
  changeset that aren't ancestors of the ones it knows, so none is missing, but some local
  changesets can be sent again.
- The bookmarks aren't pulled, and mozext doesn't request the branchmap of try for its remote
  refs, as the worker uses neither.

As with `hg pull`, the bundle also has the most recent public ancestors of the changeset on try,
which make public the local ancestors that try has as public, pulled now or before. This is what
repository.get_stack relies on to find the stack of the push. When the changeset is already
local, only these phases are requested.
"""

from mercurial import bundle2, error, exchange, registrar
from mercurial.node import bin
from mercurial.repo import factory

cmdtable: dict[bytes, tuple] = {}
command = registrar.command(cmdtable)
testedwith = b"7.2"

SAMPLE_TIERS = ((200, 1), (2000, 10), (20000, 100))


def _sample_common(repo):
    """The public changesets sent as common: all of the most recent ones, fewer and fewer older ones.

    The server sends again the local changesets between the base of the pulled changesets and
    the most recent common one it knows, so the recent ones are all sampled.
    """
    cl = repo.changelog
    revs = list(repo.revs(b"public()"))
    if not revs:
        return [repo.nullid]
    sample = set()
    for span, step in SAMPLE_TIERS:
        sample.update(revs[-span::step])
    distance = SAMPLE_TIERS[-1][0]
    while distance < len(revs):
        sample.add(revs[-distance])
        distance *= 2
    return [cl.node(rev) for rev in sorted(sample)]


@command(b"pullrev", [], b"SOURCE NODE")
def pullrev(ui, repo, source, node):
    """Pull NODE, its missing ancestors and their phases from SOURCE without discovery."""
    head = bin(node)
    unfi = repo.unfiltered()
    other = factory.peer(repo, {}, source)
    try:
        if b"heads" not in bundle2.bundle2caps(other).get(b"phases", ()):
            raise error.Abort(b"%s doesn't send the phase heads" % source)
        cg = not unfi.changelog.hasnode(head)
        with repo.wlock(), repo.lock(), repo.transaction(b"pullrev") as tr:
            stream = other.getbundle(
                b"pull",
                heads=[head],
                common=_sample_common(repo) if cg else None,
                bundlecaps=exchange.caps20to10(repo, role=b"client"),
                cg=cg,
                phases=True,
            )
            bundle2.applybundle(
                unfi, stream, tr, source=b"pull", url=other.url(), remote=other
            )
            if not unfi.changelog.hasnode(head):
                raise error.Abort(b"%s didn't send %s" % (source, node))
    finally:
        other.close()
    return 0
