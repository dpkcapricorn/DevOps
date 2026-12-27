"""Build a portable source ZIP from an explicit list, never from the user's data directory."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

here = Path(__file__).resolve().parent
tracker = here if (here / "sources.py").exists() else here.parent / "mutual-funds"
output = here / "mf-portfolio.zip"

FILES = (
    ".gitignore", ".streamlit/config.toml", "README.md", "start.bat", "start.sh",
    "launch.py", "app.py", "balances.py", "downloads.py", "export.py", "ledger.py", "market.py", "research.py",
    "portfolio.py", "replay.py", "strategy.py", "timing.py",
    "test_app.py", "test_balances.py", "test_dashboard.py", "test_portfolio.py",
    "test_replay.py", "test_research.py", "test_timing.py",
    "data/README.md", "data/activity.json.gz", "data/replay.csv.gz", "data/timing.json.gz",
    "history/2026-11/portfolio.csv", "history/2026-11/report.md",
)


def build(destination):
    requirements = (here / "requirements.txt").read_text(encoding="utf-8")
    if tracker != here:
        requirements = requirements.replace("-r ../mutual-funds/requirements.txt",
                                            (tracker / "requirements.txt").read_text().strip())
    with ZipFile(destination, "w", compression=ZIP_DEFLATED) as archive:
        for name in FILES:
            archive.write(here / name, "mf-portfolio/" + name)
        for name in ("report.py", "sources.py"):
            archive.write(tracker / name, "mf-portfolio/" + name)
        archive.writestr("mf-portfolio/requirements.txt", requirements)


if __name__ == "__main__":
    build(output)
    print(output)
