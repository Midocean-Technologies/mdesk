#!/usr/bin/env python3
"""Release helper for mDesk (stdlib only; used locally and by .github/workflows/release.yml).

    python3 scripts/release.py version            # print the current version
    python3 scripts/release.py bump 0.2.0         # set the version everywhere
    python3 scripts/release.py check v0.2.0       # versions match the tag, CHANGELOG has a section
    python3 scripts/release.py notes v0.2.0       # release notes (CHANGELOG section + downloads)

The version lives in five places that must agree: the Frappe app (mdesk/__init__.py) and the
desktop agent (package.json, package-lock.json, tauri.conf.json, Cargo.toml / Cargo.lock).
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_INIT = ROOT / "mdesk" / "__init__.py"
PACKAGE_JSON = ROOT / "agent" / "package.json"
PACKAGE_LOCK = ROOT / "agent" / "package-lock.json"
TAURI_CONF = ROOT / "agent" / "src-tauri" / "tauri.conf.json"
CARGO_TOML = ROOT / "agent" / "src-tauri" / "Cargo.toml"
CARGO_LOCK = ROOT / "agent" / "src-tauri" / "Cargo.lock"
CHANGELOG = ROOT / "CHANGELOG.md"
CRATE = "mdesk-agent"
SEMVER = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")


def fail(message: str):
	print(f"error: {message}", file=sys.stderr)
	sys.exit(1)


def strip_tag(tag: str) -> str:
	version = tag[1:] if tag.startswith("v") else tag
	if not SEMVER.match(version):
		fail(f"{tag!r} is not a version like v1.2.3")
	return version


def read_versions() -> dict[str, str | None]:
	app = re.search(r'__version__\s*=\s*"([^"]+)"', APP_INIT.read_text())
	cargo = re.search(r'(?m)^\[package\][^\[]*?^version\s*=\s*"([^"]+)"', CARGO_TOML.read_text())
	lock = re.search(
		rf'(?m)^name = "{re.escape(CRATE)}"\nversion = "([^"]+)"', CARGO_LOCK.read_text()
	)
	package_lock = json.loads(PACKAGE_LOCK.read_text())
	return {
		"mdesk/__init__.py": app.group(1) if app else None,
		"agent/package.json": json.loads(PACKAGE_JSON.read_text()).get("version"),
		"agent/package-lock.json": package_lock.get("version"),
		"agent/package-lock.json (root package)": package_lock.get("packages", {}).get("", {}).get("version"),
		"agent/src-tauri/tauri.conf.json": json.loads(TAURI_CONF.read_text()).get("version"),
		"agent/src-tauri/Cargo.toml": cargo.group(1) if cargo else None,
		"agent/src-tauri/Cargo.lock": lock.group(1) if lock else None,
	}


def current_version() -> str:
	versions = set(read_versions().values())
	if len(versions) != 1 or None in versions:
		fail("versions disagree:\n" + "\n".join(f"  {k}: {v}" for k, v in read_versions().items()))
	return versions.pop()


def changelog_section(version: str) -> str | None:
	text = CHANGELOG.read_text()
	match = re.search(rf"(?m)^## {re.escape(version)}\b[^\n]*\n(.*?)(?=^## |\Z)", text, re.S)
	return match.group(1).strip() if match else None


def _write_json(path: Path, data: dict):
	path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def bump(version: str):
	if not SEMVER.match(version):
		fail(f"{version!r} is not a version like 1.2.3")
	APP_INIT.write_text(re.sub(r'__version__\s*=\s*"[^"]+"', f'__version__ = "{version}"', APP_INIT.read_text()))

	for path in (PACKAGE_JSON, TAURI_CONF):
		data = json.loads(path.read_text())
		data["version"] = version
		_write_json(path, data)

	lock = json.loads(PACKAGE_LOCK.read_text())
	lock["version"] = version
	lock.setdefault("packages", {}).setdefault("", {})["version"] = version
	_write_json(PACKAGE_LOCK, lock)

	CARGO_TOML.write_text(
		re.sub(
			r'(?m)(^\[package\][^\[]*?^version\s*=\s*")[^"]+(")',
			rf"\g<1>{version}\g<2>",
			CARGO_TOML.read_text(),
			count=1,
		)
	)
	CARGO_LOCK.write_text(
		re.sub(
			rf'(?m)(^name = "{re.escape(CRATE)}"\nversion = ")[^"]+(")',
			rf"\g<1>{version}\g<2>",
			CARGO_LOCK.read_text(),
			count=1,
		)
	)
	print(f"version set to {version}: {current_version()}")
	if not changelog_section(version):
		print(f"note: add a '## {version} — …' section to CHANGELOG.md before tagging")


def check(tag: str):
	version = strip_tag(tag)
	current = current_version()
	if current != version:
		fail(f"tag {tag} but the files say {current}; run: python3 scripts/release.py bump {version}")
	if not changelog_section(version):
		fail(f"CHANGELOG.md has no '## {version}' section")
	print(f"ok: {tag} matches every version file and CHANGELOG.md")


def notes(tag: str):
	version = strip_tag(tag)
	section = changelog_section(version)
	if not section:
		fail(f"CHANGELOG.md has no '## {version}' section")
	repo = os.environ.get("GITHUB_REPOSITORY")
	guide = (
		f"https://github.com/{repo}/blob/{tag}/docs/INSTALLATION.md" if repo else "docs/INSTALLATION.md"
	)
	print(
		f"""{section}

## Downloads

| File | For |
|---|---|
| `mDesk_{version}_universal.dmg` | macOS 11+ (Apple Silicon and Intel) |
| `mDesk_{version}_x64-setup.exe` | Windows 10/11 — run as administrator (installs for all users) |
| `mDesk_{version}_x64_en-US.msi` | Windows 10/11 — for Intune / Group Policy |
| `mDesk_{version}_amd64.deb` | Ubuntu 24.04 — Xorg, or Wayland (GNOME) with the bundled *mDesk helper* extension |
| `mdesk-app-{version}.tar.gz` | The Frappe app source without the agent (install with `bench get-app` from GitHub instead when you can) |
| `SHA256SUMS.txt` | Checksums for every file |

The installers are not code-signed yet: macOS needs right-click → Open the first time, Windows
SmartScreen needs *More info → Run anyway*. Install and first-time setup:
[docs/INSTALLATION.md]({guide})."""
	)


def main(argv: list[str]):
	if len(argv) < 2:
		fail(__doc__.strip())
	command, args = argv[1], argv[2:]
	if command == "version":
		print(current_version())
	elif command == "bump" and len(args) == 1:
		bump(args[0])
	elif command == "check" and len(args) == 1:
		check(args[0])
	elif command == "notes" and len(args) == 1:
		notes(args[0])
	else:
		fail(__doc__.strip())


if __name__ == "__main__":
	main(sys.argv)
