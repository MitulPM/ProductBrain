ProductBrain development distribution (unsigned, internal rehearsal only).

The ProductBrain source is Apache-2.0. The bundled local typeface is a
subset of DejaVu Sans; see DejaVu.txt for the font permission and notices.
Other scripts fall back to the user's local system fonts.

The native shell uses Tauri (Apache-2.0 OR MIT), and the webview
uses React (MIT). Linux WebKitGTK is a system dependency.
The engine bundles CPython (PSF License Agreement) and was packaged with
PyInstaller (GPL with bootloader exception). For the pinned versions and
upstream source notices, see the repository lockfiles and:
  https://github.com/tauri-apps/tauri
  https://github.com/facebook/react
  https://www.python.org/psf/license/
  https://pyinstaller.org/en/stable/license.html

This notice is for engineering use; it is not a completed release audit.

Paper & Iris II bundles Latin variable weights for Geist and Newsreader
from @fontsource-variable/geist and @fontsource-variable/newsreader
version 5.3.1. See Geist-OFL.txt and Newsreader-OFL.txt. System fonts
and the existing local fallback remain in the text stack for other glyphs.

Product explorer bundles @tanstack/react-table and @tanstack/table-core
8.21.3 under the MIT license. See TanStack-Table-MIT.txt.

Advanced relationships lazily loads Cytoscape.js 3.35.0 under the MIT
license. See Cytoscape-MIT.txt.

The command palette and measurement fixture use the pinned UI modules
listed in Workspace-UI-Dependencies.txt alongside their upstream notices.

The review lifecycle uses XState 5.24.0 under the MIT license.
See XState-MIT.txt for the upstream notice.

Workspace icons use Lucide React 1.83.0. See Lucide-ISC.txt for the full
upstream icon and attribution notices.

Search uses the pinned Radix Dialog primitive (MIT); its exact upstream
license is in Radix-Dialog-MIT.txt. Its transitive runtime version was
already locked by cmdk.
