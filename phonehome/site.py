"""Render the static site: the searchable list, a page per app worth one, and what crawlers and assistants read
(no build tools, no requests to other hosts)."""
import json, html, datetime, re
from urllib.parse import unquote
from .registry import STATUS_ORDER, STATUS_LABEL, SITE_URL, switches

FIRST = 40  # cards already in the HTML; the script fetches the rest

CSS = """
:root{--bg:#0f1115;--fg:#e6e6e6;--mut:#9aa0a6;--card:#171a21;--line:#2a2f3a;--on:#ff6b6b;--prompt:#ffb347;--ext:#c084fc;--upd:#4fc3f7;--optin:#9ccc65;--clean:#66bb6a;--link:#8ab4f8}
@media (prefers-color-scheme: light){:root{--bg:#fafafa;--fg:#1b1b1b;--mut:#5f6368;--card:#fff;--line:#e0e0e0;--link:#1a56db}}
*{box-sizing:border-box}body{margin:0;font:15px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--fg)}
a{color:var(--link)}main{max-width:1100px;margin:0 auto;padding:24px 16px 64px}
header h1{margin:0 0 4px;font-size:28px}header p{margin:0;color:var(--mut)}
.stats{display:flex;gap:10px;flex-wrap:wrap;margin:18px 0}.stat{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px 14px;cursor:pointer;font:inherit;color:inherit;text-align:left}
.stat b{display:block;font-size:22px}.stat.active{outline:2px solid var(--link)}
.controls{display:flex;gap:10px;flex-wrap:wrap;margin:10px 0 18px}input,select{font:inherit;padding:8px 10px;border-radius:6px;border:1px solid var(--line);background:var(--card);color:var(--fg)}
input{flex:1;min-width:220px}
.card{background:var(--card);border:1px solid var(--line);border-left:5px solid var(--line);border-radius:8px;padding:14px 16px;margin:10px 0;overflow-wrap:anywhere}
.card.telemetry-on{border-left-color:var(--on)}.card.prompt{border-left-color:var(--prompt)}.card.external{border-left-color:var(--ext)}.card.update-check{border-left-color:var(--upd)}.card.opt-in{border-left-color:var(--optin)}.card.clean{border-left-color:var(--clean)}
.card h2{margin:0;font-size:18px;display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}.card h2 small{color:var(--mut);font-weight:normal;font-size:13px}
.badge{display:inline-block;font-size:12px;padding:2px 8px;border-radius:999px;border:1px solid var(--line);color:var(--mut)}
.badge.telemetry-on{color:var(--on);border-color:var(--on)}.badge.prompt{color:var(--prompt);border-color:var(--prompt)}.badge.external{color:var(--ext);border-color:var(--ext)}.badge.update-check{color:var(--upd);border-color:var(--upd)}.badge.opt-in,.badge.clean{color:var(--clean);border-color:var(--clean)}
.call{margin:10px 0 0;padding:10px 12px;border:1px solid var(--line);border-radius:6px}.call .t{font-weight:600}.call .d{color:var(--mut);font-size:13px}
code,pre{font:13px/1.45 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;background:rgba(127,127,127,.12);border-radius:4px}code{padding:1px 5px}pre{padding:8px 10px;overflow:auto;margin:6px 0 0;white-space:pre-wrap}
.row{display:flex;gap:16px;flex-wrap:wrap;margin-top:6px}.row>div{flex:1 1 240px;min-width:0}
.srcs{font-size:12px;color:var(--mut);margin-top:6px;word-break:break-all}.notes{color:var(--mut);font-size:13px;margin-top:8px}
.dl{display:flex;gap:10px;flex-wrap:wrap;margin:6px 0 0}.dl a{background:var(--card);border:1px solid var(--line);border-radius:6px;padding:6px 10px;text-decoration:none;font-size:13px}
footer{color:var(--mut);font-size:13px;margin-top:40px;border-top:1px solid var(--line);padding-top:12px}
.hidden{display:none!important}#more{display:block;margin:18px auto;font:inherit;padding:10px 18px;border-radius:6px;border:1px solid var(--line);background:var(--card);color:var(--fg);cursor:pointer}.empty{color:var(--mut);padding:20px;text-align:center}
.page{max-width:820px}main h2{font-size:20px;margin:32px 0 8px}.card h2{margin:0}h3{display:inline;font-size:15px;margin:0}.lead{font-size:18px;color:var(--fg)!important;margin:8px 0!important}
.crumbs{font-size:13px;color:var(--mut);margin-bottom:18px}.d{color:var(--mut);font-size:13px}.cols{list-style:none;margin:0;padding:0;columns:260px;column-gap:24px}.cols li{padding:3px 0;break-inside:avoid;overflow-wrap:anywhere}.use p{margin:0}
.copy{font-size:12px;cursor:pointer;margin-left:6px;background:none;border:1px solid var(--line);color:var(--mut);border-radius:4px;padding:1px 6px}
"""

JS = r"""
let apps = [];
const LABEL = __LABELS__;
const TYPE = {telemetry:'Usage telemetry',crash_report:'Crash / error reports',update_check:'Update check',external_asset:'Third-party asset',cloud_feature:'Vendor cloud feature'};
const DEF = {on:'on by default',off:'off by default (opt-in)',prompt:'asked on first run'};
const dec = s => { try { return decodeURIComponent(s); } catch (e) { return s; } };
const esc = s => String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const PAGE = 100;  // drawing every app at once freezes the page
let status='all', q='', cat='all', limit=PAGE;
function optout(o){ if(!o) return ''; let h='';
  if(o.env&&o.env.length) h+='<div><div class="d">Environment</div><pre>'+o.env.map(esc).join('\n')+'</pre></div>';
  if(o.config) h+='<div><div class="d">Config</div><pre>'+esc(o.config)+'</pre></div>';
  if(o.cli) h+='<div><div class="d">CLI</div><pre>'+esc(o.cli)+'</pre></div>';
  if(o.ui) h+='<div><div class="d">UI</div><div>'+esc(o.ui)+'</div></div>';
  return '<div class="row">'+h+'</div>'; }
function card(a){
  const calls=(a.calls||[]).map(c=>`<div class="call"><span class="t">${esc(TYPE[c.type]||c.type)}</span> <span class="badge ${c.default==='on'?(c.type==='telemetry'||c.type==='crash_report'?'telemetry-on':'external'):(c.default==='prompt'?'prompt':'opt-in')}">${esc(DEF[c.default]||c.default)}</span>
    ${c.destinations&&c.destinations.length?'<span class="d"> → '+c.destinations.map(esc).join(', ')+'</span>':''}
    <div>${esc(c.sends)}${c.frequency?' <span class="d">('+esc(c.frequency)+')</span>':''}</div>
    ${c.default==='off'?'':optout(c.optout)}
    <div class="srcs">Sources: ${(c.sources||[]).map(s=>'<a href="'+esc(s)+'" target="_blank" rel="noopener">'+esc(s.replace(/^https?:\/\//,''))+'</a>').join(' · ')}</div></div>`).join('');
  const envs=(a.env_optouts||[]).map(e=>e.name+'='+e.value);
  return `<article class="card ${a.status}" id="${esc(a.id)}"><h2>${a.page?'<a href="apps/'+esc(a.id)+'.html">'+esc(a.name)+'</a>':esc(a.name)} <span class="badge ${a.status}">${esc(a.status_label)}</span> <small>${esc(a.category)} · <a href="${esc(a.repo)}" target="_blank" rel="noopener">repo</a> · verified ${esc(a.verified)}</small></h2>
    ${envs.length?'<div class="d" style="margin-top:6px">Quick opt-out: <code>'+envs.map(esc).join('</code> <code>')+'</code><button class="copy" data-c="'+esc(envs.join('\n'))+'">copy</button></div>':''}
    ${calls||'<div class="notes">No outbound calls recorded.'+((a.sources&&a.sources.length)?' Checked: '+a.sources.map(s=>'<a href="'+esc(s)+'" target="_blank" rel="noopener">'+esc(dec(s).replace(/^https?:\/\//,''))+'</a>').join(' · '):'')+'</div>'}
    ${a.notes?'<div class="notes">'+esc(a.notes)+'</div>':''}</article>`; }
function render(){
  const list=document.getElementById('list'); const qq=q.trim().toLowerCase();
  const shown=apps.filter(a=>(status==='all'||a.status===status)&&(cat==='all'||a.category===cat)&&(!qq||(a.name+' '+a.id+' '+(a.images||[]).join(' ')+' '+a.category).toLowerCase().includes(qq)));
  if(qq) shown.sort((a,b)=>(b.id===qq)-(a.id===qq));
  list.innerHTML=shown.slice(0,limit).map(card).join('')||'<div class="empty">No apps match. Missing one? Open an issue or PR.</div>';
  const more=document.getElementById('more'), left=shown.length-limit;
  more.classList.toggle('hidden',left<=0); more.textContent='Show '+Math.min(PAGE,left)+' more';
  document.getElementById('count').textContent=shown.length+' of '+apps.length+' apps';
  document.querySelectorAll('.stat').forEach(s=>{const on=s.dataset.s===status;s.classList.toggle('active',on);s.setAttribute('aria-pressed',on);});
}
const fresh=()=>{limit=PAGE;if(apps.length)render();};
document.getElementById('list').onclick=e=>{const b=e.target.closest('.copy');if(!b)return;navigator.clipboard.writeText(b.dataset.c);b.textContent='copied';setTimeout(()=>b.textContent='copy',1200);};
document.getElementById('more').onclick=()=>{const from=limit;limit+=PAGE;render();const next=document.getElementById('list').children[from];if(next){next.tabIndex=-1;next.focus({preventScroll:true});}};
document.querySelectorAll('.stat').forEach(s=>s.onclick=()=>{status=s.dataset.s;fresh();});
const box=document.getElementById('q');
box.oninput=()=>{q=box.value;fresh();};
document.getElementById('cat').onchange=e=>{cat=e.target.value;fresh();};
function openHash(){const id=dec(location.hash.slice(1));if(!apps.some(a=>a.id===id))return false;q=box.value=id;status=cat='all';document.getElementById('cat').value='all';fresh();document.getElementById(id).scrollIntoView();return true;}
window.onhashchange=openHash;
// The first cards are already in the page, so the full list (several MB) loads after it is readable.
const count=document.getElementById('count'); count.textContent='Loading all apps…';
fetch('apps.json').then(r=>{if(!r.ok)throw r.status;return r.json();}).then(all=>{apps=all;if(q||!openHash())render();})
  .catch(()=>{count.textContent='The full list did not load. Reload to search it.';});
"""

TYPE = {"telemetry": "Usage telemetry", "crash_report": "Crash / error reports", "update_check": "Update check",
        "external_asset": "Third-party asset", "cloud_feature": "Vendor cloud feature"}
DEF = {"on": "on by default", "off": "off by default (opt-in)", "prompt": "asked on first run"}
KIND = {"env": "Environment", "config": "Config", "cli": "CLI", "ui": "UI"}
ICON = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'%3E%3Ctext y='.9em' font-size='90'%3E%E2%98%8E%3C/text%3E%3C/svg%3E"
REPO = "https://github.com/12burb/phonehome"
esc = lambda s: html.escape("" if s is None else str(s))


def _head(title, desc, path, ld, root=""):
    """The <head> every page shares. `root` is the relative way back to the site root."""
    url = SITE_URL + path
    ld = json.dumps({"@context": "https://schema.org", "@graph": ld}, ensure_ascii=False).replace("<", "\\u003c")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{esc(url)}">
<meta property="og:type" content="website"><meta property="og:site_name" content="phonehome">
<meta property="og:title" content="{esc(title)}"><meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{esc(url)}"><meta property="og:image" content="{SITE_URL}og.png">
<meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">
<meta property="og:image:alt" content="phonehome: does your self-hosted app phone home?">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="{ICON}">
<script type="application/ld+json">{ld}</script>
<style>{CSS}</style></head>
"""


def _src_link(u):
    return f'<a href="{esc(u)}" target="_blank" rel="noopener">{esc(unquote(u).split("://", 1)[-1])}</a>'


def _call(c, level=""):
    """One outbound call, the same markup as card() in the script."""
    cls = ("telemetry-on" if c["type"] in ("telemetry", "crash_report") else "external") if c["default"] == "on" else (
        "prompt" if c["default"] == "prompt" else "opt-in")
    label = f'<span class="t">{esc(TYPE[c["type"]])}</span>'
    out = f'<div class="call">{f"<{level}>{label}</{level}>" if level else label} <span class="badge {cls}">{DEF[c["default"]]}</span>'
    if c.get("destinations"):
        out += f'<span class="d"> → {esc(", ".join(c["destinations"]))}</span>'
    out += f'<div>{esc(c["sends"])}' + (f' <span class="d">({esc(c["frequency"])})</span>' if c.get("frequency") else "") + "</div>"
    if c["default"] != "off":
        real, remarks = switches(c)
        rows = {}
        for kind, text in real:
            rows.setdefault(kind, []).append(text)
        out += '<div class="row">' + "".join(
            f'<div><div class="d">{KIND[k]}</div><pre>{esc(chr(10).join(v))}</pre></div>' for k, v in rows.items()) + "</div>" if rows else ""
        for _, text in remarks:
            plain = text.strip().lower() in ("none found", "no switch found")
            out += '<div class="notes">No switch found.</div>' if plain else f'<div class="notes">No switch: {esc(text)}</div>'
    return out + f'<div class="srcs">Sources: {" · ".join(_src_link(s) for s in c.get("sources") or [])}</div></div>'


def _card(a):
    """A list card for the HTML that search engines, assistants and slow connections read before the script runs."""
    name = f'<a href="apps/{esc(a["id"])}.html">{esc(a["name"])}</a>' if "page" in a else esc(a["name"])
    envs = "".join(f' <code>{esc(e["name"])}={esc(e["value"])}</code>' for e in a["env_optouts"])
    return (f'<article class="card {a["status"]}" id="{esc(a["id"])}"><h2>{name} <span class="badge {a["status"]}">{esc(a["status_label"])}</span> '
            f'<small>{esc(a["category"])} · <a href="{esc(a["repo"])}" target="_blank" rel="noopener">repo</a> · verified {esc(a["verified"])}</small></h2>'
            + (f'<div class="d" style="margin-top:6px">Quick opt-out:{envs}</div>' if envs else "") + "".join(_call(c) for c in a["calls"])
            + (f'<div class="notes">{esc(a["notes"])}</div>' if a.get("notes") else "") + "</article>")


def _verdict(a):
    """(page title, one-sentence answer) for an app's page, by status."""
    n = a["name"]
    can_stop = any(switches(c)[0] for c in a["calls"] if c["default"] != "off")
    return {
        "telemetry-on": (f"{n} telemetry: what it sends" + (" and how to turn it off" if can_stop else " by default"),
                         f"Yes. {n} sends usage or crash data by default."),
        "prompt": (f"{n} telemetry: what it asks to send and how to say no", f"Only if you agree. {n} asks about telemetry when you set it up."),
        "external": (f"{n}: third-party requests" + (" and how to turn them off" if can_stop else " it makes by default"),
                     f"In part. {n} makes requests to third-party services by default."),
        "update-check": (f"{n} update check: what it contacts and how to turn it off", f"Only to look for updates. No usage telemetry was found in {n}."),
        "opt-in": (f"{n} telemetry is off by default: what it sends if enabled", f"Not by default. {n} has telemetry, but it stays off until you turn it on."),
    }[a["status"]]


def render_app(a, paged):
    """One app's page: what it sends, where, and the switch that stops it."""
    title, answer = _verdict(a)
    n, envs = a["name"], a["env_optouts"]
    hosts = sorted({h for c in a["calls"] if c["default"] != "off" for h in c.get("destinations") or []})
    named = hosts if len(hosts) <= 4 else hosts[:3] + [f"{len(hosts) - 3} more hosts"]
    lead = answer + (f" It contacts {', '.join(named[:-1])}{' and ' if named[1:] else ''}{named[-1]}." if hosts else "")
    first = next((t for c in a["calls"] if c["default"] != "off" for _, t in switches(c)[0]), None)
    desc = lead + (f" Turn it off with {envs[0]['name']}={envs[0]['value']}." if envs else f" To turn it off: {first}." if first else "")
    desc = " ".join(desc.split())
    if len(desc) > 160:
        desc = desc[:157].rsplit(" ", 1)[0] + "..."
    path = f"apps/{a['id']}.html"
    ld = [{"@type": "TechArticle", "headline": title, "description": desc, "url": SITE_URL + path, "dateModified": str(a["verified"]),
           "inLanguage": "en", "isPartOf": {"@id": SITE_URL + "#website"},
           "about": {"@type": "SoftwareApplication", "name": n, "url": a["repo"], "applicationCategory": a["category"]}},
          {"@type": "BreadcrumbList", "itemListElement": [
              {"@type": "ListItem", "position": 1, "name": "phonehome", "item": SITE_URL},
              {"@type": "ListItem", "position": 2, "name": "All apps", "item": SITE_URL + "all-apps.html"},
              {"@type": "ListItem", "position": 3, "name": n}]}]
    compose = ""
    if envs:
        svc = (a.get("images") or [a["id"]])[0]
        seen = dict.fromkeys(f'      {e["name"]}: "{e["value"]}"' for e in envs)
        text = f"services:\n  {a['id']}:\n    image: {svc}\n    environment:\n" + "\n".join(seen) if a.get("images") else \
            "\n".join(dict.fromkeys(f"{e['name']}={e['value']}" for e in envs))
        compose = (f"<h2>How to turn it off{' in docker-compose' if a.get('images') else ''}</h2>"
                   f"<p>Set {'this' if len(seen) == 1 else 'these'} for the {esc(n)} {'service' if a.get('images') else 'process'}:</p><pre>{esc(text)}</pre>")
    same = [b for b in paged if b["category"] == a["category"] and b["id"] != a["id"] and a["category"] != "Self-hosted"]
    i = next((k for k, b in enumerate(same) if b["name"].lower() > n.lower()), 0)  # the next few by name, so links spread evenly
    near = (same[i:] + same[:i])[:8]
    related = (f"<h2>Other {esc(a['category'])} apps</h2><ul class=\"cols\">" + "".join(
        f'<li><a href="{esc(b["id"])}.html">{esc(b["name"])}</a> <span class="d">{esc(b["status_label"])}</span></li>' for b in near) + "</ul>") if near else ""
    full = title + " | phonehome"
    return _head(full if len(full) <= 65 else title, desc, path, ld) + f"""<body><main class="page"><nav class="crumbs"><a href="../">phonehome</a> › <a href="../all-apps.html">All apps</a> › {esc(n)}</nav>
<header><h1>Does {esc(n)} phone home?</h1><p class="lead">{esc(lead)}</p>
<p><span class="badge {a["status"]}">{esc(a["status_label"])}</span> <span class="d">{esc(a["category"])} · <a href="{esc(a["repo"])}" rel="noopener">source code</a> · checked {esc(a["verified"])}</span></p></header>
{compose}
<h2>What {esc(n)} sends out</h2>
{"".join(_call(c, "h3") for c in a["calls"])}
{f'<p class="notes">{esc(a["notes"])}</p>' if a.get("notes") else ""}
<p class="notes">Defaults are those of the upstream release on the date above, read from the linked source or documentation. Your version or package may differ. Something wrong? <a href="{REPO}/blob/main/data/apps/{esc(a["id"])}.yaml">Correct this entry</a>.</p>
{related}
<h2>Check the rest of your stack</h2>
<p>This prints the opt-outs your compose file is missing: <code>uvx --from git+{REPO} phonehome audit docker-compose.yml</code></p>
<p class="dl"><a href="../">Search every app</a><a href="../api/v1/apps/{esc(a["id"])}.json">This entry as JSON</a><a href="../blocklists/telemetry.domains.txt">Telemetry blocklist</a></p>
<footer>Not affiliated with {esc(n)}. MIT licensed, <a href="{REPO}">source on GitHub</a>.</footer></main></body></html>
"""


def render_directory(apps):
    """Plain links to every app page, by category, so people and crawlers can reach them all without the script."""
    paged = [a for a in apps if "page" in a]
    cats = {}
    for a in paged:
        cats.setdefault(a["category"], []).append(a)
    title, desc = "Self-hosted apps that phone home, by category | phonehome", (
        f"{len(paged):,} self-hosted apps that send telemetry, call third parties or check for updates, each with what it sends and how to turn it off.")
    body = "".join(f'<h2 id="{esc(re.sub("[^a-z0-9]+", "-", c.lower()).strip("-"))}">{esc(c)}</h2><ul class="cols">' + "".join(
        f'<li><a href="apps/{esc(a["id"])}.html">{esc(a["name"])}</a> <span class="d">{esc(a["status_label"])}</span></li>'
        for a in sorted(cats[c], key=lambda a: a["name"].lower())) + "</ul>" for c in sorted(cats, key=str.lower))
    ld = [{"@type": "CollectionPage", "name": title, "description": desc, "url": SITE_URL + "all-apps.html", "isPartOf": {"@id": SITE_URL + "#website"}}]
    return _head(title, desc, "all-apps.html", ld) + f"""<body><main><nav class="crumbs"><a href="./">phonehome</a> › All apps</nav>
<header><h1>Self-hosted apps that phone home</h1><p>{esc(desc)} Apps where nothing was found, or that only check for updates with no switch, are in the <a href="./">full searchable list</a> of {len(apps):,}.</p></header>
{body}</main></body></html>
"""


def sitemap(paged):
    today = datetime.date.today().isoformat()
    urls = [("", today), ("all-apps.html", today)] + [(f"apps/{a['id']}.html", str(a["verified"])) for a in paged]
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + "".join(
        f"  <url><loc>{esc(SITE_URL + p)}</loc><lastmod>{d}</lastmod></url>\n" for p, d in urls) + "</urlset>\n")


def llms_txt(apps, api):
    """llms.txt: where an AI assistant should look things up instead of reading the web page."""
    return f"""# phonehome

> A registry of what {len(apps):,} self-hosted apps send out of your network by default (usage telemetry, crash reports, update checks, third-party requests) and the exact switch that turns each one off. Every entry links to the source code or documentation it was read from. Free, MIT, no key.

Use it to answer "does X phone home?", "how do I disable telemetry in X?", "what is this domain in my Pi-hole log?" and "which opt-outs is my docker-compose file missing?". "No outbound calls found" means nothing was found in the files that were read. It is not a network capture. Say so, and give the entry's `verified` date, when you quote one.

## Look something up

- [MCP server]({SITE_URL}mcp): streamable HTTP, no sign-in. Tools: lookup_app, search_apps, lookup_host, audit_compose, blocklist, registry_summary
- [One app as JSON]({api}/apps/grafana.json): replace `grafana` with the app's id
- [Every id, name and status]({api}/index.json)
- [Which apps contact a host]({api}/hosts.json)
- [Container image to app id]({api}/images.json)
- [OpenAPI description]({api}/openapi.json)

## Pages

- [Search every app]({SITE_URL})
- [All apps with a page, by category]({SITE_URL}all-apps.html)
- [Example: Grafana]({SITE_URL}apps/grafana.html)

## Block or audit

- [Telemetry domains for Pi-hole, Blocky and Technitium]({SITE_URL}blocklists/telemetry.domains.txt)
- [The same list for AdGuard Home and uBlock Origin]({SITE_URL}blocklists/telemetry.adguard.txt)
- [Command line, data format and how entries are checked]({REPO}#readme)
"""


def render(apps):
    today = datetime.date.today().isoformat()
    counts = {s: sum(1 for a in apps if a["status"] == s) for s in STATUS_ORDER}
    cats = sorted({a["category"] for a in apps}, key=str.lower)
    stats = f'<button type="button" class="stat" data-s="all"><b>{len(apps)}</b>apps</button>' + "".join(
        f'<button type="button" class="stat" data-s="{s}"><b>{counts[s]}</b>{html.escape(STATUS_LABEL[s])}</button>' for s in STATUS_ORDER if counts[s])
    opts = '<option value="all">All categories</option>' + "".join(f'<option>{html.escape(c)}</option>' for c in cats)
    js = JS.replace("__LABELS__", json.dumps(STATUS_LABEL))
    n = f"{len(apps) // 1000 * 1000:,}+" if len(apps) >= 1000 else str(len(apps))
    title = "Does your self-hosted app phone home? Telemetry opt-outs"
    desc = f"Look up {n} self-hosted apps: what each one sends out by default, from telemetry to update checks, and the setting that turns it off."
    dist = [{"@type": "DataDownload", "encodingFormat": t, "contentUrl": SITE_URL + u} for t, u in (
        ("application/json", "apps.json"), ("text/plain", "blocklists/telemetry.domains.txt"))]
    ld = [{"@type": "WebSite", "@id": SITE_URL + "#website", "name": "phonehome", "url": SITE_URL, "inLanguage": "en"},
          {"@type": "Dataset", "name": "phonehome: telemetry and outbound calls of self-hosted apps", "description": desc +
           " Each record lists the destinations, what is sent, how often, the opt-out and the source it was read from.",
           "url": SITE_URL, "dateModified": today, "license": "https://opensource.org/license/mit", "isAccessibleForFree": True,
           "creator": {"@type": "Person", "name": "12burb", "url": "https://github.com/12burb"}, "sameAs": REPO, "distribution": dist,
           "keywords": ["telemetry", "self-hosted", "opt-out", "privacy", "DNS blocklist", "docker compose"]}]
    return _head(title, desc, "", ld) + f"""<body><main><header><h1>Does your self-hosted app phone home?</h1><p>What each self-hosted app sends out of your network by default, and the exact switch that turns it off. Every entry links to the source code or documentation it was verified against. Generated {today}.</p></header>
<div class="stats">{stats}</div>
<div class="controls"><input id="q" type="search" placeholder="Search apps, images, categories…" aria-label="Search"><select id="cat" aria-label="Category">{opts}</select><span id="count" role="status" style="align-self:center;color:var(--mut)"></span></div>
<div class="dl"><span style="align-self:center;color:var(--mut)">Blocklists:</span>
<a href="blocklists/telemetry.hosts">telemetry.hosts</a><a href="blocklists/telemetry.adguard.txt">telemetry.adguard.txt</a><a href="blocklists/telemetry.domains.txt">telemetry.domains.txt (Pi-hole)</a>
<a href="blocklists/telemetry-and-updates.hosts">+update checks (hosts)</a><a href="blocklists/telemetry-and-updates.adguard.txt">+update checks (AdGuard)</a><a href="blocklists/telemetry-and-updates.domains.txt">+update checks (domains)</a><a href="apps.json">apps.json</a><a href="api/v1/index.json">JSON API</a><a href="{REPO}#mcp-server-for-ai-assistants">MCP server</a><a href="all-apps.html">All app pages</a></div>
<div id="list">{"".join(_card(a) for a in apps[:FIRST])}</div>
<button id="more" class="hidden" type="button"></button>
<section class="use"><h2>Disable telemetry across your docker-compose file</h2>
<p><code>uvx --from git+{REPO} phonehome audit docker-compose.yml</code> prints the opt-out variables your services are missing.</p>
<h2>Block telemetry in Pi-hole or AdGuard Home</h2>
<p>Add a blocklist above to your DNS filter. Treat it as a second layer: some apps retry or log errors when blocked, so prefer the opt-out switch.</p>
<h2>Ask from Claude, Cursor or another AI assistant</h2>
<p>Connect the free MCP server at <code>{SITE_URL}mcp</code>, or read the <a href="api/v1/index.json">JSON API</a>. No account or key.</p></section>
<footer>Status is derived from the recorded calls: anything that sends usage or crash data without being asked is “telemetry on by default”; apps that only fetch version information are “update check only”; “third-party requests” covers things like Gravatar or vendor-hosted map tiles that leak metadata but are not usage telemetry. Entries describe defaults in the upstream Docker image or default config at the verified date; your distribution or Helm chart may differ. Corrections and additions: open a pull request against <code>data/apps/</code>. Not affiliated with any listed project.</footer>
</main><script>{js}</script></body></html>"""
