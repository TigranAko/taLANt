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
        # Управление в воздухе и реактивный момент двигателя должны быть живее,
        # но оставаться в разумных пределах управляемости.
        air_match = re.search(r"const AIR_TORQUE\s*=\s*([\d.]+);", self.html)
        self.assertIsNotNone(air_match)
        self.assertGreaterEqual(float(air_match.group(1)), 6.0)
        self.assertLessEqual(float(air_match.group(1)), 7.0)
        reaction_match = re.search(r"const ENGINE_REACTION\s*=\s*([\d.]+);", self.html)
        self.assertIsNotNone(reaction_match)
        self.assertGreaterEqual(float(reaction_match.group(1)), 0.24)
        self.assertLessEqual(float(reaction_match.group(1)), 0.28)
        # Расход топлива задан именованными константами: 4-5 %/с под газом, ~3 %/с на холостом.
        gas = self._const_number("FUEL_GAS_RATE")
        idle = self._const_number("FUEL_IDLE_RATE")
        self.assertGreaterEqual(gas, 4.0)
        self.assertLessEqual(gas, 5.0)
        self.assertGreaterEqual(idle, 2.5)
        self.assertLessEqual(idle, 3.5)
        # Визуальные детали: спрайт колеса, стоп-сигналы и разметка дистанции.
        for marker in ("wheelSprite", "brakeLightOn", "drawDistanceMarkers"):
            self.assertIn(marker, self.html, marker)
        self.assertNotIn("в воздуха", self.html)

    def _const_number(self, name: str, seen: set[str] | None = None) -> float:
        seen = set(seen or ())
        self.assertNotIn(name, seen)
        seen.add(name)
        match = re.search(rf"\bconst {re.escape(name)}\s*=\s*([^;]+);", self.html)
        self.assertIsNotNone(match, name)
        expr = match.group(1).strip()
        expr = re.sub(
            r"\b[A-Z][A-Z0-9_]*\b",
            lambda m: "(" + str(self._const_number(m.group(0), seen)) + ")",
            expr,
        )
        self.assertRegex(expr, r"^[\d\s.+\-*/()]+$", name)
        return float(eval(expr, {"__builtins__": {}}, {}))

    def test_fuel_drain_is_constant_pressure(self) -> None:
        base = self._const_number("FUEL_BASE_RATE")
        gas_extra = self._const_number("FUEL_GAS_EXTRA")
        idle = self._const_number("FUEL_IDLE_RATE")
        gas = self._const_number("FUEL_GAS_RATE")
        self.assertGreater(base, 0.0)
        self.assertGreaterEqual(idle, 2.5)
        self.assertLessEqual(idle, 3.5)
        self.assertAlmostEqual(idle, base, places=3)
        self.assertGreaterEqual(gas, 4.0)
        self.assertLessEqual(gas, 5.0)
        self.assertGreater(gas, idle)
        self.assertAlmostEqual(gas, base + gas_extra, places=3)
        # Полного бака хватает примерно на 25-35 секунд и под газом, и накатом.
        self.assertGreaterEqual(100.0 / gas, 24.0)
        self.assertLessEqual(100.0 / gas, 35.0)
        self.assertGreaterEqual(100.0 / idle, 25.0)
        self.assertLessEqual(100.0 / idle, 35.0)
        # Расход идёт всегда, умножается на сложность и канистры/предупреждение сохранены.
        self.assertRegex(
            self.html,
            r"const burn\s*=\s*input\.gas\s*\?\s*FUEL_GAS_RATE\s*:\s*FUEL_IDLE_RATE;",
        )
        self.assertRegex(
            self.html,
            r"fuel\s*=\s*Math\.max\(0,\s*fuel\s*-\s*burn\s*\*\s*diff\.fuelDrainMul\s*\*\s*dt\);",
        )
        self.assertIn("fuel = Math.min(100, fuel + CAN_REFILL);", self.html)
        self.assertIn("fuel < 20", self.html)

    def test_hud_shows_distance_to_next_canister(self) -> None:
        fuel_block = re.search(
            r'<div id="fuelWrap">.*?<div id="speedo">', self.html, re.S
        )
        self.assertIsNotNone(fuel_block)
        self.assertIn('id="canDist"', fuel_block.group(0))
        self.assertIn("function nextCanDistanceM()", self.html)
        fn = re.search(r"function nextCanDistanceM\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(fn)
        body = fn.group(1)
        self.assertIn("c.got", body)
        self.assertIn("c.x", body)
        self.assertIn("car.x", body)
        self.assertIn("nextCanX", body)
        self.assertIn("PX_PER_M", body)
        self.assertRegex(self.html, r"canDist\s*:\s*\$\('canDist'\)")
        self.assertGreaterEqual(self.html.count("nextCanDistanceM()"), 2)
        self.assertIn("hudCache.canDist", self.html)
        self.assertIn("до канистры", self.html)
        self.assertRegex(self.html, r"\.canDist\s*\{[^}]*white-space:nowrap")

    def test_readme_documents_fuel_pressure_and_can_hint(self) -> None:
        text = self.readme.lower()
        self.assertRegex(text, r"4\s*[–-]\s*5\s*%/с")
        self.assertRegex(text, r"3\s*%/с")
        self.assertRegex(text, r"25\s*[–-]\s*35")
        self.assertIn("до канистры", text)

    def test_crater_map_is_low_gravity_with_own_theme_and_terrain(self) -> None:
        self.assertIn("id:'crater'", self.html)
        self.assertIn("name:'Кратер'", self.html)
        self.assertIn("gravity:0.38", self.html)
        self.assertIn("surface:'regolith'", self.html)
        self.assertIn("stars:true", self.html)
        # Множитель гравитации применяется к кузову и обоим колёсам в physics.
        start = self.html.index("function physics(dt)")
        end = self.html.index("/* ======================= столкновения", start)
        block = self.html[start:end]
        self.assertRegex(
            block, r"const g\s*=\s*GRAV\s*\*\s*\(activeMap\.gravity\s*\|\|\s*1\)"
        )
        self.assertIn("car.vy += g*dt;", block)
        self.assertIn("for (const w of wheels) w.vy += g*dt;", block)
        self.assertNotIn("car.vy += GRAV*dt", block)
        self.assertNotIn("w.vy += GRAV*dt", block)
        # Собственный процедурный рельеф с кратерами.
        raw_start = self.html.index("function rawHill(x)")
        raw_end = self.html.index("function terrainY(x)", raw_start)
        self.assertIn("activeMap.craters", self.html[raw_start:raw_end])

    def test_crater_visuals_are_drawn_in_code(self) -> None:
        sky_start = self.html.index("function buildSkyCanvas(th)")
        sky_end = self.html.index("function drawSky()", sky_start)
        self.assertIn("th.stars", self.html[sky_start:sky_end])
        self.assertIn("th.clouds === false", self.html)
        tree_start = self.html.index("function drawTree(x, y, s, h)")
        tree_end = self.html.index("function soilPattern", tree_start)
        self.assertIn("kind === 'rock'", self.html[tree_start:tree_end])
        weather_start = self.html.index("function drawWeather()")
        weather_end = self.html.index("function drawSpeedStreaks()", weather_start)
        self.assertIn("type === 'space'", self.html[weather_start:weather_end])
        self.assertIn("surface === 'regolith'", self.html)

    def test_camera_leads_ahead_without_speed_zoom_pump(self) -> None:
        start = self.html.index("function updateCamera(dt)")
        end = self.html.index("рисование: небо", start)
        block = self.html[start:end]
        self.assertRegex(
            block,
            r"Math\.min\(360,\s*vw\*0\.20\)\s*/\s*Math\.max\(0\.65,\s*camera\.zoom\)",
        )
        self.assertRegex(block, r"1 - 0\.03\*speedNorm")
        self.assertNotIn("0.07*speedNorm", block)
        self.assertIn("camera.lookY", block)
        # Компенсация отставания сглаживания: на скорости камера не съезжает назад.
        self.assertRegex(block, r"car\.x \+ camera\.look \+ car\.vx/kx")

    def test_readme_documents_crater_and_camera(self) -> None:
        text = self.readme
        self.assertIn("четыре карты", text.lower())
        self.assertIn("Кратер", text)
        self.assertIn("0,38", text)
        self.assertIn("гравитац", text.lower())
        self.assertIn("камер", text.lower())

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

    @staticmethod
    def _css_block(html: str, marker: str) -> str:
        start = html.index(marker)
        brace = html.index("{", start)
        depth = 0
        for i in range(brace, len(html)):
            if html[i] == "{":
                depth += 1
            elif html[i] == "}":
                depth -= 1
                if depth == 0:
                    return html[start:i + 1]
        raise AssertionError(f"unclosed CSS block: {marker}")

    def test_hud_actions_stay_clickable_above_overlays(self) -> None:
        self.assertIn('class="hud-actions"', self.html)
        actions = re.search(r"\.hud-actions\s*\{([^}]*)\}", self.html)
        self.assertIsNotNone(actions)
        self.assertIn("position:fixed", actions.group(1))
        z_actions = re.search(r"z-index:(\d+)", actions.group(1))
        overlay = re.search(r"\.overlay\s*\{([^}]*)\}", self.html)
        self.assertIsNotNone(overlay)
        z_overlay = re.search(r"z-index:(\d+)", overlay.group(1))
        self.assertIsNotNone(z_actions)
        self.assertIsNotNone(z_overlay)
        self.assertGreater(int(z_actions.group(1)), int(z_overlay.group(1)))
        # Пауза доступна только в заезде/паузе, а не в меню и на экране аварии.
        self.assertRegex(self.html, r'id="pauseBtn"[^>]*disabled')
        self.assertIn("function syncHudActions()", self.html)
        self.assertIn("pauseBtn.disabled", self.html)
        self.assertIn('id="menuSoundBtn"', self.html)
        self.assertIn("body.menu-open .hud-actions{display:none}", self.html)
        for call in ("startGame", "continueRun", "pauseGame", "resumeGame", "goMenu", "doCrash"):
            start = self.html.index(f"function {call}(")
            end = self.html.index("\n  }", start) + 4
            self.assertIn("syncHudActions();", self.html[start:end], call)

    def test_short_landscape_menu_uses_single_inner_scroll(self) -> None:
        low = self._css_block(self.html, "@media (max-height:520px){")
        self.assertIn("grid-template-columns", low)
        self.assertIn("grid-template-areas", low)
        self.assertIn("grid-template-rows", low)
        self.assertRegex(low, r"\.menu-panels\{[^}]*overflow-y:auto")
        self.assertRegex(low, r"#menu\{[^}]*overflow:hidden")
        # Экран аварии и пауза помещаются без прокрутки на 844x390.
        self.assertRegex(low, r"#over \.stats\{[^}]*grid-template-columns:repeat\(4,1fr\)")
        self.assertRegex(low, r"#over \.card\{[^}]*max-height:calc\(100dvh - 16px")
        self.assertRegex(low, r"#paused \.card\{[^}]*max-height:calc\(100dvh - 16px")

    def test_short_landscape_fuel_hud_does_not_cover_car(self) -> None:
        # В ландшафте машина держится слева у земли, поэтому топливо уводим
        # в верхний левый угол, чтобы HUD не перекрывал кузов и трассу.
        low = self._css_block(self.html, "@media (max-height:520px){")
        self.assertRegex(low, r"#fuelWrap\{[^}]*top:calc\(56px \+ env\(safe-area-inset-top\)\)")
        self.assertRegex(low, r"#fuelWrap\{[^}]*bottom:auto")

    def test_wide_short_menu_uses_two_columns(self) -> None:
        block = self._css_block(
            self.html,
            "@media (min-width:900px) and (min-height:521px) and (max-height:900px){",
        )
        self.assertIn("grid-template-columns", block)
        self.assertIn("grid-template-areas", block)
        self.assertRegex(block, r"\.menu-panels\{[^}]*overflow-y:auto")

    def test_small_portrait_menu_fits_viewport(self) -> None:
        block = self._css_block(self.html, "@media (max-width:560px) and (max-height:640px){")
        self.assertIn(".menu-tagline,.menu-hint{display:none}", block)
        self.assertIn("max-height:calc(100dvh - 16px)", block)

    def test_crash_contact_drops_hard_landing_reason(self) -> None:
        start = self.html.index("function crashFromContact()")
        end = self.html.index("function updateBestsForDistance", start)
        block = self.html[start:end]
        self.assertIn("Переворот", block)
        self.assertIn("Кузов задел землю", block)
        self.assertNotIn("Жёсткое приземление", self.html)
        self.assertIn("Бензин закончился", self.html)

    def test_air_coin_arcs_use_existing_rng(self) -> None:
        start = self.html.index("function ensureSpawns")
        end = self.html.index("/* ======================= ввод", start)
        block = self.html[start:end]
        self.assertIn("air:true", block)
        self.assertRegex(block, r"srand\(\)\s*<\s*0\.35")
        self.assertRegex(block, r"4\s*\+\s*Math\.floor\(srand\(\)\s*\*\s*3\)")
        self.assertRegex(block, r"4\*t\*\(1-t\)|4\s*\*\s*t\s*\*\s*\(1\s*-\s*t\)")
        self.assertIn("terrainY", block)
        # Сбор в collect не отфильтровывает воздушные монеты.
        collect_start = self.html.index("function collect()")
        collect_end = self.html.index("/* ======================= обновление игры", collect_start)
        collect_block = self.html[collect_start:collect_end]
        self.assertNotIn("c.air", collect_block)
        self.assertRegex(collect_block, r"dx\*dx\s*\+\s*dy\*dy\s*<\s*grab")

    def test_coin_tiers_thresholds_and_values_shift_earlier(self) -> None:
        start = self.html.index("const COIN_TIERS")
        end = self.html.index("function pick(", start)
        block = self.html[start:end]
        entries = re.findall(
            r"\{\s*min:\s*(\d+)\s*,\s*values:\s*\[([0-9,\s]+)\]\s*\}", block
        )
        self.assertGreaterEqual(len(entries), 5)
        mins = [int(m) for m, _ in entries]
        values = [
            [int(v) for v in vals.split(",") if v.strip()] for _, vals in entries
        ]
        expected = (
            (100, 150, 10),
            (270, 340, 25),
            (560, 650, 50),
            (950, 1050, 100),
        )
        for idx, (lo, hi, base) in enumerate(expected, start=1):
            self.assertGreaterEqual(mins[idx], lo)
            self.assertLessEqual(mins[idx], hi)
            self.assertEqual(min(values[idx]), base)
        self.assertEqual(min(values[0]), 5)
        self.assertEqual(mins, sorted(mins))
        coin_values_match = re.search(
            r"const COIN_VALUES\s*=\s*\[([0-9,\s]+)\]", self.html
        )
        self.assertIsNotNone(coin_values_match)
        coin_values = [
            int(v) for v in coin_values_match.group(1).split(",") if v.strip()
        ]
        for vals in values:
            for v in vals:
                self.assertIn(v, coin_values)
        # Воздушные дуги берут усиленные номиналы, бонус карты сдвигает tier.
        self.assertIn("vals.slice(Math.floor(vals.length/2))", self.html)
        self.assertIn("activeMap.coinBonus", self.html)

    def test_air_time_and_flip_rewards_contract(self) -> None:
        for name, lo, hi in (
            ("AIR_TIME_STEP", 0.5, 2.0),
            ("AIR_TIME_REWARD", 5, 50),
            ("AIR_FLIP_REWARD", 50, 250),
        ):
            match = re.search(rf"const {name}\s*=\s*([\d.]+);", self.html)
            self.assertIsNotNone(match, name)
            self.assertGreaterEqual(float(match.group(1)), lo)
            self.assertLessEqual(float(match.group(1)), hi)
        award = re.search(
            r"function awardAirBonus\(([^)]*)\)\{(.*?)\n  \}", self.html, re.S
        )
        self.assertIsNotNone(award)
        body = award.group(2)
        self.assertIn("coinsRun +=", body)
        self.assertIn("checkpointDirty = true", body)
        self.assertNotIn("totalCoins", body)
        self.assertIn("floaters.push", body)
        self.assertIn("awardAirBonus(AIR_TIME_REWARD, 'Полёт')", self.html)
        self.assertIn("awardAirBonus(AIR_FLIP_REWARD, 'Оборот')", self.html)
        update_start = self.html.index("function updateGame(dt)")
        update_end = self.html.index("const ui = {", update_start)
        update_block = self.html[update_start:update_end]
        self.assertIn("airSpinAngle", update_block)
        self.assertIn("airFlipsPaid", update_block)
        self.assertIn("airNextPay", update_block)
        self.assertIn("Math.PI*2", update_block)
        self.assertIn("runAirTime += dt", update_block)
        reset_start = self.html.index("function resetWorld(cp)")
        reset_end = self.html.index(
            "/* ======================= генерация монет", reset_start
        )
        reset_block = self.html[reset_start:reset_end]
        for var in ("airSpinAngle", "airFlipsPaid", "airNextPay", "airPrevAngle"):
            self.assertIn(var, reset_block)
        over_start = self.html.index("function showOver()")
        over_end = self.html.index("function pauseGame()", over_start)
        self.assertIn("runAirTime", self.html[over_start:over_end])

    def test_readme_describes_air_rewards_and_tiers(self) -> None:
        text = self.readme.lower()
        self.assertIn("воздушны", text)
        self.assertIn("дуг", text)
        self.assertIn("полёт +10", text)
        self.assertIn("оборот +100", text)

    def test_pedals_are_reachable_through_overlay_background(self) -> None:
        overlay_show = re.search(r"\.overlay\.show\s*\{([^}]*)\}", self.html)
        self.assertIsNotNone(overlay_show)
        self.assertIn("pointer-events:none", overlay_show.group(1))
        card = re.search(r"\.overlay\.show\s*>\s*\.card\s*\{([^}]*)\}", self.html)
        self.assertIsNotNone(card)
        self.assertIn("pointer-events:auto", card.group(1))

    def test_game_hotkeys_ignore_account_modal_and_text_inputs(self) -> None:
        self.assertIn("function isTextInputTarget(target)", self.html)
        start = self.html.index("function isTextInputTarget(target)")
        end = self.html.index("\n  }", start) + 4
        block = self.html[start:end]
        for marker in (".gacc-overlay", "input", "textarea", "select", "isContentEditable"):
            self.assertIn(marker, block)
        self.assertRegex(
            self.html,
            r"window\.addEventListener\('keydown', e => \{\s*"
            r"if \(isTextInputTarget\(e\.target\)\) return;",
        )

    def test_narrow_portrait_menu_tabs_and_continue_fit(self) -> None:
        tabs = re.search(r"\.menu-tabs\s*\{([^}]*)\}", self.html)
        self.assertIsNotNone(tabs)
        self.assertIn("repeat(3,minmax(0,1fr))", tabs.group(1))
        self.assertRegex(self.html, r"#continueBtn\s*\{[^}]*flex:none")
        self.assertRegex(
            self.html,
            r"@media \(max-width:360px\)\{[^}]*\.menu-tab\{[^}]*font-size:10\.5px",
        )

    def test_hidden_overlays_are_inert_and_aria_hidden(self) -> None:
        self.assertIn("function syncOverlayA11y()", self.html)
        for overlay_id in ("over", "paused"):
            tag = re.search(rf'<div[^>]*id="{overlay_id}"[^>]*>', self.html)
            self.assertIsNotNone(tag, overlay_id)
            self.assertIn('aria-hidden="true"', tag.group(0))
            self.assertIn("inert", tag.group(0))
        menu = re.search(r'<div[^>]*id="menu"[^>]*>', self.html)
        self.assertIsNotNone(menu)
        self.assertNotIn('aria-hidden="true"', menu.group(0))
        start = self.html.index("function syncOverlayA11y()")
        end = self.html.index("\n  }", start) + 4
        sync = self.html[start:end]
        self.assertIn("aria-hidden", sync)
        self.assertIn(".inert", sync)
        hud_start = self.html.index("function syncHudActions()")
        hud_end = self.html.index("\n  }", hud_start) + 4
        self.assertIn("syncOverlayA11y()", self.html[hud_start:hud_end])

    def test_debug_reset_syncs_overlay_and_hud_state(self) -> None:
        hcr = self.html.index("window.HCR = {")
        start = self.html.index("reset(){", hcr)
        end = self.html.index("\n    },", start) + 7
        block = self.html[start:end]
        self.assertIn("syncHudActions()", block)
        self.assertIn("hideAllOverlays()", block)

    def test_account_widget_touch_targets_meet_minimum(self) -> None:
        js = ACCOUNT_JS_PATH.read_text(encoding="utf-8")
        close = re.search(r"\.gacc-close\{([^}]*)\}", js)
        self.assertIsNotNone(close)
        self.assertIn("width:44px", close.group(1))
        self.assertIn("height:44px", close.group(1))
        for selector in (".gacc-tab", ".gacc-guest-link"):
            block = re.search(rf"{re.escape(selector)}\{{([^}}]*)\}}", js)
            self.assertIsNotNone(block, selector)
            self.assertIn("min-height:44px", block.group(1), selector)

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
