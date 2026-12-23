"""Developer Spotlight: AI judges GitHub profiles on categories it invents every day."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _int(name, default):
    try:
        return int(os.environ.get(name) or default)
    except ValueError:
        return default


# Everything that names the repository is derived from the environment, so a
# fork or a rename needs no code change.
REPO = os.environ.get("GITHUB_REPOSITORY") or "OWNER/developer-spotlight"
OWNER, NAME = REPO.split("/", 1)
SITE = (os.environ.get("SITE_URL") or f"https://{OWNER.lower()}.github.io/{NAME}").rstrip("/")
REPO_URL = f"https://github.com/{REPO}"

MODEL = os.environ.get("GEMINI_MODEL") or "gemini-2.5-flash-lite"
PROMPT_VERSION = "5"

FACTORS_PER_DAY = 4
ACTIVE_DAYS = _int("ACTIVE_DAYS", 7)          # a submission stays in the daily round this long
MAX_EVALS_PER_DAY = _int("MAX_EVALS_PER_DAY", 2000)
MAX_EVALS_PER_RUN = _int("MAX_EVALS_PER_RUN", 500)
MAX_README_DEVS = _int("MAX_README_DEVS", 300)  # round avatars in the "everyone" wall of the front page
README_CHARS = 6000                            # profile README text sent to the model
HISTORY_PER_USER = 90
