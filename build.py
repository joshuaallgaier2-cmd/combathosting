"""Build CombatHosting for the current OS with PyInstaller.

    pip install -r requirements.txt pyinstaller pillow
    python build.py

Output (in release/):
    Windows  CombatHosting-Windows.exe
    macOS    CombatHosting-macOS.zip   (zipped CombatHosting.app)
    Linux    CombatHosting-Linux
"""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "release"
IS_WIN, IS_MAC = sys.platform.startswith("win"), sys.platform == "darwin"

args = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--name", "CombatHosting", "--windowed",
        "--collect-data", "certifi", "--exclude-module", "tkinter",
        "--icon", str(ROOT / "assets" / ("icon.ico" if IS_WIN else "icon.png"))]
if IS_MAC:
    args += ["--osx-bundle-identifier", "io.github.combathosting"]
else:
    args += ["--onefile"]
args.append(str(ROOT / "run_combathosting.py"))
subprocess.run(args, check=True, cwd=ROOT)

OUT.mkdir(exist_ok=True)
dist = ROOT / "dist"
if IS_WIN:
    shutil.copy2(dist / "CombatHosting.exe", OUT / "CombatHosting-Windows.exe")
elif IS_MAC:
    z = OUT / "CombatHosting-macOS.zip"
    z.unlink(missing_ok=True)
    subprocess.run(["ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", str(dist / "CombatHosting.app"), str(z)], check=True)
else:
    shutil.copy2(dist / "CombatHosting", OUT / "CombatHosting-Linux")
    (OUT / "CombatHosting-Linux").chmod(0o755)
print("Built:", *[p.name for p in OUT.iterdir()])
