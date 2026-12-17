# The comment: the necko team

Applies with the general `comment.md`.

## Narrowing questions

At most one, from this table:

| Question                                                                          | When                                                         |
| --------------------------------------------------------------------------------- | ------------------------------------------------------------ |
| Does this happen in a new Firefox profile?                                        | Any failure that could come from a pref or an extension      |
| Does this still happen when `network.http.http3.enable` is set to `false`?        | A load failure or slowness on a site that may use HTTP/3     |
| Does this still happen when DNS over HTTPS is turned off in the Privacy settings? | A load failure or `NS_ERROR_UNKNOWN_HOST` with DoH on        |
| Do you use a proxy, a VPN or security software that inspects HTTPS traffic?       | A connection failure or reset with no proxy in about:support |
| Does the same page load in another browser on the same network?                   | A failure that may be the network, not Firefox               |
| <name>, could you please share a public link that shows the problem?              | The reported URL needs a login or is on an internal network  |

## When to ask for the capture block

For load failures, slow loads, DNS, proxy, cache, authentication and WebSocket bugs, the
networking log is the most useful diagnostic. Make the team's capture block the first
item in "Next steps". The only exception: when the team's `diagnostics.md` makes a pref
reset the primary ask, the pref reset and restart come first, and the capture follows,
introduced by "If the problem continues after the reset:".

Do not ask for the capture for a bug in a URL parser, a spec difference in Fetch or XHR,
or any bug whose steps or test case show the cause without a log.

The block uses the **Networking** preset. For a WebSocket bug, say in one sentence before
the block to choose **WebSockets** in place of it. For an HTTP/3 or QUIC bug, choose
**HTTP/3**. Do not edit step 2 of the capture block.

When the bug happens at startup, `about:logging` starts too late. Do not ask for the
capture block then. Point to the startup section of the in-tree HTTP logging page in
one sentence, and name the `MOZ_LOG` modules it lists.
