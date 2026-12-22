import os, re, glob, yaml

CALL_TYPES = {"telemetry", "crash_report", "update_check", "external_asset", "cloud_feature"}
DEFAULTS = {"on", "off", "prompt"}
STATUS_ORDER = ["telemetry-on", "prompt", "external", "update-check", "opt-in", "clean"]
STATUS_LABEL = {
    "telemetry-on": "Telemetry on by default",
    "prompt": "Asks on first run",
    "external": "Third-party requests by default",
    "update-check": "Update check only",
    "opt-in": "Telemetry is opt-in",
    "clean": "No outbound calls found",
}
# libyaml's loader parses the ~10k registry files several times faster than the pure-Python one
# (it matters for serverless cold starts); both are "safe" loaders and produce identical data.
_Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
HOST_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")
URL_RE = re.compile(r"^https?://[^\s/]", re.I)


# The address search engines are told to index. GitHub Pages serves the same files, but a project page there cannot have
# its own robots.txt (crawlers only read the one at the root of the host), so the Vercel copy is the main one.
SITE_URL = "https://phonehome-nine.vercel.app/"


def data_dir():
    return os.environ.get("PHONEHOME_DATA") or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "apps")

API_URL = os.environ.get("PHONEHOME_API", "https://12burb.github.io/phonehome/api/v1/apps.json")

def load_remote(url=None):
    """Fetch the published registry (same records as the YAML, plus status/env_optouts) from the static API."""
    import json, urllib.request
    with urllib.request.urlopen(urllib.request.Request(url or API_URL, headers={"User-Agent": "phonehome"}), timeout=30) as r:
        apps = json.load(r)
    for a in apps:
        a["_file"] = a["id"] + ".yaml"
    return apps

def load_apps(path=None):
    """Load the YAML registry; when installed without data/ (e.g. pipx/uvx from git) fall back to the published API."""
    path = path or data_dir()
    if not os.path.isdir(path):
        return load_remote()
    apps = []
    for f in sorted(glob.glob(os.path.join(path, "*.yaml"))):
        with open(f, encoding="utf-8") as fh:
            app = yaml.load(fh, Loader=_Loader)  # noqa: S506 - a safe loader
        if not isinstance(app, dict):
            raise ValueError(f"{f}: expected a YAML mapping (one app record), got {type(app).__name__}")
        app["_file"] = os.path.basename(f)
        apps.append(app)
    return apps


def _url_errs(where, field, urls):
    """repo/source links are rendered as <a href> on the site, so only http(s) URLs are accepted."""
    return [f"{where}: {field} must be an http(s) URL, got {u!r}" for u in urls if not (isinstance(u, str) and URL_RE.match(u))]


def validate(app):
    errs = []
    fid = app.get("_file", "?")
    for k in ("id", "name", "category", "repo", "verified", "calls"):
        if k not in app:
            errs.append(f"{fid}: missing '{k}'")
    for k in ("id", "name", "category", "notes"):
        if k in app and not isinstance(app[k], str):
            errs.append(f"{fid}: '{k}' must be a string")
    if "id" in app and app.get("_file") and app["_file"] != f"{app['id']}.yaml":
        errs.append(f"{fid}: file name must match id '{app['id']}'")
    if "repo" in app:
        errs += _url_errs(fid, "repo", [app["repo"]])
    if not isinstance(app.get("sources") or [], list):
        errs.append(f"{fid}: sources must be a list")
    else:
        errs += _url_errs(fid, "sources", app.get("sources") or [])
    calls = app.get("calls") or []
    if not isinstance(calls, list) or not all(isinstance(c, dict) for c in calls):
        return errs + [f"{fid}: calls must be a list of mappings"]
    if not calls and not app.get("sources"):
        errs.append(f"{fid}: an app with no calls needs top-level 'sources' showing where you looked")
    images = app.get("images", [])
    if not isinstance(images, list) or not all(isinstance(i, str) for i in images):
        errs.append(f"{fid}: images must be a list of strings")
    for i, c in enumerate(calls):
        where = f"{fid} calls[{i}]"
        if c.get("type") not in CALL_TYPES:
            errs.append(f"{where}: type must be one of {sorted(CALL_TYPES)}")
        if c.get("default") not in DEFAULTS:
            errs.append(f"{where}: default must be one of {sorted(DEFAULTS)}")
        for h in c.get("destinations") or []:
            if not (isinstance(h, str) and HOST_RE.match(h)):
                errs.append(f"{where}: bad hostname '{h}'")
        if not c.get("sources"):
            errs.append(f"{where}: needs at least one source URL")
        elif not isinstance(c["sources"], list):
            errs.append(f"{where}: sources must be a list")
        else:
            errs += _url_errs(where, "sources", c["sources"])
        if not c.get("sends"):
            errs.append(f"{where}: needs 'sends'")
        if "block" in c and not isinstance(c["block"], bool):
            errs.append(f"{where}: block must be true/false")
        oo = c.get("optout") or {}
        if not isinstance(oo, dict):
            errs.append(f"{where}: optout must be a mapping")
            continue
        if c.get("default") != "off" and not any(oo.get(k) for k in ("env", "config", "ui", "cli")):
            errs.append(f"{where}: default-on/prompt call needs an optout (env/config/ui/cli)")
        for e in oo.get("env") or []:
            if not (isinstance(e, str) and "=" in e):
                errs.append(f"{where}: env opt-out '{e}' must look like NAME=value")
    return errs


def status_of(app):
    calls = app.get("calls") or []
    types_on = {c["type"] for c in calls if c.get("default") == "on"}
    if "telemetry" in types_on or "crash_report" in types_on:
        return "telemetry-on"
    if any(c.get("default") == "prompt" and c["type"] in ("telemetry", "crash_report") for c in calls):
        return "prompt"
    if "external_asset" in types_on or "cloud_feature" in types_on:
        return "external"
    if "update_check" in types_on:
        return "update-check"
    if any(c["type"] in ("telemetry", "crash_report") for c in calls):
        return "opt-in"
    return "clean"


def env_optouts(app):
    """All NAME=value env opt-outs for calls that are on/prompt by default."""
    out = []
    for c in app.get("calls") or []:
        if c.get("default") == "off":
            continue
        for e in (c.get("optout") or {}).get("env") or []:
            name, _, value = e.partition("=")
            value = value.split(" (")[0].strip()
            out.append({"name": name.strip(), "value": value, "type": c["type"]})
    return out


# Entries say "none found" (705 of them), "No switch found; block x.example" and so on where an app has no way to opt out.
NO_SWITCH_RE = re.compile(r"\s*(none\b|no (dedicated |built-in )?(switch|setting)\b)", re.I)


def switches(call):
    """The call's opt-outs as (kind, text) pairs, split into real switches and "there is no switch" remarks."""
    real, remarks = [], []
    for kind in ("env", "config", "cli", "ui"):
        v = (call.get("optout") or {}).get(kind) or []
        for text in v if isinstance(v, list) else [v]:
            (remarks if NO_SWITCH_RE.match(str(text)) else real).append((kind, str(text)))
    return real, remarks


def has_page(app):
    """Whether the site gives the app a page of its own: only when there is something to read or do there.

    An app with no recorded calls, or one that only checks for updates and offers no way to stop it, stays in the
    searchable list and the API. Thousands of near-empty pages would help nobody."""
    calls = app.get("calls") or []
    return status_of(app) != "clean" and any(c.get("type") != "update_check" or switches(c)[0] for c in calls)


def public(app):
    """The published form of a record (API, site, MCP): drop internal _keys, add derived status, opt-outs and page."""
    a = {k: v for k, v in app.items() if not k.startswith("_")}
    a["status"] = status_of(app)
    a["status_label"] = STATUS_LABEL[a["status"]]
    a["env_optouts"] = env_optouts(app)
    if has_page(app):
        a["page"] = f"{SITE_URL}apps/{a['id']}.html"
    return a


# Everyday infrastructure that looks like a dedicated subdomain. Blocking one of these breaks package installs, container
# pulls or downloads on the whole network, so no entry can put it on a blocklist.
SHARED_HOSTS = {
    "api.github.com", "codeload.github.com", "gist.githubusercontent.com", "objects.githubusercontent.com",
    "raw.githubusercontent.com", "registry.npmjs.org", "registry.yarnpkg.com", "cdn.jsdelivr.net", "data.jsdelivr.com",
    "files.pythonhosted.org", "proxy.golang.org", "static.crates.io", "index.crates.io", "repo1.maven.org",
    "repo.packagist.org", "hub.docker.com", "auth.docker.io", "registry.hub.docker.com", "registry-1.docker.io",
    "fonts.googleapis.com", "fonts.gstatic.com", "cdnjs.cloudflare.com",
}


def blockable(call, host):
    """A host goes on a blocklist only when blocking it cannot break unrelated things:
    an explicit `block: true` on the call, or a dedicated subdomain (3+ labels) unless `block: false`.
    Everyday infrastructure never does."""
    if host in SHARED_HOSTS:
        return False
    b = call.get("block")
    if b is False:
        return False
    if b is True:
        return True
    return host.count(".") >= 2


def block_hosts(apps, include_update_checks=False):
    hosts = {}
    for app in apps:
        for c in app.get("calls") or []:
            if c.get("default") == "off":
                continue
            if c["type"] in ("telemetry", "crash_report") or (include_update_checks and c["type"] == "update_check"):
                for h in c.get("destinations") or []:
                    if blockable(c, h):
                        hosts.setdefault(h, set()).add(app["id"])
    return hosts
