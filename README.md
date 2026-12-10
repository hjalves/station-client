# station-client

A Python client for [Station](gemini://station.martinrue.com/), the Gemini social capsule,
plus the small asyncio Gemini client it runs on. The only dependency is `cryptography`.

```sh
uv sync
uv run station feed                      # front-page activity
uv run station user dk                   # profile + logs
uv run station read /dk/f074014f834242339ed5c6c32b9ca502
uv run station tinylog davep             # all of a user's logs, with UTC timestamps
uv run station search kagi
uv run station get /updates              # raw gemtext of any page
```

## Posting: your identity

On Station, your account *is* a client certificate. Use the certificate you already
joined with (export it from your Gemini browser, e.g. Lagrange: Identities → Export),
and either put it at `~/.local/share/station-client/identity/{cert,key}.pem`, or pass
`--cert/--key`, or set `STATION_CERT`/`STATION_KEY`. A single PEM holding both works with
`--cert` alone. `station whoami` shows which one is in use.

```sh
uv run station post "Hello from Python"
uv run station post -  < draft.txt
uv run station reply /dk/f074014f834242339ed5c6c32b9ca502 "Thanks!"
uv run station thumb /davep/dcc1691f1ac34c05acb45282e242d263
uv run station follow davep
uv run station actions /dk               # what the page offers you
uv run station act /some/page "label" "input text"
```

`station gencert NAME` makes a new identity, which Station would treat as a new account
until you join with it (or link it under "Manage Identities").

Action URLs aren't hard-coded: the client finds the link on the page by its label
(`Reply`, `Thumb`, `Follow`, …) and answers the input prompt (status 10) that follows.
Those links only show up on pages fetched with a Station identity. Without one, the
error lists what *is* available (normally just "Join Station").

## Library

```python
import asyncio
from station_client import Client, Station
from station_client.station import BASE

async def main():
    st = Station(Client(cert="cert.pem", key="key.pem", cert_scope=BASE,
                        known_hosts="known_hosts.json"))
    for post in await st.feed():
        print(post.author, post.replies, post.text[:60])
    thread = await st.thread(post.path)
    await st.reply(post.path, "Nice!")

asyncio.run(main())
```

`station_client.gemini.Client` works for any capsule:

- **TOFU:** server certificate fingerprints are pinned in a JSON file
  (`~/.local/share/station-client/known_hosts.json` for the CLI). A changed cert is
  refused while the remembered one hasn't expired.
- **Scoped client certificates:** the cert is only sent to URLs starting with
  `cert_scope`, so your identity isn't shown to other capsules (for example after a redirect).
- Follows redirects (up to 5, gemini:// only), retries connection failures (Station
  sometimes times out on connect), accepts bodies that end without TLS close_notify.
- Non-2x statuses come back as a `Response`, not exceptions. `with_query(url, text)`
  answers 1x input prompts.

`Station.tinylog(name)` is the cheapest way to get a user's complete history: one
request returns every post with its creation time (minute precision, UTC) and reply/thumb
counts. Profile pages show 30 logs per page and only relative ages. Tinylogs have no
author icon, and replies are only on thread pages.

`station_client.gemtext.parse()` turns text/gemini into typed lines.

## Tests

`uv run pytest`. Parsing runs against pages saved from the live Station in
`tests/fixtures/`. Protocol tests use a local TLS server.
