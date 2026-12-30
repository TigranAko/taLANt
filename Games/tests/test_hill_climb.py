import re
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GAME_DIR = ROOT / "Games" / "hill-climb"
HTML_PATH = GAME_DIR / "index.html"
README_PATH = GAME_DIR / "README.md"

NEW_TITLE = "Горный заезд"
OLD_TITLE_MARKERS = ("hill climb racing", "hill climb")

SAVE_KEYS = (
    "hcr_best",
    "hcr_best_map",
    "hcr_best_combo",
    "hcr_coins",
    "hcr_map",
    "hcr_car",
    "hcr_upgrades",
    "hcr_muted",
    "hcr_run",
)

TAP_TARGET_SELECTORS = (
    ".icon-btn",
    ".btn",
    ".portal-link",
    ".menu-tab",
    ".upg-btn",
    ".link-btn",
    ".pick-card",
    ".pedal",
)


class _AssetCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[str] = []
        self.srcs: list[str] = []
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append(tag.lower())
        values = {key.lower(): (value or "") for key, value in attrs}
        if "src" in values:
            self.srcs.append(values["src"])
        if "href" in values:
            self.hrefs.append(values["href"])


class HillClimbContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = HTML_PATH.read_text(encoding="utf-8")
        cls.readme = README_PATH.read_text(encoding="utf-8")

    def test_original_identity_replaces_reference_name(self) -> None:
        self.assertIn(NEW_TITLE, self.html)
        self.assertIn(NEW_TITLE, self.readme)
        combined = (self.html + "\n" + self.readme).lower()
        for marker in OLD_TITLE_MARKERS:
            self.assertNotIn(marker, combined)

    def test_readme_states_original_code_made_assets(self) -> None:
        text = self.readme.lower()
        self.assertIn("оригинальн", text)
        self.assertIn("вдохновлен", text)
        self.assertIn("canvas", text)
        self.assertIn("webaudio", text)
        self.assertIn("сторонн", text)
        self.assertIn("ассет", text)

    def test_game_stays_self_contained_without_binary_assets(self) -> None:
        parser = _AssetCollector()
        parser.feed(self.html)
        self.assertNotIn("img", parser.tags)
        self.assertNotIn("audio", parser.tags)
        self.assertNotIn("video", parser.tags)
        self.assertNotIn("iframe", parser.tags)
        for src in parser.srcs:
            self.assertIn(src, ("/static/account.js",))
        for href in parser.hrefs:
            self.assertIn(href, ("/",))
        self.assertNotRegex(self.html, r"https?://")
        self.assertNotRegex(self.html, r"url\(\s*['\"]?(?:https?:)?//")
        files = sorted(p.name for p in GAME_DIR.iterdir() if p.is_file())
        self.assertEqual(files, ["README.md", "index.html"])

    def test_storage_keys_and_account_sync_are_preserved(self) -> None:
        for key in SAVE_KEYS:
            self.assertIn(key, self.html, key)
        self.assertIn("GamesAccount.registerGameSync('hill-climb'", self.html)
        sync_match = re.search(
            r"registerGameSync\('hill-climb',\s*\[(.*?)\]\)", self.html, re.S
        )
        self.assertIsNotNone(sync_match)
        sync_block = sync_match.group(1)
        for key in (
            "hcr_best",
            "hcr_coins",
            "hcr_map",
            "hcr_car",
            "hcr_upgrades",
        ):
            self.assertIn(key, sync_block, key)
        for constant in ("BEST_MAP_KEY", "BEST_COMBO_KEY", "RUN_KEY"):
            self.assertIn(constant, sync_block, constant)
        self.assertIn("BEST_MAP_KEY = 'hcr_best_map'", self.html)
        self.assertIn("BEST_COMBO_KEY = 'hcr_best_combo'", self.html)
        self.assertIn("RUN_KEY = 'hcr_run'", self.html)
        self.assertIn("queueGameSave('hill-climb')", self.html)

    def test_safe_area_and_touch_targets_are_declared(self) -> None:
        self.assertIn("viewport-fit=cover", self.html)
        for side in ("top", "right", "bottom", "left"):
            self.assertIn(f"safe-area-inset-{side}", self.html)
        css = self.html
        for selector in TAP_TARGET_SELECTORS:
            pattern = re.escape(selector) + r"\s*\{([^}]*)\}"
            match = re.search(pattern, css)
            self.assertIsNotNone(match, selector)
            self.assertIn("min-height:44px", match.group(1), selector)
        icon_match = re.search(r"\.icon-btn\s*\{([^}]*)\}", css)
        self.assertIsNotNone(icon_match)
        self.assertIn("min-width:44px", icon_match.group(1))

    def test_new_audio_camera_and_surface_hooks_exist(self) -> None:
        for marker in (
            "engineAudio",
            "surfaceAudio",
            "camera.look",
            "get audioState()",
            "surfaceAt",
        ):
            self.assertIn(marker, self.html, marker)

    def test_portal_metadata_uses_original_name(self) -> None:
        server = (ROOT / "Games" / "server.py").read_text(encoding="utf-8")
        self.assertIn(f'"title": "{NEW_TITLE}"', server)
        self.assertNotIn("Hill Climb Racing", server)
        for path in (
            ROOT / "README.md",
            ROOT / "Games" / "README.md",
            ROOT / "AGENTS.md",
        ):
            with self.subTest(path=str(path.relative_to(ROOT))):
                text = path.read_text(encoding="utf-8").lower()
                self.assertNotIn("hill climb racing", text)
        for path in (
            ROOT / "Games" / "static" / "index.html",
            ROOT / "Games" / "static" / "account.js",
        ):
            with self.subTest(path=str(path.relative_to(ROOT))):
                text = path.read_text(encoding="utf-8")
                self.assertIn(NEW_TITLE, text)
                self.assertNotIn("hill climb", text.lower())


if __name__ == "__main__":
    unittest.main()
