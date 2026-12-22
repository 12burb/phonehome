import os, re, sys, json, subprocess, textwrap
import pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from phonehome.registry import load_apps, validate, status_of, env_optouts, block_hosts, blockable
from phonehome.cli import norm_image, match_app, audit

APPS = load_apps()

def test_dataset_is_valid():
    errs = [e for a in APPS for e in validate(a)]
    assert errs == [], "\n".join(errs)

def test_each_category_has_one_spelling():
    """The site's category filter matches the exact name, so "Home automation" would hide "Home Automation"."""
    seen = {}
    for a in load_apps():
        key = "".join(ch for ch in a["category"].lower() if ch.isalnum()).removesuffix("s")
        assert seen.setdefault(key, a["category"]) == a["category"], f"{a['id']}: use {seen[key]!r}, not {a['category']!r}"


def test_ids_unique():
    ids = [a["id"] for a in APPS]
    assert len(ids) == len(set(ids))

def test_status_rules():
    assert status_of({"calls": [{"type": "telemetry", "default": "on"}]}) == "telemetry-on"
    assert status_of({"calls": [{"type": "telemetry", "default": "prompt"}]}) == "prompt"
    assert status_of({"calls": [{"type": "update_check", "default": "on"}, {"type": "telemetry", "default": "off"}]}) == "update-check"
    assert status_of({"calls": [{"type": "external_asset", "default": "on"}]}) == "external"
    assert status_of({"calls": [{"type": "telemetry", "default": "off"}]}) == "opt-in"
    assert status_of({"calls": []}) == "clean"

def test_env_optouts_strip_comments():
    app = {"calls": [{"type": "telemetry", "default": "on", "optout": {"env": ["FOO=bar (only on first start)"]}}]}
    assert env_optouts(app) == [{"name": "FOO", "value": "bar", "type": "telemetry"}]

def test_blockable_rules():
    assert blockable({}, "telemetry.example.com")
    assert not blockable({}, "example.com")
    assert blockable({"block": True}, "example.com")
    assert not blockable({"block": False}, "telemetry.example.com")

def test_blocklist_never_contains_apex_domains_without_optin():
    for host in block_hosts(APPS, include_update_checks=True):
        assert host.count(".") >= 2 or any(
            c.get("block") is True and host in (c.get("destinations") or []) for a in APPS for c in a["calls"])

def test_norm_image():
    assert norm_image("docker.io/library/postgres:16") == "postgres"
    assert norm_image("ghcr.io/immich-app/immich-server:release") == "ghcr.io/immich-app/immich-server"
    assert norm_image("localhost:5000/grafana/grafana:10") == "localhost:5000/grafana/grafana"

def test_match_app():
    assert match_app("grafana/grafana:11.0.0", APPS)["id"] == "grafana"
    assert match_app("docker.io/grafana/grafana", APPS)["id"] == "grafana"
    assert match_app("postgres:16", APPS) is None

def test_audit_exit_codes(tmp_path):
    compose = tmp_path / "docker-compose.yml"
    compose.write_text(textwrap.dedent("""
        services:
          search:
            image: getmeili/meilisearch:v1.10
    """))
    assert audit(str(compose), APPS) == 2
    compose.write_text(textwrap.dedent("""
        services:
          search:
            image: getmeili/meilisearch:v1.10
            environment:
              MEILI_NO_ANALYTICS: "true"
    """))
    assert audit(str(compose), APPS) == 0

def test_audit_reads_env_file(tmp_path):
    (tmp_path / ".env").write_text("MEILI_NO_ANALYTICS=true\n")
    compose = tmp_path / "docker-compose.yml"
    compose.write_text("services:\n  s:\n    image: getmeili/meilisearch\n    env_file: .env\n")
    assert audit(str(compose), APPS) == 0

def test_build_runs(tmp_path):
    r = subprocess.run([sys.executable, "-m", "phonehome.build", str(tmp_path)], capture_output=True, text=True,
                       cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    assert r.returncode == 0, r.stdout + r.stderr
    assert (tmp_path / "index.html").exists() and (tmp_path / "apps.json").exists()
    assert (tmp_path / "blocklists" / "telemetry.hosts").exists()


def test_build_writes_api(tmp_path):
    from phonehome import build
    build.main(str(tmp_path))
    api = tmp_path / "api" / "v1"
    idx = json.loads((api / "index.json").read_text())
    assert idx["app_count"] == len(json.loads((api / "apps.json").read_text()))
    assert (api / "apps" / "grafana.json").exists()
    assert "stats.grafana.org" in json.loads((api / "hosts.json").read_text())
    assert json.loads((api / "openapi.json").read_text())["openapi"].startswith("3.")
    bl = json.loads((api / "blocklist.json").read_text())
    assert set(bl["telemetry"]) <= set(bl["telemetry_and_updates"])


def test_audit_compose_dict():
    from phonehome.cli import audit_compose, format_report
    apps = load_apps()
    compose = {"services": {"m": {"image": "getmeili/meilisearch:v1.10"}, "x": {"image": "nobody/unknown"}}}
    report = audit_compose(compose, apps)
    assert report[1]["app"] is None
    text, code = format_report(report)
    assert code == 2 and "MEILI_NO_ANALYTICS=true" in text
    compose["services"]["m"]["environment"] = {"MEILI_NO_ANALYTICS": "true"}
    assert format_report(audit_compose(compose, apps))[1] == 0


def test_load_apps_falls_back_to_api(tmp_path, monkeypatch):
    from phonehome import registry, build
    build.main(str(tmp_path))
    monkeypatch.setattr(registry, "API_URL", (tmp_path / "api" / "v1" / "apps.json").as_uri())
    apps = registry.load_apps(str(tmp_path / "missing"))
    assert len(apps) == len(load_apps()) and apps[0]["_file"].endswith(".yaml")


def test_mcp_tools():
    pytest.importorskip("mcp")
    from phonehome import mcp_server as m
    assert m.lookup_app("grafana/grafana")["id"] == "grafana"
    assert m.lookup_app("nope-nope").get("error")
    assert m.search_apps(status="clean")["count"] > 50
    assert m.lookup_host("udc.neo4j.com")["matches"][0]["app"] == "neo4j"
    assert "api.github.com" not in m.blocklist(include_update_checks=True)["by_host"]
    assert m.blocklist(format="pihole")["format"] == "domains"
    assert m.brief(m.apps()[0])["status_label"]
    assert m.audit_compose("services:\n  g:\n    image: grafana/grafana\n")["exit_code"] == 2
    assert m.audit_compose("services: [")["error"]


def test_blocklists_never_break_package_installs_or_logins():
    from phonehome.registry import SHARED_HOSTS
    hosts = set(block_hosts(APPS, include_update_checks=True))
    needed = {"api.crowdsec.net", "api.convex.dev", "accounts.cryptpad.fr", "app.kentucky-ai.com"}  # sign-in or core features
    assert not hosts & (SHARED_HOSTS | needed)
    assert "stats.grafana.org" in hosts


def test_mcp_answers_fit_in_an_assistants_context():
    pytest.importorskip("mcp")
    from phonehome import mcp_server as m
    shared = m.lookup_host("api.github.com")
    assert shared["count"] > 500 and len(shared["matches"]) == 25 and shared["matches"][0]["default"] == "on"
    for answer in (m.registry_summary(), shared, m.search_apps(), m.search_apps(limit=10**6), m.blocklist(include_update_checks=True)):
        assert len(json.dumps(answer)) < 60_000
    assert sum(m.registry_summary()["categories"].values()) == len(APPS)
    first, second = m.search_apps(limit=5)["apps"], m.search_apps(limit=5, offset=5)["apps"]
    assert len(first) == len(second) == 5 and first != second


def test_cli_reports_missing_file_and_unreachable_registry(tmp_path, monkeypatch, capsys):
    from phonehome import cli, registry
    assert cli.main(["audit", str(tmp_path / "nope.yml")]) == 1
    assert "no such file" in capsys.readouterr().err
    monkeypatch.setenv("PHONEHOME_DATA", str(tmp_path / "missing"))
    monkeypatch.setattr(registry, "API_URL", (tmp_path / "missing.json").as_uri())
    assert cli.main(["list"]) == 1
    assert "PHONEHOME_DATA" in capsys.readouterr().err


def test_mcp_audit_compose_never_reads_server_files(tmp_path, monkeypatch):
    pytest.importorskip("mcp")
    from phonehome import mcp_server as m
    (tmp_path / "secret.env").write_text("MEILI_NO_ANALYTICS=true\n")
    monkeypatch.chdir(tmp_path)
    for ref in ("secret.env", str(tmp_path / "secret.env")):
        r = m.audit_compose(f"services:\n  s:\n    image: getmeili/meilisearch\n    env_file: {ref}\n")
        assert r["exit_code"] == 2  # the file was not read, so the opt-out counts as missing
        assert "env_file not read" in r["report"][0]["note"]


def test_mcp_audit_compose_rejects_bad_input():
    pytest.importorskip("mcp")
    from phonehome import mcp_server as m
    assert m.audit_compose("- a\n- list\n")["error"]
    assert m.audit_compose("services: 3\n")["error"]
    assert m.audit_compose("x" * (m.MAX_COMPOSE_BYTES + 1))["error"]
    ok = m.audit_compose("services:\n  a: just-a-string\n  b:\n    image: [1, 2]\n  g:\n    image: grafana/grafana\n")
    assert ok["exit_code"] == 2 and [r["service"] for r in ok["report"]] == ["g"]


def test_audit_ignores_nested_yaml_values():
    """Aliased nested lists (a YAML 'billion laughs') must not be stringified."""
    import yaml as _yaml
    from phonehome.cli import audit_compose
    lines = ["a0: &a0 [x, x, x, x, x, x, x, x, x, x]"]
    for i in range(1, 9):
        lines.append(f"a{i}: &a{i} [" + ", ".join([f"*a{i-1}"] * 10) + "]")
    doc = "\n".join(lines) + ("\nservices:\n  m:\n    image: getmeili/meilisearch\n    environment:\n      - *a8\n"
                              "  n:\n    image: getmeili/meilisearch\n    environment:\n      MEILI_NO_ANALYTICS: *a8\n")
    report = audit_compose(_yaml.safe_load(doc), APPS, None)
    assert [f["fixed"] for r in report for f in r["findings"]] == [False, False]


def test_cli_audit_handles_non_mapping_compose(tmp_path, capsys):
    compose = tmp_path / "docker-compose.yml"
    for text in ("- not\n- a mapping\n", "", "include: [other.yml]\n"):
        compose.write_text(text)
        assert audit(str(compose), APPS) == 1  # never a silent "all clear" in CI
        assert "nothing to audit" in capsys.readouterr().err
    compose.write_text("services:\n  s:\n    image: getmeili/meilisearch\n    env_file: [{path: .env}, 5]\n")
    (tmp_path / ".env").write_text("MEILI_NO_ANALYTICS=true\n")
    assert audit(str(compose), APPS) == 0


def test_load_apps_reports_empty_file(tmp_path):
    from phonehome import registry
    (tmp_path / "empty.yaml").write_text("")
    with pytest.raises(ValueError, match="empty.yaml"):
        registry.load_apps(str(tmp_path))


def _good_app(**over):
    app = {"_file": "x.yaml", "id": "x", "name": "X", "category": "misc", "repo": "https://github.com/a/x",
           "verified": "2026-12-01", "calls": [{"type": "telemetry", "default": "on", "destinations": ["t.x.io"],
                                                "sends": "usage", "sources": ["https://github.com/a/x/blob/HEAD/a b.go"],
                                                "optout": {"env": ["X_TELEMETRY=false"]}}]}
    app.update(over)
    return app


def test_validate_rejects_non_http_links():
    assert validate(_good_app()) == []
    assert any("repo must be an http(s) URL" in e for e in validate(_good_app(repo="javascript:alert(1)")))
    bad_call = dict(_good_app()["calls"][0], sources=["javascript:alert(1)"])
    assert any("sources must be an http(s) URL" in e for e in validate(_good_app(calls=[bad_call])))
    assert any("sources must be an http(s) URL" in e for e in validate(_good_app(calls=[], sources=["data:text/html,x"])))


def test_validate_reports_wrong_types_instead_of_crashing():
    assert validate(_good_app(calls={"type": "telemetry"})) == ["x.yaml: calls must be a list of mappings"]
    assert any("images must be a list of strings" in e for e in validate(_good_app(images=[5])))
    assert any("'category' must be a string" in e for e in validate(_good_app(category=None)))
    call = dict(_good_app()["calls"][0], destinations=[8080], optout={"env": [1]})
    errs = validate(_good_app(calls=[call]))
    assert any("bad hostname" in e for e in errs) and any("NAME=value" in e for e in errs)


def _fixed(report, call_type="telemetry"):
    return [f["fixed"] for r in report for f in r["findings"] if f["type"] == call_type]


def test_audit_matches_images_with_variables(tmp_path, monkeypatch):
    """`image: name:${TAG:-latest}` is how many projects ship their compose file."""
    from phonehome.cli import audit_compose
    for name in ("REPO", "TAG", "MISSING"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / ".env").write_text("REPO=getmeili/meilisearch\n")
    images = ["getmeili/meilisearch:${TAG:-latest}", "getmeili/meilisearch:$TAG", "getmeili/meilisearch:${TAG:?set it}",
              "${REPO}:v1", "${MISSING:-${REPO:-x}}:v1"]
    for image in images:
        report = audit_compose({"services": {"m": {"image": image}}}, APPS, str(tmp_path))
        assert report[0]["app"] == "meilisearch", image
    # An untrusted client's text never sees this machine's .env or environment, only its own defaults.
    monkeypatch.setenv("REPO", "getmeili/meilisearch")
    assert audit_compose({"services": {"m": {"image": "${REPO}:v1"}}}, APPS, None)[0]["app"] is None
    assert audit_compose({"services": {"m": {"image": images[0]}}}, APPS, None)[0]["app"] == "meilisearch"


def test_audit_resolves_environment_variables(tmp_path, monkeypatch):
    from phonehome.cli import audit_compose
    for name in ("NO_ANALYTICS", "MEILI_NO_ANALYTICS", "X_UNSET"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / ".env").write_text("NO_ANALYTICS=true\n")

    def check(environment):
        svc = {"image": "getmeili/meilisearch", "environment": environment}
        return _fixed(audit_compose({"services": {"m": svc}}, APPS, str(tmp_path)))

    assert check({"MEILI_NO_ANALYTICS": "${X_UNSET:-true}"}) == [True]
    assert check({"MEILI_NO_ANALYTICS": "${NO_ANALYTICS}"}) == [True]
    assert check(["MEILI_NO_ANALYTICS=$NO_ANALYTICS"]) == [True]
    assert check({"MEILI_NO_ANALYTICS": "${NO_ANALYTICS:-false}"}) == [True]
    assert check({"MEILI_NO_ANALYTICS": "${X_UNSET}"}) == [False]
    assert check(["MEILI_NO_ANALYTICS"]) == [False]
    monkeypatch.setenv("MEILI_NO_ANALYTICS", "true")  # listed without a value: passed through from the shell
    assert check(["MEILI_NO_ANALYTICS"]) == [True]
    assert check({"MEILI_NO_ANALYTICS": None}) == [True]


def test_interpolate():
    from phonehome.cli import interpolate
    v = {"A": "1", "E": ""}
    cases = {"$A": "1", "${A}x": "1x", "${E:-d}": "d", "${E-d}": "", "${N-d}": "d", "${A:+y}": "y", "${N:+y}": "",
             "$$A": "$A", "$${A}": "${A}", "${N:-${A}}": "1", "cost 5$": "cost 5$", "${broken": "${broken"}
    assert {k: interpolate(k, v) for k in cases} == cases


def test_env_file_comments_quotes_and_export(tmp_path):
    from phonehome.cli import read_env_file
    f = tmp_path / "a.env"
    f.write_text("\ufeffexport A=true  # no telemetry\nB='x # y' # z\nC=a#b\nD=\n# E=1\n", encoding="utf-8")
    assert read_env_file(str(f)) == {"A": "true", "B": "x # y", "C": "a#b", "D": ""}


def test_match_app_prefers_the_exact_image():
    apps = [{"id": "bundle", "images": ["org/tool"]}, {"id": "own", "images": ["reg.io/org/tool"]}]
    assert match_app("reg.io/org/tool:1", apps)["id"] == "own"
    assert match_app("other.io/org/tool:1", apps)["id"] == "bundle"
    for app in ("radarr", "lidarr", "prowlarr", "whisparr", "sonarr"):
        assert match_app(f"lscr.io/linuxserver/{app}:latest", APPS)["id"] == app


def test_cli_audit_reports_unreadable_yaml(tmp_path, capsys):
    compose = tmp_path / "docker-compose.yml"
    for data in (b"services: {a: [}", b"\xff\xfe\x00"):
        compose.write_bytes(data)
        assert audit(str(compose), APPS) == 1
        assert "could not read" in capsys.readouterr().err


def test_audit_accepts_compose_merge_tags(tmp_path):
    compose = tmp_path / "docker-compose.yml"
    compose.write_text("services:\n  m:\n    image: getmeili/meilisearch\n    ports: !reset []\n"
                       "    environment: !override\n      MEILI_NO_ANALYTICS: 'true'\n")
    assert audit(str(compose), APPS) == 0


def test_audit_json_keeps_the_exit_code(tmp_path, capsys):
    compose = tmp_path / "docker-compose.yml"
    compose.write_text("services:\n  m:\n    image: getmeili/meilisearch\n")
    assert audit(str(compose), APPS, as_json=True) == 2
    assert json.loads(capsys.readouterr().out)[0]["app"] == "meilisearch"


def test_site_never_suggests_a_pypi_package():
    """The project is not on PyPI, so `pipx run phonehome` would fail, or run whoever takes the name."""
    from phonehome.site import render
    assert "pipx run phonehome" not in render([])


def test_site_draws_the_list_in_batches():
    """Ten thousand cards at once froze the page; a link to one app must still find it."""
    from phonehome.site import render
    page = render([])
    assert "shown.slice(0,limit)" in page and 'id="more"' in page
    assert "onhashchange=openHash" in page


def _site(tmp_path_factory, cache={}):
    from phonehome import build
    if "out" not in cache:
        cache["out"] = tmp_path_factory.mktemp("site")
        build.main(str(cache["out"]))
    return cache["out"]


def test_home_page_can_be_read_without_the_script(tmp_path_factory):
    """Crawlers and assistants mostly read the raw HTML, and the page used to carry 6 MB of data and an empty list."""
    page = (_site(tmp_path_factory) / "index.html").read_text()
    assert len(page) < 300_000
    assert page.split("<script>")[0].count('<article class="card') == 40 and "<h1>Does your self-hosted app phone home?</h1>" in page
    assert '<link rel="canonical" href="https://phonehome-nine.vercel.app/">' in page
    assert "fetch('apps.json')" in page


def test_app_pages_match_the_registry(tmp_path_factory):
    out = _site(tmp_path_factory)
    apps = json.loads((out / "apps.json").read_text())
    paged = {a["id"] for a in apps if "page" in a}
    assert paged == {p.stem for p in (out / "apps").glob("*.html")}
    page = (out / "apps" / "grafana.html").read_text()
    assert "Does Grafana phone home?" in page and "GF_ANALYTICS_REPORTING_ENABLED" in page and "stats.grafana.org" in page
    assert '<link rel="canonical" href="https://phonehome-nine.vercel.app/apps/grafana.html">' in page
    # nothing recorded, or an update check nobody can switch off: no page, so no near-empty pages in search results
    assert not any(a["status"] == "clean" and "page" in a for a in apps)
    titles = set()
    for p in (out / "apps").glob("*.html"):
        text = p.read_text()
        title = re.search(r"<title>(.*?)</title>", text).group(1)
        assert title not in titles, title
        titles.add(title)
        assert len(re.search(r'name="description" content="(.*?)"', text).group(1)) >= 50, p
        json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', text, re.S).group(1))


def test_every_app_page_is_linked_and_in_the_sitemap(tmp_path_factory):
    out = _site(tmp_path_factory)
    names = {p.name for p in (out / "apps").glob("*.html")}
    assert set(re.findall(r'href="apps/([^"]+)"', (out / "all-apps.html").read_text())) == names
    locs = re.findall(r"<loc>(.*?)</loc>", (out / "sitemap.xml").read_text())
    assert {u.rsplit("/", 1)[1] for u in locs if "/apps/" in u} == names and "https://phonehome-nine.vercel.app/" in locs
    for p in (out / "apps").glob("*.html"):  # the related links point at pages that exist
        assert set(re.findall(r'<li><a href="([^"/]+\.html)"', p.read_text())) <= names
    assert "Sitemap: https://phonehome-nine.vercel.app/sitemap.xml" in (out / "robots.txt").read_text()
    assert "/mcp" in (out / "llms.txt").read_text()
    assert (out / "og.png").exists()


def test_app_page_escapes_and_says_when_there_is_no_switch():
    from phonehome.registry import public, switches
    from phonehome.site import render_app
    app = {"id": "x", "name": "<b>X</b>", "category": "Media", "repo": "https://example.org/x", "verified": "2026-12-01", "notes": "</script><i>",
           "calls": [{"type": "telemetry", "default": "on", "destinations": ["t.example.org"], "sends": "a & b", "optout": {"config": ["none found"]},
                      "sources": ["https://example.org/s"]}]}
    assert switches(app["calls"][0]) == ([], [("config", "none found")])
    page = render_app(public(app), [])
    assert "<b>X" not in page and "</script><i>" not in page
    assert "No switch found." in page and "how to turn it off" not in page
