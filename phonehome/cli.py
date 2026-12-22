"""phonehome CLI: audit a docker-compose file, list apps, show one app."""
import argparse, os, re, sys, json, yaml
from .registry import load_apps, validate, status_of, STATUS_LABEL

def norm_image(img):
    img = str(img).strip().lower()
    img = img.split("@")[0]
    # strip tag (but not registry port)
    name, _, tag = img.rpartition(":")
    if name and "/" not in tag:
        img = name
    if img.startswith("docker.io/"):
        img = img[len("docker.io/"):]
    if img.startswith("library/"):
        img = img[len("library/"):]
    return img

def match_app(image, apps):
    """The app whose image list names this image. An exact name wins over a match on the last path parts
    (`quay.io/grafana/grafana` for `grafana/grafana`), whatever order the registry is in."""
    n = norm_image(image)
    partial = None
    for app in apps:
        for pat in app.get("images") or []:
            p = norm_image(pat)
            if n == p:
                return app
            if partial is None and n.endswith("/" + p):
                partial = app
    return partial


class _ComposeLoader(yaml.SafeLoader):
    """SafeLoader that also accepts Compose's merge tags, which plain YAML loaders reject."""


_ComposeLoader.add_constructor("!reset", lambda loader, node: None)


def _override(loader, node):
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node, deep=True)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node, deep=True)
    return loader.construct_scalar(node)


_ComposeLoader.add_constructor("!override", _override)


def load_compose(stream):
    """Parse compose YAML text or an open file; raises yaml.YAMLError on bad input."""
    return yaml.load(stream, Loader=_ComposeLoader)  # noqa: S506 - a SafeLoader subclass


# ${NAME}, ${NAME:-default}, ${NAME-default}, ${NAME:?error}, ${NAME:+other}, $NAME and the $$ escape.
# The braces form matches the innermost expression, so nested defaults resolve from the inside out.
_VAR_RE = re.compile(r"\$\$|\$\{([A-Za-z_]\w*)(?:(:?[-?+])([^{}]*))?\}|\$([A-Za-z_]\w*)")
_MAX_NESTING = 5


def interpolate(value, variables):
    """Substitute Compose variables the way `docker compose` does; an unset variable becomes an empty string."""
    def sub(m):
        if m.group(0) == "$$":
            return m.group(0)  # unescaped once, at the end
        name = m.group(1) or m.group(4)
        op, arg = m.group(2) or "", m.group(3) or ""
        current = variables.get(name)
        present = bool(current) if op.startswith(":") else current is not None
        if op.endswith("+"):
            return arg if present else ""
        if op.endswith("-"):
            return current if present else arg
        return current or ""

    for _ in range(_MAX_NESTING):
        new = _VAR_RE.sub(sub, value)
        if new == value:
            break
        value = new
    return value.replace("$$", "$")


def _unquote_env(value):
    """The value part of an env-file line: quotes removed, or an unquoted value without its trailing comment."""
    value = value.strip()
    if value[:1] in ("'", '"'):
        end = value.find(value[0], 1)
        return value[1:end] if end > 0 else value[1:]
    return re.split(r"\s#", value, maxsplit=1)[0].strip()


def read_env_file(path):
    env = {}
    if os.path.isfile(path):
        with open(path, encoding="utf-8-sig", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, _, v = line.partition("=")
                env[re.sub(r"^export\s+", "", k).strip()] = _unquote_env(v)
    return env

_SCALARS = (str, int, float, bool)


def _scalar(v):
    """Compose values we compare must be plain scalars; nested (possibly aliased) YAML is ignored, never stringified."""
    return isinstance(v, _SCALARS) or v is None


def env_of(service, compose_dir, variables=None):
    """Environment of one service: env_file entries (read from compose_dir; skipped when compose_dir is None)
    overridden by `environment`. `variables` fills ${VAR} references and names listed without a value."""
    variables = variables or {}
    env = {}
    files = service.get("env_file") or []
    if isinstance(files, (str, dict)):
        files = [files]
    if not isinstance(files, list) or compose_dir is None:
        files = []
    for f in files:
        path = f.get("path") if isinstance(f, dict) else f
        if not isinstance(path, str):
            continue
        env.update(read_env_file(os.path.join(compose_dir, interpolate(path, variables))))
    e = service.get("environment") or {}
    if isinstance(e, list):
        for item in e:
            if not isinstance(item, str):
                continue
            k, sep, v = item.partition("=")
            v = interpolate(v, variables) if sep else variables.get(k.strip(), "")
            env[k.strip()] = v.strip().strip('"').strip("'")
    elif isinstance(e, dict):
        for k, v in e.items():
            if _scalar(k) and _scalar(v):
                k = str(k).strip()
                env[k] = variables.get(k, "") if v is None else interpolate(str(v), variables).strip()
    return env

def same_value(actual, wanted):
    a, w = actual.strip().lower(), wanted.strip().lower()
    truthy = {"true", "1", "yes", "on"}
    falsy = {"false", "0", "no", "off"}
    if a == w:
        return True
    if a in truthy and w in truthy:
        return True
    if a in falsy and w in falsy:
        return True
    return False

def audit_compose(compose, apps, compose_dir="."):
    """Audit a parsed docker-compose mapping; returns a JSON-able report (one entry per service with an image).
    compose_dir is where env_file paths and the project's .env are read from; pass None to never read files or this
    machine's environment (e.g. when the compose text comes from an untrusted client). ${VAR:-default} references
    then resolve to their defaults."""
    services = compose.get("services") if isinstance(compose, dict) else None
    if not isinstance(services, dict):
        return []
    # Same precedence as docker compose: the shell's environment, then the project's .env file.
    variables = {} if compose_dir is None else {**read_env_file(os.path.join(compose_dir, ".env")), **os.environ}
    report = []
    for sname, svc in services.items():
        if not isinstance(svc, dict):
            continue
        image = svc.get("image")
        if not image or not _scalar(image):
            continue
        app = match_app(interpolate(str(image), variables), apps)
        if not app:
            report.append({"service": sname, "image": image, "app": None})
            continue
        env = env_of(svc, compose_dir, variables)
        findings = []
        if compose_dir is None and svc.get("env_file"):
            report_note = "env_file not read; put the opt-out under `environment` or audit locally with the CLI"
        else:
            report_note = None
        for call in app.get("calls") or []:
            if call.get("default") == "off":
                continue
            oo = call.get("optout") or {}
            envs = oo.get("env") or []
            fixable = [e for e in envs if "=" in e]
            if fixable:
                ok = False
                for e in fixable:
                    name, _, value = e.partition("=")
                    value = value.split(" (")[0].strip()
                    if name.strip() in env and same_value(env[name.strip()], value):
                        ok = True
                findings.append({"type": call["type"], "default": call["default"], "destinations": call.get("destinations") or [],
                                 "fixed": ok, "fix_env": [f.split(" (")[0] for f in fixable]})
            else:
                findings.append({"type": call["type"], "default": call["default"], "destinations": call.get("destinations") or [],
                                 "fixed": None, "fix_config": oo.get("config"), "fix_ui": oo.get("ui"), "fix_cli": oo.get("cli")})
        entry = {"service": sname, "image": image, "app": app["id"], "name": app["name"], "status": status_of(app), "findings": findings}
        if report_note:
            entry["note"] = report_note
        report.append(entry)
    return report

def format_report(report):
    """Human-readable audit text and exit code (2 = a default-on call has no opt-out set)."""
    exit_code, lines = 0, []
    for r in report:
        if not r["app"]:
            lines.append(f"  {r['service']:<22} {r['image']}  (not in registry)")
            continue
        lines.append(f"\n{r['service']}  ({r['name']}, {STATUS_LABEL[r['status']]})")
        if r.get("note"):
            lines.append(f"   note: {r['note']}")
        if not r["findings"]:
            lines.append("   no default-on outbound calls recorded")
        for f in r["findings"]:
            dest = ", ".join(f["destinations"]) or "-"
            if f["fixed"] is True:
                lines.append(f"   [ok]   {f['type']:<14} -> {dest}  (opt-out env present)")
            elif f["fixed"] is False:
                exit_code = 2
                lines.append(f"   [MISS] {f['type']:<14} -> {dest}")
                lines.append(f"          add: {' or '.join(f['fix_env'])}")
            else:
                lines.append(f"   [info] {f['type']:<14} -> {dest}  (no env switch; " + "; ".join(x for x in (f.get('fix_config'), f.get('fix_ui'), f.get('fix_cli')) if x) + ")")
    return "\n".join(lines) + "\n", exit_code

def audit(path, apps, as_json=False):
    try:
        with open(path, encoding="utf-8-sig") as fh:
            compose = load_compose(fh)
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
        print(f"phonehome: could not read {path}: {e}", file=sys.stderr)
        return 1
    if not isinstance(compose, dict) or not isinstance(compose.get("services"), dict):
        # An empty report would look like a clean bill of health.
        print(f"phonehome: {path} has no `services:` section, so there is nothing to audit", file=sys.stderr)
        return 1
    report = audit_compose(compose, apps, os.path.dirname(os.path.abspath(path)))
    text, code = format_report(report)
    print(json.dumps(report, indent=1) if as_json else text)
    return code

def main(argv=None):
    p = argparse.ArgumentParser(prog="phonehome", description="Does your self-hosted stack phone home?")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("audit", help="check a docker-compose.yml for missing telemetry opt-outs")
    a.add_argument("compose", nargs="?", default="docker-compose.yml")
    a.add_argument("--json", action="store_true")
    sub.add_parser("list", help="list all apps in the registry")
    s = sub.add_parser("show", help="show one app")
    s.add_argument("id")
    sub.add_parser("validate", help="validate the dataset")
    args = p.parse_args(argv)
    if args.cmd == "audit" and not os.path.isfile(args.compose):
        print(f"phonehome: {args.compose}: no such file (pass the path to your docker-compose.yml)", file=sys.stderr)
        return 1
    try:
        apps = load_apps()
    except OSError as e:  # no local data/ and the published API is unreachable
        print(f"phonehome: could not load the registry: {e}\n"
              "Set PHONEHOME_DATA to a local data/apps directory (e.g. a clone of the repo), "
              "or PHONEHOME_API to a reachable apps.json URL.", file=sys.stderr)
        return 1
    if args.cmd == "validate":
        errs = [e for app in apps for e in validate(app)]
        print("\n".join(errs) if errs else f"{len(apps)} apps OK")
        return 1 if errs else 0
    if args.cmd == "list":
        for app in sorted(apps, key=lambda x: x["name"].lower()):
            print(f"{app['id']:<16} {STATUS_LABEL[status_of(app)]:<34} {app['name']}")
        return 0
    if args.cmd == "show":
        for app in apps:
            if app["id"] == args.id:
                print(yaml.safe_dump({k: v for k, v in app.items() if not k.startswith('_')}, sort_keys=False, allow_unicode=True, width=100))
                return 0
        print("unknown app", args.id); return 1
    if args.cmd == "audit":
        return audit(args.compose, apps, args.json)

def run():
    """Console-script entry point: exits quietly when output is piped into e.g. `head`."""
    try:
        code = main()
        sys.stdout.flush()
    except BrokenPipeError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        code = 0
    sys.exit(code)

if __name__ == "__main__":
    run()
