"""Things that make a visitor want to join now: live stats and a countdown, a share page and image for every
verdict (so a result can be posted with a proper preview), a join page that takes a username, and a Hall of Fame."""
import html
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import ACTIVE_DAYS, REPO_URL, SITE
from .pipeline import read_json, write_json

JOIN_BASE = f"{REPO_URL}/new/main/profiles?filename="


def esc(t):
    return html.escape(str(t if t is not None else ""), quote=True)


def join_url(login="YOUR-USERNAME"):
    return f"{JOIN_BASE}{login}.json&value=%7B%22v%22%3A%201%7D"


# ------------------------------------------------------------------ founding developers

FOUNDING_CAP = 1000   # the first 1,000 members, invited ones included, by the time their file first landed


def founding_numbers(index):
    far = datetime.max.replace(tzinfo=timezone.utc)
    order = sorted(index, key=lambda l: (utc(index[l].get("j")) or far, l))
    return {l: i for i, l in enumerate(order[:FOUNDING_CAP], 1)}


def founding_bar(count, width=20):
    filled = round(width * min(count, FOUNDING_CAP) / FOUNDING_CAP)
    return "▰" * filled + "▱" * (width - filled)


def founding_badge_svg(n):
    right = f"🏅 Founding Developer #{n}"
    left = "Developer Spotlight"
    lw, rw = len(left) * 7 + 38, len(right) * 7 + 12
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{lw + rw}" height="24" role="img" aria-label="{esc(left)}: {esc(right)}">'
            '<defs><linearGradient id="g" x1="0" x2="1"><stop offset="0" stop-color="#fcd34d"/><stop offset="1" stop-color="#f59e0b"/></linearGradient></defs>'
            f'<rect width="{lw + rw}" height="24" rx="6" fill="#241a05"/>'
            f'<rect x="{lw}" width="{rw}" height="24" rx="6" fill="url(#g)"/><rect x="{lw}" width="8" height="24" fill="url(#g)"/>'
            '<g font-family="Verdana,Geneva,DejaVu Sans,sans-serif" font-size="11" text-anchor="middle">'
            f'<text x="{lw / 2}" y="16" fill="#fde68a">🔦 {esc(left)}</text>'
            f'<text x="{lw + rw / 2}" y="16" font-weight="bold" fill="#2b1c00">{esc(right)}</text></g></svg>')


# ------------------------------------------------------------------ live stats

def utc(text):
    try:
        t = datetime.fromisoformat((text or "").replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def stats(index, recs, fac, wins, today, now=None):
    now = now or datetime.now(timezone.utc)
    joins = sorted(t for t in (utc(e.get("j")) for e in index.values() if not e.get("seed")) if t)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    top = sorted((r for r in recs if not r.get("declined")), key=lambda r: (-r["overall"], r["login"]))[:1]
    return {
        "date": today,
        "joined_today": sum(1 for t in joins if t >= day_start),
        "last_join": joins[-1].isoformat() if joins else None,
        "judged_today": len(recs),
        "founding": min(len(index), FOUNDING_CAP), "founding_cap": FOUNDING_CAP,
        "next_reset": (day_start + timedelta(days=1)).isoformat(),
        "top": {"login": top[0]["login"], "score": top[0]["overall"], "title": top[0]["title"], "emoji": top[0]["emoji"]} if top else None,
        "categories": [{"name": f["name"], "emoji": f["emoji"], "login": r["login"], "score": sc["s"]} for f, r, sc in wins],
    }


STRIP_HTML = ('<div class="strip" id="strip" hidden><span id="st-join"></span><span id="st-reset"></span>'
              '<span id="st-top"></span></div>'
              '<form class="joinform" id="jf"><input id="jf-u" placeholder="your GitHub username" autocomplete="off" '
              'pattern="[A-Za-z0-9-]{1,39}" aria-label="GitHub username" required>'
              '<button type="submit">Get judged →</button></form>'
              '<p class="micro">One tiny pull request · your first verdict in about 10 minutes</p>')

STRIP_JS = """<script>
(function(){const q=s=>document.getElementById(s);
const f=q('jf');if(f)f.addEventListener('submit',e=>{e.preventDefault();const u=q('jf-u').value.trim().replace(/^@/,'');
  if(/^[A-Za-z0-9-]{1,39}$/.test(u))location.href='__JOIN__'+u+'.json&value=%7B%22v%22%3A%201%7D'});
const ago=t=>{const m=Math.max(0,Math.round((Date.now()-new Date(t))/60000));return m<2?'just now':m<60?m+' min ago':m<1440?Math.round(m/60)+' h ago':Math.round(m/1440)+' d ago'};
fetch('api/stats.json').then(r=>r.json()).then(s=>{
  const strip=q('strip');strip.hidden=false;
  q('st-join').textContent='🟢 '+s.joined_today+' joined today'+(s.last_join?' · last '+ago(s.last_join):'');
  const tick=()=>{let ms=new Date(s.next_reset)-Date.now();if(ms<0)ms=0;const h=Math.floor(ms/3600000),m=Math.floor(ms%3600000/60000);
    q('st-reset').textContent='⏳ today\\'s categories close in '+h+'h '+String(m).padStart(2,'0')+'m'};tick();setInterval(tick,30000);
  if(s.top)q('st-top').textContent='🎯 beat '+s.top.score+' to take #1 today';
}).catch(()=>{});})();
</script>"""

STRIP_CSS = """
.strip{display:flex;flex-wrap:wrap;gap:6px 18px;justify-content:center;margin:18px 0 4px;font:600 12.5px ui-monospace,Consolas,monospace;color:var(--dim)}
.joinform{display:flex;gap:8px;justify-content:center;margin:14px auto 0;max-width:460px;flex-wrap:wrap}
.joinform input{flex:1 1 200px;padding:11px 14px;border:1px solid var(--text);background:var(--panel);font:inherit;font-size:15px;border-radius:0;min-width:0}
.joinform button{padding:11px 20px;border:1px solid var(--a);background:var(--a);color:#fff;font:inherit;font-weight:600;cursor:pointer;border-radius:0}
.micro{font-size:12.5px;color:var(--dim);margin:8px 0 0}
.sharebar{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0 0}
.sharebar a,.sharebar button{padding:7px 14px;border:1px solid var(--text);background:var(--panel);color:var(--text);font:inherit;font-size:13px;cursor:pointer;text-decoration:none;border-radius:0}
.sharebar a:hover,.sharebar button:hover{background:var(--panel2)}
.streak{font-size:13px;color:var(--a);font-weight:600}
"""


# ------------------------------------------------------------------ share pages and images

def share_png_path(data, login):
    return Path(data) / "share" / login[:2] / f"{login}.png"


def share_text(rec):
    return f"{rec['emoji']} {rec['title']}: {rec['overall']}/100. An AI judged my GitHub profile README."


def share_page(login, rec, has_png):
    title = f"{rec['emoji']} {rec['title']} · @{login}"
    desc = f"Score {rec['overall']}/100. {rec['verdict']}"[:240]
    img = f"{SITE}/share/{login[:2]}/{login}.png" if has_png else f"{SITE}/og.png"
    target = f"{SITE}/u/?u={login}"
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{esc(title)}</title>'
            f'<link rel="icon" type="image/svg+xml" href="{SITE}/favicon.svg">'
            f'<meta name="description" content="{esc(desc)}"><link rel="canonical" href="{esc(target)}">'
            f'<meta property="og:type" content="website"><meta property="og:site_name" content="Developer Spotlight">'
            f'<meta property="og:title" content="{esc(title)}"><meta property="og:description" content="{esc(desc)}">'
            f'<meta property="og:image" content="{esc(img)}"><meta property="og:image:width" content="1200">'
            f'<meta property="og:image:height" content="630"><meta name="twitter:card" content="summary_large_image">'
            f'<meta name="twitter:title" content="{esc(title)}"><meta name="twitter:image" content="{esc(img)}">'
            f'<meta http-equiv="refresh" content="0; url={esc(target)}"></head>'
            f'<body><p><a href="{esc(target)}">{esc(title)}</a></p></body></html>')


def card_html(login, rec, uid):
    best = sorted(rec.get("scores") or [], key=lambda s: -s["s"])[:3]
    bars = "".join(f'<div class="b"><span>{esc(s["e"])} {esc(s["f"])}</span><i><u style="width:{s["s"]}%"></u></i><b>{s["s"]}</b></div>'
                   for s in best)
    return f"""<!doctype html><meta charset="utf-8"><style>
*{{box-sizing:border-box}}body{{margin:0;width:1200px;height:630px;background:#f2f1ed;color:#1c1b18;font-family:"Segoe UI",Helvetica,Arial,sans-serif;display:flex;align-items:center;justify-content:center}}
.f{{width:1110px;height:560px;border:2px solid #1c1b18;padding:44px 52px;display:flex;flex-direction:column;justify-content:space-between}}
.k{{font:600 20px ui-monospace,Consolas,monospace;letter-spacing:.14em;text-transform:uppercase;color:#a8451b}}
.top{{display:flex;gap:28px;align-items:center}}img{{width:120px;height:120px;border:2px solid #1c1b18;border-radius:6px}}
h1{{font-size:54px;line-height:1.05;margin:0;letter-spacing:-.02em}}.u{{font:600 24px ui-monospace,Consolas,monospace;color:#4a483f;margin-top:8px}}
.sc{{margin-left:auto;text-align:center;font:700 76px/1 "Segoe UI";color:#a8451b}}.sc small{{display:block;font:600 16px ui-monospace,Consolas,monospace;color:#4a483f;letter-spacing:.1em}}
p{{font-size:27px;line-height:1.35;margin:0;color:#2c2a25;font-style:italic}}
.b{{display:grid;grid-template-columns:330px 1fr 50px;gap:14px;align-items:center;font:600 19px ui-monospace,Consolas,monospace;margin:5px 0}}
.b span{{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}.b i{{display:block;height:10px;background:#e2dfd5}}.b u{{display:block;height:10px;background:#a8451b}}
.ft{{font:600 18px ui-monospace,Consolas,monospace;color:#4a483f;display:flex;justify-content:space-between}}</style>
<div class="f"><div class="k">Developer Spotlight · AI verdict</div>
<div class="top"><img src="https://github.com/{esc(login)}.png?size=200" alt="">
<div><h1>{esc(rec["emoji"])} {esc(rec["title"])}</h1><div class="u">@{esc(login)}</div></div>
<div class="sc">{rec["overall"]}<small>OUT OF 100</small></div></div>
<p>{esc(rec["verdict"][:200])}</p><div>{bars}</div>
<div class="ft"><span>Get judged in one pull request</span><span>{esc(SITE.split("//")[1])}</span></div></div>"""


def capture_share(data, targets, limit=30):
    """targets: ordered {login: record}. One 1200x630 PNG per verdict, redone when the verdict changes."""
    data = Path(data)
    idx_path = data / "share" / "index.json"
    index = read_json(idx_path, {})
    key = lambda r: f"{r.get('date')}:{r.get('overall')}:{r.get('title')}"
    todo = [(l, r) for l, r in targets.items() if r and not r.get("declined") and index.get(l) != key(r)][:limit]
    if not todo:
        return 0
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("playwright not installed: no share images this run")
        return 0
    done = 0
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.environ.get("BROWSER_CHANNEL") or "chrome")
        ctx = browser.new_context(viewport={"width": 1200, "height": 630})
        for login, rec in todo:
            page = ctx.new_page()
            try:
                page.set_content(card_html(login, rec, ""), wait_until="load", timeout=20000)
                page.wait_for_timeout(300)
                path = share_png_path(data, login)
                path.parent.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(path))
                index[login] = key(rec)
                done += 1
            except Exception as e:
                print(f"  share image {login}: {str(e)[:100]}")
            finally:
                page.close()
        browser.close()
    if done:
        write_json(idx_path, index)
    print(f"{done} share images")
    return done


# ------------------------------------------------------------------ join page and Hall of Fame

JOIN_JS = """<script>
const u=(new URLSearchParams(location.search).get('u')||'').replace(/^@/,'');
const box=document.getElementById('jbox');
function go(name){location.href='__JOIN__'+name+'.json&value=%7B%22v%22%3A%201%7D'}
if(/^[A-Za-z0-9-]{1,39}$/.test(u)){
  box.innerHTML='';const i=document.createElement('img');i.src='https://github.com/'+u+'.png?size=160';i.width=i.height=80;i.alt='';
  const h=document.createElement('h1');h.textContent='@'+u+', your verdict is waiting';
  const p=document.createElement('p');p.textContent='One tiny pull request and the AI reads your profile. You get a title, a score, a README screenshot and badges.';
  const b=document.createElement('button');b.textContent='Get judged as @'+u+' →';b.className='btn';b.onclick=()=>go(u);
  box.append(i,h,p,b)}
else{document.getElementById('jf2').hidden=false;
  document.getElementById('jf2').addEventListener('submit',e=>{e.preventDefault();const n=document.getElementById('jf2u').value.trim().replace(/^@/,'');if(/^[A-Za-z0-9-]{1,39}$/.test(n))go(n)})}
</script>"""


def join_body(sample):
    ex = ""
    if sample:
        ex = (f'<h2>What you get</h2><div class="pcards three"><div class="pcard"><div class="pbody"><div class="who">'
              f'<div><b>{esc(sample["emoji"])} {esc(sample["title"])}</b><small>@{esc(sample["login"])}</small></div>'
              f'<span class="sc">{sample["overall"]}</span></div><p>{esc(sample["verdict"])}</p></div></div></div>')
    return ('<div class="hero"><div id="jbox"><h1>Get <span class="grad">judged</span></h1>'
            '<p>Type your GitHub username. It opens one prefilled pull request, you only press the green button.</p>'
            '<form class="joinform" id="jf2" hidden><input id="jf2u" placeholder="your GitHub username" required>'
            '<button type="submit">Get judged →</button></form></div>'
            f'<p class="micro">You become a contributor of an open source project. Judged once a day for {ACTIVE_DAYS} days.</p></div>' + ex)


def hall_body(days, factors, ranks, wins_for, esc_=esc):
    rows = []
    for d in sorted(days, reverse=True):
        recs = [r for r in days[d] if not r.get("declined")]
        if not recs:
            continue
        top = sorted(recs, key=lambda r: (-r["overall"], r["login"]))[0]
        wins = wins_for(days[d], factors.get(d, {}))
        cats = "".join(f'<li>{esc_(f["emoji"])} <b>{esc_(f["name"])}</b> · <a href="../u/?u={esc_(r["login"])}">@{esc_(r["login"])}</a> · {sc["s"]}</li>'
                       for f, r, sc in wins)
        rows.append(f'<div class="sect"><h3><a href="../days/{d}.html">{d}</a></h3>'
                    f'<p>🥇 <a href="../u/?u={esc_(top["login"])}"><b>@{esc_(top["login"])}</b></a> · {esc_(top["emoji"])} {esc_(top["title"])} · '
                    f'<b>{top["overall"]}</b> of {len(recs)} developers</p><ul>{cats}</ul></div>')
    return ('<h1>🏛 Hall of Fame</h1><p class="sub">Every day\'s #1 and category winners, kept forever. '
            'Your name could be here tomorrow.</p>' + "".join(rows))
