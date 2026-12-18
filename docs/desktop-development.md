# Linux first-launch development build

This slice is being qualified on Linux x86-64. It is not a production
installer or a claim of support for other platforms. First launch offers a
blank starting state or a read-only fictional example. It does not open a
database, set up an account or contact a provider.

The desktop window loads local React assets. Its named Tauri capability can
read the launch result and quit; it has no shell or filesystem plugin.
Native code reads a fixed bundled resource, checks its ELF architecture and
build-embedded digest, copies only verified bytes into a private directory,
then starts a version handshake. A matching handshake shows the app, engine
and protocol versions. A failure produces a repair message rather than
trying a different file or an executable on PATH. The preparation process is
documented in [the engine handshake](engine-handshake.md).

To build on a compatible development host, install the
[Tauri Linux prerequisites](https://v2.tauri.app/start/prerequisites/), Rust
1.94, Node 24 and Python 3.12. In a disposable build environment:

```sh
python -m pip install -r desktop/engine-build-linux.txt
python scripts/package_linux_engine.py
cd desktop
npm ci
npm run typecheck
npm run tauri -- build --bundles deb -- --locked
```

The Linux desktop CI is designed to install the generated development
package in a disposable runner, run the packaged webview without networking
from a path containing spaces, and check its reported versions. Only a
successful installed smoke run establishes this behavior; the frontend-only
build is not sufficient. Code signing, live workspaces and the production
installer are not part of this slice.

### Development background check
Normal close quits the workspace; there is no enabled connector schedule, autostart registration, paid agent launch or background toggle in the regular desktop profile. The disposable installed fixture exercises hide/show on the native window, checks a single synthetic local scope from the authenticated owner bridge, and revalidates authority before reads and before accepting results. Sleep, offline and resume are injected policy transitions, not physical power or network tests. Disable clears permission and pending work; quitting releases the owner, and no permission is restored on reopening. To recover in the fixture, return to the app and explicitly reauthorize the local scope rather than restarting past due work automatically. Don't expose monitoring controls to users until a supported return-to-window path and actual authority-aware connector are available.
