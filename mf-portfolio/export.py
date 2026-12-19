"""Build a self-contained source ZIP with just the initial public paper basket."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

here = Path(__file__).resolve().parent
tracker = here.parent / "mutual-funds"
output = here / "mf-portfolio.zip"

with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
    for name in ("portfolio.py", "test_portfolio.py", "README.md", ".gitignore",
                 "history/2026-11/portfolio.csv", "history/2026-11/report.md"):
        archive.write(here / name, "mf-portfolio/" + name)
    for name in ("report.py", "sources.py", "requirements.txt"):
        archive.write(tracker / name, "mf-portfolio/" + name)
print(output)
