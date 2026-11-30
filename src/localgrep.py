"""Shallow-clone repos and grep locally for phone-home indicators (code search is unreliable for OR queries)."""
import sys, os, subprocess, yaml, glob, collections
OUT = os.path.expanduser("~/research/tmp/verify")
PAT = r"telemetry|analytics|posthog|sentry\.io|sentry_dsn|segment\.(io|com)|mixpanel|plausible|api\.github\.com|releases/latest|update.?check|check.?for.?updates?|version.?check|phone.?home|heartbeat|umami|googletagmanager|matomo|scarf\.sh|amplitude|rudderstack|bugsnag|rollbar|datadoghq|newrelic|usage.?stat|usage.?report"
EXC = [":!*lock*", ":!*.min.js", ":!*.map", ":!*.svg", ":!*.po", ":!*.pot", ":!*.xlf", ":!**/node_modules/**", ":!**/vendor/**", ":!**/locale*/**", ":!**/lang/**", ":!**/i18n/**", ":!**/translations/**", ":!*.md", ":!*.mdx", ":!*.rst", ":!**/docs/**", ":!**/test*/**", ":!**/__tests__/**", ":!*_test.go", ":!*.snap", ":!CHANGELOG*", ":!**/fixtures/**"]
def run(id_, repo):
    d = os.path.join(OUT, id_)
    if not os.path.isdir(d):
        r = subprocess.run(["git", "clone", "-q", "--depth", "1", repo, d], capture_output=True, text=True, timeout=600)
        if r.returncode: return f"## {id_} CLONE FAILED {r.stderr.strip()[:150]}"
    r = subprocess.run(["git", "-C", d, "grep", "-I", "-i", "-c", "-E", PAT, "--", "."] + EXC, capture_output=True, text=True)
    rows = [l.rsplit(":", 1) for l in r.stdout.splitlines()]
    rows.sort(key=lambda x: -int(x[1]))
    open(os.path.join(OUT, id_ + ".hits"), "w").write(r.stdout)
    return f"## {id_} files={len(rows)}\n" + "\n".join(f"   {n:>4} {p}" for p, n in rows[:8])
if __name__ == "__main__":
    todo = []
    for a in sys.argv[1:]:
        if "=" in a: todo.append(a.split("=", 1))
    if "--or-clean" in sys.argv:
        for f in sorted(glob.glob("data/apps/*.yaml")):
            d = yaml.safe_load(open(f))
            if d.get("calls"): continue
            if any("github.com/search" in s and "+OR+" in s for s in d.get("sources") or []):
                todo.append((d["id"], d["repo"]))
    for id_, repo in todo:
        try: print(run(id_, repo), flush=True)
        except Exception as e: print(f"## {id_} ERR {e}", flush=True)
