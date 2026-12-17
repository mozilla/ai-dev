# Severity and priority: the necko team

Applies with the general `severity-priority.md`.

## Examples

| Severity | Examples                                                                                                                                            |
| -------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| S1       | No page loads after an update for a common configuration; the cache serves one site's response to another                                           |
| S2       | A crash in necko on common sites; every HTTP/3 site fails to load; a proxy or DoH configuration that a company uses stops working after an update   |
| S3       | A load failure on one site that a reload or turning off HTTP/3 works around; slow loads on a rare network; a Fetch spec difference with a test case |
| S4       | Wording in a network error page; a cosmetic issue in about:networking                                                                               |

| Priority | Examples                                                                           |
| -------- | ---------------------------------------------------------------------------------- |
| P1       | An S1 confirmed on release; a regression from a landed patch blocking uplift       |
| P2       | A load failure with clear steps on a public site; a crash that reproduces reliably |
| P3       | A rare proxy or network setup; a single-reporter issue with no duplicates          |

## Situations

| Situation                                                         | Severity | Priority |
| ----------------------------------------------------------------- | -------- | -------- |
| Load failure regression introduced in the current Nightly         | S2       | P1       |
| A site fails to load, no workaround                               | S2       | P2       |
| A site fails over HTTP/3 only, Firefox falls back or a pref works | S3       | P2       |
| Slow loads on one network, other networks are fine                | S3       | P3       |
| A spec difference in Fetch, XHR or URL parsing with a test case   | S3       | P3       |
| A shutdown hang in necko with no user-visible effect              | S3       | P3       |
