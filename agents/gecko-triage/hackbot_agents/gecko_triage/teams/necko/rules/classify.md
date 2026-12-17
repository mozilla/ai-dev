# Classify: the necko team's bug types

Applies in `workflow.md` step 3, in addition to the general types.

| Type                    | Indicators                                                                   | Typical component      |
| ----------------------- | ---------------------------------------------------------------------------- | ---------------------- |
| Load failure            | a connection error page, `NS_ERROR_NET_*`, `NS_ERROR_CONNECTION_REFUSED`     | Networking: HTTP       |
| HTTP/3 or QUIC          | works only with `network.http.http3.enable` off, Alt-Svc, `h3` in devtools   | Networking: HTTP       |
| HTTP authentication     | Basic, Digest, NTLM, Negotiate, Kerberos, repeated auth prompts, SSO         | Networking: HTTP       |
| Slow loads or transfers | slow page load, slow download or upload, requests stuck as pending           | Networking: HTTP       |
| DNS or DoH              | `NS_ERROR_UNKNOWN_HOST`, DNS-over-HTTPS, TRR mode, HTTPS records, ECH        | Networking: DNS        |
| Proxy                   | proxy, PAC, WPAD, SOCKS, `NS_ERROR_PROXY_*`, system proxy settings           | Networking: Proxy      |
| Cache                   | stale content after reload, a cached response that should not be, revalidate | Networking: Cache      |
| WebSockets              | `WebSocket`, `ws://`, `wss://`, a socket that closes or never opens          | Networking: WebSockets |
| Fetch or XHR            | `fetch()`, `XMLHttpRequest`, `keepalive`, Local Network Access               | DOM: Networking        |
| Connectivity            | offline mode, network change, captive portal, VPN, IPv6                      | Networking             |
| URL parsing             | a URL that parses differently from the URL Standard or other browsers        | Networking             |
| file:// or jar:         | a local `file://` page, `jar:` URLs, omni.ja                                 | Networking: File, JAR  |

Not necko, suggest the component but do not move the bug. The necko triager will do that.

| Indicators                                                            | Component                      |
| --------------------------------------------------------------------- | ------------------------------ |
| Certificate errors, `SEC_ERROR_*`, `SSL_ERROR_*`, client certificates | Core :: Security: PSM          |
| Cookies that are not set, sent or kept                                | Core :: Networking: Cookies    |
| CORS, CSP, mixed content blocking                                     | Core :: DOM: Security          |
| HTTPS-Only or HTTPS-First mode                                        | Core :: DOM: Security          |
| The Network panel of the developer tools                              | DevTools :: Netmonitor         |
| Downloads list, the download dialog, file saving                      | Toolkit :: Downloads API       |
| Tracking protection blocking a request                                | Core :: Privacy: Anti-Tracking |
| WebRTC calls, ICE, TURN                                               | Core :: WebRTC: Networking     |
