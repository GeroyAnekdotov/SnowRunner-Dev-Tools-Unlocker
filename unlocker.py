"""Run the Windows patcher menu or command line to verify, install or restore the mod."""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

from pak import matches, prepare
from ssl_format import require, unique

VERSION = "0.2.0"
TITLE = "SnowRunner Dev Tools Unlocker"


def digest(data):
    """Compute the SHA-256 fingerprint used to identify an archive and its backup."""
    return hashlib.sha256(data).hexdigest()


def installations():
    """Look for SnowRunner in Steam libraries and Epic Games Launcher manifests."""
    if os.name != "nt":
        return
    import winreg
    roots = {Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Steam"}
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            roots.add(Path(winreg.QueryValueEx(key, "SteamPath")[0]))
    except OSError:
        pass
    for root in list(roots):
        vdf = root / "steamapps/libraryfolders.vdf"
        if vdf.is_file():
            for value in re.findall(r'"path"\s+"([^"]+)"', vdf.read_text(encoding="utf-8-sig")):
                roots.add(Path(value.replace("\\\\", "\\")))
    for root in roots:
        for acf in (root / "steamapps").glob("appmanifest_*.acf"):
            text = acf.read_text(encoding="utf-8-sig", errors="replace")
            match = re.search(r'"installdir"\s+"([^"]+)"', text, re.I)
            if match and re.search(r'"name"\s+"SnowRunner"', text, re.I):
                yield acf.parent / "common" / match[1]
    manifests = Path(os.environ.get("ProgramData", "C:/ProgramData")) / "Epic/EpicGamesLauncher/Data/Manifests"
    for manifest in manifests.glob("*.item"):
        try:
            app = json.loads(manifest.read_text(encoding="utf-8-sig"))
            if app.get("DisplayName", "").casefold() == "snowrunner":
                yield Path(app["InstallLocation"])
        except (ValueError, KeyError, OSError):
            continue


def discover(game):
    """Resolve a game folder or explicit file path to a single PAK containing Release SSL."""
    if game:
        root = game.resolve(strict=True)
    else:
        roots = {x.resolve() for x in installations() if x.is_dir()}
        require(len(roots) == 1, f"Found {len(roots)} game folders. Specify --game PATH.")
        root = roots.pop()
    if root.is_file():
        require(root.suffix.lower() == ".pak", "Select a .pak or the game directory")
        return root
    candidates = []
    for path in root.rglob("*"):
        if path.suffix.lower() != ".pak" or not path.is_file():
            continue
        with ZipFile(path) as archive:
            if matches(archive):
                candidates.append(path)
    return unique(candidates, "PAK with Release SSL (or specify --game FILE.pak)")


def closed():
    """Stop installation or restoration if SnowRunner is running on Windows."""
    if os.name == "nt":
        exe = Path(os.environ["SystemRoot"]) / "System32/tasklist.exe"
        result = subprocess.run([str(exe), "/FI", "IMAGENAME eq SnowRunner.exe", "/FO", "CSV", "/NH"],
                                check=True, stdout=subprocess.PIPE)
        require(b"snowrunner.exe" not in result.stdout.lower(), "Close SnowRunner first.")


def backup_folder(patched):
    """Use the patched archive's fingerprint to find its matching backup folder."""
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local/share")
    return base / TITLE / "Backups" / digest(patched)


def replace(target, old, new):
    """Verify a temporary copy and replace the live PAK only if it has not changed."""
    # Stage beside the live archive so the final rename stays on one volume.
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".unlock-", delete=False) as temp:
        path = Path(temp.name)
        try:
            temp.write(new)
            temp.flush()
            os.fsync(temp.fileno())
        except BaseException:
            temp.close()
            path.unlink(missing_ok=True)
            raise
    try:
        require(path.read_bytes() == new, "Staging verification failed")
        closed()
        require(target.read_bytes() == old, "Archive changed during validation. Retry.")
        os.replace(path, target)
        require(target.read_bytes() == new, "Post-write verification failed. Check the backup.")
    finally:
        path.unlink(missing_ok=True)


def save_backup(data, patched):
    """Keep a verified copy of the original PAK without overwriting an existing backup."""
    folder = backup_folder(patched)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (digest(data) + ".pak")
    if not path.exists():
        with path.open("xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    require(path.read_bytes() == data, "Existing backup is damaged. No replacement made.")
    print("Original backup:", path)


def run(action, target, original=None):
    """Carry out the requested action and check that any backup matches the installed mod."""
    print("Archive:", target)
    data = target.read_bytes()
    print("Current SHA256:", digest(data))
    if action == "restore":
        if original:
            clean = original.read_bytes()
            require(prepare(clean) == data, "This original does not reproduce the installed patch.")
            save_backup(clean, data)
        else:
            backup = unique(backup_folder(data).glob("*.pak"), "matching automatic backup")
            clean = backup.read_bytes()
            require(digest(clean) == backup.stem, "Backup SHA256 mismatch")
            require(prepare(clean) == data, "Backup does not match the installed patch")
        closed()
        replace(target, data, clean)
        print("Original restored. SHA256:", digest(clean))
        return
    result = prepare(data)
    if result is None:
        print("Already installed. All patch signatures verified.")
        backups = list(backup_folder(data).glob("*.pak"))
        if backups:
            path = unique(backups, "automatic backup")
            require(digest(path.read_bytes()) == path.stem, "Backup SHA256 mismatch")
            print("Backup:", path)
        else:
            print("No local backup. Keep your original archive for restore --original PATH.")
        return
    print("Compatible unpatched archive. Patched SHA256:", digest(result))
    if action == "install":
        closed()
        save_backup(data, result)
        replace(target, data, result)
        print("Installed and verified.")


def main():
    """Read the command line or menu choice, find the game and report the result."""
    parser = argparse.ArgumentParser(prog=TITLE)
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("action", choices=("verify", "install", "restore"), nargs="?")
    parser.add_argument("--game", type=Path, help="Game folder or path to the live PAK")
    parser.add_argument("--original", type=Path, help="Original PAK for restoring a legacy installation")
    args = parser.parse_args()
    interactive = not args.action
    try:
        print(TITLE, VERSION)
        if interactive:
            selection = input("1 Verify   2 Install   3 Restore   Enter to exit: ").strip()
            if not selection:
                return 0
            args.action = {"1": "verify", "2": "install", "3": "restore"}.get(selection)
            require(args.action, "Unknown action")
            if not args.game:
                folder = input("Game folder or PAK (Enter for automatic discovery): ").strip().strip('"')
                if folder:
                    args.game = Path(folder)
        require(not args.original or args.action == "restore", "--original is only for restore")
        target = discover(args.game)
        run(args.action, target, args.original)
        return 0
    except Exception as exc:
        print(f"Stopped: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        if interactive:
            input("Press Enter to close.")


if __name__ == "__main__":
    sys.exit(main())
