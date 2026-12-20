"""Verify semantic tokens and offline assets without waiting for a desktop build."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1] / "desktop"
TOKENS = ROOT / "src/paper-iris.css"


def luminance(color):
    rgb = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [part / 12.92 if part <= .04045 else ((part + .055) / 1.055) ** 2.4 for part in rgb]
    return .2126 * linear[0] + .7152 * linear[1] + .0722 * linear[2]


def ratio(a, b):
    first, second = sorted((luminance(a), luminance(b)))
    return (second + .05) / (first + .05)


class PaperIrisTests(unittest.TestCase):
    def test_theme_tokens_meet_text_and_control_contrast_targets(self):
        css = TOKENS.read_text()
        for theme in ("light", "dark"):
            declarations = re.search(r'\[data-paper-theme="' + theme + r'"\]\s*\{([^}]+)\}', css).group(1)
            palette = dict(re.findall(r"--color-([a-z-]+):\s*(#[a-f0-9]{3,6})", declarations))
            palette = {key: color if len(color) == 7 else "#" + "".join(v * 2 for v in color[1:])
                       for key, color in palette.items()}
            for surface in ("canvas", "surface", "accent-wash"):
                for foreground in ("ink", "muted", "accent"):
                    self.assertGreaterEqual(ratio(palette[surface], palette[foreground]), 4.5,
                                            (theme, surface, foreground))
            self.assertGreaterEqual(ratio(palette["accent"], palette["accent-ink"]), 4.5, theme)
            self.assertGreaterEqual(ratio(palette["surface"], palette["control"]), 3, theme)

    def test_fonts_are_bundled_with_notices_and_motion_fallback(self):
        css = TOKENS.read_text()
        for name in ("geist-latin-wght", "newsreader-latin-wght"):
            self.assertIn(f'./assets/{name}.woff2', css)
            self.assertTrue((ROOT / f"src/assets/{name}.woff2").read_bytes().startswith(b"wOF2"))
        for name in ("Geist", "Newsreader"):
            self.assertIn("SIL OPEN FONT LICENSE", (ROOT / f"notices/{name}-OFL.txt").read_text())
        self.assertNotRegex(css, r"url\([\"']?https?://")
        self.assertIn("prefers-reduced-motion: reduce", css)
        self.assertIn("forced-colors: active", css)
