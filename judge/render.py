"""Turn the data branch into things people look at.

  README.md          the repository front page (committed to main)
  _site/             GitHub Pages: today, one static page per past day,
                     a profile page, and a badge and a card per member

Ranks are per day: a verdict is ranked among everyone judged that same day.
Scores from different days use different categories and are never compared.
Every string from a profile or from the model is escaped on the way out.
"""
import html
import re
from datetime import datetime, timezone
import json
import shutil
from pathlib import Path

from . import growth, live
from . import ACTIVE_DAYS, MAX_README_DEVS, REPO, REPO_URL, SITE
from .pipeline import BEAUTY, admin_beauty, apply_readme_rule, beauty_picks, read_day, read_json

DESCRIPTION = ("Free, open-source gallery and daily leaderboard of GitHub profile READMEs. An AI judges every profile on new "
               "categories each day, with README screenshots, badges and examples. Add yours with one pull request.")
TAGLINE = "AI judges your GitHub profile on things nobody thought were worth judging."
MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}
SOURCES = {"image": "🖼 profile image", "details": "👤 profile details", "readme": "📄 README"}
TOP = 99
SHOWN = 9  # cards above the fold: three full rows of three
BEAUTY_SHOWN = 24  # README screenshots on the beauty page
DIRECTORY_SIZE = 180


def esc(text):
    return html.escape(str(text), quote=True)


def mdesc(text):
    """Escape for Markdown files: HTML-escape, then defuse Markdown syntax."""
    out = esc(text)
    # Defuse Markdown syntax, but leave the HTML entities esc() just made (&#x27; ...) alone.
    return re.sub(r"&#?\w+;|[\\*_\[\]`|~#]", lambda m: m.group(0) if len(m.group(0)) > 1 else f"&#{ord(m.group(0))};", out)


def avatar(login, size):
    return f"https://github.com/{login}.png?size={size}"


def load(data):
    data = Path(data)
    index = read_json(data / "index.json", {})
    dates = sorted((p.stem for p in (data / "days").glob("*.jsonl")), reverse=True)
    days = {}
    for date in dates:
        # Members who deleted their file disappear from every page.
        recs = [r for r in read_day(data, date).values() if r["login"] in index]
        days[date] = sorted(recs, key=lambda r: (-r.get("overall", -1), r["login"]))
    factors = {p.stem: read_json(p, {}) for p in (data / "factors").glob("*.json")}
    return index, days, factors


def load_shots(data):
    shots = read_json(Path(data) / "shots" / "index.json", {})
    index = read_json(Path(data) / "index.json", {})
    return {l: s for l, s in shots.items() if l in index}


def eligible(records):
    return [r for r in records if not r.get("declined") and not r.get("unsafe")]


def ranks_for(days):
    """{date: {login: (rank, total)}}. Rank 1 is the highest score of that day."""
    out = {}
    for date, recs in days.items():
        ok = sorted(eligible(recs), key=lambda r: (-r["overall"], r["login"]))
        out[date] = {r["login"]: (i + 1, len(ok)) for i, r in enumerate(ok)}
    return out


def top_n(records, n=10):
    return sorted(eligible(records), key=lambda r: (-r["overall"], r["login"]))[:n]


def top_beauty(records, n=BEAUTY_SHOWN):
    """[(record, beauty score entry)] of one day, most beautiful README first. Only profiles that have a README."""
    out = []
    for r in eligible(records):
        if r.get("readme_sha"):
            out += [(r, sc) for sc in r["scores"] if sc["f"] == BEAUTY["name"]][:1]
    return sorted(out, key=lambda x: (-x[1]["s"], -x[0]["overall"], x[0]["login"]))[:n]


def beauty_order(recs, index, admin=None, last=None, n=BEAUTY_SHOWN, picks=()):
    """[(login, verdict record)] for the beauty page, best first.
    With a curated list (`picks`, see pipeline.beauty_picks) the page is exactly that list, in that order.
    Without one the day's beauty scores give the order, and `admin` (pipeline.admin_beauty) can step in:
    a number is that README's score and sorts with the rest, "#3" puts it in third place.
    A member who was not judged today is shown with their latest verdict (`last` is {login: (record, date)})."""
    admin, last = admin or {}, last or {}
    known = {l.lower(): l for l in index}
    today = {r["login"]: r for r in recs}
    rec_of = lambda login: today.get(login) or (last.get(login) or ({"login": login},))[0]
    curated = [known[p] for p in picks if p in known]
    if curated:
        return [(login, rec_of(login)) for login in curated]
    rows = [(sc["s"], 1, r["login"], r) for r, sc in top_beauty(recs, None) if r["login"].lower() not in admin]
    placed = []
    for key, value in admin.items():
        login = known.get(key)
        if not login:
            continue
        if isinstance(value, int):
            rows.append((value, 0, login, rec_of(login)))   # on a tie the maintainers' choice goes first
        else:
            placed.append((int(value[1:]), login, rec_of(login)))
    out = [(login, rec) for _s, _k, login, rec in sorted(rows, key=lambda x: (-x[0], x[1], x[2]))]
    for place, login, rec in sorted(placed, key=lambda x: x[0]):
        out.insert(min(place - 1, len(out)), (login, rec))
    return out[:n]


def beauty_body(date, chosen, shots, live=(), curated=False):
    """The README Beauty page, in the order of beauty_order(), without scores. Each README is shown as it looks
    on GitHub: the live HTML view when there is one (`live`: logins that have it), else its screenshot."""
    head = (f'<h1 style="font-size:40px;margin:40px 0 4px">{esc(BEAUTY["emoji"])} Most beautiful READMEs</h1>'
            '<p class="sub">' + ('Hand-picked profile READMEs' if curated else
                                 'The best-looking profile READMEs' + (f' of {esc(date)}' if date else '') + ', best first')
            + '. Original artwork, a custom banner, a clear colour theme and animation are what catch the eye. '
            'Each one is shown as it looks on GitHub: scroll inside a README to see all of it.</p>')
    cards = []
    for login, r in chosen:
        l = esc(login)
        shot = shot_full_url(shots, login)
        if login in live:
            pic = (f'<iframe class="bview" src="../readme/{l[:2]}/{l}.html" sandbox="allow-popups allow-popups-to-escape-sandbox" '
                   f'loading="lazy" title="README of {l}"></iframe>')
        elif shot:
            pic = f'<div class="bview shotview"><img src="{esc(shot)}" alt="README of {l}" loading="lazy"></div>'
        else:
            pic = '<div class="bview noshot">The README view is on its way</div>'
        title = f'{esc(r.get("emoji", ""))} {esc(r.get("title", ""))}'.strip()
        cards.append(
            f'<div class="bcard" id="b-{l}"><div class="frame"><u></u><u></u><u></u><em>github.com/{l}</em>'
            f'<a href="https://github.com/{l}" target="_blank" rel="noopener">Open on GitHub →</a></div>{pic}'
            f'<a class="pbody" href="../u/?u={l}"><div class="who">'
            f'<img src="{avatar(l, 80)}" width="40" height="40" alt="" loading="lazy">'
            f'<div><b>@{l}</b><small>{title}</small></div></div>'
            + (f'<p>{esc(r["verdict"])}</p>' if r.get("verdict") else "") + '</a></div>')
    tool = ('<div id="curate" class="curate" hidden></div>'
            '<p class="micro" style="text-align:center;margin-top:26px"><a href="?curate">Maintainers: curate this list</a></p>')
    if not cards:
        return head + '<p class="sub">Nothing to show yet.</p>' + tool
    return head + '<div class="bcards">' + "".join(cards) + "</div>" + tool


def beauty_script(chosen, curated):
    """The list editor for maintainers (beauty page with ?curate). It only builds the new beauty.json and opens
    GitHub's editor for it: saving needs write access to the repository, the page itself can change nothing."""
    state = {"list": [l for l, _r in chosen], "curated": bool(curated), "repo": REPO,
             "edit": f"{REPO_URL}/edit/main/beauty.json", "raw": f"https://raw.githubusercontent.com/{REPO}/main/beauty.json"}
    return BEAUTY_JS.replace("__STATE__", json.dumps(state).replace("</", "<\\/"))


BEAUTY_JS = """<script>
(()=>{
const S=__STATE__;
if(!new URLSearchParams(location.search).has('curate'))return;
const box=document.getElementById('curate');box.hidden=false;
const el=(t,txt,cls)=>{const e=document.createElement(t);if(txt!=null)e.textContent=txt;if(cls)e.className=cls;return e};
let list=S.list.slice(),file={about:[],scores:{}},members=[],drag=null;
const h=el('h2','Curate the beauty page');
const p=el('p','Add, remove and reorder. The page will show exactly this list, top to bottom. Nothing is saved until you commit beauty.json on GitHub.','sub');
const add=el('div',null,'crow');
const inp=el('input');inp.placeholder='GitHub username of a member…';inp.setAttribute('list','cmembers');inp.autocomplete='off';
const dl=el('datalist');dl.id='cmembers';
const pos=el('input');pos.type='number';pos.min=1;pos.placeholder='place';pos.title='Place in the list (empty = top)';pos.className='cpos';
const addb=el('button','Add','btn');
add.append(inp,dl,pos,addb);
const ol=el('ol',null,'clist');
const out=el('textarea');out.readOnly=true;out.rows=8;out.className='cjson';
const acts=el('div',null,'crow');
const save=el('button','Copy and open beauty.json on GitHub','btn');
const auto=el('button','Back to automatic order','btn ghost');
const msg=el('span',null,'cmsg');
acts.append(save,auto,msg);
const how=el('p','On GitHub: select everything in the editor, paste, then "Commit changes". The page updates a few minutes later.','micro');
box.append(h,p,add,ol,acts,how,out);
const json=()=>JSON.stringify({about:file.about,picks:list,scores:file.scores},null,2)+'\\n';
function draw(){
  ol.textContent='';
  list.forEach((l,i)=>{
    const li=el('li');li.draggable=true;
    const n=el('span',String(i+1),'cn');const a=el('a','@'+l);a.href='#b-'+l;
    const up=el('button','↑');const dn=el('button','↓');const rm=el('button','✕');
    up.title='Move up';dn.title='Move down';rm.title='Remove';up.disabled=i===0;dn.disabled=i===list.length-1;
    up.onclick=()=>move(i,i-1);dn.onclick=()=>move(i,i+1);rm.onclick=()=>{list.splice(i,1);draw()};
    li.ondragstart=()=>{drag=i;li.classList.add('drag')};li.ondragend=()=>{drag=null;li.classList.remove('drag')};
    li.ondragover=e=>e.preventDefault();li.ondrop=e=>{e.preventDefault();if(drag!==null&&drag!==i)move(drag,i)};
    li.append(n,a,up,dn,rm);ol.append(li)});
  if(!list.length)ol.append(el('li','Empty list: the page falls back to the automatic order by beauty score.','cempty'));
  out.value=json()}
function move(from,to){if(to<0||to>=list.length)return;list.splice(to,0,list.splice(from,1)[0]);draw()}
function addOne(){
  const want=inp.value.trim().replace(/^@/,'').toLowerCase();if(!want)return;
  const hit=members.find(m=>m.toLowerCase()===want);
  if(members.length&&!hit){msg.textContent='@'+want+' is not a member yet.';return}
  const login=hit||want;
  if(list.includes(login)){msg.textContent='@'+login+' is already in the list.';return}
  const at=Math.max(1,Math.min(parseInt(pos.value)||1,list.length+1));
  list.splice(at-1,0,login);inp.value='';pos.value='';msg.textContent='Added @'+login+' at place '+at+'.';draw()}
addb.onclick=addOne;inp.onkeydown=e=>{if(e.key==='Enter')addOne()};
auto.onclick=()=>{list=[];msg.textContent='List emptied. Commit it to go back to the automatic order.';draw()};
save.onclick=async()=>{
  try{await navigator.clipboard.writeText(json());msg.textContent='Copied. Paste it over the whole file on GitHub.'}
  catch(e){out.focus();out.select();msg.textContent='Copy the text below by hand, then paste it on GitHub.'}
  window.open(S.edit,'_blank','noopener')};
fetch(S.raw,{cache:'no-store'}).then(r=>r.ok?r.json():null).then(j=>{
  if(j&&typeof j==='object'){if(Array.isArray(j.about))file.about=j.about;if(j.scores&&typeof j.scores==='object')file.scores=j.scores}
  draw()}).catch(()=>draw());
fetch('../api/members.json').then(r=>r.json()).then(ms=>{members=ms.map(m=>m[0]);
  for(const m of members){const o=el('option');o.value=m;dl.append(o)}}).catch(()=>{});
draw();box.scrollIntoView();
})();
</script>"""


def winners(records, fac):
    """Highest score per category of one day. Only meaningful within that day."""
    out = []
    for f in fac.get("factors", []):
        best = None
        for r in eligible(records):
            for sc in r["scores"]:
                if sc["f"] == f["name"] and (best is None or sc["s"] > best[1]["s"]):
                    best = (r, sc)
        if best:
            out.append((f, best[0], best[1]))
    return out


def shot_full_url(shots, login):
    url = shot_url(shots, login)
    value = shots.get(login, "")
    kind = value.split(":", 1)[1] if ":" in value else ""
    return url.replace(f"/{login}.jpg", f"/{login}-full.jpg") if url and kind in ("f", "g", "i", "k", "2") else url


def win_log(days, factors):
    """{login: [{"date", "wins": [...]}]}, newest day first: every day each member won a category."""
    out = {}
    for date in sorted(days, reverse=True):
        got = {}
        for f, r, sc in winners(days[date], factors.get(date, {})):
            got.setdefault(r["login"], []).append({"f": f["name"], "e": f["emoji"], "s": sc["s"]})
        for login, wins in got.items():
            out.setdefault(login, []).append({"date": date, "wins": wins})
    return out


def winner_map(days, factors):
    """{login: {"date": ..., "wins": [{"f", "e", "s"}]}}, the latest day each member won a category."""
    out = {}
    for date in sorted(days):
        for f, r, sc in winners(days[date], factors.get(date, {})):
            entry = out.get(r["login"])
            if not entry or entry["date"] != date:
                entry = out[r["login"]] = {"date": date, "wins": []}
            entry["wins"].append({"f": f["name"], "e": f["emoji"], "s": sc["s"]})
    return out


def shot_url(shots, login):
    sha = shots.get(login)
    return f"https://raw.githubusercontent.com/{REPO}/data/shots/{login[:2]}/{login}.jpg?v={sha[:7]}" if sha else None


def joined_at(index, login):
    """When a member joined, as a real instant: join times carry different UTC offsets (git commit dates)."""
    try:
        t = datetime.fromisoformat((index[login].get("j") or "").replace("Z", "+00:00"))
        return t.astimezone(timezone.utc) if t.tzinfo else t.replace(tzinfo=timezone.utc)
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)


def members_recent_first(index):
    """Everyone, newest member first. Members who joined at the same moment are in alphabetical order."""
    return sorted(index, key=lambda l: (-joined_at(index, l).timestamp(), l))


def latest_day(days, today):
    return today if days.get(today) else next((d for d in days if days[d]), today)


# ---------------------------------------------------------------- README

def latest_verdicts(days):
    """{login: (record, date)} for each member's most recent verdict that was not declined."""
    last = {}
    for date in sorted(days):
        for r in days[date]:
            if not r.get("declined"):
                last[r["login"]] = (r, date)
    return last


def recent_joins(index, count, exclude=()):
    """The newest members, newest first, invited or self-joined alike. Each account counts once, by when
    its file first landed (a version bump never moves it). Anyone already shown among the top cards is
    skipped so no developer appears twice on the page."""
    ok = [l for l in index if l not in exclude]
    return sorted(ok, key=lambda l: (joined_at(index, l), l), reverse=True)[:count]


def cards_table(items, cols):
    """One table cell per card (header, verdict, screenshot stacked), so the only lines are the ones between
    cards. GitHub cannot style table borders, so there is nothing else to tune."""
    out = ["<table>"]
    for i in range(0, len(items), cols):
        group = items[i:i + cols]
        width = f' width="{100 // cols}%" valign="top"'
        cells = []
        for it in group:
            body = "<br>".join([it["head"], it["text"]]) + ("<br><br>" + it["shot"] if it["shot"] else "")
            cells.append(f"<td{width}>{body}</td>")
        cells += ["<td></td>"] * (cols - len(group))
        out.append("<tr>" + "".join(cells) + "</tr>")
    out.append("</table>")
    return "\n".join(out)


def readme(data, today):
    return build_readme(data, today)[0]


def build_readme(data, today):
    """Returns (markdown, set of logins whose round avatar the markdown uses)."""
    index, days, factors = load(data)
    active = read_json(Path(data) / "active.json", {})
    shots = load_shots(data)
    liveidx = read_json(Path(data) / "render" / "index.json", {})
    latest = latest_day(days, today)
    shown = days.get(latest, [])
    ranks = ranks_for(days).get(latest, {})
    last = latest_verdicts(days)
    fac = factors.get(latest) or factors.get(today) or {}
    join = f"{REPO_URL}/new/main/profiles?filename=YOUR-USERNAME.json&value=%7B%22v%22%3A%201%7D"
    verdicts = sum(len(v) for v in days.values())
    used = set()

    def face(login, size):
        used.add(login)
        return f'<img src="{SITE}/avatar/{login}.svg" width="{size}" height="{size}" alt="">'

    def profile_card(login, rec, with_rank=True):
        l = esc(login)
        rk = ranks.get(login)
        shot = shot_url(shots, login)
        if rec:
            head = (f'<a href="{SITE}/u/?u={l}">{face(l, 36)} <b>@{l}</b></a><br>'
                    f'{mdesc(rec["emoji"])} <b>{mdesc(rec["title"])}</b> · {rec["overall"]}'
                    + (f' · {MEDALS.get(rk[0], "#" + str(rk[0]))}' if rk and with_rank else "")
                    + (f' · <a href="{SITE}/u/?u={l}"><sub>▶ animated</sub></a>' if (liveidx.get(login) or {}).get("a") else ""))
            text = f'<sub><i>{mdesc(rec["verdict"])}</i></sub>'
        else:
            head = f'<a href="{SITE}/u/?u={l}">{face(l, 36)} <b>@{l}</b></a><br>⏳ <b>being judged…</b>'
            text = "<sub><i>The AI is reading this profile right now.</i></sub>"
        if shot:
            pic = f'<a href="https://github.com/{l}"><img src="{shot}" width="100%" alt="README of {l}"></a>'
        elif rec and not rec.get("readme_sha"):
            pic = "<sub>No profile README yet. Add one and the screenshot appears here.</sub>"
        else:
            pic = ""
        return {"head": head, "text": text, "shot": pic}

    out = [f"""<div align="center">

# 🔦 Developer Spotlight

### {TAGLINE}

A free, open-source **GitHub profile README** gallery, leaderboard and badge generator, with new categories invented by the AI every day.

[**➕ Join in 60 seconds**]({join}) · [**Today's verdicts**]({SITE}/) · [**Most beautiful READMEs**]({SITE}/beauty/) · [**Every past day**]({SITE}/days/) · [**Hall of Fame**]({SITE}/hall/)

`{len(index)}` developers · `{verdicts}` verdicts · `{len(days)}` days · 🏅 Founding Developers `{min(len(index), growth.FOUNDING_CAP)} / {growth.FOUNDING_CAP}` {growth.founding_bar(len(index), 10)}

[![Stars](https://img.shields.io/github/stars/{REPO}?style=flat&color=7c3aed)]({REPO_URL}/stargazers)
[![Forks](https://img.shields.io/github/forks/{REPO}?style=flat&color=7c3aed)]({REPO_URL}/forks)
[![License](https://img.shields.io/github/license/{REPO}?color=555)](LICENSE)

</div>

## 🆕 Just joined
"""]
    joined = recent_joins(index, 5, exclude={r["login"] for r in top_n(shown, SHOWN)})
    items = [profile_card(l, (last.get(l) or (None,))[0]) for l in joined]
    if True:
        items.insert(0, {
            "head": f'<a href="{join}"><b>👋 Your profile could be here</b></a>',
            "text": "<sub><i>Add a tiny file, get an AI verdict, a README screenshot and a badge. It takes about a minute.</i></sub>",
            "shot": f'<a href="{join}"><b>➕ Join now</b></a>'})
    out.append(cards_table(items, 3))
    out.append(f"""
**Join in 60 seconds, no git needed, works from your phone:**
1. [**Click here to open the new-file page**]({join}). The content `{{"v": 1}}` is already filled in.
2. In the file name, replace `YOUR-USERNAME` with your GitHub username in lowercase (the only thing you type).
3. Press **Commit changes…**, then **Propose changes**, then **Create pull request**. GitHub makes the fork for you.
4. A bot merges it within about 5 minutes. You then show up above with a README screenshot, an AI verdict and a badge to paste in your own profile.

Already joined? Open your file again, change `{{"v": 1}}` to `{{"v": 2}}` and propose the change, to be judged on your new README.
""")

    names = " · ".join(f"{mdesc(f['emoji'])} {mdesc(f['name'])}" for f in fac.get("factors", []))
    out.append(f"## 🎲 Today's categories\n")
    if fac.get("factors"):
        out.append(f"**{latest}** · {names}\n")
        out.append("<details>\n<summary>What do they mean? (the AI invents four new ones every day)</summary>\n")
        out.append("| | Category | Judges | A high score means |\n|---|---|---|---|")
        out += [f"| {mdesc(f['emoji'])} | **{mdesc(f['name'])}** | {SOURCES.get(f.get('source'), '')} | {mdesc(f['question'])} |" for f in fac["factors"]]
        out.append("\n</details>")
    else:
        out.append("The first categories appear with the first daily run.")

    ranked = top_n(shown, TOP)
    out.append(f"\n## 🏅 Top {SHOWN} of {latest}\n")
    if ranked:
        out.append(f"The {SHOWN} best overall scores among {len(ranks)} developers judged on {latest}. "
                   f"Ranks only compare within one day, because every day has new categories. [Full day]({SITE}/days/{latest}.html)\n")
        out.append(cards_table([profile_card(r["login"], r) for r in ranked[:SHOWN]], 3))
    else:
        out.append("Nobody has been judged yet. Be the first.")

    out.append("\n## 🥇 Category winners\n")
    wins = winners(shown, fac)
    if wins:
        out.append(f"The highest score in each of {latest}'s categories. Winners get their own gold badge.\n")
        out.append("| Category | Winner | Score | Why | Badge |\n|---|---|---|---|---|")
        for f, r, sc in wins:
            l = esc(r["login"])
            out.append(f"| {mdesc(f['emoji'])} **{mdesc(f['name'])}** | {face(l, 24)} [@{l}]({SITE}/u/?u={l}) | {sc['s']} | {mdesc(sc['r'])} | "
                       f'<img src="{SITE}/winner/{l}.svg" height="20" alt="winner badge"> |')
    else:
        out.append("Winners appear after the first verdicts.")

    if len(ranked) > SHOWN:
        out.append(f"\n<details open>\n<summary><b>Ranks {SHOWN + 1} to {len(ranked)}</b></summary>\n")
        out.append(cards_table([profile_card(r["login"], r) for r in ranked[SHOWN:]], 3))
        out.append("\n</details>")

    pool = eligible(shown)[TOP:TOP + DIRECTORY_SIZE]
    if pool:
        out.append(f"\n## 🗂 Directory\n")
        out.append(f"Ranks {TOP + 1} onwards on {latest}. Click a face for the verdict.\n")
        rows = ["<table>"]
        for i in range(0, len(pool), 9):
            cells = []
            for r in pool[i:i + 9]:
                l = esc(r["login"])
                rk = ranks.get(r["login"], (0, 0))[0]
                cells.append(f'<td align="center" width="11%"><a href="{SITE}/u/?u={l}">{face(l, 44)}<br>'
                             f'<sub><b>{l}</b></sub></a><br><sub>{mdesc(r["emoji"])} {r["overall"]} · #{rk}</sub></td>')
            cells += ["<td></td>"] * (9 - len(cells))
            rows.append("<tr>" + "".join(cells) + "</tr>")
        rows.append("</table>")
        out.append("\n".join(rows))
        rest = len(eligible(shown)) - TOP - DIRECTORY_SIZE
        if rest > 0:
            out.append(f"\n…and {rest} more on [the site]({SITE}/days/{latest}.html).")

    out.append(f"""
<details>
<summary><b>🏅 Put your award in your own profile README</b></summary>

The badge shows your award, score and rank of the day, and updates by itself after each verdict.
The **top 10 of each day get an @mention** in a new [issue]({REPO_URL}/issues) with their badge ready to paste.

**What you get**

| | |
|---|---|
| Rank badge (podium and top 10 get a medal) | <img src="{SITE}/examples/badge.svg" alt="sample badge"> |
| Gold winner badge, if you win a category | <img src="{SITE}/examples/winner.svg" alt="sample winner badge"> |
| Card with all the day's scores | <img src="{SITE}/examples/card.svg" width="320" alt="sample card"> |

**Paste into your profile README**
```markdown
[![Developer Spotlight]({SITE}/badge/your-username.svg)]({SITE}/u/?u=your-username)
```

The card instead of the badge:

```markdown
[![Developer Spotlight]({SITE}/card/your-username.svg)]({SITE}/u/?u=your-username)
```

Won a category? Your gold badge lives at `{SITE}/winner/your-username.svg`.

</details>

<details>
<summary><b>💡 Make your profile README stand out</b></summary>

The judge reads your README, avatar, name and bio. Things that tend to make a profile memorable:

- A first line with a personality, not a job title.
- One real story or oddly specific fact instead of a skills list.
- An avatar that is a deliberate choice.
- Fewer badges, better placed. A wall of icons reads as noise.
- Changed it? Raise `v` in your profile file to be judged again.

New to profile READMEs? Create a repository named exactly like your username, add a `README.md`, and GitHub shows it on your profile.

| Widget | What it does |
|---|---|
| [github-readme-stats](https://github.com/anuraghazra/github-readme-stats) | Stats and language cards |
| [readme-typing-svg](https://github.com/DenverCoder1/readme-typing-svg) | Animated typing text |
| [github-readme-streak-stats](https://github.com/DenverCoder1/github-readme-streak-stats) | Contribution streak card |
| [github-profile-trophy](https://github.com/ryo-ma/github-profile-trophy) | Trophies for your activity |
| [skill-icons](https://github.com/tandpfun/skill-icons) | Tech icons in one line |
| [capsule-render](https://github.com/kyechan99/capsule-render) | Headers and footers |
| [shields.io](https://shields.io/) | Badges |

(We never use popularity numbers in a verdict. Show them if you like; the judge ignores them.)

</details>
""")
    members = members_recent_first(index)
    out.append(f"<details>\n<summary><b>👥 Everyone who joined ({len(members)})</b></summary>\n")
    wall = [f'<a href="{SITE}/u/?u={l}">{face(l, 36)}</a>' for l in map(esc, members[:MAX_README_DEVS])]
    out.append("<p>\n" + "\n".join(wall) + "\n</p>" if wall else "This wall is waiting for its first face.")
    if len(members) > MAX_README_DEVS:
        out.append(f"\n…and {len(members) - MAX_README_DEVS} more on [the site]({SITE}/#everyone).")
    out.append("\n</details>")

    out.append(f"""
<details>
<summary><b>🔍 How it works</b></summary>

- **What is judged:** your profile README, avatar image, display name and bio. Nothing else.
- **What is ignored:** stars, followers, sponsors, contribution counts. The judge is told to disregard them.
- **Who is judged:** everyone who added themselves, every day for {ACTIVE_DAYS} days. A first group of developers with active, creative profile READMEs was invited to start the board. If you are one of them and want out, delete your file in `profiles/` with a pull request or open an issue.
- **Changed your README?** Raise the number in your file (`{{"v": 2}}`) to be judged again and start a fresh {ACTIVE_DAYS} days. **Want out?** Delete your file with a pull request.
- **Ranks:** per day, by overall score. Different days have different categories, so ranks never carry over.
- **The categories:** invented by the AI once a day and saved before anyone is judged. See [`prompts/`](prompts/).
- **Screenshots:** taken by a GitHub Action with a headless browser for the top 99 of the day and the newest members. Profiles without a README show a note instead.
- **Everything is public:** the code, both prompts, and every result on the [`data` branch]({REPO_URL}/tree/data). The only secret is the API key.
- **Past days never change:** each day has a permanent page under [`{SITE}/days/`]({SITE}/days/).

Verdicts are AI-written entertainment about a README, not statements of fact about a person.
Run your own copy: see [CONTRIBUTING.md](CONTRIBUTING.md).

</details>
""")
    return "\n".join(out), used


# ---------------------------------------------------------------- SVG

def _short(text, limit):
    text = str(text)
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _width(text):
    """Rough pixel width at 11px, so the badge can be sized without a font."""
    return sum(14 if ord(c) > 0x2000 else 7.0 for c in text)


def rank_label(rank, suffix=""):
    """🥇🥈🥉 for the podium, 🏅 for the rest of the top 10, plain for everyone else."""
    if not rank:
        return ""
    medal = MEDALS.get(rank[0]) or ("🏅" if rank[0] <= 10 else "")
    return f"{medal} #{rank[0]} of {rank[1]}{suffix}".strip()


def badge_svg(entry, rank=None, date=None):
    """With a date the badge is frozen to that day: its rank, award and score, whatever happens later."""
    left = "Developer Spotlight" + (f" · {date}" if date else "")
    if entry.get("t"):
        parts = []
        if rank:
            parts.append(rank_label(rank))
        parts.append(f"{entry['e']} {_short(entry['t'], 28)}")
        parts.append(str(entry["s"]))
        right = " · ".join(parts)
    else:
        right = "awaiting verdict"
    lw, rw = int(_width(left)) + 20, int(_width(right)) + 18
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{lw + rw}" height="24" role="img" aria-label="{esc(left)}: {esc(right)}">'
        '<defs><linearGradient id="g" x1="0" x2="1"><stop offset="0" stop-color="#7c3aed"/><stop offset="1" stop-color="#ec4899"/></linearGradient></defs>'
        f'<rect width="{lw + rw}" height="24" rx="6" fill="#141824"/>'
        f'<rect x="{lw}" width="{rw}" height="24" rx="6" fill="url(#g)"/><rect x="{lw}" width="8" height="24" fill="url(#g)"/>'
        f'<g fill="#fff" font-family="Verdana,Geneva,DejaVu Sans,sans-serif" font-size="11" text-anchor="middle">'
        f'<text x="{lw / 2}" y="16" fill="#c9d1e3">🔦 {esc(left)}</text>'
        f'<text x="{lw + rw / 2}" y="16" font-weight="bold">{esc(right)}</text></g></svg>')


def winner_badge_svg(info, dated=False):
    left = "Developer Spotlight" + (f" · {info['date']}" if dated else "")
    wins = info["wins"]
    if len(wins) == 1:
        right = f"🏆 {wins[0]['e']} {_short(wins[0]['f'], 24)} · {wins[0]['s']}"
    else:
        right = f"🏆 {len(wins)} category wins"
    lw, rw = int(_width(left)) + 20, int(_width(right)) + 20
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{lw + rw}" height="24" role="img" aria-label="{esc(left)}: {esc(right)}">'
        '<defs><linearGradient id="g" x1="0" x2="1"><stop offset="0" stop-color="#fcd34d"/><stop offset="1" stop-color="#f59e0b"/></linearGradient></defs>'
        f'<rect width="{lw + rw}" height="24" rx="6" fill="#241a05"/>'
        f'<rect x="{lw}" width="{rw}" height="24" rx="6" fill="url(#g)"/><rect x="{lw}" width="8" height="24" fill="url(#g)"/>'
        f'<g font-family="Verdana,Geneva,DejaVu Sans,sans-serif" font-size="11" text-anchor="middle">'
        f'<text x="{lw / 2}" y="16" fill="#fde68a">🔦 {esc(left)}</text>'
        f'<text x="{lw + rw / 2}" y="16" font-weight="bold" fill="#2b1c00">{esc(right)}</text></g></svg>')


def sample_svgs():
    """Static examples shown in the README and on the site, so people see what they would get."""
    entry = {"t": "The Silent Shadow Profile", "e": "🥷", "s": 92.4}
    rec = {"title": "The Silent Shadow Profile", "emoji": "🥷", "overall": 92.4, "date": "2026-12-21",
           "scores": [{"f": f, "s": v} for f, v in (("Avatar Monochrome Mystery", 94), ("Excessive Badge Density", 88),
                                                    ("Greeting Card Energy", 97), ("Corner Shadow Depth", 91))]}
    win = {"date": "2026-12-21", "wins": [{"f": "Greeting Card Energy", "e": "💌", "s": 97}]}
    return {"badge": badge_svg(entry, (1, 128)), "rank-badge": badge_svg(entry, (7, 128)),
            "winner": winner_badge_svg(win), "card": card_svg("your-username", rec, (1, 128))}


def card_svg(login, rec, rank=None):
    rows = []
    for i, s in enumerate(rec["scores"][:5]):
        y = 104 + i * 20
        rows.append(
            f'<text x="24" y="{y}" fill="#c9d1e3" font-size="12">{esc(_short(s["f"], 34))}</text>'
            f'<rect x="270" y="{y - 9}" width="150" height="8" rx="4" fill="#2b3245"/>'
            f'<rect x="270" y="{y - 9}" width="{150 * s["s"] / 100:.0f}" height="8" rx="4" fill="url(#g)"/>'
            f'<text x="456" y="{y}" fill="#fff" font-size="12" text-anchor="end">{s["s"]}</text>')
    rk = rank_label(rank, f" on {rec['date']}" if rec.get("date") else "")
    h = 104 + 20 * len(rec["scores"][:5])
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="480" height="{h}" viewBox="0 0 480 {h}" role="img" '
        f'aria-label="Developer Spotlight: {esc(rec["title"])}, {rec["overall"]}">'
        '<defs><linearGradient id="g" x1="0" x2="1"><stop offset="0" stop-color="#7c3aed"/><stop offset="1" stop-color="#ec4899"/></linearGradient></defs>'
        f'<rect x="1" y="1" width="478" height="{h - 2}" rx="14" fill="#141824" stroke="url(#g)" stroke-width="2"/>'
        '<g font-family="Segoe UI,Helvetica,Arial,sans-serif">'
        f'<text x="24" y="32" fill="#8b93a7" font-size="11" letter-spacing="1">DEVELOPER SPOTLIGHT · {esc(rec["date"])}</text>'
        f'<text x="24" y="60" fill="#fff" font-size="19" font-weight="bold">{esc(rec["emoji"])} {esc(_short(rec["title"], 30))}</text>'
        f'<text x="24" y="80" fill="#8b93a7" font-size="12">@{esc(login)}</text>'
        f'<text x="456" y="62" fill="#fff" font-size="30" font-weight="bold" text-anchor="end">{rec["overall"]}</text>'
        f'<text x="456" y="80" fill="#c4b5fd" font-size="12" text-anchor="end">{esc(rk)}</text>'
        + "".join(rows) + '</g></svg>')


# ---------------------------------------------------------------- site

CSS = growth.STRIP_CSS + """
:root{--bg:#f2f1ed;--panel:#f8f7f3;--panel2:#ebe9e2;--line:#d9d6cc;--text:#16130f;--dim:#6f6a5f;--a:#a8451b;--g:linear-gradient(90deg,#a8451b,#e08a55);--sh:none;--mono:ui-monospace,"JetBrains Mono","SFMono-Regular",Menlo,Consolas,monospace}
*{box-sizing:border-box}html{scroll-behavior:smooth}
body{margin:0;color:var(--text);background:var(--bg);font:15px/1.6 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Inter,Roboto,sans-serif;-webkit-font-smoothing:antialiased;
 }
a{color:var(--a);text-decoration:none}a:hover{text-decoration:underline}
nav{font-family:var(--mono);position:sticky;top:0;z-index:5;display:flex;gap:2px;align-items:center;padding:0 24px;height:52px;backdrop-filter:blur(14px);background:rgba(242,241,237,.92);border-bottom:1px solid var(--line)}
nav .brand{font-weight:600;font-size:16px;color:var(--text);font-family:ui-sans-serif,system-ui,sans-serif;margin-right:auto;letter-spacing:-.01em}nav .brand:hover{text-decoration:none}
nav a.l{color:var(--dim);padding:6px 12px;font-size:11.5px;letter-spacing:.14em;text-transform:uppercase}nav a.l:hover{color:var(--text);background:var(--panel2);text-decoration:none}
nav a.cta{background:#16130f;color:#fff;font-weight:600;font-size:11.5px;letter-spacing:.14em;text-transform:uppercase;padding:0 22px;height:52px;line-height:52px;margin:0 -24px 0 10px}nav a.cta:hover{text-decoration:none;opacity:.88}
main{max-width:1120px;margin:0 auto;padding:0 28px 24px;border-left:1px solid var(--line);border-right:1px solid var(--line);background:var(--bg)}
.hero{text-align:center;padding:0 0 8px}.crumb{display:flex;justify-content:space-between;margin:0 -28px 28px;padding:11px 28px;border-bottom:1px solid var(--line);background:var(--panel2);font:11px var(--mono);letter-spacing:.14em;text-transform:uppercase;color:var(--dim)}.crumb b{font-weight:500;color:var(--text)}
.pill{display:inline-block;font-family:var(--mono);letter-spacing:.1em;text-transform:uppercase;border:1px solid var(--line);color:var(--dim);border-radius:2px;padding:3px 12px;font-size:12.5px;margin-bottom:18px}
.hero h1{font-size:clamp(30px,4.6vw,48px);line-height:1.1;margin:0 0 14px;letter-spacing:-.035em;font-weight:650}
.grad{background:var(--g);-webkit-background-clip:text;background-clip:text;color:transparent}
.hero p{color:var(--dim);font-size:16.5px;margin:0 auto 14px;max-width:560px}
.btns{display:flex;gap:10px;justify-content:center;flex-wrap:wrap}
.btn{display:inline-block;background:#16130f;color:#fff;font-family:var(--mono);letter-spacing:.1em;text-transform:uppercase;font-weight:600;font-size:14.5px;padding:9px 20px;border-radius:0}.btn:hover{text-decoration:none;opacity:.88}
.btn.ghost{background:transparent;box-shadow:none;border:1px solid var(--line);color:var(--text)}.btn.ghost:hover{background:var(--panel2);opacity:1}
.stats{font-family:var(--mono);letter-spacing:.06em;display:flex;gap:28px;justify-content:center;margin:16px 0 0;color:var(--dim);font-size:13.5px;flex-wrap:wrap}.fbar{color:var(--a);letter-spacing:0}.stat b{color:var(--text);font-size:15px;font-weight:600;margin-right:5px}
h2{margin:36px 0 4px;font-size:13px;font-weight:500;font-family:var(--mono);letter-spacing:.14em;text-transform:uppercase;padding-top:18px;border-top:1px solid var(--line)}.sub{color:var(--dim);margin:0 0 16px;font-size:14px}
.factors{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px;margin-top:6px}
.factor{box-shadow:var(--sh);background:var(--panel);border:1px solid var(--line);border-radius:0;padding:13px 14px}
.factor i{font-style:normal;font-size:20px}.factor b{display:block;margin:4px 0 2px;font-size:14px;font-weight:600}.factor span{color:var(--dim);font-size:13px;line-height:1.45;display:block}.factor small{display:block;margin-top:8px;font-size:11.5px;color:#a8451b}
.lb{display:grid;gap:6px}
.lbrow{box-shadow:var(--sh);display:grid;grid-template-columns:34px 36px 1fr auto;gap:12px;align-items:center;background:var(--panel);border:1px solid var(--line);border-radius:0;padding:8px 16px 8px 10px;color:var(--text)}
.lbrow:hover{background:var(--panel2);text-decoration:none}
.lbrow .rk{font-size:16px;font-weight:600;text-align:center;color:var(--dim)}.lbrow img{border-radius:50%;display:block}
.lbrow b{display:block;line-height:1.3;font-weight:550;font-size:14.5px}.lbrow small{color:var(--dim);font-size:12.5px}.lbrow .sc{font-size:16px;font-weight:600;font-variant-numeric:tabular-nums}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:12px}
.card{box-shadow:var(--sh);background:var(--panel);border:1px solid var(--line);border-radius:0;padding:16px;color:var(--text);display:block}
a.card:hover{background:var(--panel2);text-decoration:none}
.top{display:flex;gap:12px;align-items:center}.top img{border-radius:50%}.top div{flex:1;min-width:0}.top b{display:block;font-size:15.5px;line-height:1.3;font-weight:600}.top span{color:var(--dim);font-size:13px}
.top .score{flex:none}.score{font-size:22px;font-weight:600;font-variant-numeric:tabular-nums}
.card p{color:#3d3a33;font-size:14px;margin:10px 0}
.card .shot{display:block;width:100%;max-height:260px;object-fit:cover;object-position:top;border:1px solid var(--line);margin:4px 0 10px}
.tag{display:inline-block;font-size:11.5px;border:1px solid #f0c36a;background:#fff7e3;color:#a56a00;border-radius:2px;padding:1px 9px;margin-bottom:8px}
.chip{display:inline-block;font-size:11.5px;background:#f3e2d8;color:#a8451b;border-radius:2px;padding:1px 9px;margin-left:6px;vertical-align:middle;font-style:normal}
.bars{list-style:none;margin:0;padding:0;font-size:12.5px}.bars li{display:grid;grid-template-columns:1fr 84px 26px;gap:10px;align-items:center;margin:5px 0;color:var(--dim)}
.bars span{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.bars em{height:4px;border-radius:2px;background:#e2dfd5;overflow:hidden;display:block}
.bars em i{display:block;height:100%;background:var(--g)}.bars b{color:var(--text);text-align:right;font-weight:550}
.bars small{grid-column:1/-1;color:var(--dim);margin:-2px 0 4px}
.wins{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin-top:10px}.win .wbadge{max-width:100%;height:auto}
@media(max-width:1000px){.wins{grid-template-columns:repeat(2,minmax(0,1fr))}}@media(max-width:560px){.wins{grid-template-columns:1fr}}
.win{box-shadow:var(--sh);background:var(--panel);border:1px solid var(--line);border-radius:0;padding:13px 14px}.win h3{margin:0 0 8px;font-size:14px;font-weight:600}.win .who{display:flex;gap:10px;align-items:center;margin-bottom:6px;color:var(--text)}.win .who img{border-radius:50%}.win p{margin:0;color:var(--dim);font-size:13px}.wbadge{display:block;max-width:100%;height:auto;margin-top:10px}
.search{width:100%;max-width:420px;background:var(--panel);border:1px solid var(--line);color:var(--text);border-radius:0;padding:10px 14px;font-size:14.5px;margin:0 0 14px;outline:none}.search:focus{border-color:var(--a)}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:8px}
.mem{background:var(--panel);border:1px solid var(--line);border-radius:0;padding:12px 8px;text-align:center;color:var(--text);min-width:0}.mem:hover{background:var(--panel2);text-decoration:none}
.mem img{border-radius:50%;display:block;margin:0 auto 6px}.mem b{display:block;font-size:13.5px;font-weight:550;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.mem small{color:var(--dim);font-size:12px;display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.more{display:block;margin:18px auto 0;background:transparent;border:1px solid var(--line);color:var(--text);border-radius:0;padding:8px 22px;font-size:14px;cursor:pointer}.more:hover{background:var(--panel2)}
.days{list-style:none;padding:0;margin:0}.days li{padding:12px 0;border-bottom:1px solid var(--line);display:flex;gap:18px;flex-wrap:wrap;font-size:14px}.days span{color:var(--dim)}
.pager{display:flex;justify-content:space-between;margin:24px 0}
.pcards{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:12px}
.pcards.three{grid-template-columns:repeat(3,1fr)}
@media(max-width:820px){.pcards.three{grid-template-columns:1fr}}
.pcard{box-shadow:var(--sh);transition:transform .15s,border-color .15s;display:flex;flex-direction:column;background:var(--panel);border:1px solid var(--line);border-radius:0;overflow:hidden;color:var(--text)}
.pcard:hover{border-color:#a8451b;transform:translateY(-2px);text-decoration:none}
.frame{display:flex;gap:5px;align-items:center;padding:7px 11px;background:#efede6;border-bottom:1px solid var(--line)}
.frame u{width:7px;height:7px;border-radius:50%;background:#c9c5b8}
.frame em{font-style:normal;font-size:11px;color:var(--dim);margin-left:7px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.pic{height:210px;overflow:hidden;background:#ebe9e2;border-bottom:1px solid var(--line)}.pic img{width:100%;display:block}
.noshot{height:100%;display:flex;align-items:center;justify-content:center;color:var(--dim);font-size:13px}
.pbody{padding:12px 14px 14px}.who{display:flex;gap:10px;align-items:center}.who img{border-radius:50%}.who div{flex:1;min-width:0}.who b{display:block;line-height:1.3;font-weight:600;font-size:14px}.who small{color:var(--dim);font-size:12.5px}
.who .sc{font-weight:600;font-variant-numeric:tabular-nums}
.pbody p{margin:8px 0 0;color:#3d3a33;font-size:13px;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden}
.bcards{display:grid;grid-template-columns:1fr;gap:26px;margin:18px auto 0;max-width:940px}
.bcard{box-shadow:var(--sh);display:flex;flex-direction:column;background:var(--panel);border:1px solid var(--line);overflow:hidden;color:var(--text);scroll-margin-top:70px}
.bcard .frame a{margin-left:auto;font-size:11.5px;white-space:nowrap}
.bview{display:block;width:100%;height:760px;border:0;border-bottom:1px solid var(--line);background:#0d1117}
.bview.shotview{overflow-y:auto}.bview.shotview img{width:100%;display:block}
.bcard .pbody{display:block;color:var(--text)}.bcard .pbody:hover{background:var(--panel2);text-decoration:none}.bcard p{color:#3d3a33;font-size:14px;margin:10px 0 0}
@media(max-width:600px){.bview{height:70vh}}
.curate{max-width:940px;margin:34px auto 0;padding:18px 20px;border:1px dashed #a8451b;background:var(--panel)}.curate h2{margin-top:0}
.crow{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin:10px 0}.crow input{flex:1;min-width:180px;padding:9px 11px;border:1px solid var(--line);background:var(--bg);font:inherit}
.crow .cpos{flex:none;width:86px;min-width:0}.crow button{cursor:pointer;border:0;font:inherit}.cmsg{color:var(--dim);font-size:13px}
.clist{list-style:none;margin:12px 0;padding:0}.clist li{display:flex;gap:8px;align-items:center;padding:7px 9px;border:1px solid var(--line);margin-bottom:-1px;background:var(--bg);cursor:grab}
.clist li.drag{opacity:.4}.clist .cn{width:26px;color:var(--dim);font-variant-numeric:tabular-nums}.clist a{flex:1;font-weight:600}
.clist button{border:1px solid var(--line);background:var(--panel);cursor:pointer;width:30px;height:28px;font:inherit}.clist button:disabled{opacity:.3;cursor:default}
.clist .cempty{color:var(--dim);cursor:default}.cjson{width:100%;box-sizing:border-box;margin-top:10px;font:12px/1.5 var(--mono);padding:10px;border:1px solid var(--line);background:var(--bg)}
.pcard.cta{justify-content:center;align-items:center;text-align:center;padding:24px;border-style:dashed;border-color:#a8451b;background:var(--panel)}
.pcard.cta .plus{width:44px;height:44px;border-radius:50%;border:1px solid var(--line);display:flex;align-items:center;justify-content:center;font-size:24px;font-weight:300;margin-bottom:10px;color:var(--a)}
.pcard.cta b{font-size:14.5px;font-weight:600}.pcard.cta p{color:var(--dim);font-size:13px;margin:6px 0 0}
details.cats{background:var(--panel);border:1px solid var(--line);border-radius:0;padding:4px 16px;margin:18px 0}
details.cats summary{cursor:pointer;list-style:none;display:flex;gap:6px 10px;align-items:center;flex-wrap:wrap;padding:9px 0;font-size:13.5px}
details.cats summary::-webkit-details-marker{display:none}
details.cats summary span{font-weight:600;margin-right:4px}details.cats summary i{font-style:normal;font-size:12.5px;color:#a8451b;background:#f3e2d8;padding:2px 10px;border-radius:2px}
details.cats summary em{margin-left:auto;color:var(--dim);font-style:normal;font-size:12.5px}details.cats[open] summary em{display:none}
details.cats[open]{padding-bottom:14px}
.prof-wrap{max-width:700px;margin:0 auto;padding-top:44px}
.prof{display:flex;flex-direction:column;align-items:center;text-align:center;gap:6px}
.prof img{border-radius:50%;display:block}.prof h1{margin:6px 0 0;font-size:26px;font-weight:650;letter-spacing:-.03em}
.prof .meta{color:var(--dim);font-size:13.5px;display:flex;gap:6px 14px;flex-wrap:wrap;justify-content:center}
.sect{margin:34px 0 0}.sect h3{margin:0 0 10px;font-size:12px;font-weight:600;color:var(--dim);text-transform:uppercase;letter-spacing:.09em;text-align:center}
.badgebox{box-shadow:var(--sh);background:var(--panel);border:1px solid var(--line);border-radius:0;padding:6px 18px}
.snipbox{padding:16px 0;border-bottom:1px solid var(--line)}.snipbox:last-child{border-bottom:0}
.sniphead b{display:block;font-size:14px;font-weight:600}.sniphead span{display:block;color:var(--dim);font-size:13px;margin:2px 0 10px}
.snippv{display:block;max-width:100%;margin:0 auto 12px;height:auto}.snipbox:first-child .snippv{height:24px;width:auto}
.snip{display:flex;gap:8px;align-items:center;text-align:left}
.snip code{flex:1;min-width:0;background:#ece9e1;border:1px solid var(--line);border-radius:0;padding:8px 10px;font-size:12px;color:#2d2a24;white-space:nowrap;overflow-x:auto;scrollbar-width:thin;scrollbar-color:#bdb8a8 transparent}
.copy{flex:none;background:var(--panel2);border:1px solid var(--line);color:var(--text);border-radius:0;padding:7px 13px;cursor:pointer;font-size:12.5px}.copy:hover{background:#e2dfd5}
.livebox{display:block;width:100%;height:720px;max-width:100%;border:1px solid var(--line);border-radius:12px;background:#0d1117}
.shotbox{display:block;border:1px solid var(--line);border-radius:0;overflow:hidden;background:#ebe9e2}.shotbox img{display:block;width:100%}
.shotnote{color:var(--dim);font-size:13.5px;text-align:center;border:1px dashed var(--line);border-radius:0;padding:22px}
.hist{list-style:none;margin:0;padding:0}.hist li{border-top:1px solid var(--line)}
.hist details summary{cursor:pointer;list-style:none;display:grid;grid-template-columns:92px 1fr auto;gap:10px;padding:11px 2px;font-size:14px;align-items:center}
.hist summary::-webkit-details-marker{display:none}.hist summary .d{color:var(--dim);font-size:13px}.hist summary .s{font-weight:600;font-variant-numeric:tabular-nums}
.hist details>div{padding:0 2px 14px}.hist p{color:#3d3a33;font-size:14px;margin:0 0 10px}
footer{color:var(--dim);font-size:13px;text-align:center;padding:40px 24px;border-top:1px solid var(--line);margin-top:64px}
@media(max-width:600px){.livebox{height:75vh}.hero{padding-top:40px}.lbrow{grid-template-columns:28px 32px 1fr auto;gap:9px}.cards{grid-template-columns:1fr}nav a.l{display:none}}
"""


# The site icon: a spotlight beam on the dark of the "Get judged" button. One SVG, sharp at every size.
FAVICON = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="14" fill="#16130f"/>'
           '<path d="M32 13 53 50H11Z" fill="#f5b942" opacity=".38"/><ellipse cx="32" cy="50" rx="21" ry="6.5" fill="#f5b942"/>'
           '<circle cx="32" cy="13" r="6.5" fill="#fff"/></svg>')


def page(title, body, base, script=""):
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{esc(title)}</title><meta name="description" content="{esc(DESCRIPTION)}">'
        f'<meta name="keywords" content="GitHub profile README, profile README examples, GitHub profile badge, awesome profile README, developer leaderboard, AI judge">'
        f'<meta name="theme-color" content="#f2f1ed"><link rel="icon" type="image/svg+xml" href="{SITE}/favicon.svg">'
        f'<meta property="og:type" content="website"><meta property="og:site_name" content="Developer Spotlight">'
        f'<meta property="og:title" content="{esc(title)}"><meta property="og:description" content="{esc(DESCRIPTION)}">'
        f'<meta property="og:image" content="{SITE}/og.png"><meta name="twitter:card" content="summary_large_image">'
        f'<meta name="twitter:title" content="{esc(title)}"><meta name="twitter:image" content="{SITE}/og.png">'
        f'<style>{CSS}</style></head><body>'
        f'<nav><a class="brand" href="{base}./">Developer Spotlight</a>'
        f'<a class="l" href="{base}./">Today</a><a class="l" href="{base}days/">Every day</a><a class="l" href="{base}beauty/">Beauty</a><a class="l" href="{base}hall/">Hall of Fame</a>'
        f'<a class="l" href="{REPO_URL}">GitHub</a><a class="cta" href="{REPO_URL}/new/main/profiles?filename=YOUR-USERNAME.json&value=%7B%22v%22%3A%201%7D">Get judged</a></nav>'
        f'<main>{body}</main>'
        '<footer>Verdicts are AI-written entertainment about a README, not statements of fact about a person.<br>'
        f'Open source: <a href="{REPO_URL}">{esc(REPO)}</a></footer>{script}</body></html>')


def card(rec, base, reasons=False, shot=None, rank=None):
    l = esc(rec["login"])
    head = (f'<div class="top"><img src="{avatar(l, 96)}" width="48" height="48" alt="" loading="lazy"><div>'
            f'<b>{esc(rec.get("emoji", "🤐"))} {esc(rec.get("title", "The Unjudgeable"))}</b>'
            f'<span>@{l}' + (f'<i class="chip">#{rank[0]} of {rank[1]}</i>' if rank else "") + '</span></div>')
    if rec.get("declined"):
        return (f'<a class="card" href="{base}u/?u={l}">{head}</div>'
                '<p>The AI declined to judge this profile today.</p></a>')
    bars = "".join(
        f'<li><span>{esc(s["e"])} {esc(s["f"])}</span><em><i style="width:{int(s["s"])}%"></i></em><b>{int(s["s"])}</b>'
        + (f'<small>{esc(s["r"])}</small>' if reasons else "") + "</li>" for s in rec["scores"])
    tag = '<span class="tag">prompt injection attempt detected</span>' if rec.get("injection") else ""
    return (f'<a class="card" href="{base}u/?u={l}">{head}<div class="score">{rec["overall"]}</div></div>'
            f'<p>{esc(rec["verdict"])}</p>{tag}'
            + (f'<img class="shot" src="{esc(shot)}" alt="README of {l}" loading="lazy">' if shot else "")
            + f'<ul class="bars">{bars}</ul></a>')


def factors_html(fac):
    if not fac.get("factors"):
        return '<p class="sub">No categories were recorded for this day.</p>'
    return '<div class="factors">' + "".join(
        f'<div class="factor"><i>{esc(f["emoji"])}</i><b>{esc(f["name"])}</b><span>{esc(f["question"])}</span><small>{esc(SOURCES.get(f.get("source"), ""))}</small></div>'
        for f in fac["factors"]) + "</div>"


HOME_JS = """<script>
const grid=document.getElementById('grid'),q=document.getElementById('q'),more=document.getElementById('more');
let all=[],view=[],shown=0;const STEP=60;
const el=(t,x,c)=>{const e=document.createElement(t);if(x!=null)e.textContent=x;if(c)e.className=c;return e};
function add(){for(const m of view.slice(shown,shown+STEP)){const a=el('a',null,'mem');a.href='u/?u='+m[0];
  const i=el('img');i.src='https://github.com/'+m[0]+'.png?size=80';i.width=i.height=44;i.alt='';i.loading='lazy';
  a.append(i,el('b','@'+m[0]),el('small',m[2]?(m[1]+' '+m[3]+(m[4]?' · #'+m[4]:'')):'awaiting verdict'));grid.append(a)}
  shown=Math.min(view.length,shown+STEP);more.style.display=shown<view.length?'block':'none'}
function filter(){const s=q.value.trim().toLowerCase();view=s?all.filter(m=>m[0].includes(s)||(m[2]||'').toLowerCase().includes(s)):all;grid.textContent='';shown=0;add()}
fetch('api/members.json').then(r=>r.json()).then(d=>{all=d;filter()}).catch(()=>{grid.textContent='Could not load the member list.'});
q.addEventListener('input',filter);more.addEventListener('click',add);
</script>"""


USER_JS = """<script>
const SITE=__SITE__;
const u=(new URLSearchParams(location.search).get('u')||'').toLowerCase();
const root=document.getElementById('user');
const el=(tag,text,cls)=>{const e=document.createElement(tag);if(text!=null)e.textContent=text;if(cls)e.className=cls;return e};
function bars(rec){const ul=el('ul',null,'bars');
  for(const s of rec.scores){const li=el('li');const em=el('em');const i=el('i');i.style.width=s.s+'%';em.append(i);
    li.append(el('span',s.e+' '+s.f),em,el('b',s.s),el('small',s.r));ul.append(li)}return ul}
function snippet(label,desc,text,preview){const box=el('div',null,'snipbox');
  const head=el('div',null,'sniphead');head.append(el('b',label),el('span',desc));box.append(head);
  if(preview){const pv=el('img');pv.src=preview;pv.alt=label+' preview';pv.className='snippv';box.append(pv)}
  const w=el('div',null,'snip');w.append(el('code',text));
  const b=el('button','Copy','copy');b.onclick=()=>{navigator.clipboard.writeText(text);b.textContent='Copied';setTimeout(()=>b.textContent='Copy',1500)};w.append(b);box.append(w);return box}
function section(title){const s=el('div',null,'sect');s.append(el('h3',title));return s}
if(!/^[a-z0-9][a-z0-9-]{0,38}$/.test(u)){root.textContent='No developer given.'}
else fetch('../api/u/'+u.slice(0,2)+'/'+u+'.json').then(r=>{if(!r.ok)throw 0;return r.json()}).then(d=>{
  document.title='@'+u+' · Developer Spotlight';root.textContent='';
  const wrap=el('div',null,'prof-wrap');root.append(wrap);
  const link=SITE+'/u/?u='+u, badge=SITE+'/badge/'+u+'.svg';
  const latest=(d.history||[]).find(h=>!h.declined);
  const p=el('div',null,'prof');const img=el('img');img.src='https://github.com/'+u+'.png?size=200';img.width=96;img.height=96;img.alt='';
  const a=el('a','@'+u);a.href='https://github.com/'+u;
  const meta=el('div',null,'meta');meta.append(a);
  const medal=n=>n==1?'🥇 ':n==2?'🥈 ':n==3?'🥉 ':n<=10?'🏅 ':'';
  const ranked=(d.history||[]).filter(h=>!h.declined&&h.r);
  const best=ranked.slice().sort((x,y)=>x.r-y.r||(x.date<y.date?1:-1))[0];
  if(latest&&latest.r)meta.append(el('span','Latest: '+medal(latest.r)+'#'+latest.r+' of '+latest.n+' on '+latest.date));
  if(best&&best!==latest)meta.append(el('span','Best: '+medal(best.r)+'#'+best.r+' of '+best.n+' on '+best.date));
  if(d.joined)meta.append(el('span','joined '+d.joined.slice(0,10)));
  if(d.active_until)meta.append(el('span',new Date(d.active_until)>new Date()?'judged daily until '+d.active_until.slice(0,10):'not in the daily round'));
  if(d.founding)meta.append(el('span','🏅 Founding Developer #'+d.founding,'streak'));
  const nj=(d.history||[]).filter(h=>!h.declined).length;
  if(nj&&d.active_until&&new Date(d.active_until)>new Date())meta.append(el('span','Day '+Math.min(nj,__DAYS__)+' of __DAYS__','streak'));
  if(ranked.length>1&&ranked[0].r&&ranked[1].r){const dl=ranked[1].r-ranked[0].r;if(dl)meta.append(el('span',(dl>0?'▲ up ':'▼ down ')+Math.abs(dl)+' places since '+ranked[1].date,'streak'))}
  p.append(img,el('h1',d.name||u),meta);wrap.append(p);
  if(latest){const sb=el('div',null,'sharebar');const sl=SITE+'/s/'+u.slice(0,2)+'/'+u+'.html';
    const txt=(latest.emoji||'')+' '+latest.title+': '+latest.overall+'/100. An AI judged my GitHub profile README.';
    const x=el('a','Share on X');x.href='https://twitter.com/intent/tweet?text='+encodeURIComponent(txt)+'&url='+encodeURIComponent(sl);x.target='_blank';x.rel='noopener';
    const li=el('a','Share on LinkedIn');li.href='https://www.linkedin.com/sharing/share-offsite/?url='+encodeURIComponent(sl);li.target='_blank';li.rel='noopener';
    const cp=el('button','Copy share link');cp.onclick=()=>{navigator.clipboard.writeText(sl);cp.textContent='Copied';setTimeout(()=>cp.textContent='Copy share link',1500)};
    sb.append(x,li,cp);wrap.append(sb)}

  const bs=section('Show it on your profile');const box=el('div',null,'badgebox');const live=[];
  live.push(snippet('Badge · Markdown','One slim line with your award, score and rank of the day. Paste it into your profile README.md (or any Markdown file). It updates by itself after every verdict.','[![Developer Spotlight]('+badge+')]('+link+')',badge));
  live.push(snippet('Badge · HTML','The same badge as HTML, for places that do not render Markdown: your own website, a blog, or an HTML README where you want to set the size.','<a href="'+link+'"><img src="'+badge+'" alt="Developer Spotlight"></a>'));
  if(latest)live.push(snippet('Card · Markdown','A bigger card with the score of every category of the day, not just the total. Fits a README with some room to spare.','[![Developer Spotlight]('+SITE+'/card/'+u+'.svg)]('+link+')',SITE+'/card/'+u+'.svg'));
  if(d.wins){const wn=d.wins.wins.map(w=>(w.e||'')+' '+w.f).join(', ');
    const wb=SITE+'/winner/'+u+'.svg';
    box.append(snippet('Winner badge · Markdown','Gold, and separate from your rank badge. You won '+(d.wins.wins.length>1?d.wins.wins.length+' categories':'a category')+' on '+d.wins.date+': '+wn+'.','[![Developer Spotlight winner]('+wb+')]('+link+')',wb))}
  for(const w of (d.winlog||[]).filter(x=>!d.wins||x.date!==d.wins.date).slice(0,3)){const fw=SITE+'/winner/'+w.date+'/'+u+'.svg';
    box.append(snippet('Winner badge of '+w.date+' · Markdown','Frozen gold badge for the '+(w.wins.length>1?w.wins.length+' categories':'category')+' you won on '+w.date+': '+w.wins.map(x=>(x.e||'')+' '+x.f).join(', ')+'.','[![Developer Spotlight winner '+w.date+']('+fw+')]('+SITE+'/days/'+w.date+'.html)',fw))}
  const dated=(d.history||[]).filter(h=>!h.declined&&h.r&&h.r<=99).sort((x,y)=>x.r-y.r||(x.date<y.date?1:-1)).slice(0,3);
  for(const h of dated){const fb=SITE+'/badge/'+h.date+'/'+u+'.svg';
    box.append(snippet('Badge of '+h.date+' (#'+h.r+' of '+h.n+') · Markdown','Frozen: it always shows the rank you had on '+h.date+', even after later rounds. Good for bragging about one specific day.','[![Developer Spotlight '+h.date+']('+fb+')]('+SITE+'/days/'+h.date+'.html)',fb))}
  if(d.founding){const fb=SITE+'/founding/'+u+'.svg';box.append(snippet('Founding Developer badge · Markdown','Gold and permanent: you were one of the first 1,000 developers. It never changes.','[![Founding Developer]('+fb+')]('+link+')',fb))}
  live.forEach(x=>box.append(x));
  bs.append(box);wrap.append(bs);

  const ss=section('Profile README');
  if(d.live){const f=el('iframe',null,'livebox');f.src='../readme/'+u.slice(0,2)+'/'+u+'.html';f.setAttribute('sandbox','allow-popups allow-popups-to-escape-sandbox');f.setAttribute('loading','lazy');f.title='README of '+u;ss.append(f);
    const n=el('div',d.animated?'Live view: animations play here. ':'Live view of the README. ','shotnote');n.style.marginTop='8px';const g=el('a','Open on GitHub →');g.href='https://github.com/'+u;n.append(g);ss.append(n)}
  else if(d.shot){const a2=el('a',null,'shotbox');a2.href='https://github.com/'+u;a2.target='_blank';a2.rel='noopener';const si=el('img');si.src=d.shot;si.alt='README of '+u;a2.append(si);ss.append(a2)}
  else{const n=el('div',null,'shotnote');n.append('Screenshots are taken for new and spotlighted developers. ');const g=el('a','View the profile on GitHub →');g.href='https://github.com/'+u;n.append(g);ss.append(n)}
  wrap.append(ss);

  if(latest){const vs=section('Latest verdict');const c=el('div',null,'card');const top=el('div',null,'top');const t=el('div');
    t.append(el('b',(latest.emoji||'')+' '+latest.title),el('span',latest.date));top.append(t,el('div',latest.overall,'score'));c.append(top,el('p',latest.verdict));
    if(latest.injection)c.append(el('span','prompt injection attempt detected','tag'));c.append(bars(latest));vs.append(c);wrap.append(vs)}
  const older=(d.history||[]).filter(h=>h!==latest);
  if(older.length){const hs=section('History');const ul=el('ul',null,'hist');
    for(const h of older){const li=el('li');const det=el('details');const sm=el('summary');
      sm.append(el('span',h.date,'d'),el('span',h.declined?'The AI declined to judge this day':(h.emoji||'')+' '+h.title+(h.r?'  ·  '+(h.r==1?'🥇 ':h.r==2?'🥈 ':h.r==3?'🥉 ':'')+'#'+h.r+' of '+h.n:'')),el('span',h.declined?'':String(h.overall),'s'));det.append(sm);
      if(!h.declined){const body=el('div');body.append(el('p',h.verdict),bars(h));
        if(h.r&&h.r<=99){const fb=SITE+'/badge/'+h.date+'/'+u+'.svg';body.append(snippet('Badge of '+h.date+' · Markdown','Frozen at #'+h.r+' of '+h.n+' on that day.','[![Developer Spotlight '+h.date+']('+fb+')]('+SITE+'/days/'+h.date+'.html)',fb))}
        det.append(body)}li.append(det);ul.append(li)}
    hs.append(ul);wrap.append(hs)}
}).catch(()=>{root.textContent='@'+u+' has no verdict yet. New members are judged within minutes.'});
</script>"""



def site(data, out, today):
    data, out = Path(data), Path(out)
    index, days, factors = load(data)
    shots = load_shots(data)
    ranks = ranks_for(days)
    wmap = winner_map(days, factors)
    wlog = win_log(days, factors)
    founding = growth.founding_numbers(index)
    shutil.rmtree(out, ignore_errors=True)
    for sub in ("days", "u", "badge", "card", "api"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    (out / ".nojekyll").write_text("")

    latest = latest_day(days, today)
    recs = days.get(latest, [])
    fac = factors.get(latest, {})
    verdicts = sum(len(v) for v in days.values())
    active = read_json(data / "active.json", {})
    last_v = latest_verdicts(days)
    join = f"{REPO_URL}/new/main/profiles?filename=YOUR-USERNAME.json&value=%7B%22v%22%3A%201%7D"

    def shot_card(login, rec, shot, rank=None):
        l = esc(login)
        pic = (f'<img src="{esc(shot)}" alt="README of {l}" loading="lazy">' if shot
               else '<div class="noshot">No profile README yet</div>')
        if rec:
            title = f'<b>{esc(rec["emoji"])} {esc(rec["title"])}</b>'
            meta = f'<span class="sc">{rec["overall"]}</span>'
            text = esc(rec["verdict"])
        else:
            title, meta, text = "<b>⏳ Being judged…</b>", "", "The AI is reading this profile right now."
        chip = f'<i class="chip">#{rank[0]} of {rank[1]}</i>' if rank else ""
        return (f'<a class="pcard" href="u/?u={l}"><div class="frame"><u></u><u></u><u></u><em>github.com/{l}</em></div>'
                f'<div class="pic">{pic}</div><div class="pbody"><div class="who"><img src="{avatar(l, 80)}" width="40" height="40" alt="" loading="lazy">'
                f'<div>{title}<small>@{l}{chip}</small></div>{meta}</div><p>{text}</p></a>').replace("</p></a>", "</p></div></a>")

    body = [
        '<div class="crumb"><span>01 / <b>Developer Spotlight</b></span><span>AI judged · GitHub native · open source</span></div>'
        '<div class="hero"><span class="pill">🔦 AI judges · new categories every day</span>'
        '<h1>Every developer deserves<br>to be <span class="grad">spotlighted</span></h1>'
        f'<p>{esc(TAGLINE)} Add yourself with one tiny pull request.</p>'
        + growth.STRIP_HTML +
        f'<div class="btns"><a class="btn" href="{join}">Get judged</a><a class="btn ghost" href="#everyone">Browse developers</a></div>'
        f'<div class="stats"><div class="stat"><b>{len(index)}</b>developers</div>'
        f'<div class="stat"><b>{verdicts}</b>verdicts</div><div class="stat"><b>{len(days)}</b>days</div>'
        f'<div class="stat"><b>{min(len(index), growth.FOUNDING_CAP)} / {growth.FOUNDING_CAP}</b>founding spots <span class="fbar">{growth.founding_bar(len(index))}</span></div></div>'
        f'<p class="micro">🏅 The first {growth.FOUNDING_CAP} developers get a permanent <b>Founding Developer</b> badge.</p></div>',
    ]
    joined = recent_joins(index, 5, exclude={r["login"] for r in top_n(recs, SHOWN)})
    cards = [shot_card(l, (last_v.get(l) or (None,))[0], shot_url(shots, l), ranks.get(last_v.get(l, (0, ""))[1], {}).get(l)) for l in joined]
    cards.insert(0, f'<a class="pcard cta" href="{join}"><div class="plus">+</div><b>Your profile could be here</b>'
                 '<p>Add a tiny file, get an AI verdict, a README screenshot and a badge. It takes about a minute.</p></a>')
    body.append('<h2 id="joined">🆕 Just joined</h2><p class="sub">The newest submissions, judged within minutes.</p>'
                '<div class="pcards three">' + "".join(cards) + "</div>")
    if fac.get("factors"):
        body.append(f'<details class="cats"><summary><span>🎲 Today\'s {len(fac["factors"])} categories</span>'
                    + "".join(f'<i>{esc(f["emoji"])} {esc(f["name"])}</i>' for f in fac["factors"])
                    + '<em>details</em></summary>' + factors_html(fac)
                    + f'<p class="sub" style="margin-top:12px">Invented by the AI that morning'
                    + (f': {esc(fac["theme"])}' if fac.get("theme") else "") + '.</p></details>')
    ranked = top_n(recs, TOP)
    if ranked:
        def pc(r):
            return shot_card(r["login"], r, shot_url(shots, r["login"]), ranks[latest].get(r["login"]))
        body.append(f'<h2 id="top">🏅 Top {SHOWN} of {latest}</h2><p class="sub">The {SHOWN} best overall scores among {len(ranks.get(latest, {}))} developers. '
                    'Ranks only compare within one day.</p><div class="pcards three">' + "".join(pc(r) for r in ranked[:SHOWN]) + "</div>")
        wins = winners(recs, fac)
        if wins:
            body.append('<h2 id="winners">🥇 Category winners</h2><p class="sub">The highest score in each category of the day. Winners get their own gold badge.</p><div class="wins">'
                        + "".join(f'<div class="win"><h3>{esc(f["emoji"])} {esc(f["name"])}</h3>'
                                  f'<a class="who" href="u/?u={esc(r["login"])}"><img src="{avatar(esc(r["login"]), 72)}" width="36" height="36" alt="">'
                                  f'<b>@{esc(r["login"])}</b><span class="chip">{sc["s"]}</span></a><p>{esc(sc["r"])}</p>'
                                  f'<img class="wbadge" src="winner/{esc(r["login"])}.svg" alt="winner badge" loading="lazy"></div>'
                                  for f, r, sc in wins) + "</div>")
        if len(ranked) > SHOWN:
            body.append(f'<details class="cats" open><summary><span>Ranks {SHOWN + 1} to {len(ranked)}</span><em>hide</em></summary>'
                        '<div class="pcards three" style="margin-top:12px">' + "".join(pc(r) for r in ranked[SHOWN:]) + "</div></details>")
    else:
        body.append('<h2>Nobody has been judged yet</h2><p class="sub">Be the first.</p>')
    body.append(f'<h2 id="everyone">👥 Everyone who joined</h2><p class="sub">{len(index)} developers.</p>'
                '<input id="q" class="search" type="search" placeholder="Search by username or award…" autocomplete="off">'
                '<div id="grid" class="grid">Loading…</div><button id="more" class="more" style="display:none">Show more</button>')
    (out / "index.html").write_text(page("Developer Spotlight", "".join(body), "", HOME_JS + growth.STRIP_JS.replace("__JOIN__", growth.JOIN_BASE)), encoding="utf-8")

    # Member list for the search grid: [login, emoji, title, score, rank, total]
    last, last_date = {}, {}
    for date in sorted(days):
        for r in days[date]:
            if not r.get("declined"):
                last[r["login"]], last_date[r["login"]] = r, date
    members = []
    for login in members_recent_first(index):
        r = last.get(login)
        rk = ranks.get(last_date.get(login), {}).get(login)
        members.append([login, r["emoji"], r["title"], r["overall"], rk[0] if rk else 0] if r else [login, "", "", 0, 0])
    (out / "api" / "members.json").write_text(json.dumps(members, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    # One permanent static page per day.
    dates = sorted(days)
    items = []
    for i, date in enumerate(dates):
        drecs, dfac = days[date], factors.get(date, {})
        prev = f'<a href="{dates[i - 1]}.html">← {dates[i - 1]}</a>' if i else "<span></span>"
        nxt = f'<a href="{dates[i + 1]}.html">{dates[i + 1]} →</a>' if i + 1 < len(dates) else "<span></span>"
        dtop = top_n(drecs, 10)
        board = ('<h2>Top 10</h2><div class="lb">' + "".join(
            f'<a class="lbrow" href="../u/?u={esc(r["login"])}"><span class="rk">{MEDALS.get(j, j)}</span>'
            f'<img src="{avatar(esc(r["login"]), 88)}" width="44" height="44" alt="" loading="lazy">'
            f'<div><b>{esc(r["emoji"])} {esc(r["title"])}</b><small>@{esc(r["login"])}</small></div>'
            f'<span class="sc">{r["overall"]}</span></a>' for j, r in enumerate(dtop, 1)) + "</div>") if dtop else ""
        dbody = (f'<h1 style="font-size:40px;margin:40px 0 4px">{date}</h1><p class="sub">{len(drecs)} developers judged'
                 + (f' · {esc(dfac["theme"])}' if dfac.get("theme") else "")
                 + (f' · model {esc(dfac["model"])}' if dfac.get("model") else "") + '</p>'
                 + factors_html(dfac) + board + '<h2>All verdicts</h2><div class="cards">'
                 + "".join(card(r, "../", reasons=True, shot=shot_url(shots, r["login"]), rank=ranks[date].get(r["login"])) for r in drecs)
                 + f'</div><div class="pager">{prev}{nxt}</div>')
        (out / "days" / f"{date}.html").write_text(page(f"{date} · Developer Spotlight", dbody, "../"), encoding="utf-8")
        names = ", ".join(f["name"] for f in dfac.get("factors", []))
        items.append(f'<li><a href="{date}.html"><b>{date}</b></a><span>{len(drecs)} judged</span><span>{esc(names)}</span></li>')
    dbody = ('<h1 style="font-size:40px;margin:40px 0 4px">Every day</h1><p class="sub">Each day keeps its own permanent page.</p><ul class="days">'
             + "".join(reversed(items)) + "</ul>") if items else '<h1>Every day</h1><p class="sub">No days yet.</p>'
    (out / "days" / "index.html").write_text(page("Every day · Developer Spotlight", dbody, "../"), encoding="utf-8")

    # Profile page: one static file that loads a member's JSON by name.
    (out / "u" / "index.html").write_text(
        page("Developer Spotlight", '<div id="user">Loading…</div>', "../", USER_JS.replace("__SITE__", json.dumps(SITE)).replace("__DAYS__", str(ACTIVE_DAYS))),
        encoding="utf-8")
    users = data / "users"
    liveidx = read_json(data / "render" / "index.json", {})
    if users.exists():
        for f in users.glob("*/*.json"):
            u = read_json(f, None)
            if not u or u.get("login") not in index:
                continue
            u["joined"] = index[u["login"]].get("j")
            if u["login"] in founding:
                u["founding"] = founding[u["login"]]
            u["shot"] = shot_full_url(shots, u["login"])
            if u["login"] in wmap:
                u["wins"] = wmap[u["login"]]
                u["winlog"] = wlog.get(u["login"], [])
            u["history"] = [apply_readme_rule(h) for h in u.get("history", [])]
            if u["login"] in liveidx:
                u["live"] = True
                u["animated"] = bool((liveidx.get(u["login"]) or {}).get("a"))
            for h in u.get("history", []):
                rk = ranks.get(h.get("date"), {}).get(u["login"])
                if rk:
                    h["r"], h["n"] = rk
            dest = out / "api" / "u" / f.parent.name
            dest.mkdir(parents=True, exist_ok=True)
            (dest / f.name).write_text(json.dumps(u, ensure_ascii=False), encoding="utf-8")

    for login in index:
        src = data / "render" / login[:2] / f"{login}.html"
        if login in liveidx and src.exists():
            dest = out / "readme" / login[:2]
            dest.mkdir(parents=True, exist_ok=True)
            (dest / f"{login}.html").write_text(live.restyle(src.read_text(encoding="utf-8")), encoding="utf-8")
    # Growth: live stats, share pages and images, join page, Hall of Fame.
    all_wins = winners(recs, fac)
    (out / "api" / "stats.json").write_text(json.dumps(growth.stats(index, recs, fac, all_wins, latest), ensure_ascii=False), encoding="utf-8")
    for sub in ("s", "share", "join", "hall", "founding", "beauty"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    for login, (rec, _d) in last_v.items():
        if login in index and not rec.get("declined"):
            png = growth.share_png_path(data, login)
            if png.exists():
                (out / "share" / login[:2]).mkdir(parents=True, exist_ok=True)
                shutil.copyfile(png, out / "share" / login[:2] / f"{login}.png")
            (out / "s" / login[:2]).mkdir(parents=True, exist_ok=True)
            (out / "s" / login[:2] / f"{login}.html").write_text(growth.share_page(login, rec, png.exists()), encoding="utf-8")
    for login, n in founding.items():
        (out / "founding" / f"{login}.svg").write_text(growth.founding_badge_svg(n), encoding="utf-8")
    sample = (top_n(recs, 3) or [None])[0]
    (out / "join" / "index.html").write_text(page("Get judged · Developer Spotlight", growth.join_body(sample), "../",
                                                  growth.JOIN_JS.replace("__JOIN__", growth.JOIN_BASE)), encoding="utf-8")
    (out / "hall" / "index.html").write_text(page("Hall of Fame · Developer Spotlight", growth.hall_body(days, factors, ranks, winners, esc), "../"), encoding="utf-8")
    picks = beauty_picks()
    chosen = beauty_order(recs, index, admin_beauty(), last_v, picks=picks)
    has_live = {l for l in liveidx if (data / "render" / l[:2] / f"{l}.html").exists()}
    (out / "beauty" / "index.html").write_text(
        page("Most beautiful READMEs · Developer Spotlight", beauty_body(latest, chosen, shots, has_live, bool(picks)), "../",
             beauty_script(chosen, bool(picks))), encoding="utf-8")
    og = Path(__file__).resolve().parent.parent / "assets" / "social-preview.png"
    if og.exists():
        shutil.copyfile(og, out / "og.png")
    (out / "favicon.svg").write_text(FAVICON, encoding="utf-8")
    (out / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {SITE}/sitemap.xml\n", encoding="utf-8")
    urls = [f"{SITE}/", f"{SITE}/beauty/", f"{SITE}/days/"] + [f"{SITE}/days/{d}.html" for d in sorted(days)]
    (out / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "".join(f"<url><loc>{u}</loc></url>\n" for u in urls) + "</urlset>\n", encoding="utf-8")
    (out / "examples").mkdir(parents=True, exist_ok=True)
    for name, svg in sample_svgs().items():
        (out / "examples" / f"{name}.svg").write_text(svg, encoding="utf-8")

    # Gold badges for category winners.
    (out / "winner").mkdir(parents=True, exist_ok=True)
    for login, info in wmap.items():
        if login in index:
            (out / "winner" / f"{login}.svg").write_text(winner_badge_svg(info), encoding="utf-8")

    # Frozen badges per day: the rank badge of everyone ranked in the top TOP that day, and the gold badge of
    # every category winner of that day. They never change, so a badge pasted from an issue stays true.
    for date, drecs in days.items():
        rk = ranks.get(date, {})
        (out / "badge" / date).mkdir(parents=True, exist_ok=True)
        for r_ in eligible(drecs):
            pos = rk.get(r_["login"])
            if pos and pos[0] <= TOP:
                entry = {"t": r_["title"], "e": r_["emoji"], "s": r_["overall"]}
                (out / "badge" / date / f"{r_['login']}.svg").write_text(badge_svg(entry, pos, date), encoding="utf-8")
        won = {}
        for f, r_, sc in winners(drecs, factors.get(date, {})):
            won.setdefault(r_["login"], []).append({"f": f["name"], "e": f["emoji"], "s": sc["s"]})
        if won:
            (out / "winner" / date).mkdir(parents=True, exist_ok=True)
        for login, wins in won.items():
            (out / "winner" / date / f"{login}.svg").write_text(
                winner_badge_svg({"date": date, "wins": wins}, True), encoding="utf-8")

    # A badge for every member, a card for everyone with a verdict.
    for login, entry in index.items():
        rk = ranks.get(last_date.get(login), {}).get(login)
        if login in last:  # the live badge follows the (rule-checked) latest verdict
            entry = {**entry, "s": last[login]["overall"]}
        (out / "badge" / f"{login}.svg").write_text(badge_svg(entry, rk), encoding="utf-8")
        if login in last:
            (out / "card" / f"{login}.svg").write_text(card_svg(login, last[login], rk), encoding="utf-8")
