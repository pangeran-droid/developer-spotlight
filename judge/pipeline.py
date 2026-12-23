"""One run of the judge. Idempotent: safe to run every hour and after every merge.

  1. sync    - find profiles that were added, bumped or deleted since last run
  2. factors - make sure today's AI-invented categories exist
  3. judge   - evaluate every active profile that has no verdict for today
Rendering (README, site, badges) lives in render.py.

Data layout (the `data` branch):
  state.json            last processed commit of the main branch
  index.json            every member: version and latest verdict
  active.json           members whose submission is younger than ACTIVE_DAYS
  factors/DATE.json     the categories the AI invented that day
  days/DATE.jsonl       every verdict of that day, append-only
  users/ab/login.json   one member's verdict history
"""
import hashlib
import json
import re
import subprocess
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import (ACTIVE_DAYS, FACTORS_PER_DAY, HISTORY_PER_USER, MAX_EVALS_PER_DAY,
               MAX_EVALS_PER_RUN, PROMPT_VERSION)
from .ai import Declined
from .github import BATCH, LOGIN_RE, fetch_achievements, fetch_avatar


def read_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def write_json(path, obj, indent=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=indent, sort_keys=True) + "\n",
                    encoding="utf-8")


def user_path(data, login):
    return Path(data) / "users" / login[:2] / f"{login}.json"


def read_day(data, date):
    """Verdicts of one day, one per member (the last line wins)."""
    out = {}
    try:
        with open(Path(data) / "days" / f"{date}.jsonl", encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    rec = apply_readme_rule(json.loads(line))
                    out[rec["login"]] = rec
    except FileNotFoundError:
        pass
    return out


def clean(text, limit):
    """Model output is untrusted too: one line, no control characters, bounded."""
    text = "".join(" " if unicodedata.category(c)[0] == "C" else c for c in str(text))
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


# ---------------------------------------------------------------- 1. sync

def _git(root, *args):
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)


def profile_changes(root, profiles, last_commit, known):
    """Return (head, [(status, login)]) with status "A" (added/bumped) or "D"."""
    head = _git(root, "rev-parse", "HEAD")
    head = head.stdout.strip() if head.returncode == 0 else None
    if head and last_commit and _git(root, "merge-base", "--is-ancestor", last_commit, head).returncode == 0:
        rel = Path(profiles).resolve().relative_to(Path(root).resolve()).as_posix()
        diff = _git(root, "diff", "--name-status", "--no-renames", last_commit, head, "--", rel + "/")
        changes = []
        for line in diff.stdout.splitlines():
            status, _, name = line.partition("\t")
            if name.endswith(".json"):
                changes.append(("D" if status.startswith("D") else "A", Path(name).stem))
        return head, changes
    # First run, or history was rewritten: reconcile against every file.
    present = {p.stem for p in Path(profiles).glob("*.json")}
    return head, [("A", l) for l in sorted(present)] + [("D", l) for l in sorted(set(known) - present)]


def sync(data, root, profiles, now, full=False):
    data = Path(data)
    state = read_json(data / "state.json", {})
    index = read_json(data / "index.json", {})
    active = read_json(data / "active.json", {})
    head, changes = profile_changes(root, profiles, None if full else state.get("last_commit"), index)
    for status, login in changes:
        if not LOGIN_RE.match(login):
            continue
        if status == "D":
            index.pop(login, None)
            active.pop(login, None)
            user_path(data, login).unlink(missing_ok=True)
            continue
        content = read_json(Path(profiles) / f"{login}.json", {})
        version = content.get("v") if isinstance(content, dict) else None
        if not isinstance(version, int) or isinstance(version, bool):
            continue
        entry = index.setdefault(login, {})
        seeded = bool(isinstance(content, dict) and content.get("seed"))
        # An invited developer who submits their own file is a new member for real.
        reclaimed = bool(entry.get("seed")) and not seeded
        if seeded:
            entry["seed"] = True
        else:
            entry.pop("seed", None)
        if entry.get("v") != version or reclaimed:  # new member, or a re-submission
            entry["v"] = version
            active[login] = now.isoformat(timespec="seconds")
    for login, entry in index.items():  # join time: when the file first landed, never reset by a version bump
        if "j" not in entry:
            added = _git(root, "log", "--diff-filter=A", "--format=%cI", "-1", "--", f"profiles/{login}.json")
            entry["j"] = (added.stdout.strip() if added.returncode == 0 and added.stdout.strip()
                          else now.isoformat(timespec="seconds"))
    cutoff = now - timedelta(days=ACTIVE_DAYS)
    active = {l: t for l, t in active.items() if l in index and datetime.fromisoformat(t) > cutoff}
    if head:
        state["last_commit"] = head
    write_json(data / "state.json", state, indent=1)
    write_json(data / "index.json", index)
    write_json(data / "active.json", active, indent=0)
    return index, active


# ---------------------------------------------------------------- 2. factors

SOURCES = {"image", "details", "readme"}


def valid_factors(raw):
    factors = raw.get("factors") if isinstance(raw, dict) else None
    if not isinstance(factors, list) or len(factors) != FACTORS_PER_DAY:
        raise ValueError("wrong number of categories")
    out = []
    for f in factors:
        name, question = clean(f["name"], 48), clean(f["question"], 180)
        if not name or not question:
            raise ValueError("empty category")
        source = clean(f.get("source") or "", 12).lower()
        if source not in SOURCES:
            raise ValueError(f"unknown source {source!r}")
        out.append({"name": name, "emoji": clean(f.get("emoji") or "🏅", 8) or "🏅", "question": question, "source": source})
    if len({f["name"].lower() for f in out}) != len(out):
        raise ValueError("duplicate categories")
    if not SOURCES <= {f["source"] for f in out}:
        raise ValueError("categories must cover the profile image, the personal details and the README")
    return clean(raw.get("theme") or "", 60), out


BEAUTY = {"name": "README Beauty", "emoji": "🎨", "source": "readme",
          "question": "How eye-catching and original does the README look: its own artwork, banner, colour theme, layout? Stock widgets alone are not beauty."}


BEAUTY_WEIGHT = 2   # the beauty category counts double in the overall score


def overall_of(scores):
    w = [BEAUTY_WEIGHT if sc.get("f") == BEAUTY["name"] else 1 for sc in scores]
    return round(sum(sc["s"] * k for sc, k in zip(scores, w)) / sum(w), 1)


def apply_beauty(rec, readme, seen=False):
    """README Beauty follows what the README really contains. When the model was shown a screenshot (`seen`)
    its opinion is the larger part. Without one it reads only the text and a list of counts, so its opinion is
    the smaller part and can lift the score only a little above the count. Either way a README built only from
    stock widgets stays in the middle, whatever the model says."""
    from .ai import design_score, design_signals
    if not rec.get("scores") or not readme:
        return rec
    ds = design_score(design_signals(readme))
    scores = []
    for sc in rec["scores"]:
        if sc.get("f") == BEAUTY["name"]:
            share, lift = (0.6, 25) if seen else (0.3, 8)
            sc = dict(sc, s=min(round(sc["s"] * share + ds * (1 - share)), ds + lift))
        scores.append(sc)
    return {**rec, "scores": scores, "overall": overall_of(scores)}


def admin_beauty(path=None):
    """What the maintainers set in beauty.json (repository root): {login in lower case: value}, in file order.
    A number 0-100 is that README's beauty score. "#3" is a place on the beauty page, without a score."""
    from . import ROOT
    raw = read_json(Path(path) if path else ROOT / "beauty.json", {})
    raw = raw.get("scores") if isinstance(raw, dict) else None
    out = {}
    for name, value in (raw or {}).items() if isinstance(raw, dict) else []:
        login = str(name).strip().lstrip("@").lower()
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            out[login] = max(0, min(100, int(round(value))))
        elif isinstance(value, str) and re.fullmatch(r"#\d{1,3}", value.strip()):
            out[login] = "#" + str(max(1, int(value.strip()[1:])))
    return out


def beauty_picks(path=None):
    """The maintainers' curated list for the beauty page: "picks" in beauty.json, logins in lower case, in order.
    When it is not empty the page shows exactly these READMEs in this order."""
    from . import ROOT
    raw = read_json(Path(path) if path else ROOT / "beauty.json", {})
    raw = raw.get("picks") if isinstance(raw, dict) else None
    out = []
    for name in raw if isinstance(raw, list) else []:
        login = str(name).strip().lstrip("@").lower()
        if LOGIN_RE.match(login) and login not in out:
            out.append(login)
    return out


def apply_admin_beauty(rec, admin):
    """A beauty score the maintainers set replaces the judged one, so it also counts in the overall score."""
    fixed = admin.get(str(rec.get("login", "")).lower())
    if not isinstance(fixed, int) or not rec.get("scores") or not rec.get("readme_sha"):
        return rec
    scores = [dict(sc, s=fixed) if sc.get("f") == BEAUTY["name"] else sc for sc in rec["scores"]]
    return {**rec, "scores": scores, "overall": overall_of(scores), "beauty_by_admin": True}


def with_beauty(factors):
    """Every day's first category is the same: how beautiful the README is. It replaces the first README
    category the AI invented, so the day still has four categories and all three sources."""
    rest = list(factors)
    for i, f in enumerate(rest):
        if f.get("source") == "readme":
            del rest[i]
            break
    else:
        rest = rest[:-1]
    return [dict(BEAUTY)] + [f for f in rest if f["name"].lower() != BEAUTY["name"].lower()][:FACTORS_PER_DAY - 1]


def ensure_factors(data, ai, date):
    """Today's categories are invented once, saved, then used for everyone."""
    path = Path(data) / "factors" / f"{date}.json"
    saved = read_json(path, None)
    if saved:
        return saved
    if ai is None:
        return None
    earlier = sorted((Path(data) / "factors").glob("*.json"), reverse=True)
    recent = [f["name"] for p in earlier[:30] for f in read_json(p, {}).get("factors", [])]
    record = None
    for _ in range(2):
        try:
            raw, model = ai.factors(date, recent)
            theme, factors = valid_factors(raw)
            factors = with_beauty(factors)
            record = {"date": date, "theme": theme, "factors": factors, "model": model,
                      "prompt_version": PROMPT_VERSION, "source": "generated"}
            break
        except (Declined, ValueError, KeyError, TypeError, RuntimeError) as e:
            print(f"category generation failed: {e}")
    if record is None:
        # No hand-written fallback list exists on purpose. Reuse a set the AI
        # invented on an earlier day, chosen by the date so it is reproducible.
        if not earlier:
            return None
        pick = earlier[int(hashlib.sha256(date.encode()).hexdigest(), 16) % len(earlier)]
        old = read_json(pick, {})
        record = {**old, "date": date, "source": f"reused from {old.get('date')}",
                  "factors": with_beauty(old.get("factors", []))}
    write_json(path, record, indent=1)
    return record


# ---------------------------------------------------------------- 3. judge

NO_README_CATEGORY_CAP = 10   # a README category cannot score above this without a README
NO_README_OVERALL_CAP = 30     # ...and nobody without a README can rank above this overall


def apply_readme_rule(rec):
    """A profile without a README cannot win the day, however good its avatar is. Applied when a verdict is made
    and again when old records are loaded, so it also fixes verdicts written before the rule existed."""
    if rec.get("declined") or rec.get("readme_sha") or not rec.get("scores"):
        return rec
    scores = [dict(sc, s=min(sc["s"], NO_README_CATEGORY_CAP)) if sc.get("src") == "readme" else sc
              for sc in rec["scores"]]
    overall = min(overall_of(scores), NO_README_OVERALL_CAP)
    return {**rec, "scores": scores, "overall": min(rec.get("overall", overall), overall)}


BLANK_WORDS = {"location": ("location", "where", "city", "country", "timezone", "address", "map"),
               "bio": ("bio", "tagline"),
               "company": ("company", "employer", "workplace"),
               "website": ("website", "homepage", "blog", "domain"),
               "status": ("status",)}


PLACEHOLDERS = {"null", "none", "n/a", "na", "nil", "undefined", "unknown", "-", "--", "?", "nan", "empty", "no", "nowhere"}


def blank_fields(profile):
    """Fields that are empty or only a placeholder such as the text 'null'."""
    return [k for k in BLANK_WORDS
            if str(profile.get(k) or "").strip().strip(".").lower() in PLACEHOLDERS | {""}]


def cap_blank(rec, factors, blanks):
    """A category about a field the profile left empty (no location, no bio...) cannot score above the cap."""
    if not blanks or not rec.get("scores"):
        return rec
    scores = []
    for sc, f in zip(rec["scores"], factors):
        text = f"{f.get('name', '')} {f.get('question', '')}".lower()
        hit = f.get("source") == "details" and any(w in text for k in blanks for w in BLANK_WORDS[k])
        scores.append(dict(sc, s=min(sc["s"], NO_README_CATEGORY_CAP)) if hit else sc)
    return {**rec, "scores": scores, "overall": overall_of(scores)}


NON_ENGLISH = re.compile("[\u2e80-\u9fff\uac00-\ud7af\u3040-\u30ff\u0400-\u04ff\u0600-\u06ff\u0e00-\u0e7f\uf900-\ufaff]")


class NotEnglish(ValueError):
    pass


def valid_verdict(raw, factors):
    scores = raw.get("scores") if isinstance(raw, dict) else None
    if not isinstance(scores, list) or len(scores) != len(factors):
        raise ValueError("wrong number of scores")
    out = []
    for factor, s in zip(factors, scores):
        out.append({"f": factor["name"], "e": factor["emoji"], "src": factor.get("source"),
                    "s": max(0, min(100, int(s["score"]))), "r": clean(s.get("reason") or "", 200)})
    title = clean(raw.get("title") or "", 48)
    verdict = clean(raw.get("verdict") or "", 320)
    if NON_ENGLISH.search(title + verdict + "".join(o["r"] for o in out)):
        raise NotEnglish("not English")
    if not title or not verdict:
        raise ValueError("empty title or verdict")
    return {"scores": out, "title": title, "emoji": clean(raw.get("emoji") or "🏆", 8) or "🏆",
            "verdict": verdict, "injection": bool(raw.get("injection_attempt")),
            "unsafe": bool(raw.get("unsafe_content")),
            "overall": overall_of(out)}


def judge_one(ai, factors, profile, mock):
    """Return a verdict record, a declined record, or None for a transient failure."""
    profile = dict(profile)
    profile["avatar"] = None if mock else fetch_avatar(profile.get("avatar_url"))
    profile["achievements"] = None if mock else fetch_achievements(profile["login"])
    base = {"login": profile["login"], "id": profile.get("id"), "name": clean(profile.get("name") or "", 60),
            "readme_sha": profile.get("readme_sha"),
            "avatar_sha": hashlib.sha256(profile["avatar"][1]).hexdigest()[:16] if profile["avatar"] else None}
    try:
        for attempt in range(2):  # the model sometimes slips into Chinese: ask again once
            try:
                raw, model = ai.judge(factors, profile)
                rec = cap_blank({**base, **valid_verdict(raw, factors), "model": model}, factors, blank_fields(profile))
                rec = apply_beauty(rec, profile.get("readme"), seen=bool(profile.get("readme_shot")))
                if profile.get("readme_shot"):
                    rec["readme_seen"] = True   # the model looked at a screenshot of the README
                return apply_readme_rule(apply_admin_beauty(rec, admin_beauty()))
            except NotEnglish:
                if attempt:
                    raise
    except NotEnglish:
        print(f"  {profile['login']}: verdict not in English twice, will retry next run")
        return None
    except (Declined, ValueError, KeyError, TypeError) as e:
        return {**base, "declined": clean(str(e), 80)}
    except RuntimeError as e:  # network or quota: leave for the next run
        print(f"  {profile['login']}: {e}")
        return None


def judge(data, ai, fetch, token, factors, index, active, date, now, mock=False, shots_for=None):
    data = Path(data)
    done = read_day(data, date)
    # A member who left and came back today still has a verdict on file: rebuild their profile data from it.
    for login, rec in done.items():
        if login in index and not user_path(data, login).exists():
            record_user(data, index, active, rec)
    write_json(data / "index.json", index)
    # Members who have never had a verdict go first, then oldest submission.
    pending = sorted((l for l in active if l not in done),
                     key=lambda l: (index[l].get("d") is not None, active[l]))
    budget = min(MAX_EVALS_PER_RUN, MAX_EVALS_PER_DAY - len(done))
    pending = pending[:max(0, budget)]
    judged = 0
    for start in range(0, len(pending), BATCH):
        chunk = pending[start:start + BATCH]
        profiles = fetch(chunk, token)
        for login in chunk:
            if login not in profiles:  # account renamed or deleted
                active.pop(login, None)
        if shots_for:  # a picture of each README for the judge; failing here must not stop the judging
            try:
                for login, jpeg in shots_for(profiles).items():
                    profiles[login] = dict(profiles[login], readme_shot=("image/jpeg", jpeg))
            except Exception as e:
                print(f"README screenshots for the judge failed: {str(e)[:120]}")
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda p: judge_one(ai, factors, p, mock), profiles.values()))
        records = []
        for rec in filter(None, results):
            rec.update({"date": date, "at": now.isoformat(timespec="seconds"),
                        "v": index[rec["login"]]["v"], "prompt_version": PROMPT_VERSION})
            records.append(rec)
        (data / "days").mkdir(parents=True, exist_ok=True)
        with open(data / "days" / f"{date}.jsonl", "a", encoding="utf-8") as fh:
            for rec in records:
                fh.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")
                record_user(data, index, active, rec)
        judged += len(records)
        write_json(data / "index.json", index)
        write_json(data / "active.json", active, indent=0)
        failed = len(profiles) - len(records)
        if failed > max(3, len(profiles) // 2):
            print("too many failures in one batch, stopping this run")
            break
    return judged


def record_user(data, index, active, rec):
    login = rec["login"]
    entry = index[login]
    entry.update({"id": rec.get("id"), "name": rec.get("name") or ""})
    path = user_path(data, login)
    user = read_json(path, {"history": []})
    user.update({"login": login, "id": rec.get("id"), "name": rec.get("name") or ""})
    if login in active:
        until = datetime.fromisoformat(active[login]) + timedelta(days=ACTIVE_DAYS)
        user["active_until"] = until.isoformat(timespec="seconds")
    if not rec.get("declined"):
        entry.update({"t": rec["title"], "e": rec["emoji"], "s": rec["overall"], "d": rec["date"],
                      "n": entry.get("n", 0) + 1})
    user["history"] = ([rec] + [h for h in user["history"] if h.get("date") != rec["date"]])[:HISTORY_PER_USER]
    write_json(path, user)


def run(data, root, profiles, ai, fetch, token=None, now=None, mock=False, shots_for=None):
    now = now or datetime.now(timezone.utc)
    date = now.strftime("%Y-%m-%d")
    index, active = sync(data, root, profiles, now, full=mock)
    factors = ensure_factors(data, ai, date)
    judged = 0
    if ai is not None and factors:
        judged = judge(data, ai, fetch, token, factors["factors"], index, active, date, now, mock, shots_for)
    print(f"{date}: {len(index)} members, {len(active)} active, {judged} judged this run")
    return date
