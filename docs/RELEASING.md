# Releasing mDesk

A release is a Git tag (`v0.1.0`) plus a GitHub Release with the desktop agent installers for every
operating system, a package of the Frappe app, release notes and checksums. GitHub Actions builds
everything and publishes the release when every file is attached. Versions `0.x` and versions with
a suffix (`1.2.0-rc.1`) are published as a **pre-release**.

Repository: `https://github.com/Midocean-Technologies/mdesk` (default branch `main`).

## What a release contains

| File | Built on | For |
|---|---|---|
| `mDesk_<version>_universal.dmg` | macOS runner | macOS 11+ (Apple Silicon and Intel) |
| `mDesk_<version>_x64-setup.exe` | Windows runner | Windows 10/11 — per-machine install, starts at every logon |
| `mDesk_<version>_x64_en-US.msi` | Windows runner | Windows 10/11 — Intune / Group Policy deployment |
| `mDesk_<version>_amd64.deb` | Ubuntu 24.04 runner | Ubuntu 24.04 (Xorg session) |
| `mdesk-app-<version>.tar.gz` | Ubuntu runner | The Frappe app without the agent sources (offline copies; normally install with `bench get-app` from GitHub) |
| `SHA256SUMS.txt` | | Checksums of all of the above |
| Source code (zip / tar.gz) | GitHub | Added by GitHub automatically |

The release notes are the matching section of [CHANGELOG.md](../CHANGELOG.md) plus a downloads table.

## How to release

1. **Write the changelog.** Add a section at the top of `CHANGELOG.md`:

   ```markdown
   ## 0.2.0 — short title (Month YYYY)
   ```

2. **Set the version everywhere** (Frappe app + agent: five files must agree):

   ```bash
   cd apps/mdesk
   python3 scripts/release.py bump 0.2.0
   python3 scripts/release.py check v0.2.0      # must say "ok"
   ```

3. **Test** (server tests on the test site, agent tests):

   ```bash
   bench --site mdesk-test.localhost run-tests --app mdesk
   (cd agent/src-tauri && cargo test)
   ```

4. **Commit, tag and push:**

   ```bash
   git commit -am "chore: release 0.2.0"
   git tag -a v0.2.0 -m "mDesk 0.2.0"
   git push origin main v0.2.0
   ```

5. **Wait for the *Release* workflow** (GitHub → Actions → Release, about 15–25 minutes). It:
   - checks that the tag matches every version file and that CHANGELOG.md has the section — it
     stops early if not;
   - creates a draft release with the notes (hidden until it is published);
   - builds the macOS, Windows and Ubuntu installers and attaches them;
   - packages the Frappe app and adds `SHA256SUMS.txt`;
   - **publishes** the release (pre-release for `0.x`). If any installer fails, the release stays a
     draft and nothing is published.

6. **Check** GitHub → Releases: the files are there and download. Edit the notes if needed.

7. **Update sites.** Frappe Cloud: deploy the bench group with the new commit and update the site.
   Self-hosted: see [INSTALLATION.md → Upgrade](INSTALLATION.md#6-upgrade).

### Building again

If a build fails for a reason outside the code (a runner problem), run the workflow again from
GitHub → Actions → Release → *Run workflow*, with the same tag. Files in the draft are replaced.
If the code must change, delete the tag and the release, fix, and tag again.

## Code signing (not configured yet)

Unsigned installers work but show warnings (macOS: right-click → Open; Windows: SmartScreen). To
sign:

- **macOS** — an Apple Developer ID certificate. Add repository secrets `APPLE_CERTIFICATE`
  (base64 .p12), `APPLE_CERTIFICATE_PASSWORD`, `APPLE_SIGNING_IDENTITY`, and for notarisation
  `APPLE_ID`, `APPLE_PASSWORD` (app-specific password), `APPLE_TEAM_ID`. Then pass them as `env:`
  to the *Build the installer* step in `.github/workflows/release.yml`.
- **Windows** — a code-signing certificate (or Azure Trusted Signing); configure
  `bundle.windows.certificateThumbprint` / `signCommand` in `agent/src-tauri/tauri.conf.json` and
  provide the certificate to the Windows job.

## Versioning

`MAJOR.MINOR.PATCH`. Bump MINOR for new features, PATCH for fixes. The agent and the app share one
version. The agent ↔ server contract has its own `API_VERSION` (see [AGENT_API.md](AGENT_API.md));
change it only for incompatible changes, and release the server first.
