# Meta bugs: the necko team

Applies in `workflow.md` step 4b. The table is a reference. A `search_bugs` for `[meta]`
in the team's components, with `include_fields=id,summary,keywords`, lists the live set
when something here looks stale.

| Alias         | Bug     | Area                                       |
| ------------- | ------- | ------------------------------------------ |
| `doh`         | 1649372 | DNS-over-HTTPS (TRR)                       |
|               | 1682799 | DNS                                        |
|               | 1634793 | HTTPS records (HTTPSSVC)                   |
| `quic`        | 1158011 | QUIC and HTTP/3                            |
|               | 2060483 | HTTP/3 black holes and dead connections    |
|               | 1711687 | HTTP/2 bugs                                |
|               | 1709343 | Upload speed                               |
|               | 1716548 | Necko performance                          |
|               | 1865370 | Request prioritization and ordering        |
|               | 1953459 | Happy Eyeballs                             |
|               | 136898  | IPv6                                       |
|               | 1756181 | HTTP cache                                 |
|               | 1713800 | HTTP/2 proxy                               |
|               | 1882276 | Proxy DNS leaks                            |
|               | 1671883 | Proxy auto-config (PAC)                    |
|               | 1931036 | Microsoft SSO                              |
|               | 1797691 | WebSockets                                 |
|               | 1994710 | WebSockets over HTTP/3                     |
|               | 1709355 | WebTransport                               |
|               | 1407355 | 103 Early Hints                            |
|               | 1198508 | Captive portal detection                   |
|               | 1879387 | Android: network change during a page load |
|               | 1633342 | Necko shutdown crashes and hangs           |
|               | 1872711 | Necko error messages                       |
|               | 1753203 | about:networking                           |
|               | 906714  | URL parser and the URL Standard            |
|               | 1465462 | The Fetch Standard                         |
|               | 726433  | XMLHttpRequest and its specification       |
|               | 1481298 | Local Network Access                       |
| `doh-rollout` | 1571543 | DNS-over-HTTPS Rollout                     |

A Fetch or XHR interop bug that a current Interop focus area lists also blocks the
Interop meta bug of that year. Find it with `search_bugs`, and put the more specific
meta bug in the plan's `meta_bug`.
