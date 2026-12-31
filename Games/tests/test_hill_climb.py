import re
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GAME_DIR = ROOT / "Games" / "hill-climb"
HTML_PATH = GAME_DIR / "index.html"
README_PATH = GAME_DIR / "README.md"
ACCOUNT_JS_PATH = ROOT / "Games" / "static" / "account.js"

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

    def test_gameplay_polish_contracts(self) -> None:
        # Тяжёлые blur-фильтры над анимированным canvas снижают FPS на телефонах.
        self.assertNotIn("backdrop-filter", self.html)
        # Физика не должна уходить в slow-motion на низком FPS.
        fd_match = re.search(r"const FD = 1/(\d+);", self.html)
        self.assertIsNotNone(fd_match)
        self.assertLessEqual(int(fd_match.group(1)), 240)
        steps_match = re.search(r"while \(acc >= FD && steps < (\d+)\)", self.html)
        self.assertIsNotNone(steps_match)
        self.assertGreaterEqual(int(steps_match.group(1)), 20)
        # Управление в воздухе и реактивный момент двигателя должны быть мягче.
        air_match = re.search(r"const AIR_TORQUE\s*=\s*([\d.]+);", self.html)
        self.assertIsNotNone(air_match)
        self.assertLessEqual(float(air_match.group(1)), 5.5)
        reaction_match = re.search(r"const ENGINE_REACTION\s*=\s*([\d.]+);", self.html)
        self.assertIsNotNone(reaction_match)
        self.assertLessEqual(float(reaction_match.group(1)), 0.25)
        # Расход топлива задан именованными константами и заметно ощутимее.
        gas_match = re.search(r"const FUEL_GAS_RATE\s*=\s*([\d.]+);", self.html)
        idle_match = re.search(r"const FUEL_IDLE_RATE\s*=\s*([\d.]+);", self.html)
        self.assertIsNotNone(gas_match)
        self.assertIsNotNone(idle_match)
        self.assertGreaterEqual(float(gas_match.group(1)), 4.5)
        self.assertLessEqual(float(gas_match.group(1)), 8.0)
        self.assertGreaterEqual(float(idle_match.group(1)), 0.4)
        # Визуальные детали: спрайт колеса, стоп-сигналы и разметка дистанции.
        for marker in ("wheelSprite", "brakeLightOn", "drawDistanceMarkers"):
            self.assertIn(marker, self.html, marker)
        self.assertNotIn("в воздуха", self.html)

    def test_account_widget_has_no_backdrop_filter_blur(self) -> None:
        account_js = ACCOUNT_JS_PATH.read_text(encoding="utf-8")
        self.assertNotIn("backdrop-filter", account_js)
        self.assertNotRegex(account_js, r"blur\(\s*[1-9]")

    def test_continue_button_shows_checkpoint_map_car_and_plural(self) -> None:
        self.assertIn("function plural(n, one, few, many)", self.html)
        match = re.search(r"function updateContinueBtn\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(match)
        block = match.group(1)
        self.assertIn("Продолжить:", block)
        self.assertIn("pendingCheckpoint.map", block)
        self.assertIn("pendingCheckpoint.car", block)
        self.assertIn("plural(", block)
        self.assertNotIn(" + ' монет'", block)

    def test_gas_hold_from_menu_or_over_starts_and_accelerates(self) -> None:
        self.assertRegex(
            self.html,
            r"if \(isGasKey\(e\.code\)\)\{\s*"
            r"if \(state === 'menu' \|\| state === 'over'\) startGame\(\);\s*"
            r"unlockAudio\(\);\s*"
            r"setGas\(true\);\s*return;",
        )
        self.assertRegex(
            self.html,
            r"bindPedal\(\$\('gasBtn'\),\s*\(\) => \{[^}]*startGame\(\);[^}]*setGas\(true\);",
        )

    def test_air_hint_waits_for_first_landing_and_short_air_delay(self) -> None:
        self.assertIn("let groundedOnce = false;", self.html)
        self.assertIn("let airEpisode = 0;", self.html)
        self.assertRegex(self.html, r"groundedOnce = false;\s*\n\s*airEpisode = 0;")
        self.assertRegex(
            self.html,
            r"const airborne = state === 'play' && groundedOnce && "
            r"airEpisode > [0-9.]+ && !wheels\[0\]\.grounded && !wheels\[1\]\.grounded;",
        )

    def test_distance_markers_compensate_camera_zoom(self) -> None:
        start = self.html.index("function drawDistanceMarkers")
        end = self.html.index("function drawWheel", start)
        block = self.html[start:end]
        self.assertIn("camera.zoom", block)
        self.assertRegex(block, r"scale\(\s*(?:1\s*/\s*Math\.max\([^)]*camera\.zoom|invZoom|inv)")
        self.assertIn("const w = 38, h = 16", block)
        self.assertIn("bold 10px", block)
        self.assertIn("fillRect(-1.7, -28, 3.4, 28)", block)

    def test_russian_pluralization_and_upgrade_wording(self) -> None:
        self.assertIn("function plural(n, one, few, many)", self.html)
        self.assertRegex(self.html, r"plural\(MAPS\.length,\s*'карта',\s*'карты',\s*'карт'\)")
        self.assertRegex(self.html, r"plural\(CARS\.length,\s*'машина',\s*'машины',\s*'машин'\)")
        self.assertIn("'Улучшение „' + b.name + '“ до уровня '", self.html)
        self.assertNotIn("b.name + ' улучшен до уровня '", self.html)
        self.assertNotRegex(self.html, r"\+ ' монет")
        self.assertNotIn("'Купить ' + b.name", self.html)
        self.assertIn("'Купить улучшение „' + b.name + '“ за '", self.html)

    def test_muted_setting_is_synced_with_account(self) -> None:
        sync_match = re.search(
            r"registerGameSync\('hill-climb',\s*\[(.*?)\]\)", self.html, re.S
        )
        self.assertIsNotNone(sync_match)
        self.assertIn("hcr_muted", sync_match.group(1))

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
