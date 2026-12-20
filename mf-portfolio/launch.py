"""First-run installer and localhost launcher. Uses only the standard library."""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path


def main():
    root = Path(__file__).resolve().parent
    os.chdir(root)
    env = root / ".venv"
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        if sys.version_info < (3, 12):
            sys.exit("Please install Python 3.12 or newer, then run this launcher again.")
        create = [sys.executable, "-m", "venv", str(env)]
        if importlib.util.find_spec("ensurepip") is None:
            # Some Linux distributions ship venv and pip separately.
            create.append("--without-pip")
        subprocess.run(create, check=True)

    requirements = Path("requirements.txt").read_bytes()
    if not Path("sources.py").is_file():
        shared = Path("../mutual-funds/requirements.txt")
        if not shared.is_file():
            sys.exit("Missing shared readers. Use the standalone ZIP made by export.py.")
        requirements += shared.read_bytes()
    marker = env / "installed-requirements.txt"
    if not marker.is_file() or marker.read_bytes() != requirements:
        print("Installing dashboard packages. Internet access is required for setup.", flush=True)
        pip = [str(python), "-m", "pip"]
        if subprocess.run(pip + ["--version"], capture_output=True).returncode:
            pip = [sys.executable, "-m", "pip", "--python", str(python)]
        subprocess.run(pip + ["install", "-r", "requirements.txt"], check=True)
        marker.write_bytes(requirements)

    os.execv(str(python), [str(python), "-m", "streamlit", "run", "app.py",
                           "--server.address=127.0.0.1", "--browser.gatherUsageStats=false"])


if __name__ == "__main__":
    main()
