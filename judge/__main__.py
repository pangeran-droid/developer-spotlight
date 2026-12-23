"""python -m judge run [--mock]"""
import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import MODEL, ROOT
from . import avatars, feed, growth, notify, pipeline, render, shots
from . import live
from .ai import Gemini, Mock, Qwen
from .github import fetch_profiles, mock_profiles


def main():
    ap = argparse.ArgumentParser(prog="judge")
    ap.add_argument("command", choices=["run", "render"])
    ap.add_argument("--data", default=str(ROOT / "data"))
    ap.add_argument("--site", default=str(ROOT / "_site"))
    ap.add_argument("--mock", action="store_true", help="fake AI and fake profiles, for local testing")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    now = datetime.now(timezone.utc)
    date = now.strftime("%Y-%m-%d")
    if args.command == "run":
        key, token = os.environ.get("GEMINI_API_KEY"), os.environ.get("GITHUB_TOKEN")
        if args.mock:
            ai, fetch = Mock(), mock_profiles
        elif os.environ.get("DASHSCOPE_API_KEY") and os.environ.get("QWEN_BASE_URL") and token:
            ai, fetch = Qwen(os.environ["DASHSCOPE_API_KEY"], os.environ.get("QWEN_MODEL") or "qwen3.7-flash",
                             os.environ["QWEN_BASE_URL"]), fetch_profiles
        elif key and token:
            ai, fetch = Gemini(key, MODEL), fetch_profiles
        else:
            ai, fetch = None, None
            print("GEMINI_API_KEY or GITHUB_TOKEN is not set: nothing will be judged, pages are still built.")
        pipeline.run(args.data, ROOT, ROOT / "profiles", ai, fetch, token=token, now=now, mock=args.mock,
                     shots_for=None if args.mock or ai is None else shots.ForJudge(args.data))
        usage = getattr(ai, "usage", None)
        if usage and usage["calls"]:
            path = Path(args.data) / "usage" / f"{date}.json"
            total = pipeline.read_json(path, {"calls": 0, "prompt": 0, "output": 0, "thoughts": 0})
            for k in total:
                total[k] += usage[k]
            pipeline.write_json(path, total, indent=1)
            print(f"{type(ai).__name__} this run: {usage['calls']} calls, {usage['prompt']} prompt, {usage['output']} output, "
                  f"{usage['thoughts']} thinking tokens. Today so far: {total['calls']} calls, "
                  f"{total['prompt'] + total['output'] + total['thoughts']} tokens.")
    if args.command == "run" and not args.mock:
        try:
            notify.sync_live(args.data, token)
        except Exception as e:  # a failed notification must never block judging
            print(f"notification failed: {e}")
        try:
            if os.environ.get("FEED_ENABLED") != "true":  # paused: set the repo variable FEED_ENABLED=true to resume
                raise RuntimeError("paused (FEED_ENABLED is not true)")
            feed.sync(args.data, pipeline.read_json(Path(args.data) / "index.json", {}), date, token)
        except Exception as e:  # the feed is a bonus, never a reason to stop
            print(f"feed failed: {e}")
        index, days, _ = render.load(args.data)
        active = pipeline.read_json(Path(args.data) / "active.json", {})
        last = render.latest_verdicts(days)
        ranked = [r["login"] for r in render.top_n(days.get(date, []), render.TOP)]
        targets = {}  # in priority order: newest joins and the top cards get a tall shot, the rest a thumbnail
        for l in render.recent_joins(index, 5, exclude=set(ranked[:render.SHOWN])) + ranked[:render.SHOWN]:
            targets.setdefault(l, True)
        for l, _rec in render.beauty_order(days.get(date, []), index, pipeline.admin_beauty(), last,
                                            picks=pipeline.beauty_picks()):  # tall shots and live views
            targets.setdefault(l, True)
        for l in ranked[render.SHOWN:]:
            targets.setdefault(l, False)
        shots.capture(args.data, {l: (last[l][0].get("readme_sha"), full) for l, full in targets.items() if l in last}, limit=30)
        growth.capture_share(args.data, {l: last[l][0] for l in list(targets) if l in last}, limit=30)
        live.capture(args.data, {l: last[l][0].get("readme_sha") for l in targets if l in last}, token, limit=30)
    text, used = render.build_readme(args.data, date)
    # A mock run must never overwrite the real README (it would be committed by accident).
    target = Path(args.data) / "README.mock.md" if args.mock else ROOT / "README.md"
    target.write_text(text, encoding="utf-8", newline="\n")
    render.site(args.data, args.site, date)
    avatars.write(Path(args.site) / "avatar", used, ROOT / ".avatar-cache", offline=args.mock)
    print(f"{target.name} and {Path(args.site).name}/ written")


if __name__ == "__main__":
    main()
