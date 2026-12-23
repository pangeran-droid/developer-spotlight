"""Screenshots of the profile README, taken only for the few developers featured
on the front page. Uses the Chrome that GitHub's Ubuntu runners already have.
Skipped quietly when Playwright is not installed.
"""
import os
import time
from pathlib import Path

from .pipeline import read_json, write_json

VIEWPORT, MARGIN, THUMB_HEIGHT, FULL_HEIGHT = 1000, 20, 620, 2400
# index value: "<readme sha>:k" when the thumbnail and the tall shot exist, "<readme sha>:l" for the thumbnail only.
# ":f", ":t" and ":2" are the older, unpadded shots: still shown, re-shot when there is room.
CURRENT = ("k", "l")



def shot_path(data, login, full=False):
    return Path(data) / "shots" / login[:2] / (f"{login}-full.jpg" if full else f"{login}.jpg")


def has_shot(index, login, sha, full):
    value = index.get(login, "")
    if not value.startswith(sha):
        return False
    kind = value.split(":", 1)[1] if ":" in value else ""
    return kind == "k" or (not full and kind == "l")


JUDGE_SHOTS_PER_RUN = int(os.environ.get("JUDGE_SHOTS_PER_RUN") or 150)   # new screenshots taken for the judge in one run
JUDGE_SHOT_SECONDS = int(os.environ.get("JUDGE_SHOT_SECONDS") or 900)      # ...and the time they may take in total


class ForJudge:
    """Gives the judge a picture of each README: the thumbnail of its top. Takes the ones that are missing,
    within a count and time budget for the run; a profile left without one is judged from the counts alone."""

    def __init__(self, data, take=None):
        self.data, self.left, self.until = Path(data), JUDGE_SHOTS_PER_RUN, time.monotonic() + JUDGE_SHOT_SECONDS
        self.take = take or capture

    def __call__(self, profiles):
        """profiles: {login: profile}. Returns {login: jpeg bytes} for every README whose current version has a shot."""
        want = {l: (p["readme_sha"], False) for l, p in profiles.items() if p.get("readme_sha")}
        index = read_json(self.data / "shots" / "index.json", {})
        missing = {l: v for l, v in want.items() if not index.get(l, "").startswith(v[0])}
        if missing and self.left > 0 and time.monotonic() < self.until:
            self.left -= self.take(self.data, missing, limit=self.left, until=self.until) or 0
            index = read_json(self.data / "shots" / "index.json", {})
        out = {}
        for l, (sha, _) in want.items():
            path = shot_path(self.data, l)
            if index.get(l, "").startswith(sha) and path.exists():
                out[l] = path.read_bytes()
        return out


def capture(data, targets, limit=30, until=None):
    """targets: ordered {login: (readme_sha, want_tall_shot)}. Takes what is missing, in order,
    and re-shoots only when the README changed. A tall shot also gives the thumbnail.
    `until` is a time.monotonic() deadline: no new page is opened after it."""
    data = Path(data)
    index = read_json(data / "shots" / "index.json", {})
    todo = [(l, s, f) for l, (s, f) in targets.items() if s and not has_shot(index, l, s, f)][:limit]
    if not todo:
        return 0
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("playwright not installed: no screenshots this run")
        return 0
    done = 0
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.environ.get("BROWSER_CHANNEL") or "chrome")
        ctx = browser.new_context(viewport={"width": VIEWPORT, "height": 1600}, color_scheme="dark")
        for login, sha, full_wanted in todo:
            if until is not None and time.monotonic() > until:
                break
            page = ctx.new_page()
            try:
                page.goto(f"https://github.com/{login}", wait_until="domcontentloaded", timeout=30000)
                page.wait_for_function("!!document.querySelector('article.markdown-body')", timeout=10000)
                try:
                    page.wait_for_load_state("networkidle", timeout=8000)
                except Exception:
                    pass
                page.evaluate("window.scrollTo(0, 0)")
                page.wait_for_timeout(300)
                # Give the README room to breathe: padding and a visible border on the article itself.
                page.evaluate("""() => {
                    const el = document.querySelector('#readme article.markdown-body') || document.querySelector('article.markdown-body')
                               || document.querySelector('#readme');
                    const set = (k, v) => el.style.setProperty(k, v, 'important');
                    set('box-sizing', 'border-box'); set('padding', '32px 40px 36px'); set('overflow', 'hidden');
                    set('border', '2px solid #4c566a'); set('border-radius', '12px'); set('background', '#0d1117');
                    el.querySelectorAll('img').forEach(i => i.style.setProperty('max-width', '100%', 'important'));
                    window.__shotEl = el;
                    return null;
                }""")
                page.wait_for_timeout(300)
                box = page.evaluate("""() => {
                    const r = window.__shotEl.getBoundingClientRect();
                    return {x: r.x, y: r.y + window.scrollY, width: r.width, height: r.height};
                }""")
                if box["width"] < 100 or box["height"] < 20:
                    continue
                shot_path(data, login).parent.mkdir(parents=True, exist_ok=True)
                for full, cap in ((True, FULL_HEIGHT), (False, THUMB_HEIGHT)):
                    if full and not full_wanted:
                        continue
                    # Cut the README itself at `cap` (overflow is hidden), so the frame's bottom border and rounded
                    # corners are part of the picture instead of the crop slicing through the content.
                    box = page.evaluate("""(cap) => {
                        const el = window.__shotEl;
                        el.style.setProperty('max-height', cap + 'px', 'important');
                        const r = el.getBoundingClientRect();
                        return {x: r.x, y: r.y + window.scrollY, width: r.width, height: r.height};
                    }""", cap)
                    page.screenshot(path=str(shot_path(data, login, full)), type="jpeg", quality=72, full_page=True,
                                    clip={"x": box["x"], "y": box["y"], "width": box["width"], "height": box["height"]})
                index[login] = sha + (":k" if full_wanted else ":l")
                done += 1
            except Exception as e:
                print(f"  screenshot {login}: {str(e)[:120]}")
            finally:
                page.close()
        browser.close()
    write_json(data / "shots" / "index.json", index)
    print(f"{done} screenshots taken")
    return done
