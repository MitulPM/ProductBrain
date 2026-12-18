"""Check the fresh repository's local links, artwork and governance."""
from pathlib import Path
from urllib.parse import unquote, urlsplit
import re
import struct
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
DIMENSIONS = {"hero-light.svg": (1600, 600), "hero-dark.svg": (1600, 600),
              "social-preview.svg": (1280, 640), "mark.svg": (64, 64)}
REQUIRED = ["README.md", "CONTRIBUTING.md", "SECURITY.md", "CODE_OF_CONDUCT.md",
            "CHANGELOG.md", "LICENSE", "AGENTS.md", "docs/architecture.md",
            ".github/workflows/repository.yml", ".github/PULL_REQUEST_TEMPLATE.md"]
LINK = re.compile(r'\]\(([^()\s]+)\)|(?:src|srcset)="([^" ]+)"')


def relative_target(folder, raw, root):
    parsed = urlsplit(raw)
    if parsed.scheme or parsed.netloc or not parsed.path:
        return None
    target = (folder / unquote(parsed.path)).resolve()
    if not target.is_relative_to(root):
        raise ValueError(f"Link escapes repository: {raw}")
    return target


def check(root=ROOT):
    errors = []
    for name in REQUIRED:
        if not (root / name).is_file():
            errors.append(f"Missing required file: {name}")
    for path in [*root.glob("*.md"), *(root / "docs").rglob("*.md")]:
        for groups in LINK.findall(path.read_text()):
            url = groups[0] or groups[1]
            target = relative_target(path.parent, url, root)
            if target is not None and not target.exists():
                errors.append(f"{path.name}: missing link target {url}")
    for path in (root / "assets").glob("*.svg"):
        elm = ET.parse(path).getroot()
        for child in elm.iter():
            if child.tag.split("}")[-1] in {"script", "foreignObject", "image"}:
                errors.append(f"{path.name}: external or executable asset element")
            if any(key.lower().startswith("on") for key in child.attrib):
                errors.append(f"{path.name}: event handler")
        expected = DIMENSIONS.get(path.name)
        if expected and (int(elm.get("width")), int(elm.get("height"))) != expected:
            errors.append(f"{path.name}: expected dimensions {expected}")
    png = (root / "assets/social-preview.png").read_bytes()
    if not png.startswith(b"\x89PNG\r\n\x1a\n") or struct.unpack(">II", png[16:24]) != (1280, 640):
        errors.append("Social preview dimensions must be 1280 × 640")
    if len(png) >= 1_000_000:
        errors.append("Social preview must be under 1 MB")
    return errors


if __name__ == "__main__":
    violations = check()
    if violations:
        raise SystemExit("\n".join(violations))
    print("PASS: governance files, local documentation links and original visual assets")
