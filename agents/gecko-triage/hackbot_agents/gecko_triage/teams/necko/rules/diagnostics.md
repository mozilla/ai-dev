# Diagnostics: the necko team

Applies with the general `diagnostics.md`, in `workflow.md` steps 2a, 2b and 5. The
in-tree pages have the necko facts, and the system prompt carries them:
`netwerk/docs/submitting_networking_bugs.md` lists what a useful report has,
`netwerk/docs/http/logging.md` the log modules and the startup capture, and the two DNS
pages the DNS-over-HTTPS modes and the TRR skip reasons. This file adds the triage
decisions and a few facts that the pages do not have.

## Prefs

Read the prefs in "Important Modified Preferences" and the networking section of
about:support. A pref can turn off HTTP/2 or HTTP/3, change the DNS resolver, route
traffic through a proxy or turn off the cache. If such a pref can explain the bug, make
the pref reset the primary ask in "Needs info". Ask the reporter to reset those prefs,
close every Firefox window and restart. The restart is not optional. The team's
`comment.md` says where the capture goes.

These values are easy to read wrong:

- `network.trr.mode`: `0` is the default and `5` means the user turned DoH off. `2` is
  TRR first, with a fallback to the native resolver. `3` is TRR only, with no fallback,
  so a TRR failure is a load failure.
- `network.proxy.type`: `5` (system settings) is the default. `0` is no proxy, `1`
  manual, `2` a PAC URL and `4` WPAD.
- `network.proxy.socks_remote_dns` set to `false` with a SOCKS proxy resolves names
  locally. That is a DNS leak, and names that only the proxy knows fail.
- `network.http.http3.enable` set to `false` turns off HTTP/3. A bug that goes away with
  it is an HTTP/3 bug, not a site bug.
- `network.http.http2.enabled` set to `false` turns off HTTP/2. It is rarely changed on
  purpose; ask why.
- `network.dns.disableIPv6` set to `true` hides IPv6 addresses. It can fix a broken IPv6
  network and break an IPv6-only one.
- `network.http.max-connections` and `network.http.max-persistent-connections-per-server`
  set low make loads slow; set high they can trip server limits.
- `browser.cache.disk.enable` set to `false` turns off the disk cache. Reloads and
  back navigation then always use the network.
- `network.negotiate-auth.trusted-uris`, `network.automatic-ntlm-auth.trusted-uris` and
  `network.http.windows-sso.enabled` decide where Firefox sends system credentials. An
  enterprise policy often sets them.

An enterprise policy in about:support can set proxy, DNS-over-HTTPS and authentication
prefs. The reporter cannot reset those. Name the policy in the inventory, and do not ask
for a reset.

## Profiles

Read each profile link with `profile_analyst`, as the general `diagnostics.md` says. The
capture rule for `profile_analyst` is the networking threads of the in-tree logging
page: `Socket Thread`, `DNS Resolver`, `Cache2 I/O`, `StreamTrans` and `TRR Background`,
and network markers for the requests in the bug.

A profile with `MOZ_LOG` markers from `nsHttp`, `nsSocketTransport` or `nsHostResolver`
is a networking log. Read the log lines in it as the next section says. A profile with
no networking thread and no networking log does not count as evidence for "Analyzed".
Record it as present but non-networking, and add "networking log" to what is missing
when the bug type needs it.

## Networking logs

A log inline in a comment, in an attachment or in a profile: find the request in the bug
by its URL, then read its life in order. Look for these signals:

- the final status of the channel, an `NS_ERROR_*` value or a `NS_BINDING_*` value;
- the DNS result for the host, and whether TRR or the native resolver answered;
- the proxy the channel used, from the proxy info lines;
- the HTTP version of the connection, and whether an Alt-Svc moved it to HTTP/3;
- a connection that is reset, timed out or closed before the response;
- an authentication challenge that repeats with no change.

A log that does not have the request in the bug, for example one captured before the
steps, is present but does not show the cause. Ask for a new capture.

A log sent by email to a developer: record it as present and not readable by the agent.
Do not ask the reporter to send it again.

## Not a necko bug

Many network failures are outside Firefox. Before naming a code cause, check for these:

- an error page that names a certificate or TLS error, which belongs to PSM;
- a proxy, VPN or security product in about:support, or in the report, that inspects
  HTTPS traffic;
- a failure that the reporter also sees in another browser on the same network;
- a site that sends a broken response, seen in the log or the developer tools.

When one of them explains the bug, say so in the comment. The necko triager will confirm
and move the bug themselves.

## Required information

"Make Sure the Bug has Clear Steps to Reproduce" and "Additional Questions" in the
in-tree page list the data a necko bug needs: steps, whether a proxy or DoH is used, and
about:support.

**Decision rule.** After step 2b, use the artifact findings, not only the presence of an
item, to decide whether to spawn `bug_investigator`. The investigation needs enough data
to start, not a specific artifact. Any one of these is enough:

- a networking log that has the failing request;
- a profile with networking threads that shows the slow or stuck request;
- a crash id with a necko frame;
- steps that reproduce the problem every time, on a public URL or with a test case;
- a cause that the reporter found, with source citations;
- a spec difference with a test case, for Fetch, XHR, WebSocket or URL parsing.

Slow load and intermittent failure bugs are the exception: they need the networking log
or a profile, because steps alone do not show the cause. When one item is present,
missing items do not block the investigation. Spawn `bug_investigator`, then use its
"Fixable" answer and the Fixability table in `workflow.md` to choose the branch. "The
decision" in `workflow.md` then decides between `analyzed` and `needs_info`.
