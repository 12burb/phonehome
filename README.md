# phonehome — does your self-hosted app phone home?

**Find out which self-hosted apps send telemetry, and how to disable it.** phonehome is a registry of what self-hosted apps send out of your network by default (usage telemetry, crash reports, update checks and third-party requests), with the **exact switch that turns each one off**. Every entry links to the source code or documentation it was checked against. The registry covers more than 10,000 projects; see [How entries are checked](#how-entries-are-checked) for what an entry does and does not prove.

**Live site and hosted MCP server:** <https://phonehome-nine.vercel.app> · the same files on GitHub Pages: <https://12burb.github.io/phonehome/>

Examples: [Grafana](https://phonehome-nine.vercel.app/apps/grafana.html) · [n8n](https://phonehome-nine.vercel.app/apps/n8n.html) · [Meilisearch](https://phonehome-nine.vercel.app/apps/meilisearch.html) · [every app that phones home, by category](https://phonehome-nine.vercel.app/all-apps.html)

It ships as:

- **Website** — searchable list of every app, plus a page for each app that sends something out and gives you something to act on, built from `data/apps/` by `python -m phonehome.build`. The same build is deployed to Vercel (`vercel.json`) and to GitHub Pages on every push to `main`. Search engines are pointed at the Vercel address (`SITE_URL` in `phonehome/registry.py`), because a project page on GitHub Pages can't have its own `robots.txt`.
- **Blocklists** — `blocklists/telemetry.{hosts,adguard.txt,domains.txt}` on the site, for Pi-hole, AdGuard Home, Blocky, Technitium, uBlock and `/etc/hosts`. A second set, `telemetry-and-updates.*`, also blocks update-check hosts.
- **JSON API** — `https://12burb.github.io/phonehome/api/v1/` (static, CORS-open, OpenAPI described) for scripts, dashboards and bots.
- **MCP server** — `phonehome-mcp` gives Claude Desktop / Cursor / any MCP client tools to look up apps, audit a compose file and identify hosts.
- **CLI** — `phonehome audit docker-compose.yml` matches your service images against the registry and prints the opt-out variables you are missing.
- **Data** — `apps.json` at the site root (`dist/apps.json` in a local build), one JSON array for anyone to reuse.

Why: self-hosting is about control, yet many popular apps ship with analytics on, and the flag to disable it is buried in a config reference. This project is the shared fact base so nobody has to grep the source again.

## Quick start

No PyPI needed: run it straight from GitHub with [uv](https://docs.astral.sh/uv/), or install it with pipx.

```bash
# one-off run, nothing installed
uvx --from git+https://github.com/12burb/phonehome phonehome audit docker-compose.yml

# or install the `phonehome` and `phonehome-mcp` commands
pipx install git+https://github.com/12burb/phonehome
phonehome audit docker-compose.yml        # add --json for machine-readable output
phonehome list                            # every app and its status
phonehome show grafana                    # one full record
```

Installed without the `data/` directory (e.g. via uvx/pipx) the CLI and MCP server read the published API, so they are always as current as the site. To work offline, point `PHONEHOME_DATA` at a local `data/apps` directory (for example in a clone of this repo); `PHONEHOME_API` overrides the URL of `apps.json`.

Example output:

```
grafana  (Grafana, Telemetry on by default)
   [ok]   telemetry      -> stats.grafana.org  (opt-out env present)
   [MISS] update_check   -> grafana.com
          add: GF_ANALYTICS_CHECK_FOR_UPDATES=false or GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES=false

meili  (Meilisearch, Telemetry on by default)
   [MISS] telemetry      -> telemetry.meilisearch.com, api.segment.io
          add: MEILI_NO_ANALYTICS=true
```

Exit code `2` means at least one default-on call has no opt-out in your compose file, so it works as a CI gate (also with `--json`). Exit code `1` means the audit could not run.

`${VAR}` references are filled from your shell and the `.env` file next to the compose file, as `docker compose` does.

Blocklists: point your DNS filter at `https://12burb.github.io/phonehome/blocklists/telemetry.domains.txt` (plain domains) or `.../blocklists/telemetry.adguard.txt`. Only dedicated telemetry hostnames are listed; shared hosts like `sentry.io` or `api.github.com` are never included unless an entry explicitly marks them blockable. Prefer the opt-out switch — some apps log errors or retry when DNS is blocked.

## JSON API

Everything the site shows is also plain JSON on GitHub Pages — no key, no rate limit beyond GitHub's, CORS `*`:

| URL | Contents |
|---|---|
| `/api/v1/index.json` | counts, endpoint list, and id/name/status for every app |
| `/api/v1/apps.json` | all apps with calls, destinations, payloads, opt-outs, sources, and `page` (the app's page on the site, if it has one) |
| `/api/v1/apps/<id>.json` | one app, e.g. [`apps/grafana.json`](https://12burb.github.io/phonehome/api/v1/apps/grafana.json) |
| `/api/v1/hosts.json` | destination host → which apps contact it and why |
| `/api/v1/images.json` | container image → app id (for your own compose audits) |
| `/api/v1/blocklist.json` | safe-to-block hosts as JSON (text lists live under `/blocklists/`) |
| `/api/v1/openapi.json` | OpenAPI 3.1 description of the above |

Base URL: `https://12burb.github.io/phonehome/api/v1` (also served at `https://phonehome-nine.vercel.app/api/v1`). Files are regenerated on every push to `main`.

```bash
curl -s https://12burb.github.io/phonehome/api/v1/apps/meilisearch.json | jq '.env_optouts'
```

## MCP server (for AI assistants)

`phonehome-mcp` exposes the registry over the Model Context Protocol so an assistant can answer "does X phone home?",
audit a compose file you paste, or explain a domain from your Pi-hole log. Tools: `lookup_app`, `search_apps`, `lookup_host`,
`audit_compose`, `blocklist`, `registry_summary`, `refresh_registry`.

**Hosted (nothing to install):** `https://phonehome-nine.vercel.app/mcp` — streamable HTTP, no auth, deployed to Vercel from `main` (`api/mcp.py`).

```bash
claude mcp add --transport http phonehome https://phonehome-nine.vercel.app/mcp
```

```json
{ "mcpServers": { "phonehome": { "url": "https://phonehome-nine.vercel.app/mcp" } } }
```

The same host also mirrors the site, the JSON API (`/api/v1/`) and the blocklists (`/blocklists/`).

**Local (stdio)** for Claude Desktop / Claude Code / Cursor / Windsurf, needs [uv](https://docs.astral.sh/uv/):

```json
{
  "mcpServers": {
    "phonehome": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/12burb/phonehome", "phonehome-mcp"]
    }
  }
}
```

Claude Code one-liner: `claude mcp add phonehome -- uvx --from "git+https://github.com/12burb/phonehome" phonehome-mcp`

**Self-hosted remote** (streamable HTTP) — run it once for your team or homelab and point clients at `http://host:8787/mcp`:

```bash
docker build -t phonehome-mcp https://github.com/12burb/phonehome.git && docker run -d -p 8787:8787 phonehome-mcp
# or without Docker:
uvx --from "git+https://github.com/12burb/phonehome" phonehome-mcp --transport streamable-http --host 0.0.0.0 --port 8787
```

## How entries are classified

| Status | Meaning |
| --- | --- |
| Telemetry on by default | Sends usage or crash data without asking |
| Asks on first run | Prompts the admin during setup |
| Third-party requests by default | Leaks metadata to outside services (Gravatar, vendor map tiles, icon CDNs) but no usage telemetry |
| Update check only | Only fetches version information |
| Telemetry is opt-in | Telemetry code exists but is off until you enable it |
| No outbound calls found | Nothing recorded |

The status is derived automatically from the recorded `calls`. Defaults describe the upstream Docker image / default config at the `verified` date; distributions, Helm charts and “all-in-one” images may differ.

## Data format

One YAML file per app in `data/apps/<id>.yaml`:

```yaml
id: grafana
name: Grafana
category: Monitoring
repo: https://github.com/grafana/grafana
images: [grafana/grafana, grafana/grafana-oss]     # used by `phonehome audit`
verified: 2026-11-14
calls:
  - type: telemetry            # telemetry | crash_report | update_check | external_asset | cloud_feature
    default: "on"              # on | off | prompt
    destinations: [stats.grafana.org]
    sends: Counters of running instances, versions, dashboards and errors
    frequency: every 24h
    optout:
      env: ["GF_ANALYTICS_REPORTING_ENABLED=false"]   # NAME=value, used by the audit
      config: "[analytics] reporting_enabled = false"
      ui: ...                                           # optional
      cli: ...                                          # optional
    block: false               # optional: force a host in/out of the blocklists
    sources:
      - https://grafana.com/docs/grafana/latest/setup-grafana/configure-grafana/#analytics
notes: optional free text
```

Rules enforced by `phonehome validate` (and CI): every call needs a source URL and a description of what is sent; every default-on or prompt call needs an opt-out; env opt-outs must be `NAME=value`.

## How entries are checked

Each entry records the source files or documentation pages it was checked against, and its `notes` field says how. Earlier entries were researched one at a time from config references and source code. Most of the long tail was checked by searching a shallow clone of the project's repository for telemetry, analytics and update-check code plus a sweep of hard-coded external URLs; those entries say so in their notes ("source reading, not a network capture").

What that means in practice:

- "No outbound calls found" means nothing was found in the files searched, not that the app was observed on the network.
- Defaults describe the upstream code or image at the `verified` date. Behaviour can change between releases; the monthly re-check (below) flags sources whose telemetry-related text changed.
- Coverage goes beyond server apps: some entries are desktop apps, CLI tools, MCP servers or libraries, and many use the catch-all category `Self-hosted`.

Corrections are welcome; see [Contributing](#contributing).

## Monthly re-check

`.github/workflows/recheck.yml` runs `python -m phonehome.recheck --update` on the 1st of every month. It fetches every source URL, fingerprints only the telemetry-related lines, and compares them with `data/source_hashes.json`. When anything changed or could not be fetched it:

- uploads the full Markdown report as the `recheck-report` workflow artifact,
- opens an issue labelled `needs-verification` with a summary and as much of the report as fits,
- commits the refreshed fingerprints to `main`.

Run it locally with `python -m phonehome.recheck` (writes `recheck-report.md`, which is git-ignored; add `--update` to rewrite the fingerprints).

## Contributing

1. Add or edit `data/apps/<id>.yaml`. Cite the config reference, `.env.example`, or the source file that proves the default and the switch — not a blog post.
2. Run `phonehome validate && pytest -q`.
3. Open a pull request. Corrections from maintainers of the listed projects are especially welcome; if we got your project wrong, tell us and we will fix it fast.

Things we want next: more hand-verified entries for popular apps, and a `check` subcommand that inspects a running container's environment.

## Development

```bash
git clone https://github.com/12burb/phonehome && cd phonehome
python3 -m venv .venv && . .venv/bin/activate   # Python 3.10+
pip install -e . pytest
phonehome validate
pytest -q
python -m phonehome.build dist     # site + blocklists + apps.json
python -m http.server -d dist 8000
```

## Repository layout

| Path | What it is |
| --- | --- |
| `data/apps/*.yaml` | the registry, one file per app |
| `data/source_hashes.json` | fingerprints used by the monthly re-check |
| `phonehome/` | Python package: CLI (`cli.py`), validator (`registry.py`), site and API build (`build.py`, `site.py`), MCP server (`mcp_server.py`), re-check (`recheck.py`) |
| `api/mcp.py` | Vercel function that serves the MCP server at `/mcp` |
| `assets/og.png` | link preview image |
| `tests/` | pytest suite (dataset validity, status rules, audit, build) |
| `.github/workflows/` | CI + GitHub Pages deploy, monthly re-check |
| `src/` | research notes and helper scripts used while building the dataset; not needed to use the project (see [`src/README.md`](src/README.md)) |

## License

MIT. Not affiliated with any listed project; trademarks belong to their owners.
