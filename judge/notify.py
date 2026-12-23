"""Tell each day's top 10 about it, once, through GitHub itself.

An issue that @mentions a user makes GitHub notify them. One issue per finished
day, opened early the next UTC day, when the ranking can no longer change.
`notified/DATE.json` on the data branch makes this idempotent.
"""
import json
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import ACTIVE_DAYS, REPO, REPO_URL, SITE
from .pipeline import read_day, read_json, write_json
from .render import MEDALS, mdesc, ranks_for, top_n, winners


def body(date, top, total, wins=(), ping=None, live=False):
    """wins: [(category dict, record, score dict)] for that day. Every badge in here is frozen to `date`.

    ping: logins that may be @mentioned (None = everyone). live: the running version, no mentions and no badges."""
    day = f"{SITE}/days/{date}.html"

    def at(l):
        return f"@{l}" if ping is None or l in ping else l
    names = " ".join(dict.fromkeys(at(r['login']) for r in list(top) + [w[1] for w in wins]))
    rows = ["| # | Developer | Award | Score |", "|---|---|---|---|"]
    for i, r in enumerate(top, 1):
        rows.append(f"| {MEDALS.get(i, i)} | [@{r['login']}]({SITE}/u/?u={r['login']}) | {mdesc(r['emoji'])} {mdesc(r['title'])} | **{r['overall']}** |")
    if live:
        head = (f"**Live ranking of {date}.** This page updates itself as developers are judged "
                f"(**{total} so far**), and a comment below notes every change. "
                f"It is fixed and closed when the UTC day ends. "
                f"The judging categories change every day, so ranks only compare within one day.\n\n")
    elif names.strip():
        head = (f"Congratulations {names}!\n\n"
                f"You ranked in the **top 10 of {total} developers** judged on {date}. "
                f"The judging categories change every day, so ranks only compare within one day.\n\n")
    else:
        head = (f"Final ranking of {date}: the **top 10 of {total} developers**. "
                f"The judging categories change every day, so ranks only compare within one day.\n\n")
    out = head + "\n".join(rows)
    if wins:
        out += f"\n\n## Category winners of {date}\n\n" + "\n".join(
            f"- {mdesc(f['emoji'])} **{mdesc(f['name'])}**: [@{r['login']}]({SITE}/u/?u={r['login']}) with {sc['s']}"
            for f, r, sc in wins)
    if live:
        return (out + f"\n\n---\n_Verdicts are AI-written entertainment about a README, not statements of fact about a person. "
                f"[All verdicts of {date}]({day})._")
    snippets = []

    def snippet(l, note=""):
        mine = [w for w in wins if w[1]["login"] == l]
        badge = f"{SITE}/badge/{date}/{l}.svg"
        text = f"[![Developer Spotlight {date}]({badge})]({day})"
        shown = text
        if not any(r["login"] == l for r in top):
            text = shown = ""
        if mine:
            win = f"{SITE}/winner/{date}/{l}.svg"
            wtext = f"[![Developer Spotlight winner {date}]({win})]({day})"
            text = (text + "\n" + wtext).strip()
            shown = (shown + " " + wtext).strip()
        return (f"<details><summary>{at(l)}{note}</summary>\n\n{shown}\n\n"
                f"Paste this into your profile README:\n\n```markdown\n{text}\n```\n\n"
                f"Want a badge that always follows your latest day? Get it on [your profile page]({SITE}/u/?u={l}).\n\n</details>")
    for r in top:
        snippets.append(snippet(r["login"]))
    for l in dict.fromkeys(w[1]["login"] for w in wins):
        if l not in {r["login"] for r in top}:
            snippets.append(snippet(l, " (category winner)"))
    return (out + f"\n\n## Show it on your profile\n\nOpen your name below to see your badge and copy the code. "
            f"These badges are frozen to {date}: they always show the rank and category you earned on that day.\n\n"
            + "\n".join(snippets) +
            f"\n\n---\n_Verdicts are AI-written entertainment about a README, not statements of fact about a person. "
            f"You are judged once a day for {ACTIVE_DAYS} days after you join. "
            f"Do not want to be listed? Delete your file in `profiles/` with a pull request and your verdicts disappear._")


def create_issue(token, title, text):
    req = urllib.request.Request(
        f"https://api.github.com/repos/{REPO}/issues",
        data=json.dumps({"title": title, "body": text}).encode(),
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "User-Agent": "developer-spotlight"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def notify_yesterday(data, token, now=None, create=create_issue):
    """Returns the issue number, or None when there was nothing to do."""
    data = Path(data)
    now = now or datetime.now(timezone.utc)
    date = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    marker = data / "notified" / f"{date}.json"
    if marker.exists() or not (data / "days" / f"{date}.jsonl").exists():
        return None
    index = read_json(data / "index.json", {})
    recs = [r for r in read_day(data, date).values() if r["login"] in index]
    top = top_n(recs, 10)
    if not top:
        return None
    total = len(ranks_for({date: recs})[date])
    fac = read_json(data / "factors" / f"{date}.json", {})
    issue = create(token, f"🏅 Top 10 of {date}", body(date, top, total, winners(recs, fac),
                                                   ping={l for l in index if not index[l].get("seed")}))
    write_json(marker, {"date": date, "issue": issue.get("number"), "logins": [r["login"] for r in top]}, indent=1)
    print(f"opened issue #{issue.get('number')} for the top 10 of {date}")
    return issue.get("number")


def api(token, method, path, payload=None):
    req = urllib.request.Request(
        f"https://api.github.com/repos/{REPO}{path}", method=method,
        data=None if payload is None else json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "User-Agent": "developer-spotlight"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def link(l):
    return f"[{l}]({SITE}/u/?u={l})"


def changes(prev, cur, scores, ping_ok, mentioned):
    """One line per change of the top 10. Only first-time entrants who may be pinged get a real @mention."""
    lines, pinged = [], []
    for i, l in enumerate(cur, 1):
        if l not in prev:
            if l in ping_ok and l not in mentioned:
                # "rank 6", never "#6": in an issue GitHub turns #6 into a link to issue or pull request 6, title included
                lines.append(f"\U0001f389 @{l} enters the top 10 at **rank {i}** with **{scores[l]}**. Welcome!")
                pinged.append(l)
            else:
                lines.append(f"\U0001f195 {link(l)} enters at **rank {i}** with **{scores[l]}**")
        elif prev.index(l) + 1 != i:
            was = prev.index(l) + 1
            lines.append(f"{'\U0001f4c8' if i < was else '\U0001f4c9'} {link(l)} rank {was} \u2192 **rank {i}**")
    for l in prev:
        if l not in cur:
            lines.append(f"\U0001f44b {link(l)} slipped out of the top 10")
    return lines[:25], pinged


def sync_live(data, token, now=None, call=api):
    """One issue per day: opened with the first ranking, edited as it moves, closed and fixed after the day ends.

    State lives in notified/DATE.json. Members invited by seeding are never @mentioned."""
    data = Path(data)
    now = now or datetime.now(timezone.utc)
    today = now.strftime("%Y-%m-%d")
    yday = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    index = read_json(data / "index.json", {})
    ok = lambda l: l in index and not index[l].get("seed")

    # 1. fix yesterday's issue
    ym = data / "notified" / f"{yday}.json"
    m = read_json(ym, None)
    if m and m.get("live") and not m.get("final"):
        recs = [r for r in read_day(data, yday).values() if r["login"] in index]
        top = top_n(recs, 10)
        fac = read_json(data / "factors" / f"{yday}.json", {})
        wins = winners(recs, fac)
        total = len(ranks_for({yday: recs})[yday]) if recs else 0
        final = [r["login"] for r in top]
        late = [l for l in dict.fromkeys(final + [w[1]["login"] for w in wins]) if ok(l) and l not in m.get("mentioned", [])]
        n = m["issue"]
        call(token, "PATCH", f"/issues/{n}", {"title": f"\U0001f3c5 Top 10 of {yday}", "body": body(yday, top, total, wins, ping=set()),
                                               "state": "closed", "state_reason": "completed"})
        text = f"\U0001f512 **Final ranking of {yday} is fixed.** The badges to paste are in the description above."
        if late:
            text += "\n\nCongratulations " + " ".join(f"@{l}" for l in late) + "! You finished in the top 10 or won a category."
        call(token, "POST", f"/issues/{n}/comments", {"body": text})
        m.update(final=True, logins=final, mentioned=sorted(set(m.get("mentioned", [])) | set(late)))
        write_json(ym, m, indent=1)
        print(f"fixed issue #{n} for {yday}")
    elif not m:
        notify_yesterday(data, token, now, lambda t, title, text: call(t, "POST", "/issues", {"title": title, "body": text}))

    # 2. today's live issue
    if not (data / "days" / f"{today}.jsonl").exists():
        return None
    recs = [r for r in read_day(data, today).values() if r["login"] in index]
    top = top_n(recs, 10)
    if not top:
        return None
    cur = [r["login"] for r in top]
    scores = {r["login"]: r["overall"] for r in top}
    tm = data / "notified" / f"{today}.json"
    m = read_json(tm, None)
    if m and (not m.get("live") or m.get("final")):
        return None  # a finished issue (or one made by the old once-a-day flow) is left alone
    fac = read_json(data / "factors" / f"{today}.json", {})
    wins = winners(recs, fac)
    total = len(ranks_for({today: recs})[today])
    text = body(today, top, total, wins, ping=set(), live=True)
    sig = [[r["login"], r["overall"]] for r in top] + [total]
    if not m:
        issue = call(token, "POST", "/issues", {"title": f"\U0001f3c5 Top 10 of {today} (live)", "body": text})
        m = {"date": today, "issue": issue["number"], "live": True, "top": [], "mentioned": [], "sig": None}
        write_json(tm, m, indent=1)
        print(f"opened live issue #{m['issue']} for {today}")
    n = m["issue"]
    if m.get("sig") != sig:
        call(token, "PATCH", f"/issues/{n}", {"body": text})
    lines, pinged = changes(m["top"], cur, scores, {l for l in cur if ok(l)}, set(m["mentioned"]))
    if lines:
        call(token, "POST", f"/issues/{n}/comments", {"body": f"**{now.strftime('%H:%M')} UTC**\n\n" + "\n".join(f"- {x}" for x in lines)})
    m.update(top=cur, sig=sig, mentioned=sorted(set(m["mentioned"]) | set(pinged)))
    write_json(tm, m, indent=1)
    return n
