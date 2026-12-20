"""Package the known engine source into the desktop development artifact."""
from pathlib import Path
import hashlib
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "engine/python/handshake.py"
DESTINATION = ROOT / "desktop/src-tauri/generated/productbrain-engine"


def run():
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise SystemExit("Run this development packaging step on Linux x86-64.")
    with TemporaryDirectory(prefix="productbrain-engine-build-") as p:
        home = Path(p)
        subprocess.run(
            [sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile", "--clean",
             "--name", "productbrain-engine", "--distpath", str(home / "dist"),
             "--add-data", f"{SOURCE.parent / 'agent_skill'}:agent_skill", str(SOURCE)],
            cwd=home, check=True,
        )
        binary = home / "dist/productbrain-engine"
        digest = hashlib.sha256(binary.read_bytes()).hexdigest()
        print(f"Linux development engine: {digest}")
        DESTINATION.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(binary, DESTINATION)
        DESTINATION.chmod(0o500)


if __name__ == "__main__":
    run()
