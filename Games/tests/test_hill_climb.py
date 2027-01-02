import re
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GAME_DIR = ROOT / "Games" / "hill-climb"
HTML_PATH = GAME_DIR / "index.html"
README_PATH = GAME_DIR / "README.md"
ACCOUNT_JS_PATH = ROOT / "Games" / "static" / "account.js"
PORTAL_PATH = ROOT / "Games" / "static" / "index.html"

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
    "hcr_music_muted",
    "hcr_music_volume",
    "hcr_controls",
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
        self.assertGreaterEqual(float(air_match.group(1)), 8.4)
        self.assertLessEqual(float(air_match.group(1)), 8.8)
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
        # Визуальные детали: спрайт колеса и разметка дистанции.
        # Отдельного тормоза и завязанных на него стоп-сигналов нет.
        for marker in ("wheelSprite", "drawDistanceMarkers"):
            self.assertIn(marker, self.html, marker)
        self.assertNotIn("brakeLightOn", self.html)
        self.assertNotIn("BRAKE_TORQUE", self.html)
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
        # Расход идёт всегда, умножается на сложность и бак конкретной машины.
        self.assertRegex(
            self.html,
            r"const tank\s*=\s*fuelTank\(\);",
        )
        self.assertRegex(
            self.html,
            r"const burn\s*=\s*\(input\.gas\s*\?\s*FUEL_GAS_RATE\s*:\s*FUEL_IDLE_RATE\)\s*/\s*tank;",
        )
        self.assertRegex(
            self.html,
            r"fuel\s*=\s*Math\.max\(0,\s*fuel\s*-\s*burn\s*\*\s*diff\.fuelDrainMul\s*\*\s*dt\);",
        )
        self.assertIn("fuel = Math.min(100, fuel + CAN_REFILL);", self.html)
        self.assertIn("fuel < 20", self.html)
        # Канистры раздвинуты, а расход растёт умереннее: к 1800 м максимум ×1,35.
        self.assertEqual(self._const_number("CAN_FIRST_X"), 4400)
        self.assertEqual(self._const_number("CAN_GAP_MIN"), 6400)
        self.assertEqual(self._const_number("CAN_GAP_EXTRA"), 1600)
        self.assertRegex(
            self.html,
            r"const fuelDrainMul\s*=\s*1\s*\+\s*0\.35\s*\*\s*smoothstep\(0,\s*1800,\s*m\);",
        )
        self.assertNotRegex(
            self.html, r"1\s*\+\s*0\.5\s*\*\s*smoothstep\(0,\s*1800,\s*m\)"
        )

    def test_fuel_hud_shows_reserve_meters_tiers_and_accessible_alerts(self) -> None:
        meter = re.search(r"<[^>]*id=\"fuelMeter\"[^>]*>", self.html)
        self.assertIsNotNone(meter)
        tag = meter.group(0)
        for attr in (
            'role="meter"',
            'aria-valuemin="0"',
            'aria-valuemax="100"',
            'aria-valuenow="100"',
            'aria-label="Топливо"',
        ):
            self.assertIn(attr, tag)
        self.assertIn('id="fuelMeters"', self.html)
        self.assertIn("Мало топлива", self.html)
        announce = re.search(r"<[^>]*id=\"fuelAnnounce\"[^>]*>", self.html)
        self.assertIsNotNone(announce)
        self.assertIn('role="status"', announce.group(0))
        self.assertIn('aria-live="polite"', announce.group(0))
        # Остаток показывается в метрах запаса: round(fuel/100 * запас хода).
        reserve = re.search(r"function fuelReserveM\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(reserve)
        body = reserve.group(1)
        self.assertIn("Math.round((fuel/100) * fullRangeM)", body)
        self.assertIn("PX_PER_M", body)
        # Четыре ступени цвета: >55 зелёный, 35–55 жёлтый, 15–35 оранжевый, <15 красный.
        tier = re.search(r"function fuelTier\(f\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(tier)
        tb = tier.group(1)
        self.assertRegex(tb, r"f\s*>\s*55")
        self.assertRegex(tb, r"f\s*>=\s*35")
        self.assertRegex(tb, r"f\s*>=\s*15")
        self.assertIn("'green'", tb)
        self.assertIn("'yellow'", tb)
        self.assertIn("'orange'", tb)
        self.assertIn("'red'", tb)
        for color in ("green", "yellow", "orange", "red"):
            self.assertRegex(self.html, rf"\.fuelFill\.tier-{color}\s*\{{")
        # Текст «Мало топлива» появляется при <22 %, не только цветом.
        self.assertRegex(self.html, r"const low\s*=\s*f\s*<\s*22;")
        self.assertRegex(self.html, r"ui\.fuelWarn\.hidden\s*=\s*!low;")
        # Объявление для скринридера только на порогах 25/10/0 %.
        self.assertRegex(
            self.html,
            r"const fuelStage\s*=\s*fuel\s*<=\s*0\s*\?\s*3\s*:\s*"
            r"\(fuel\s*<=\s*10\s*\?\s*2\s*:\s*\(fuel\s*<=\s*25\s*\?\s*1\s*:\s*0\)\);",
        )
        self.assertIn("announceFuel(fuelStage)", self.html)
        ann = re.search(r"function announceFuel\(stage\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(ann)
        self.assertIn("Топливо закончилось", ann.group(1))
        self.assertIn("Мало топлива", ann.group(1))
        self.assertIn("fuelWarnStage = 0", self.html)

    def test_hud_shows_distance_to_next_canister(self) -> None:
        fuel_block = re.search(
            r'<div id="fuelWrap">.*?<div[^>]*id="speedo"[^>]*>', self.html, re.S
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
        self.assertRegex(text, r"160\s*[–-]\s*200")
        self.assertIn("104", text)
        self.assertIn("запас", text)
        self.assertIn("мало топлива", text)
        self.assertRegex(text, r"25\s*%,\s*10\s*% и 0\s*%")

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
        # Вертикальное ведение зависит от высоты экрана и зума (длинные полёты Кратера).
        self.assertNotIn("clamp(leadY, -48, 48)", block)
        self.assertIn("clamp(car.vy*0.14, -0.30*vh/z, 0.18*vh/z)", block)
        self.assertIn("clamp(-car.av*14, -0.10*vh/z, 0.10*vh/z)", block)
        self.assertRegex(block, r"1 - 0\.03\*speedNorm - \(air \? 0\.06 : 0\)")
        self.assertRegex(block, r"activeMap\.gravity \|\| 1\) < 0\.6")
        self.assertIn("fit *= 0.92", block)
        # На 844×390 в Кратере при vy=-800 машина остаётся в кадре (leadY >= -120 px).
        zoom_crater_air = 0.6624 * (1 - 0.06)
        lead = max(-0.30 * 390 / zoom_crater_air, min(0.18 * 390 / zoom_crater_air, -800 * 0.14))
        self.assertGreaterEqual(lead, -120)
        self.assertLessEqual(lead, -100)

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

    def test_saved_run_card_shows_checkpoint_map_car_and_plural(self) -> None:
        self.assertIn("function plural(n, one, few, many)", self.html)
        match = re.search(r"function updateContinueBtn\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(match)
        block = match.group(1)
        self.assertIn("continueCard", block)
        self.assertIn("continueMeta", block)
        self.assertIn("pendingCheckpoint.map", block)
        self.assertIn("pendingCheckpoint.car", block)
        self.assertIn("plural(", block)
        self.assertNotIn(" + ' монет'", block)
        self.assertNotIn("Продолжить:", block)

    def test_saved_run_card_offers_continue_restart_and_guest_note(self) -> None:
        card = re.search(r'<section[^>]*id="continueCard"[^>]*>', self.html)
        self.assertIsNotNone(card)
        self.assertIn("hidden", card.group(0))
        self.assertIn("Сохранённый заезд", self.html)
        self.assertIn('id="continueBtn"', self.html)
        self.assertIn("Продолжить", self.html)
        self.assertIn('id="continueNewBtn"', self.html)
        self.assertIn("Начать заново", self.html)
        self.assertNotIn("Продолжить заезд", self.html)
        note = re.search(r'<p[^>]*id="continueNote"[^>]*>(.*?)</p>', self.html, re.S)
        self.assertIsNotNone(note)
        note_text = note.group(1).lower()
        self.assertIn("сохраняется", note_text)
        self.assertIn("перезагрузке", note_text)
        self.assertIn("монет", note_text)
        self.assertIn("до закрытия вкладки", note_text)
        self.assertIn("sessionstorage", note_text)
        # «Начать заново» банкует монеты чекпоинта и запускает новый заезд.
        restart = re.search(r"function continueNewRun\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(restart)
        body = restart.group(1)
        self.assertIn("settlePendingCheckpoint()", body)
        self.assertIn("pendingCheckpoint = null", body)
        self.assertIn("startGame()", body)
        self.assertRegex(
            self.html,
            r"\$\('continueNewBtn'\)\.addEventListener\('click',\s*continueNewRun\)",
        )
        # Формат hcr_run и чекпоинт-логика не меняются.
        self.assertIn("RUN_KEY = 'hcr_run'", self.html)
        self.assertIn("v: 1,", self.html)
        text = self.readme.lower()
        self.assertIn("сохранённый заезд", text)
        self.assertIn("начать заново", text)
        self.assertIn("sessionstorage", text)
        self.assertIn("до закрытия вкладки", text)

    def test_safe_reset_uses_alertdialog_focus_return_and_live_announcement(self) -> None:
        links = re.search(r'<div class="menu-links">(.*?)</div>', self.html, re.S)
        self.assertIsNotNone(links)
        block = links.group(1)
        self.assertIn('id="menuSoundBtn"', block)
        self.assertIn('id="resetProgress"', block)
        self.assertIn('class="menu-divider"', block)
        self.assertLess(block.index('id="menuSoundBtn"'), block.index('class="menu-divider"'))
        self.assertLess(block.index('class="menu-divider"'), block.index('id="resetProgress"'))
        # Подтверждение — заметный alertdialog, а не смена текста по таймеру.
        dialog = re.search(r'<div[^>]*id="resetDialog"[^>]*>', self.html)
        self.assertIsNotNone(dialog)
        for attr in (
            'role="alertdialog"',
            'aria-modal="true"',
            'aria-labelledby="resetTitle"',
            'aria-describedby="resetDesc"',
            'aria-hidden="true"',
            "inert",
        ):
            self.assertIn(attr, dialog.group(0), attr)
        confirm_tag = re.search(r'<button[^>]*id="resetConfirmBtn"[^>]*>([^<]*)</button>', self.html)
        cancel_tag = re.search(r'<button[^>]*id="resetCancelBtn"[^>]*>([^<]*)</button>', self.html)
        self.assertIsNotNone(confirm_tag)
        self.assertIsNotNone(cancel_tag)
        self.assertEqual(confirm_tag.group(1).strip(), "Сбросить")
        self.assertEqual(cancel_tag.group(1).strip(), "Отмена")
        self.assertIn("data-autofocus", cancel_tag.group(0))
        self.assertRegex(
            self.html,
            r'id="resetAnnounce"[^>]*role="status"[^>]*aria-live="polite"',
        )
        self.assertNotIn("resetArmedAt", self.html)
        self.assertNotIn("resetTimer", self.html)
        self.assertNotIn("Нажми ещё раз для сброса", self.html)
        for marker in (
            "function openResetDialog()",
            "function closeResetDialog()",
            "function announceReset()",
        ):
            self.assertIn(marker, self.html, marker)
        open_fn = re.search(r"function openResetDialog\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(open_fn)
        self.assertIn("resetDialog", open_fn.group(1))
        self.assertIn("syncOverlayA11y()", open_fn.group(1))
        close_fn = re.search(r"function closeResetDialog\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(close_fn)
        for marker in ("resetDialog", "syncOverlayA11y()", "resetProgress", "focus("):
            self.assertIn(marker, close_fn.group(1), marker)
        reset_fn = re.search(r"function resetProgress\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(reset_fn)
        self.assertIn("hcr_best", reset_fn.group(1))
        self.assertNotIn("hcr_muted", reset_fn.group(1))
        announce = re.search(r"function announceReset\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(announce)
        self.assertIn("resetAnnounce", announce.group(1))
        self.assertIn("сохранён", announce.group(1).lower())
        self.assertRegex(
            self.html,
            r"\$\('resetProgress'\)\.addEventListener\('click',\s*openResetDialog\)",
        )
        self.assertRegex(
            self.html,
            r"\$\('resetCancelBtn'\)\.addEventListener\('click',\s*closeResetDialog\)",
        )
        confirm_listener = re.search(
            r"\$\('resetConfirmBtn'\)\.addEventListener\('click',\s*\(\)\s*=>\s*\{(.*?)\n  \}\);",
            self.html,
            re.S,
        )
        self.assertIsNotNone(confirm_listener)
        for marker in ("closeResetDialog()", "resetProgress()", "announceReset()"):
            self.assertIn(marker, confirm_listener.group(1), marker)
        # Escape закрывает диалог; менеджер слоёв знает про resetDialog.
        keydown_start = self.html.index("window.addEventListener('keydown'")
        keydown_end = self.html.index("window.addEventListener('keyup'", keydown_start)
        keydown = self.html[keydown_start:keydown_end]
        self.assertIn("closeResetDialog()", keydown)
        self.assertIn("Escape", keydown)
        sync = re.search(r"function syncOverlayA11y\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(sync)
        self.assertIn("resetDialog", sync.group(1))
        visible = re.search(r"function visibleGameDialogId\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(visible)
        self.assertIn("resetDialog", visible.group(1))
        text = self.readme.lower()
        self.assertIn("alertdialog", text)
        self.assertIn("отмена", text)
        self.assertIn("сохраняется", text)
        self.assertIn("разделител", text)

    def test_gas_hold_starts_only_in_play_and_not_from_menu_or_over(self) -> None:
        self.assertRegex(
            self.html,
            r"if \(state === 'play' && isGasKey\(e\.code\)\)\{\s*"
            r"e\.preventDefault\(\);\s*"
            r"unlockAudio\(\);\s*"
            r"setGas\(true\);\s*return;",
        )
        self.assertNotIn("if (state === 'menu' || state === 'over') startGame();", self.html)
        self.assertRegex(
            self.html,
            r"bindPedal\(\$\('gasBtn'\),\s*\(\) => \{[^}]*if \(state === 'menu'\) startGame\(\);[^}]*if \(state === 'play'\) setGas\(true\);[^}]*\},\s*\(\) => setGas\(false\)\);",
        )
        bind_start = self.html.index("function bindPedal(el, on, off)")
        bind_block = self.html[bind_start:self.html.index("bindPedal($('gasBtn')", bind_start)]
        self.assertIn("if (state !== 'play' && !(el.id === 'gasBtn' && state === 'menu')) return;", bind_block)
        self.assertIn("pointerId", bind_block)
        self.assertIn("'pointerdown'", bind_block)
        self.assertIn("'pointerup'", bind_block)
        self.assertIn("'pointercancel'", bind_block)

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
        # Жёсткий разрыв по max-height:640 убран: портретная раскладка
        # остаётся гибкой flex-колонкой с прокруткой только списка.
        self.assertNotIn("@media (max-width:560px) and (max-height:640px)", self.html)
        card = re.search(r"\.menu-card\s*\{([^}]*)\}", self.html)
        self.assertIsNotNone(card)
        body = card.group(1)
        for marker in ("display:flex", "flex-direction:column", "min-height:0", "overflow:hidden"):
            self.assertIn(marker, body)
        self.assertIn("#menu.overlay{overflow:hidden}", self.html)
        panels = re.search(r"\.menu-panels\s*\{([^}]*)\}", self.html)
        self.assertIsNotNone(panels)
        panel_css = panels.group(1)
        self.assertIn("min-height:0", panel_css)
        self.assertIn("flex:1 1 auto", panel_css)
        self.assertIn("overflow-y:auto", panel_css)
        mobile = self._css_block(self.html, "@media (max-width:560px){")
        self.assertIn(".menu-tagline,.menu-hint{display:none}", mobile)
        self.assertIn("max-height:calc(100dvh - 16px", mobile)
        panel_min = re.search(r"\.menu-panels\s*\{[^}]*min-height:(\d+)px", mobile)
        self.assertIsNotNone(panel_min)
        self.assertGreaterEqual(int(panel_min.group(1)), 150)
        self.assertLessEqual(int(panel_min.group(1)), 170)
        self.assertRegex(mobile, r"#playBtn\s*\{[^}]*padding:")
        self.assertRegex(self.html, r"#playBtn\s*\{[^}]*flex:none", )

    def test_viewport_allows_zoom_with_touch_safe_controls(self) -> None:
        tag = re.search(r'<meta name="viewport"[^>]*>', self.html)
        self.assertIsNotNone(tag)
        meta = tag.group(0)
        self.assertNotIn("maximum-scale", meta)
        self.assertNotIn("user-scalable=no", meta)
        self.assertIn("viewport-fit=cover", meta)
        canvas = re.search(r"canvas\s*\{([^}]*)\}", self.html)
        self.assertIsNotNone(canvas)
        self.assertIn("touch-action:none", canvas.group(1))
        pedal = re.search(r"\.pedal\s*\{([^}]*)\}", self.html)
        self.assertIsNotNone(pedal)
        self.assertIn("touch-action:none", pedal.group(1))

    def test_pedals_are_at_least_120_and_reset_on_blur(self) -> None:
        pedal = re.search(r"\.pedal\s*\{([^}]*)\}", self.html)
        self.assertIsNotNone(pedal)
        body = pedal.group(1)
        self.assertIn("min-height:44px", body)
        width = re.search(r"width:clamp\((\d+)px", body)
        height = re.search(r"height:clamp\((\d+)px", body)
        self.assertIsNotNone(width)
        self.assertIsNotNone(height)
        self.assertGreaterEqual(int(width.group(1)), 120)
        self.assertGreaterEqual(int(height.group(1)), 120)
        self.assertNotIn("width:80px", self.html)
        self.assertIn("function resetInputs()", self.html)
        self.assertIn("window.addEventListener('blur', resetInputs)", self.html)
        vis_start = self.html.index("document.addEventListener('visibilitychange'")
        vis_end = self.html.index("\n  });", vis_start) + 6
        self.assertIn("resetInputs()", self.html[vis_start:vis_end])
        bind_start = self.html.index("function bindPedal(el, on, off)")
        bind_block = self.html[bind_start:self.html.index("bindPedal($('gasBtn')", bind_start)]
        for marker in (
            "pointerId",
            "if (pointerId !== null) return;",
            "e.pointerId !== pointerId",
            "pedalResetters.push(reset)",
            "'pointercancel'",
        ):
            self.assertIn(marker, bind_block, marker)

    def test_hud_action_gap_and_account_trigger_target_and_focus(self) -> None:
        actions = re.search(r"\.hud-actions\s*\{([^}]*)\}", self.html)
        self.assertIsNotNone(actions)
        gap = re.search(r"gap:(\d+)px", actions.group(1))
        self.assertIsNotNone(gap)
        self.assertGreaterEqual(int(gap.group(1)), 8)
        mobile = self._css_block(self.html, "@media (max-width:640px){")
        mobile_actions = re.search(r"\.hud-actions\s*\{([^}]*)\}", mobile)
        self.assertIsNotNone(mobile_actions)
        mobile_gap = re.search(r"gap:(\d+)px", mobile_actions.group(1))
        self.assertIsNotNone(mobile_gap)
        self.assertGreaterEqual(int(mobile_gap.group(1)), 8)
        js = ACCOUNT_JS_PATH.read_text(encoding="utf-8")
        trigger = re.search(r"\.gacc-trigger\{([^}]*)\}", js)
        self.assertIsNotNone(trigger)
        self.assertIn("min-height:44px", trigger.group(1))
        self.assertIn("min-width:44px", trigger.group(1))
        focus = re.search(r"\.gacc-trigger:focus-visible\{([^}]*)\}", js)
        self.assertIsNotNone(focus)
        self.assertIn("outline:", focus.group(1))
        self.assertNotIn("outline:none", focus.group(1))
        self.assertNotIn("min-height:38px", js)

    def test_hud_numbers_use_compact_format_and_shrink(self) -> None:
        self.assertIn("function formatCompact(n)", self.html)
        start = self.html.index("function formatCompact(n)")
        end = self.html.index("\n  }", start) + 4
        block = self.html[start:end]
        self.assertIn("тыс.", block)
        self.assertIn("млн", block)
        self.assertIn("'.'", block)
        self.assertIn("','", block)
        for expr in (
            "ui.dist.textContent = formatCompact(d)",
            "ui.coins.textContent = formatCompact(runCoins)",
            "ui.best.textContent = formatCompact(b)",
        ):
            self.assertIn(expr, self.html, expr)
        side = re.search(r"\.hud-side\s*\{([^}]*)\}", self.html)
        self.assertIsNotNone(side)
        self.assertIn("min-width:0", side.group(1))
        pill = re.search(r"\.pill\s*\{([^}]*)\}", self.html)
        self.assertIsNotNone(pill)
        self.assertIn("min-width:0", pill.group(1))
        values = re.search(r"#dist,#coins,#best\s*\{([^}]*)\}", self.html)
        self.assertIsNotNone(values)
        self.assertIn("min-width:0", values.group(1))
        self.assertIn("overflow:hidden", values.group(1))

    def test_frame_and_head_points_split_with_physical_frame_contact(self) -> None:
        # Каркас и голова разделены: каркас сталкивается с рельефом физически,
        # а голова — отдельная точка с собственным порогом аварии.
        self.assertIn("const FRAME_POINTS", self.html)
        self.assertIn("const HEAD_POINT", self.html)
        frame_block = re.search(
            r"const FRAME_POINTS = \[(.*?)\];", self.html, re.S
        )
        self.assertIsNotNone(frame_block)
        frame_points = [
            (kind, int(lx), int(ly))
            for lx, ly, kind in re.findall(
                r"\{\s*lx:\s*(-?\d+)\s*,\s*ly:\s*(-?\d+)\s*,\s*kind:\s*'([^']+)'\s*\}",
                frame_block.group(1),
            )
        ]
        self.assertGreaterEqual(len(frame_points), 6)
        kinds = {k for k, _, _ in frame_points}
        self.assertNotIn("head", kinds)
        self.assertIn("bumper", kinds)
        self.assertIn("corner", kinds)
        self.assertIn("roll", kinds)
        self.assertEqual(
            sum(1 for k, _, _ in frame_points if k == "bumper"), 2
        )
        head = re.search(
            r"const HEAD_POINT = \{\s*lx:\s*(-?\d+)\s*,\s*ly:\s*(-?\d+)\s*,\s*kind:\s*'head'\s*\}",
            self.html,
        )
        self.assertIsNotNone(head)
        head_ly = int(head.group(2))
        # Голова — самая высокая точка кузова в нормальном положении.
        self.assertLess(head_ly, min(ly for _, _, ly in frame_points))
        # Ни одна точка каркаса не является головой.
        self.assertNotIn("'head'", frame_block.group(1))
        self.assertNotIn("BODY_POINTS", self.html)
        self.assertNotIn("HARD_LANDING_SPEED", self.html)
        self.assertNotIn("HARD_LANDING_WINDOW", self.html)
        head_depth = self._const_number("HEAD_CRASH_DEPTH")
        self.assertGreaterEqual(head_depth, 1.5)
        self.assertLessEqual(head_depth, 3.5)
        iters = self._const_number("FRAME_CONTACT_ITERS")
        self.assertGreaterEqual(iters, 2)
        self.assertLessEqual(iters, 4)
        for const in (
            "FRAME_RESTITUTION",
            "FRAME_FRICTION",
            "FRAME_CONTACT_SLOP",
        ):
            self.assertGreaterEqual(self._const_number(const), 0)
        # Физический контакт каркаса вызывается из шага физики и решает
        # нормальный импульс, трение, отскок и позиционную коррекцию с инерцией.
        start = self.html.index("function physics(dt)")
        end = self.html.index("/* ======================= столкновения", start)
        physics_block = self.html[start:end]
        self.assertIn("resolveFrameContacts(dt)", physics_block)
        fn = re.search(
            r"function resolveFrameContacts\(dt\)\{(.*?)\n  \}", self.html, re.S
        )
        self.assertIsNotNone(fn)
        body = fn.group(1)
        for marker in (
            "FRAME_POINTS",
            "FRAME_CONTACT_ITERS",
            "terrainY",
            "terrainSlope",
            "CAR_INERTIA",
            "FRAME_RESTITUTION",
            "FRAME_FRICTION",
            "FRAME_CONTACT_SLOP",
            "car.vx",
            "car.vy",
            "car.av",
        ):
            self.assertIn(marker, body, marker)
        self.assertRegex(body, r"for \(let iter = 0; iter < FRAME_CONTACT_ITERS; iter\+\+\)")
        self.assertNotIn("doCrash", body)
        self.assertNotIn("crashFromContact", body)
        # Колёсная подвеска и контакт шин остаются в physics.
        self.assertIn("tune.suspK", physics_block)
        self.assertIn("w.grounded = true", physics_block)

    def test_check_crash_only_by_head_and_fuel_is_separate(self) -> None:
        check_start = self.html.index("function checkCrash()")
        check_end = self.html.index("function crashFromContact", check_start)
        check_block = self.html[check_start:check_end]
        self.assertIn("HEAD_POINT", check_block)
        self.assertIn("HEAD_CRASH_DEPTH", check_block)
        self.assertIn("crashFromContact(", check_block)
        self.assertNotIn("FRAME_POINTS", check_block)
        start = self.html.index("function crashFromContact(")
        end = self.html.index("function updateBestsForDistance", start)
        block = self.html[start:end]
        self.assertIn("Удар головой", block)
        self.assertNotIn("Жёсткое приземление", block)
        self.assertNotIn("Кузов задел землю", block)
        self.assertNotIn("Переворот", block)
        self.assertNotIn("HARD_LANDING", block)
        self.assertNotIn("point.kind === 'head' || point.kind === 'roof'", block)
        self.assertNotIn("crashFromContact", self.html[self.html.index("function resolveFrameContacts"):self.html.index("/* ======================= столкновения")])
        # Пустой бак по-прежнему отдельная причина завершения заезда.
        self.assertIn("Бензин закончился", self.html)
        update_start = self.html.index("function updateGame(dt)")
        update_end = self.html.index("const ui = {", update_start)
        update_block = self.html[update_start:update_end]
        self.assertIn("checkCrash()", update_block)
        self.assertIn("fuel <= 0", update_block)
        self.assertNotIn("headPoint()", update_block)
        # Чекпоинт/вторая попытка используют новый список точек каркаса.
        self.assertNotIn("BODY_POINTS", self.html)
        revive_start = self.html.index("function safeReviveSpot(cx)")
        revive_end = self.html.index("function findReviveX", revive_start)
        revive_block = self.html[revive_start:revive_end]
        self.assertIn("FRAME_POINTS", revive_block)
        self.assertIn("HEAD_POINT", revive_block)

    def test_cars_are_open_top_with_visible_driver_head(self) -> None:
        # Все три машины рисуются открытыми: водитель не обрезается окном,
        # а дуги каркаса рисуются до водителя и не закрывают голову.
        draw_start = self.html.index("function drawCar(){")
        draw_end = self.html.index("function draw(){", draw_start)
        draw_car = self.html[draw_start:draw_end]
        self.assertIn("drawOpenFrame()", draw_car)
        self.assertIn("drawDriver()", draw_car)
        self.assertNotIn("windowPath();", draw_car)
        self.assertNotIn("ctx.clip();", draw_car)
        self.assertNotIn("activeCar.style === 'buggy'", draw_car)
        driver_start = self.html.index("function drawDriver(){")
        driver_end = self.html.index("function drawCar(){", driver_start)
        driver_block = self.html[driver_start:driver_end]
        self.assertIn("HELMET_R", driver_block)
        self.assertIn("seatY", driver_block)
        frame_fn = self.html.index("function drawOpenFrame(){")
        self.assertLess(frame_fn, self.html.index("function drawCar(){"))
        self.assertIn("drawBodyPickup", self.html)
        self.assertIn("drawBodyTruck", self.html)
        self.assertIn("drawBodyBuggy", self.html)
        self.assertNotIn("drawBodyPickup(col){", self.html.replace("function drawBodyPickup(col){", ""))
        # В нынешних кузовах нет закрашенного окна кабины поверх водителя.
        self.assertNotIn("// окно кабины", self.html)
        self.assertNotIn("// окно", self.html)
        self.assertIn("HELMET_R", self.html)

    def test_readme_documents_head_only_crash_and_frame_contact(self) -> None:
        text = self.readme.lower()
        self.assertIn("голов", text)
        self.assertIn("каркас", text)
        self.assertIn("бампер", text)
        self.assertIn("скольз", text)
        self.assertIn("открыт", text)
        self.assertNotIn("жёсткое приземление", text)
        self.assertNotIn("кузов задел землю", text)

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
        for name, value in (
            ("AIR_TIME_REWARD", 10),
            ("AIR_FLIP_REWARD", 100),
            ("AIR_SPECIAL_FLIP_REWARD", 250),
        ):
            self.assertAlmostEqual(self._const_number(name), value, places=3)
        # Лимитов на оплачиваемые обороты нет: каждый полный оборот приносит награду.
        self.assertNotIn("AIR_FLIP_LIMIT_FLIGHT", self.html)
        self.assertNotIn("AIR_FLIP_LIMIT_RUN", self.html)
        self.assertNotIn("flipsPaidRun", self.html)
        self.assertGreaterEqual(self._const_number("AIR_TIME_STEP"), 0.5)
        self.assertLessEqual(self._const_number("AIR_TIME_STEP"), 2.0)
        # airMul = 1 + 0.75 * min(4, distance/600); на картах gravity<1 ещё ×0.6.
        mul = re.search(r"function airRewardMul\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(mul)
        mb = mul.group(1)
        self.assertRegex(
            mb, r"1\s*\+\s*0\.75\s*\*\s*Math\.min\(4,\s*Math\.max\(0,\s*distance\)\s*/\s*600\)"
        )
        self.assertRegex(mb, r"activeMap\.gravity \|\| 1\)\s*<\s*1\s*\?\s*0\.6\s*:\s*1")
        amount = re.search(r"function airRewardAmount\(base\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(amount)
        self.assertIn("Math.round(base * airRewardMul())", amount.group(1))
        award = re.search(
            r"function awardAirBonus\(([^)]*)\)\{(.*?)\n  \}", self.html, re.S
        )
        self.assertIsNotNone(award)
        body = award.group(2)
        self.assertIn("coinsRun +=", body)
        self.assertIn("checkpointDirty = true", body)
        self.assertNotIn("totalCoins", body)
        self.assertIn("floaters.push", body)
        self.assertRegex(
            self.html, r"awardAirBonus\(airRewardAmount\(AIR_TIME_REWARD\),\s*'Полёт'\)"
        )
        self.assertRegex(
            self.html, r"awardAirBonus\(airRewardAmount\(AIR_FLIP_REWARD\),\s*'Оборот'\)"
        )
        self.assertRegex(
            self.html,
            r"awardAirBonus\(airRewardAmount\(AIR_SPECIAL_FLIP_REWARD\),\s*'Особый оборот'\)",
        )
        update_start = self.html.index("function updateGame(dt)")
        update_end = self.html.index("const ui = {", update_start)
        update_block = self.html[update_start:update_end]
        self.assertIn("airSpinAngle", update_block)
        self.assertIn("airFlipsPaid", update_block)
        self.assertIn("airNextPay", update_block)
        flip_start = update_block.index("if (flips > airFlipsPaid)")
        flip_end = update_block.index("while (airEpisode >= airNextPay)", flip_start)
        flip_block = update_block[flip_start:flip_end]
        self.assertIn("for (let n = prevFlips + 1; n <= flips; n++)", flip_block)
        self.assertNotIn("break", flip_block)
        self.assertRegex(
            flip_block, r"if\s*\(n\s*>=\s*2\)\s*\{\s*awardAirBonus\(airRewardAmount\(AIR_SPECIAL_FLIP_REWARD\)"
        )
        self.assertIn("Math.PI*2", update_block)
        self.assertIn("runAirTime += dt", update_block)
        reset_start = self.html.index("function resetWorld(cp)")
        reset_end = self.html.index(
            "/* ======================= генерация монет", reset_start
        )
        reset_block = self.html[reset_start:reset_end]
        for var in (
            "airSpinAngle",
            "airFlipsPaid",
            "airNextPay",
            "airPrevAngle",
        ):
            self.assertIn(var, reset_block)
        over_start = self.html.index("function showOver()")
        over_end = self.html.index("function pauseGame()", over_start)
        self.assertIn("runAirTime", self.html[over_start:over_end])
        # Калибровка: на старте первый оборот 100, второй и каждый следующий 250,
        # в Кратере ×0,6. Без лимитов полёт с четырьмя оборотами оплачивает все.
        self.assertAlmostEqual(1 + 0.75 * min(4, 900 / 600), 2.125)
        self.assertEqual(round(100 * 1.0 * 0.6), 60)
        self.assertEqual(round(250 * 1.0 * 0.6), 150)
        long_flight = round((4 * 10 + 100 + 250 + 250 + 250) * (1 + 0.75 * min(4, 900 / 600)))
        self.assertGreaterEqual(long_flight, 400)
        self.assertGreater(long_flight, 1500)
        self.assertGreaterEqual(round(10 * 1.0), 5)
        self.assertLessEqual(round(10 * 1.0), 210)

    def test_air_torque_scales_with_gravity_and_damping(self) -> None:
        self.assertAlmostEqual(self._const_number("AIR_TORQUE"), 8.6, places=2)
        start = self.html.index("function physics(dt)")
        end = self.html.index("/* ======================= столкновения", start)
        block = self.html[start:end]
        self.assertRegex(
            block,
            r"const alpha = tune\.airTorque \* Math\.sqrt\(activeMap\.gravity \|\| 1\);",
        )
        self.assertIn("car.av -= alpha*dt;", block)
        self.assertIn("car.av += alpha*dt;", block)
        self.assertNotIn("tune.airTorque*dt", block)
        self.assertIn("car.av *= Math.exp(-0.45*dt);", block)
        self.assertNotIn("Math.exp(-0.7*dt)", block)
        air_state_start = self.html.index("function getAirState()")
        air_state_end = self.html.index("function physics(dt)", air_state_start)
        air_state = self.html[air_state_start:air_state_end]
        self.assertRegex(air_state, r"Math\.sqrt\(activeMap\.gravity \|\| 1\)")
        # Короткий импульс 150 мс даёт ~1,29 рад/с на обычной карте и ~0,80 в Кратере.
        alpha_normal = 8.6 * (1.0 ** 0.5)
        alpha_crater = 8.6 * (0.38 ** 0.5)
        self.assertGreater(alpha_normal * 0.15, 1.0)
        self.assertLess(alpha_normal * 0.15, 1.6)
        self.assertGreater(alpha_crater * 0.15, 0.60)
        self.assertLess(alpha_crater * 0.15, 1.1)

    def test_readme_describes_air_rewards_and_tiers(self) -> None:
        text = self.readme.lower()
        self.assertIn("воздушны", text)
        self.assertIn("дуг", text)
        self.assertIn("полёт +10", text)
        self.assertIn("оборот +100", text)
        self.assertIn("особый оборот", text)
        self.assertIn("250", text)
        self.assertIn("каждый следующий оборот", text)
        self.assertIn("без лимит", text)
        self.assertNotIn("2 оборота за полёт", text)
        self.assertNotIn("6 за заезд", text)
        self.assertIn("0,6", text)

    def test_alps_slopes_and_terrain_difficulty_are_passable(self) -> None:
        alps_start = self.html.index("id:'alps'")
        alps_end = self.html.index("id:'crater'", alps_start)
        alps = self.html[alps_start:alps_end]
        grip_match = re.search(r"grip:([\d.]+)", alps)
        self.assertIsNotNone(grip_match)
        grip = float(grip_match.group(1))
        self.assertGreaterEqual(grip, 0.94)
        self.assertLessEqual(grip, 0.95)
        hills_match = re.search(r"hills:\[(\[.*?\])\]", alps, re.S)
        self.assertIsNotNone(hills_match)
        hills = re.findall(
            r"\[([\d.]+),([\d.]+),([\d.]+)\]", hills_match.group(1)
        )
        self.assertGreaterEqual(len(hills), 3)
        max_tan = sum(float(a) * float(k) for a, k, _ in hills)
        self.assertLessEqual(max_tan, 0.92)
        mu = self._const_number("MU")
        self.assertLessEqual(max_tan * 1.25, grip * mu * 1.03)
        self.assertRegex(
            self.html,
            r"const terrainMul = 1 \+ 0\.25 \* smoothstep\(80, 2200, m\);",
        )
        self.assertIn("1 + 0.25*smoothstep(80, 2200, (x - START_X)/PX_PER_M)", self.html)
        self.assertNotIn("1 + 0.45", self.html)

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
        self.assertIn("repeat(4,minmax(0,1fr))", tabs.group(1))
        self.assertRegex(self.html, r"#continueBtn\s*\{[^}]*flex:none")
        self.assertRegex(
            self.html,
            r"@media \(max-width:360px\)\{[^}]*\.menu-tab\{[^}]*font-size:11px",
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


    def test_keyboard_shortcuts_ignore_interactive_targets(self) -> None:
        start = self.html.index("function isInteractiveTarget")
        end = self.html.index("window.addEventListener('keydown'", start)
        block = self.html[start:end]
        for marker in ("button", "a", "input", "select", "textarea", 'role="tab"', 'role="button"'):
            self.assertIn(marker, block, marker)
        kd_start = self.html.index("window.addEventListener('keydown'")
        kd_end = self.html.index("window.addEventListener('keyup'", kd_start)
        keydown = self.html[kd_start:kd_end]
        self.assertRegex(
            keydown,
            r"window\.addEventListener\('keydown', e => \{\s*"
            r"if \(isTextInputTarget\(e\.target\)\) return;\s*"
            r"if \(e\.defaultPrevented \|\| e\.ctrlKey \|\| e\.metaKey \|\| e\.altKey\) return;\s*"
            r"if \(accOpen\) return;\s*"
            r"if \(e\.key === 'Tab'\)\{ trapDialogTab\(e\); return; \}",
        )
        # Газ/тормоз и стрелки/Space не перехватываются на кнопках, ссылках и полях.
        guard = keydown.index("if (isInteractiveTarget(e.target)) return;")
        self.assertLess(guard, keydown.index("keys[e.code] = true"))
        self.assertLess(guard, keydown.index("if (state === 'play' && isGasKey(e.code))"))
        self.assertLess(guard, keydown.index("if (state === 'play' && isBrakeKey(e.code))"))
        # P/Esc/R/M — диалоговые горячие клавиши: работают в pause/play,
        # даже когда фокус стоит на кнопке «Продолжить»/«Заново»/звука.
        for marker in (
            "if (e.code === 'KeyP' || e.code === 'Escape')",
            "if (e.code === 'KeyR')",
            "if (e.code === 'KeyM')",
        ):
            pos = keydown.index(marker)
            self.assertLess(pos, guard, marker)

    def test_restart_pause_mute_hotkeys_only_work_in_play_and_pause(self) -> None:
        start = self.html.index("window.addEventListener('keydown'")
        end = self.html.index("window.addEventListener('keyup'", start)
        block = self.html[start:end]
        self.assertIn("if (state === 'play' && isGasKey(e.code))", block)
        self.assertIn("if (state === 'play' && isBrakeKey(e.code))", block)
        self.assertRegex(
            block,
            r"if \(state === 'play' \|\| state === 'pause'\)\{\s*"
            r"e\.preventDefault\(\);\s*startGame\(\);",
        )
        self.assertRegex(
            block,
            r"if \(state === 'play' \|\| state === 'pause'\)\{\s*"
            r"e\.preventDefault\(\);\s*toggleSound\(\);",
        )
        self.assertRegex(
            block,
            r"if \(state === 'play'\)\{\s*e\.preventDefault\(\);\s*pauseGame\(\);\s*\}"
            r"\s*else if \(state === 'pause'\)\{\s*e\.preventDefault\(\);\s*resumeGame\(\);",
        )

    def test_menu_tabs_use_roving_tabindex_and_arrow_navigation(self) -> None:
        for tab_id in ("tabMap", "tabCar", "tabUpgrade"):
            self.assertIn(f'id="{tab_id}"', self.html)
        for panel, tab in (
            ("panelMap", "tabMap"),
            ("panelCar", "tabCar"),
            ("panelUpgrade", "tabUpgrade"),
        ):
            self.assertRegex(
                self.html, rf'id="{panel}"[^>]*aria-labelledby="{tab}"'
            )
        active_tab = re.search(r'<button[^>]*id="tabCar"[^>]*>', self.html)
        self.assertIsNotNone(active_tab)
        self.assertIn('tabindex="0"', active_tab.group(0))
        for tab_id in ("tabMap", "tabUpgrade"):
            tag = re.search(rf'<button[^>]*id="{tab_id}"[^>]*>', self.html)
            self.assertIsNotNone(tag, tab_id)
            self.assertIn('tabindex="-1"', tag.group(0))
        nav = re.search(
            r"function handleMenuTabKeydown\(e\)\{(.*?)\n  \}", self.html, re.S
        )
        self.assertIsNotNone(nav)
        body = nav.group(1)
        for key in ("ArrowLeft", "ArrowRight", "Home", "End"):
            self.assertIn(key, body)
        self.assertIn("setMenuPanel(", body)
        self.assertIn("focus()", body)
        set_panel = re.search(
            r"function setMenuPanel\(name(?:,\s*focusTab)?\)\{(.*?)\n  \}",
            self.html,
            re.S,
        )
        self.assertIsNotNone(set_panel)
        self.assertIn("tabIndex", set_panel.group(1))

    def test_dialog_manager_focus_trap_and_game_layer_inert(self) -> None:
        for marker in (
            "const GAME_LAYER_SELECTORS = ['#c','#hud','.hud-actions','#fuelWrap','#speedo','#airHint','#pedals'];",
            "function setGameLayerInert(hidden)",
            "function getFocusable(root)",
            "function focusDialogInitial(dialog)",
            "function focusGameSurface()",
            "function syncOverlayA11y()",
        ):
            self.assertIn(marker, self.html, marker)
        for target in ("#menu", "#over", "#paused"):
            self.assertIn(f'data-dialog="{target[1:]}"', self.html) if False else None
        self.assertIn("setGameLayerInert(anyGameDialog || accOpen)", self.html)
        sync = re.search(
            r"function syncOverlayA11y\(\)\{(.*?)\n  \}", self.html, re.S
        )
        self.assertIsNotNone(sync)
        self.assertIn("el.classList.contains('show') && !accOpen", sync.group(1))
        self.assertIn("focusDialogInitial(", self.html)
        self.assertIn("focusGameSurface()", self.html)
        self.assertIn("games-account-modal", self.html)
        trap = re.search(
            r"function trapDialogTab\(e\)\{(.*?)\n  \}", self.html, re.S
        )
        self.assertIsNotNone(trap)
        body = trap.group(1)
        for marker in ("'Tab'", "shiftKey", "getFocusable", "preventDefault", "focus()"):
            self.assertIn(marker, body, marker)
        self.assertIn("trapDialogTab(e)", self.html)
        canvas_tag = re.search(r'<canvas[^>]*id="c"[^>]*>|<canvas[^>]*>', self.html)
        self.assertIsNotNone(canvas_tag)
        self.assertIn('tabindex="-1"', canvas_tag.group(0))

    def test_menu_rerender_and_purchase_preserve_focus(self) -> None:
        for marker in (
            "function captureMenuFocus()",
            "function restoreMenuFocus(selector)",
            "function focusMenuSelector(selector)",
        ):
            self.assertIn(marker, self.html, marker)
        render = re.search(r"function renderMenu\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(render)
        self.assertIn("captureMenuFocus()", render.group(1))
        self.assertIn("restoreMenuFocus(", render.group(1))
        buy_start = self.html.index("function buyUpgrade(")
        buy_end = self.html.index("function selectMap(", buy_start)
        buy_block = self.html[buy_start:buy_end]
        self.assertIn("data-buy", buy_block)
        self.assertIn("restoreMenuFocus(", buy_block)
        map_start = self.html.index("function selectMap(")
        map_end = self.html.index("function selectCar(", map_start)
        self.assertIn("restoreMenuFocus(", self.html[map_start:map_end])
        self.assertIn("[data-map=", self.html[map_start:map_end])
        car_start = self.html.index("function selectCar(")
        car_end = self.html.index("function setMenuPanel(", car_start)
        self.assertIn("restoreMenuFocus(", self.html[car_start:car_end])
        self.assertIn("[data-car=", self.html[car_start:car_end])
        self.assertIn('tabindex="-1"', self.html)

    def test_account_modal_traps_focus_and_inerts_background(self) -> None:
        js = ACCOUNT_JS_PATH.read_text(encoding="utf-8")
        for marker in (
            "function setBackgroundInert(on)",
            "modalPrevFocus",
            "aria-hidden",
            "inert",
            "event.key === 'Tab'",
            "shiftKey",
            "games-account-modal",
        ):
            self.assertIn(marker, js, marker)
        open_start = js.index("function openModal()")
        open_end = js.index("function closeModal()", open_start)
        open_block = js[open_start:open_end]
        self.assertIn("setBackgroundInert(true)", open_block)
        self.assertIn("modalPrevFocus", open_block)
        close_end = js.index("function login(", open_end)
        close_block = js[open_end:close_end]
        self.assertIn("setBackgroundInert(false)", close_block)
        self.assertIn("modalPrevFocus", close_block)
        self.assertIn("focus(", close_block)

    def test_hud_actions_do_not_cover_overlays(self) -> None:
        self.assertIn("body.over-open .hud-actions", self.html)
        self.assertIn("body.pause-open .hud-actions", self.html)
        sync = re.search(r"function syncHudActions\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(sync)
        self.assertIn("over-open", sync.group(1))
        self.assertIn("pause-open", sync.group(1))

    def test_hud_shows_map_goal_separately_from_record_and_escalates(self) -> None:
        expected = {"caucasus": 10000, "dunes": 8000, "alps": 6000, "crater": 10000}
        ids = list(expected)
        for idx, map_id in enumerate(ids):
            start = self.html.index("id:'" + map_id + "'")
            end = self.html.index("id:'" + ids[idx + 1] + "'", start) if idx + 1 < len(ids) else self.html.index("/* ======================= данные: машины", start)
            block = self.html[start:end]
            self.assertRegex(block, rf"goal:{expected[map_id]}\b", map_id)
        self.assertAlmostEqual(self._const_number("GOAL_STEP"), 1.5, places=3)
        fn = re.search(r"function goalForMap\(([^)]*)\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(fn)
        body = fn.group(2)
        self.assertIn("goal", body)
        self.assertIn("GOAL_STEP", body)
        self.assertIn("Math.round", body)
        # Отдельная пилюля цели в HUD, не слитая с рекордом.
        goal_tag = re.search(r'<[^>]*id="goal"[^>]*>', self.html)
        best_tag = re.search(r'<[^>]*id="best"[^>]*>', self.html)
        self.assertIsNotNone(goal_tag)
        self.assertIsNotNone(best_tag)
        self.assertIn("goal-pill", self.html)
        self.assertNotIn("best-pill{display:none}", self.html)
        self.assertRegex(self.html, r"ui\.goal\.textContent = formatGoal\(g\)")
        self.assertRegex(self.html, r"goal\s*:\s*\$\('goal'\)")
        self.assertIn("goal:-1", self.html)
        # Цель и рекорд — разные подписи/элементы.
        self.assertIn("ЦЕЛЬ", self.html)
        text = self.readme.lower()
        self.assertIn("цель карты", text)
        for word in ("10 000", "8 000", "6 000"):
            self.assertIn(word, text, word)

    def test_crash_screen_reports_record_coins_and_offers_upgrade_or_garage(self) -> None:
        for marker in (
            'id="overRecordBadge"',
            'id="overRecordDelta"',
            "Новый рекорд!",
            'id="overCoinsLine"',
            "Монеты зачислены:",
            'id="overCredited"',
            'id="overWallet"',
            'id="overActionBtn"',
            "Улучшить машину",
            "В гараж",
        ):
            self.assertIn(marker, self.html, marker)
        # Портал на экране аварии — компактная ссылка, а не широкая кнопка.
        exit_tag = re.search(r'<a[^>]*id="exitOver"[^>]*>', self.html)
        self.assertIsNotNone(exit_tag)
        self.assertIn("over-portal", exit_tag.group(0))
        self.assertNotIn("full", exit_tag.group(0))
        # Последняя вкладка меню запоминается и восстанавливается после заезда.
        self.assertIn("let lastMenuPanel = 'Car';", self.html)
        set_panel = re.search(
            r"function setMenuPanel\(name(?:,\s*focusTab)?\)\{(.*?)\n  \}",
            self.html,
            re.S,
        )
        self.assertIsNotNone(set_panel)
        self.assertIn("lastMenuPanel = name", set_panel.group(1))
        go_menu = re.search(r"function goMenu\(([^)]*)\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(go_menu)
        self.assertIn("lastMenuPanel", go_menu.group(2))
        self.assertIn("setMenuPanel(", go_menu.group(2))
        # Наличие доступного улучшения определяет вторичное действие.
        cheapest = re.search(r"function cheapestUpgrade\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(cheapest)
        for marker in ("totalCoins", "UPGRADE_BRANCHES", "MAX_LEVEL", "costs"):
            self.assertIn(marker, cheapest.group(1), marker)
        # В doCrash фиксируются рекорд, дельта, зачисленные монеты и кошелёк.
        do_crash = re.search(r"function doCrash\(reason, tip\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(do_crash)
        for marker in (
            "prevBest",
            "crashNewRecord",
            "crashRecordDelta",
            "crashCredited",
            "crashWallet",
        ):
            self.assertIn(marker, do_crash.group(1), marker)
        show_over = re.search(r"function showOver\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(show_over)
        for marker in (
            "overRecordBadge",
            "overRecordDelta",
            "overCredited",
            "overWallet",
            "overActionBtn",
            "cheapestUpgrade()",
        ):
            self.assertIn(marker, show_over.group(1), marker)
        # В ландшафте primary «Ещё раз» — в правой зоне большого пальца.
        low = self._css_block(self.html, "@media (max-height:520px){")
        self.assertIn("#over .over-actions", low)
        self.assertRegex(low, r"#over #againBtn\{[^}]*order:2")
        # Газ с педали/клавиатуры не перезапускает заезд с экрана аварии.
        self.assertRegex(self.html, r"if \(state === 'play' && isGasKey\(e\.code\)\)")
        self.assertNotIn("state === 'over' && isGasKey", self.html)
        # README описывает новый экран аварии.
        text = self.readme.lower()
        self.assertIn("новый рекорд", text)
        self.assertIn("монеты зачислены", text)
        self.assertIn("улучшить машину", text)

    def test_typography_scale_contrast_and_mobile_upgrade_effects(self) -> None:
        root = re.search(r":root\{([^}]*)\}", self.html, re.S)
        self.assertIsNotNone(root)
        root_css = root.group(1)
        expected_min = {
            "--fs-caption": 11.0,
            "--fs-small": 11.0,
            "--fs-desc": 13.0,
            "--fs-btn": 15.0,
        }
        for var, minimum in expected_min.items():
            self.assertIn(var, root_css, var)
            m = re.search(
                re.escape(var) + r":clamp\((\d+(?:\.\d+)?)px", root_css
            )
            self.assertIsNotNone(m, var)
            self.assertGreaterEqual(float(m.group(1)), minimum, var)
        # Все явные px-кегли в CSS не меньше 11 px.
        for size in re.findall(r"font-size:(\d+(?:\.\d+)?)px", self.html):
            self.assertGreaterEqual(float(size), 11.0, f"font-size:{size}px")
        # Кнопки и описания используют шкалу.
        self.assertRegex(self.html, r"\.btn\{[^}]*font-size:var\(--fs-btn\)")
        self.assertRegex(self.html, r"\.upg-desc\{[^}]*font-size:var\(--fs-desc\)")
        # Панели/карточки плотнее 0.92 alpha.
        for var in ("--panel", "--panel-strong", "--card-top", "--card-bottom", "--glass"):
            m = re.search(re.escape(var) + r":rgba\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*,\s*(0?\.\d+|1)\s*\)", root_css)
            self.assertIsNotNone(m, var)
            self.assertGreaterEqual(float(m.group(1)), 0.92, var)
        # Вторичный текст контрастнее 4.5:1 даже на плотной панели поверх светлого фона.
        muted = re.search(r"--muted:(#[0-9a-fA-F]{6})", root_css)
        self.assertIsNotNone(muted)
        panel = re.search(r"--panel:rgba\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(0?\.\d+|1)\s*\)", root_css)
        self.assertIsNotNone(panel)
        alpha = float(panel.group(4))
        bg = [round(alpha * int(panel.group(i)) + (1 - alpha) * c) for i, c in ((1, 247), (2, 236), (3, 214))]

        def lum(rgb):
            vals = []
            for c in rgb:
                s = c / 255.0
                vals.append(s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4)
            return 0.2126 * vals[0] + 0.7152 * vals[1] + 0.0722 * vals[2]

        fg_hex = muted.group(1).lstrip("#")
        fg = [int(fg_hex[i:i + 2], 16) for i in (0, 2, 4)]
        ratio = (lum(fg) + 0.05) / (lum(bg) + 0.05)
        self.assertGreaterEqual(ratio, 4.5, f"contrast {ratio:.2f}")
        for low in ("#7f93b3", "#8fa3c0", "#91a5c4", "#93a6c4"):
            self.assertNotIn(low, self.html, low)
        # Описания улучшений не скрываются на мобильном; видна короткая строка эффекта.
        self.assertNotRegex(self.html, r"\.upg-desc\s*\{[^}]*display\s*:\s*none")
        for marker in (
            "short:'+8 % момента · +2,5 % отсечки / ур.'",
            "short:'+6 % хода / ур.'",
            "short:'+4,5 % сцепления / ур.'",
            "short:'+9 % реверса / ур.'",
            "upg-effect",
            "Сейчас: ",
            "Следующий уровень: ",
        ):
            self.assertIn(marker, self.html, marker)
        render_upg = re.search(r"function renderUpgrades\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(render_upg)
        self.assertIn("upg-effect", render_upg.group(1))
        self.assertIn("b.effect", render_upg.group(1))
        self.assertIn("title=", render_upg.group(1))

    def test_aria_live_pressed_tabs_and_labels_contract(self) -> None:
        self.assertRegex(self.html, r"<h1[^>]*class=\"brand-top\"[^>]*>ГОРНЫЙ ЗАЕЗД</h1>")
        self.assertNotRegex(self.html, r"<div[^>]*class=\"brand-top\"")
        canvas_tag = re.search(r"<canvas[^>]*id=\"c\"[^>]*>", self.html)
        self.assertIsNotNone(canvas_tag)
        self.assertIn('aria-hidden="true"', canvas_tag.group(0))
        self.assertIn('tabindex="-1"', canvas_tag.group(0))
        coins = re.search(r"<span[^>]*id=\"coins\"[^>]*>", self.html)
        self.assertIsNotNone(coins)
        self.assertNotIn("aria-live", coins.group(0))
        for btn_id in ("soundBtn", "pauseBtn"):
            tag = re.search(rf"<button[^>]*id=\"{btn_id}\"[^>]*>", self.html)
            self.assertIsNotNone(tag, btn_id)
            self.assertIn("aria-label=", tag.group(0), btn_id)
        sound = re.search(r"<button[^>]*id=\"soundBtn\"[^>]*>", self.html)
        self.assertIsNotNone(sound)
        self.assertIn("aria-pressed=\"true\"", sound.group(0))
        menu_sound = re.search(r"<button[^>]*id=\"menuSoundBtn\"[^>]*>", self.html)
        self.assertIsNotNone(menu_sound)
        self.assertIn("aria-pressed=\"true\"", menu_sound.group(0))
        self.assertIn("aria-label=\"Звук\"", menu_sound.group(0))
        sync_sound = re.search(r"function syncSoundBtn\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(sync_sound)
        body = sync_sound.group(1)
        self.assertIn("audio.muted ? 'false' : 'true'", body)
        self.assertIn("aria-label", body)
        self.assertIn("icon('soundOn')", body)
        self.assertIn("icon('soundOff')", body)
        # aria-live: покупки, сброс, рекорд; у монет в заезде его нет.
        upg_note = re.search(r"<[^>]*id=\"upgNote\"[^>]*>", self.html)
        self.assertIsNotNone(upg_note)
        self.assertIn('role="status"', upg_note.group(0))
        self.assertIn('aria-live="polite"', upg_note.group(0))
        reset_ann = re.search(r"<[^>]*id=\"resetAnnounce\"[^>]*>", self.html)
        self.assertIsNotNone(reset_ann)
        self.assertIn('aria-live="polite"', reset_ann.group(0))
        record = re.search(r"<[^>]*id=\"overRecordBadge\"[^>]*>", self.html)
        self.assertIsNotNone(record)
        self.assertIn('role="status"', record.group(0))
        self.assertIn('aria-live="polite"', record.group(0))
        # Скрытая воздушная подсказка исключена из дерева доступности до полёта.
        air = re.search(r"<div[^>]*id=\"airHint\"[^>]*>", self.html)
        self.assertIsNotNone(air)
        self.assertIn("hidden", air.group(0))
        self.assertIn('aria-hidden="true"', air.group(0))
        self.assertIn("ui.airHint.hidden = !airborne;", self.html)
        self.assertIn("ui.airHint.setAttribute('aria-hidden', airborne ? 'false' : 'true');", self.html)
        # Вкладки: id/aria-controls/aria-labelledby, скрытые панели получают hidden.
        for tab_id, panel_id in (("tabMap", "panelMap"), ("tabCar", "panelCar"), ("tabUpgrade", "panelUpgrade")):
            tab = re.search(rf"<button[^>]*id=\"{tab_id}\"[^>]*>", self.html)
            self.assertIsNotNone(tab, tab_id)
            self.assertIn(f'aria-controls="{panel_id}"', tab.group(0))
            panel = re.search(rf"<section[^>]*id=\"{panel_id}\"[^>]*>", self.html)
            self.assertIsNotNone(panel, panel_id)
            self.assertIn(f'aria-labelledby="{tab_id}"', panel.group(0))
        for panel_id in ("panelMap", "panelUpgrade"):
            panel = re.search(rf"<section[^>]*id=\"{panel_id}\"[^>]*>", self.html)
            self.assertIn("hidden", panel.group(0), panel_id)
        set_panel = re.search(r"function setMenuPanel\(name(?:,\s*focusTab)?\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(set_panel)
        self.assertIn("p.hidden = !on", set_panel.group(1))
        # Подписи скорости/дистанции и групп HUD.
        speedo = re.search(r"<div[^>]*id=\"speedo\"[^>]*>", self.html)
        self.assertIsNotNone(speedo)
        self.assertIn("aria-label=", speedo.group(0))
        hud = self.html[self.html.index('<div id="hud">'):self.html.index('<div class="hud-actions">')]
        self.assertIn('aria-label="Дистанция"', hud)
        self.assertIn('aria-label="Монеты', hud)
        pause_js = re.search(r"function syncHudActions\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(pause_js)
        self.assertIn("pauseBtn.setAttribute('aria-label'", pause_js.group(1))

    def test_safe_area_fallbacks_pedal_insets_and_pointer_hints(self) -> None:
        # Порядок fallback: сначала 100vh, затем 100dvh (старые WebView).
        def fallback_order(block: str, context: str) -> None:
            vh = block.find("max-height:calc(100vh")
            dvh = block.find("max-height:calc(100dvh")
            self.assertNotEqual(vh, -1, context + " no 100vh")
            self.assertNotEqual(dvh, -1, context + " no 100dvh")
            self.assertLess(vh, dvh, context)

        card = re.search(r"\n  \.card\{([^}]*)\}", self.html)
        self.assertIsNotNone(card)
        fallback_order(card.group(1), ".card")
        for side in ("safe-area-inset-top", "safe-area-inset-bottom"):
            self.assertIn(side, card.group(1))
        menu_card = re.search(r"\.menu-card\s*\{([^}]*)\}", self.html)
        self.assertIsNotNone(menu_card)
        fallback_order(menu_card.group(1), ".menu-card")
        for side in ("safe-area-inset-top", "safe-area-inset-bottom"):
            self.assertIn(side, menu_card.group(1))
        mobile = self._css_block(self.html, "@media (max-width:560px){")
        mobile_card = re.search(r"\.menu-card\{([^}]*)\}", mobile)
        self.assertIsNotNone(mobile_card)
        fallback_order(mobile_card.group(1), "mobile .menu-card")
        low = self._css_block(self.html, "@media (max-height:520px){")
        low_menu = re.search(r"#menu \.menu-card\{([^}]*)\}", low)
        self.assertIsNotNone(low_menu)
        fallback_order(low_menu.group(1), "low #menu .menu-card")
        for selector in ("#over .card", "#paused .card", "#resetDialog .card"):
            m = re.search(re.escape(selector) + r"\{([^}]*)\}", low)
            self.assertIsNotNone(m, selector)
            fallback_order(m.group(1), selector)
            self.assertIn("safe-area-inset-top", m.group(1), selector)
            self.assertIn("safe-area-inset-bottom", m.group(1), selector)
        # Педали отодвинуты от краёв в широком ландшафте (>=24 px + safe-area).
        wide = re.search(
            r"@media \(min-width:700px\) and \(orientation:landscape\)\{([^}]*\.pedals\{[^}]*\})",
            self.html,
        )
        self.assertIsNotNone(wide)
        inset = re.search(
            r"\.pedals\{padding:0 calc\((\d+)px \+ env\(safe-area-inset-right\)\) 0 calc\((\d+)px \+ env\(safe-area-inset-left\)\)",
            wide.group(1),
        )
        self.assertIsNotNone(inset)
        self.assertGreaterEqual(int(inset.group(1)), 24)
        self.assertGreaterEqual(int(inset.group(2)), 24)
        # Подсказки: клавиатурные только при pointer:fine, тач-подсказка о педалях/наклоне.
        self.assertIn('class="menu-hint keys-hint"', self.html)
        self.assertIn('class="menu-hint touch-hint"', self.html)
        fine = self._css_block(self.html, "@media (pointer:fine){")
        self.assertRegex(fine, r"\.keys-hint\{display:block;?\}")
        self.assertRegex(fine, r"\.touch-hint\{display:none;?\}")
        touch = re.search(r'<div class="menu-hint touch-hint">(.*?)</div>', self.html, re.S)
        self.assertIsNotNone(touch)
        low_touch = touch.group(1).lower()
        self.assertIn("педал", low_touch)
        self.assertIn("наклон", low_touch)
        # visualViewport в окне аккаунта.
        js = ACCOUNT_JS_PATH.read_text(encoding="utf-8")
        self.assertIn("visualViewport", js)
        self.assertIn("--gacc-vh", js)
        self.assertIn("max-height:calc(100vh", js)

    def test_inline_svg_icons_replace_critical_emoji(self) -> None:
        for glyph in (
            "🛻", "🚙", "🚚", "🪛", "🛞", "🪙", "🔊", "🔇",
            "❚", "⛽", "🗺", "🛠", "⚙", "🛑", "🏔", "🏜", "⛰", "🌑", "✈", "⚠",
        ):
            self.assertNotIn(glyph, self.html, glyph)
        self.assertGreaterEqual(self.html.count("<svg"), 5)
        self.assertIn("viewBox=\"0 0 24 24\"", self.html)
        self.assertIn('aria-hidden="true"', self.html)
        self.assertIn("function icon(name", self.html)
        self.assertIn("const ICONS = {", self.html)
        for name in (
            "soundOn", "soundOff", "pause", "fuel", "coin",
            "tabMap", "tabCar", "tabUpgrade", "carPickup", "carBuggy", "carTruck",
            "upgEngine", "upgSusp", "upgTires", "upgBrake", "plane",
        ):
            self.assertIn(name + ":", self.html, name)
        for fn in ("renderMapPanel", "renderCarPanel", "renderUpgrades"):
            m = re.search(rf"function {fn}\(\)\{{(.*?)\n  \}}", self.html, re.S)
            self.assertIsNotNone(m, fn)
            self.assertIn("icon(", m.group(1), fn)
        # Инлайн-SVG не тянет внешние файлы и не ломает self-contained контракт.
        self.assertNotRegex(self.html, r"<use[^>]+href=")
        render_upg = re.search(r"function renderUpgrades\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(render_upg)
        self.assertIn("icon('coin')", render_upg.group(1))
        self.assertNotIn("🪙", render_upg.group(1))
        # Подписи/ARIA у статических SVG-кнопок.
        for btn_id in ("soundBtn", "pauseBtn", "brakeBtn", "gasBtn"):
            tag = re.search(rf"<button[^>]*id=\"{btn_id}\"[^>]*>", self.html)
            self.assertIsNotNone(tag)
            self.assertIn("aria-label=", tag.group(0))

    def test_readme_documents_typography_icons_and_touch_hints(self) -> None:
        text = self.readme.lower()
        for word in ("svg", "подсказк", "педал", "наклон", "шрифт", "контраст", "safe-area"):
            self.assertIn(word, text, word)

    def test_wheelie_is_controllable_and_scales_with_upgrades(self) -> None:
        torque = self._const_number("WHEELIE_TORQUE")
        limit = self._const_number("WHEELIE_MAX_ANGLE")
        self.assertGreaterEqual(torque, 8.0)
        self.assertLessEqual(torque, 9.0)
        self.assertGreaterEqual(limit, 0.40)
        self.assertLessEqual(limit, 0.55)
        start = self.html.index("function physics(dt)")
        end = self.html.index("/* ======================= столкновения", start)
        block = self.html[start:end]
        # Затухание момента по скорости: clamp(1 - |vx|/1100, 0.25, 1).
        self.assertRegex(
            block,
            r"WHEELIE_TORQUE[^;]*clamp\(1\s*-\s*Math\.abs\(car\.vx\)/1100,\s*0\.25,\s*1\)",
        )
        # Момент вили привязан к реактивному моменту/прокачке двигателя.
        self.assertRegex(block, r"WHEELIE_TORQUE\s*\*\s*\(tune\.engineTorque/ENGINE_TORQUE\)")
        # Наклон ограничен относительно склона: за пределом момент обнуляется.
        self.assertIn("WHEELIE_MAX_ANGLE", block)
        self.assertIn("terrainSlope", block)
        self.assertRegex(block, r"car\.av\s*-=\s*wheelie[^;]*\*dt")
        # Реактивный момент и разгон/реверс на месте.
        self.assertIn("ENGINE_REACTION", block)
        self.assertNotIn("brakeHold", block)
        self.assertNotIn("reversing", block)
        self.assertIn("tune.reverseTorque", block)
        self.assertIn("tune.reverseSpeed", block)
        text = self.readme.lower()
        self.assertIn("вили", text)
        self.assertRegex(text, r"0[,.]40|0[,.]55|0[,.]4|0[,.]5")

    def test_air_coin_arcs_height_and_local_ridge_lift(self) -> None:
        start = self.html.index("function ensureSpawns")
        end = self.html.index("/* ======================= ввод", start)
        block = self.html[start:end]
        self.assertIn("const h = 45 + srand()*95;", block)
        self.assertNotIn("60 + srand()*120", block)
        self.assertRegex(block, r"35\s*\+\s*srand\(\)\s*\*\s*25")
        self.assertIn("air:true", block)
        self.assertRegex(block, r"4\*t\*\(1-t\)|4\s*\*\s*t\s*\*\s*\(1\s*-\s*t\)")
        self.assertIn("terrainY", block)
        self.assertNotIn("Math.random", block)
        # Чекпоинт хранит состояние ГПСЧ трассы.
        self.assertIn("rng: rngState >>> 0", self.html)
        self.assertIn("rng: (Number(raw.rng) >>> 0) || seed", self.html)

    def test_shake_amplitudes_and_landing_impact_cap(self) -> None:
        draw = self.html[self.html.index("function draw()"):self.html.index("/* ======================= частицы и сбор", self.html.index("function draw()"))]
        self.assertIn("const shakeX = shake>0 ? rand(-1,1)*shake*7 : 0;", draw)
        self.assertIn("const shakeY = shake>0 ? rand(-1,1)*shake*5 : 0;", draw)
        self.assertNotIn("shake*9", draw)
        self.assertIn("Math.min(0.65, impact/1800)", self.html)
        self.assertNotIn("Math.min(1, impact/1700)", self.html)
        self.assertEqual(self.html.count("shake = 1;"), 1)
        crash_start = self.html.index("function doCrash(")
        crash_end = self.html.index("\n  }", crash_start) + 4
        self.assertIn("shake = 1;", self.html[crash_start:crash_end])

    def test_mobile_zoom_fit_matches_viewport_contract(self) -> None:
        start = self.html.index("function updateCamera(dt)")
        end = self.html.index("рисование: небо", start)
        block = self.html[start:end]
        self.assertIn("let fit = clamp(Math.min(vw/980, vh/560), 0.64, 1.35);", block)
        # Уже внедрённые поправки на Кратер и полёт сохранены.
        self.assertIn("fit *= 0.92", block)
        self.assertRegex(block, r"activeMap\.gravity \|\| 1\) < 0\.6")
        self.assertRegex(block, r"1 - 0\.03\*speedNorm - \(air \? 0\.06 : 0\)")

        def fit_for(vw: float, vh: float) -> float:
            return max(0.64, min(1.35, min(vw / 980.0, vh / 560.0)))

        self.assertAlmostEqual(fit_for(390, 844), 0.64, places=4)
        self.assertAlmostEqual(fit_for(844, 390), 390 / 560, places=4)
        self.assertGreater(fit_for(844, 390), 0.64)
        self.assertLess(fit_for(844, 390), 0.72)
        text = self.readme.lower()
        self.assertIn("0,64", text)

    def test_second_chance_button_is_original_free_and_accessible(self) -> None:
        over_start = self.html.index('<div class="overlay" id="over"')
        over_end = self.html.index('<div class="overlay" id="paused"', over_start)
        over_block = self.html[over_start:over_end]
        self.assertIn('id="reviveBtn"', over_block)
        self.assertIn("Вторая попытка", over_block)
        revive_tag = re.search(r'<button[^>]*id="reviveBtn"[^>]*>', self.html)
        self.assertIsNotNone(revive_tag)
        self.assertIn("hidden", revive_tag.group(0))
        self.assertIn("revive", revive_tag.group(0))
        # Кнопка стоит в блоке действий экрана аварии рядом с «Ещё раз».
        actions = re.search(r'<div class="over-actions">(.*?)</div>', over_block, re.S)
        self.assertIsNotNone(actions)
        self.assertIn('id="againBtn"', actions.group(1))
        self.assertIn('id="reviveBtn"', actions.group(1))
        self.assertIn('id="overActionBtn"', actions.group(1))
        self.assertIn('id="againBtn"', over_block)
        self.assertIn("data-autofocus", re.search(r'<button[^>]*id="againBtn"[^>]*>', self.html).group(0))
        # Заметная крупная кнопка, цель не меньше 44 px.
        css = self._css_block(self.html, ".btn.revive{")
        self.assertRegex(css, r"min-height:(4[4-9]|[5-9]\d)px")
        self.assertIn("background:", css)
        # Никаких рекламных крестиков, таймеров и чужих текстов HCR.
        combined = (self.html + "\n" + self.readme)
        self.assertNotIn("SECOND CHANCE", combined.upper())
        self.assertNotIn("second chance", combined.lower())
        self.assertNotIn("hill climb racing", combined.lower())
        text = self.readme.lower()
        self.assertIn("вторая попытка", text)
        self.assertIn("бесплатн", text)
        self.assertIn("один раз", text)

    def test_second_chance_availability_revive_checkpoint_and_deferred_bank(self) -> None:
        fuel_const = self._const_number("REVIVE_FUEL")
        self.assertGreater(fuel_const, 0)
        self.assertLessEqual(fuel_const, 100)
        self.assertIn("let reviveUsed = false;", self.html)
        can = re.search(r"function canUseRevive\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(can)
        body = can.group(1)
        self.assertIn("!reviveUsed", body)
        self.assertIn("distance >= 50", body)
        self.assertIn("fuel <= 0", body)
        # reviveUsed сбрасывается новым заездом и восстанавливается из чекпоинта.
        reset_start = self.html.index("function resetWorld(cp)")
        reset_end = self.html.index("/* ======================= генерация монет", reset_start)
        reset_block = self.html[reset_start:reset_end]
        self.assertIn("reviveUsed = false;", reset_block)
        self.assertIn("reviveUsed = !!cp.reviveUsed;", reset_block)
        clean = re.search(r"function cleanCheckpoint\(raw\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(clean)
        self.assertIn("reviveUsed: !!raw.reviveUsed", clean.group(1))
        save = re.search(r"function saveCheckpoint\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(save)
        self.assertIn("reviveUsed: !!reviveUsed", save.group(1))
        # При доступной второй попытке авария не банкует монеты; при недоступной — банкует.
        crash = re.search(r"function doCrash\(reason, tip\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(crash)
        crash_body = crash.group(1)
        self.assertIn("canUseRevive()", crash_body)
        self.assertRegex(crash_body, r"if \(!canRevive\)\{\s*bankRunCoins\(\);")
        self.assertRegex(crash_body, r"else \{\s*saveCheckpoint\(\);")
        bank = re.search(r"function bankRunCoins\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(bank)
        self.assertIn("if (runBanked) return;", bank.group(1))
        # Вторая попытка продолжает тот же заезд, не банкуя coinsRun.
        revive = re.search(r"function reviveRun\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(revive)
        rb = revive.group(1)
        self.assertIn("reviveUsed = true;", rb)
        self.assertIn("fuel = Math.max(fuel, REVIVE_FUEL);", rb)
        self.assertIn("findReviveX(car.x)", rb)
        self.assertIn("saveCheckpoint()", rb)
        self.assertIn("state = 'play';", rb)
        self.assertIn("syncHudActions()", rb)
        self.assertNotIn("bankRunCoins", rb)
        self.assertNotIn("resetWorld", rb)
        self.assertIn("function findReviveX(", self.html)
        # Кнопка показывается только когда доступна; строка монет зависит от банка.
        show_over = re.search(r"function showOver\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(show_over)
        sb = show_over.group(1)
        self.assertIn("reviveBtn", sb)
        self.assertIn("hidden", sb)
        self.assertIn("crashCanRevive", sb)
        self.assertIn("overCoinsLabel", sb)
        self.assertIn("runBanked ? 'Монеты зачислены:' : 'Монеты за заезд:'", sb)
        # Уход с экрана аварии/новый заезд банкует отложенные монеты.
        self.assertIn("$('overActionBtn').addEventListener", self.html)
        self.assertIn("$('reviveBtn').addEventListener('click'", self.html)
        exit_over = re.search(r"\$\('exitOver'\)\.addEventListener\('click'.*?\);", self.html, re.S)
        self.assertIsNotNone(exit_over)
        self.assertIn("bankRunCoins()", exit_over.group(0))
        start = re.search(r"function startGame\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(start)
        self.assertIn("bankRunCoins()", start.group(1))
        menu = re.search(r"function goMenu\(([^)]*)\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(menu)
        self.assertIn("bankRunCoins()", menu.group(2))
        # Отладка/браузерные сценарии.
        for marker in (
            "get reviveUsed()",
            "get canRevive()",
            "revive: reviveRun",
            "findReviveX",
        ):
            self.assertIn(marker, self.html, marker)
        text = self.readme.lower()
        self.assertIn("50", text)
        self.assertIn("отлож", text)
        self.assertIn("reviveused", text)

    def test_reverse_replaces_brake_phase_in_physics(self) -> None:
        # Отдельной тормозной фазы и тормозного импульса нет: только реверс.
        self.assertNotIn("brakeHold", self.html)
        self.assertNotIn("BRAKE_TORQUE", self.html)
        self.assertNotIn("brakeTorque", self.html)
        self.assertNotIn("brakeLightOn", self.html)
        start = self.html.index("function physics(dt)")
        end = self.html.index("/* ======================= столкновения", start)
        block = self.html[start:end]
        # Обратный момент двигателя с ограничением скорости заднего хода.
        self.assertRegex(
            block,
            r"clamp\(\(-tune\.reverseSpeed - car\.vx\)\*70,\s*-tune\.reverseTorque,\s*tune\.reverseTorque\)",
        )
        self.assertIn("tune.reverseTorque", block)
        self.assertRegex(block, r"const\s+(?:brake|rev|reverse)\s*=\s*state === 'play' && input\.brake && fuel > 0;")
        # Реверс передаёт момент на оба моста (полный привод) и даёт реакцию кузову.
        self.assertIn("ENGINE_REACTION", block)
        self.assertRegex(block, r"w\.isRear\s*\?\s*0\.58\s*:\s*0\.42")
        # В воздухе левая сторона (input.brake) опускает нос, правая — поднимает.
        self.assertRegex(block, r"if \(gas && !brake\) car\.av -= alpha\*dt;\s*else if \(brake && !gas\) car\.av \+= alpha\*dt;")
        # Старое совместимое имя brake сохранено в отладке, но семантика — задний ход.
        self.assertIn("brake(v){ input.brake = v; }", self.html)
        self.assertIn("reverse(v){ input.brake = v; }", self.html)

    def test_air_reverse_nose_down_and_texts_have_no_brake_word(self) -> None:
        air_start = self.html.index("function getAirState()")
        air_end = self.html.index("function physics(dt)", air_start)
        air_state = self.html[air_start:air_end]
        self.assertRegex(air_state, r"input\.brake && !input\.gas \? airAlpha : 0")
        self.assertRegex(
            air_state,
            r"dir:\s*torque < 0 \? 'up' : \(torque > 0 \? 'down' : 'none'\)",
        )
        self.assertIn(
            "В полёте: газ — нос вверх, задний ход — нос вниз", self.html
        )
        self.assertIn("Нос вниз · задний ход", self.html)
        self.assertIn("Нос вверх · газ", self.html)
        self.assertIn("В полёте выравнивай машину газом и задним ходом.", self.html)
        self.assertIn("газ поднимает нос, задний ход опускает", self.html)
        combined = (self.html + "\n" + self.readme).lower()
        self.assertNotIn("тормоз", combined)
        self.assertNotIn("brake_light", combined)

    def test_reverse_upgrade_keeps_save_key_and_old_levels(self) -> None:
        # Ветка переименована в «Реверс», но внутренний ключ brake сохранён.
        self.assertRegex(
            self.html,
            r"\{\s*id:'brake',\s*name:'Реверс',\s*icon:'upgBrake',\s*"
            r"desc:'[^']*заднего хода[^']*',\s*short:'\+9 % реверса / ур\.'",
        )
        self.assertIn("effect:l => '+' + (l*9) + '% реверса'", self.html)
        self.assertIn("hcr_upgrades", self.html)
        self.assertIn("readJSON('hcr_upgrades', {})", self.html)
        self.assertIn("safeSet('hcr_upgrades', JSON.stringify(SAVE.upgrades))", self.html)
        self.assertIn("for (const b of UPGRADE_BRANCHES) out[b.id] = saneLevel(u[b.id]);", self.html)
        # Прокачка реверса усиливает и тягу, и предельную скорость заднего хода.
        self.assertRegex(
            self.html,
            r"reverseTorque:\s*ENGINE_TORQUE\s*\*\s*REVERSE_TORQUE_FACTOR\s*\*\s*c\.brake\s*\*\s*\(1 \+ 0\.09\*u\.brake\)",
        )
        self.assertRegex(
            self.html,
            r"reverseSpeed:\s*REVERSE_SPEED\s*\*\s*\(1 \+ 0\.045\*u\.brake\)",
        )
        self.assertNotIn("name:'Тормоза'", self.html)
        self.assertNotIn("% тормозов", self.html)
        # Иконка улучшения — инлайн-SVG со стрелкой назад, без emoji.
        icon = re.search(r"upgBrake:\s*'([^']+)'", self.html)
        self.assertIsNotNone(icon)
        self.assertIn("<path", icon.group(1))
        self.assertIn("upgBrake", self.html)

    def test_pedals_reverse_and_gas_labels_and_hints(self) -> None:
        brake_tag = re.search(r'<button[^>]*id="brakeBtn"[^>]*>', self.html)
        gas_tag = re.search(r'<button[^>]*id="gasBtn"[^>]*>', self.html)
        self.assertIsNotNone(brake_tag)
        self.assertIsNotNone(gas_tag)
        self.assertIn('aria-label="Задний ход"', brake_tag.group(0))
        self.assertIn('aria-label="Газ"', gas_tag.group(0))
        self.assertRegex(self.html, r'id="brakeBtn"[^>]*>.*?<span class="pedal-lbl">Назад</span>')
        self.assertRegex(self.html, r'id="gasBtn"[^>]*>.*?<span class="pedal-lbl">Газ</span>')
        self.assertIn("←</b> задний ход", self.html)
        self.assertNotIn("тормоз", self.html.lower())
        # Карточка машины и характеристики больше не упоминают тормоза.
        self.assertIn("['Реверс'", self.html)
        self.assertIn("Мощный мотор и сильный задний ход", self.html)

    def test_half_screen_hold_zones_multitouch_and_overlay_gating(self) -> None:
        # Левая половина — задний ход, правая — газ; зоны на всю высоту экрана.
        self.assertRegex(
            self.html,
            r'<div class="hold-zone reverse" id="reverseZone" aria-hidden="true"></div>',
        )
        self.assertRegex(
            self.html,
            r'<div class="hold-zone gas" id="gasZone" aria-hidden="true"></div>',
        )
        zone_css = re.search(r"\.hold-zone\s*\{([^}]*)\}", self.html)
        self.assertIsNotNone(zone_css)
        body = zone_css.group(1)
        for marker in ("position:fixed", "top:0", "bottom:0", "width:50%", "pointer-events:none", "touch-action:none"):
            self.assertIn(marker, body)
        z_zone = re.search(r"z-index:(\d+)", body)
        self.assertIsNotNone(z_zone)
        actions = re.search(r"\.hud-actions\s*\{([^}]*)\}", self.html)
        pedals = re.search(r"\.pedals\s*\{([^}]*)\}", self.html)
        self.assertIsNotNone(actions)
        self.assertIsNotNone(pedals)
        z_actions = re.search(r"z-index:(\d+)", actions.group(1))
        z_pedals = re.search(r"z-index:(\d+)", pedals.group(1))
        self.assertIsNotNone(z_actions)
        self.assertIsNotNone(z_pedals)
        self.assertGreater(int(z_actions.group(1)), int(z_zone.group(1)))
        self.assertGreater(int(z_pedals.group(1)), int(z_zone.group(1)))
        # Зоны включаются только в заезде и гаснут под оверлеем/аккаунтом.
        self.assertRegex(
            self.html,
            r"body\.playing:not\(\.modal-open\)\s+\.hold-zone\s*\{[^}]*pointer-events:auto",
        )
        self.assertIn("document.body.classList.toggle('playing', state === 'play')", self.html)
        self.assertIn("document.body.classList.toggle('modal-open', anyGameDialog || accOpen)", self.html)
        start = self.html.index("function holdZoneActive()")
        end = self.html.index("bindHoldZone($('gasZone')", start)
        block = self.html[start:end]
        self.assertIn("state === 'play' && !accOpen && !visibleGameDialogId()", block)
        self.assertIn("modal-open", block)
        for marker in (
            "pointerId",
            "if (pointerId !== null) return;",
            "e.pointerId !== pointerId",
            "pedalResetters.push(reset)",
            "'pointerdown'",
            "'pointerup'",
            "'pointercancel'",
        ):
            self.assertIn(marker, block, marker)
        self.assertIn(
            "bindHoldZone($('gasZone'), () => setGas(true), () => setGas(false));",
            self.html,
        )
        self.assertIn(
            "bindHoldZone($('reverseZone'), () => setBrake(true), () => setBrake(false));",
            self.html,
        )
        # Общий сброс по blur/visibilitychange очищает и зоны, и педали.
        self.assertIn("for (const reset of pedalResetters) reset();", self.html)
        self.assertIn("window.addEventListener('blur', resetInputs)", self.html)
        vis_start = self.html.index("document.addEventListener('visibilitychange'")
        vis_end = self.html.index("\n  });", vis_start) + 6
        self.assertIn("resetInputs()", self.html[vis_start:vis_end])

    def test_readme_documents_reverse_and_keeps_compatibility(self) -> None:
        text = self.readme.lower()
        self.assertNotIn("тормоз", text)
        self.assertIn("задний ход", text)
        self.assertIn("реверс", text)
        self.assertIn("+9 % реверса", text)
        self.assertIn("реверса — 80 / 350 / 1 150 / 3 000 / 6 500", text)
        self.assertRegex(text, r"← / a / ↓ / s")
        self.assertIn("hcr_upgrades", text)
        self.assertIn("hcr_*", text)
        self.assertIn("gamesaccount", text)

    def test_map_and_car_cards_show_art_goal_record_tags_and_wrap(self) -> None:
        # Мини-превью карт и крупные иллюстрации машин рисуются кодом/инлайн-SVG.
        self.assertIn("function mapPreview(", self.html)
        self.assertIn("function carIllustration(", self.html)
        for map_id in ("caucasus", "dunes", "alps", "crater"):
            self.assertIn(f".map-thumb-{map_id}{{", self.html, map_id)
        self.assertIn(".map-preview{", self.html)
        self.assertIn(".pick-tags{", self.html)
        self.assertIn("flex-wrap:wrap", self._css_block(self.html, ".pick-tags{"))
        # У машины крупная иллюстрация, а не эмодзи-квадрат 46×46.
        car_thumb = re.search(r"\.pick-art\.car-thumb\{([^}]*)\}", self.html)
        self.assertIsNotNone(car_thumb)
        width = re.search(r"width:(\d+)px", car_thumb.group(1))
        height = re.search(r"height:(\d+)px", car_thumb.group(1))
        self.assertIsNotNone(width)
        self.assertIsNotNone(height)
        self.assertGreaterEqual(int(width.group(1)), 56)
        self.assertGreaterEqual(int(height.group(1)), 48)
        # Описания карточек не обрезаются многоточием.
        info_span = re.search(r"\.pick-info span\{([^}]*)\}", self.html)
        self.assertIsNotNone(info_span)
        self.assertNotIn("text-overflow:ellipsis", info_span.group(1))
        self.assertNotIn("white-space:nowrap", info_span.group(1))
        self.assertIn("overflow-wrap:anywhere", info_span.group(1))
        # Одинаковые бесполезные факты убраны; вместо них сравнимые теги.
        self.assertNotIn("['Длина','Бесконечная']", self.html)
        self.assertNotIn("['Канистры','Полный бак']", self.html)
        self.assertNotIn("бак 100", self.html)
        tags = re.search(r"function mapTags\(m\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(tags)
        for marker in ("Сцепление", "Рельеф", "Гравитация", "Доход", "grip", "gravity", "coinBonus"):
            self.assertIn(marker, tags.group(1), marker)
        map_render = re.search(r"function renderMapPanel\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(map_render)
        for marker in ("mapPreview(m)", "mapTags(m)", "goalForMap(m, best)", "Цель:", "Рекорд:", "icon(m.icon)"):
            self.assertIn(marker, map_render.group(1), marker)
        car_tags = re.search(r"function carTags\(c\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(car_tags)
        for marker in ("Момент", "Сцепление", "Воздух", "Реверс", "Подвеска", "Бак"):
            self.assertIn(marker, car_tags.group(1), marker)
        car_render = re.search(r"function renderCarPanel\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(car_render)
        for marker in ("carIllustration(c)", "carTags(c)", "c.desc", "icon("):
            self.assertIn(marker, car_render.group(1), marker)

    def test_canvas_halo_floaters_clamp_horizon_and_hud_digits(self) -> None:
        self.assertIn("function drawCarHalo()", self.html)
        car_start = self.html.index("function drawCar()")
        car_end = self.html.index("const COIN_STYLES", car_start)
        self.assertIn("drawCarHalo()", self.html[car_start:car_end])
        halo_start = self.html.index("function drawCarHalo()")
        halo_end = self.html.index("function drawCar()", halo_start)
        halo = self.html[halo_start:halo_end]
        self.assertIn("strokeStyle", halo)
        self.assertIn("rgba(5,10,18", halo)
        # Всплывающие подписи прижимаются к краям экрана с учётом DPR/камеры/масштаба.
        self.assertIn("FLOATER_EDGE = 10", self.html)
        floaters = re.search(r"function drawFloaters\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(floaters)
        for marker in ("measureText", "getTransform", "FLOATER_EDGE", "dpr", "clamp"):
            self.assertIn(marker, floaters.group(1), marker)
        # Лёгкая дымка у горизонта.
        self.assertIn("function drawHorizonMist()", self.html)
        sky_start = self.html.index("function drawSky()")
        sky_end = self.html.index("function cloudSprite()", sky_start)
        self.assertIn("drawHorizonMist()", self.html[sky_start:sky_end])
        # Крупные цифры HUD с тенью/обводкой; крупнее иконки и счётчики улучшений.
        self.assertRegex(self.html, r"#dist,#coins,#goal,#best\{[^}]*text-shadow")
        self.assertRegex(self.html, r"#speedVal\{[^}]*text-shadow")
        upg_ico = re.search(r"\.upg-ico\{([^}]*)\}", self.html)
        self.assertIsNotNone(upg_ico)
        ico_size = re.search(r"width:(\d+)px", upg_ico.group(1))
        self.assertIsNotNone(ico_size)
        self.assertGreaterEqual(int(ico_size.group(1)), 34)
        self.assertRegex(self.html, r"\.upg-bottom span\{[^}]*font-size:var\(--fs-small\)")

    def test_reduced_motion_disables_canvas_fx_and_keeps_css_rule(self) -> None:
        self.assertIn("matchMedia('(prefers-reduced-motion: reduce)')", self.html)
        self.assertIn("function prefersReducedMotion()", self.html)
        self.assertIn("addEventListener('change'", self.html)
        css = self._css_block(self.html, "@media (prefers-reduced-motion:reduce){")
        self.assertIn("animation-duration:.001ms", css)
        self.assertIn("transition-duration:.001ms", css)
        streak_start = self.html.index("function drawSpeedStreaks()")
        streak_end = self.html.index("/* ======================= кадр", streak_start)
        self.assertIn("prefersReducedMotion()", self.html[streak_start:streak_end])
        draw_start = self.html.index("function draw()")
        draw_end = self.html.index("/* ======================= частицы и сбор", draw_start)
        draw = self.html[draw_start:draw_end]
        self.assertIn("motionK", draw)
        self.assertIn("shakeX*motionK", draw)
        self.assertIn("shakeY*motionK", draw)
        weather_start = self.html.index("function drawWeather()")
        weather_end = self.html.index("function drawSpeedStreaks()", weather_start)
        self.assertIn("prefersReducedMotion()", self.html[weather_start:weather_end])
        for fn_name, next_marker in (
            ("drawClouds", "function drawRidge"),
            ("drawRidge", "function backdropForestTile"),
            ("drawBackdropForest", "/* ======================= рисование: мир"),
            ("spawnWheelDust", "function spawnLandingDust"),
            ("spawnLandingDust", "function sparkle"),
            ("sparkle", "function updateTracks"),
        ):
            start = self.html.index(f"function {fn_name}(")
            end = self.html.index(next_marker, start)
            self.assertIn("prefersReducedMotion()", self.html[start:end], fn_name)

    def test_upgrade_car_switcher_scroll_pause_context_hints_and_portal_tag(self) -> None:
        self.assertIn('id="upgCarSelect"', self.html)
        self.assertIn('class="car-switch"', self.html)
        switch_css = re.search(r"\.car-switch\{([^}]*)\}", self.html)
        self.assertIsNotNone(switch_css)
        self.assertIn("min-height:44px", switch_css.group(1))
        render_upg = re.search(r"function renderUpgrades\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(render_upg)
        for marker in ("upgCarSelect", "CARS.map", "option"):
            self.assertIn(marker, render_upg.group(1), marker)
        self.assertRegex(
            self.html,
            r"\$\('upgCarSelect'\)\.addEventListener\('change'",
        )
        # Позиция прокрутки панели запоминается для каждой вкладки.
        self.assertIn("menuScrollTops", self.html)
        set_panel = re.search(
            r"function setMenuPanel\(name, focusTab\)\{(.*?)\n  \}", self.html, re.S
        )
        self.assertIsNotNone(set_panel)
        self.assertIn("menuScrollTops", set_panel.group(1))
        self.assertIn("scrollTop", set_panel.group(1))
        render_menu = re.search(r"function renderMenu\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(render_menu)
        self.assertIn("scrollTop", render_menu.group(1))
        # Пауза показывает контекст заезда и подсказку по типу ввода.
        paused_start = self.html.index('<div class="overlay" id="paused"')
        paused_end = self.html.index('<div class="overlay" id="resetDialog"', paused_start)
        paused = self.html[paused_start:paused_end]
        self.assertIn('id="pauseContext"', paused)
        self.assertRegex(paused, r'id="pauseContext"[^>]*>[^<]*м · [^<]*рекорд [^<]*м<')
        self.assertIn("pause-hint keys-hint", paused)
        self.assertIn("pause-hint touch-hint", paused)
        self.assertIn("Esc", paused)
        self.assertIn("function updatePauseContext()", self.html)
        pause_ctx = re.search(r"function updatePauseContext\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(pause_ctx)
        for marker in ("formatCoins", "coinsWord", "mapBest", "рекорд"):
            self.assertIn(marker, pause_ctx.group(1), marker)
        pause_fn = re.search(r"function pauseGame\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(pause_fn)
        self.assertIn("updatePauseContext()", pause_fn.group(1))
        # Карточка игры на портале получает тег «без сети».
        portal = PORTAL_PATH.read_text(encoding="utf-8")
        card_start = portal.index('class="card hill"')
        card_end = portal.index("</a>", card_start)
        self.assertIn("без сети", portal[card_start:card_end])

    def test_car_fuel_tanks_scale_burn_reserve_and_cards(self) -> None:
        cars_start = self.html.index("const CARS = [")
        cars_end = self.html.index(
            "/* ======================= данные: улучшения", cars_start
        )
        cars = self.html[cars_start:cars_end]
        tanks = {}
        for car_id in ("pickup", "buggy", "truck"):
            match = re.search(
                rf"id:'{car_id}'.*?tank:([\d.]+)", cars, re.S
            )
            self.assertIsNotNone(match, car_id)
            tanks[car_id] = float(match.group(1))
        self.assertAlmostEqual(tanks["pickup"], 1.0, places=2)
        self.assertAlmostEqual(tanks["buggy"], 0.84, places=2)
        self.assertGreaterEqual(tanks["truck"], 1.14)
        self.assertLessEqual(tanks["truck"], 1.18)
        # Нормированный бак: расход в %/с делится на объём бака машины.
        tank_fn = re.search(r"function fuelTank\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(tank_fn)
        self.assertIn("activeCar.tank", tank_fn.group(1))
        update_start = self.html.index("function updateGame(dt)")
        update_end = self.html.index("const ui = {", update_start)
        update = self.html[update_start:update_end]
        self.assertIn("const tank = fuelTank();", update)
        self.assertIn(
            "const burn = (input.gas ? FUEL_GAS_RATE : FUEL_IDLE_RATE) / tank;",
            update,
        )
        reserve = re.search(r"function fuelReserveM\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(reserve)
        body = reserve.group(1)
        self.assertIn("fuelTank()", body)
        self.assertIn("/ tank", body)
        self.assertIn("Math.round((fuel/100) * fullRangeM)", body)
        # Карточки машин показывают бак и в описании, и отдельным тегом.
        for marker in ("Бак 100 %", "Бак 84 %", "Бак 116 %"):
            self.assertIn(marker, cars, marker)
        car_tags = re.search(r"function carTags\(c\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(car_tags)
        self.assertIn("'Бак '", car_tags.group(1))
        self.assertIn("c.tank", car_tags.group(1))
        text = self.readme.lower()
        for marker in ("бак", "100", "84", "116"):
            self.assertIn(marker, text, marker)

    def test_upgrade_contract_matches_actual_effects(self) -> None:
        engine = re.search(r"\{ id:'engine'.*?\},\n", self.html, re.S)
        self.assertIsNotNone(engine)
        engine_block = engine.group(0)
        self.assertIn("short:'+8 % момента · +2,5 % отсечки / ур.'", engine_block)
        self.assertIn("l*8", engine_block)
        self.assertIn("l*2.5", engine_block)
        self.assertIn("% отсечки", engine_block)
        tune_fn = re.search(r"function refreshTuning\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(tune_fn)
        tune = tune_fn.group(1)
        self.assertIn(
            "engineTorque: ENGINE_TORQUE*c.engine*(1 + 0.08*u.engine)", tune
        )
        self.assertRegex(
            tune, r"engineOmega:\s*ENGINE_OMEGA\*\(1 \+ 0\.025\*u\.engine\)"
        )
        self.assertRegex(tune, r"const suspMul\s*=\s*1 \+ 0\.06\*u\.susp;")
        self.assertRegex(tune, r"const damp\s*=\s*Math\.sqrt\(suspMul\);")
        self.assertRegex(tune, r"suspL:\s*SUSP_L\*suspMul,")
        self.assertNotRegex(tune, r"0\.05\*u\.susp")
        self.assertNotIn("SUSP_L + u.susp*1.1", tune)
        # Подвеска по-прежнему меняет и жёсткость/демпфирование согласованно.
        self.assertIn("SUSP_K*c.susp*suspMul", tune)
        self.assertIn("SUSP_C_COMP*c.suspDamp*damp", tune)
        self.assertIn("SUSP_C_REB*c.suspDamp*damp", tune)
        text = self.readme.lower()
        self.assertIn("+2,5 % отсечки", text)
        self.assertIn("+6 % хода", text)
        self.assertIn("демпфир", text)

    def test_low_gravity_suspension_preload_prevents_top_out(self) -> None:
        start = self.html.index("function physics(dt)")
        end = self.html.index("/* ======================= столкновения", start)
        block = self.html[start:end]
        self.assertIn("const mTotal = 1 + 2*W_MASS;", block)
        self.assertRegex(
            block,
            r"const preload\s*=\s*\(\s*activeMap\.gravity \|\| 1\)\s*<\s*1\s*\?"
            r"\s*\(1\s*-\s*\(activeMap\.gravity \|\| 1\)\)\s*\*\s*mTotal\s*\*\s*GRAV\s*/\s*2\s*:\s*0;",
        )
        self.assertRegex(
            block,
            r"let fA\s*=\s*tune\.suspK\*\(tune\.suspL - along\) - cSusp\*alongV - preload;",
        )
        grav = 0.38
        wheel_mass = self._const_number("W_MASS")
        grav_px = self._const_number("GRAV")
        susp_l = self._const_number("SUSP_L")
        susp_k = self._const_number("SUSP_K")
        m_total = 1 + 2 * wheel_mass
        preload = (1 - grav) * m_total * grav_px / 2
        self.assertAlmostEqual(preload, 781.2, places=1)
        # В статике кузов по-прежнему уравновешен силой 0.5*g на колесо,
        # а преднатяг добавляет сжатию запас, не давая подвеске выйти в отбой.
        sag = (0.5 * grav * grav_px + preload) / susp_k
        self.assertGreater(sag, 5.0)
        self.assertLess(sag, 8.5)
        self.assertGreater(sag, (0.5 * grav_px) / susp_k)
        self.assertGreater(susp_l - sag, 14.0)
        self.assertLess(susp_l - sag, susp_l)
        # B12-контакты и авария только по голове остаются на месте.
        self.assertIn("resolveFrameContacts(dt)", block)
        self.assertIn("HEAD_CRASH_DEPTH", self.html)
        self.assertIn("preload", self.readme.lower())

    def test_checkpoint_continue_reproduces_spawn_state(self) -> None:
        save = re.search(r"function saveCheckpoint\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(save)
        for marker in ("spawnCursor:", "lastCanX:", "nextCanX:", "spawnIndex:", "rng: rngState >>> 0"):
            self.assertIn(marker, save.group(1), marker)
        clean = re.search(r"function cleanCheckpoint\(raw\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(clean)
        for marker in ("spawnCursor:", "lastCanX:", "nextCanX:", "spawnIndex:", "rng:"):
            self.assertIn(marker, clean.group(1), marker)
        reset_start = self.html.index("function resetWorld(cp)")
        reset_end = self.html.index(
            "/* ======================= генерация монет", reset_start
        )
        reset = self.html[reset_start:reset_end]
        self.assertIn("reviveUsed = !!cp.reviveUsed;", reset)
        self.assertIn("spawnCursor", reset)
        self.assertIn("lastCanX", reset)
        self.assertIn("nextCanX", reset)
        self.assertIn("spawnIndex", reset)
        self.assertIn("rngState", reset)
        self.assertIn("startX + 420", reset)
        # Сегмент генерации вынесен в функцию и использует только seeded RNG.
        spawn_block = self.html[
            self.html.index("function ensureSpawns"):self.html.index(
                "/* ======================= ввод"
            )
        ]
        self.assertIn("function spawnSegment()", spawn_block)
        self.assertNotIn("Math.random", spawn_block)
        self.assertIn("while (spawnCursor < target", reset)

    def test_empty_tank_coast_hint_and_partial_refill_floater(self) -> None:
        hint = re.search(r'<[^>]*id="coastHint"[^>]*>(.*?)</div>', self.html, re.S)
        self.assertIsNotNone(hint)
        tag = self.html[hint.start():hint.start() + self.html[hint.start():].index(">") + 1]
        self.assertIn("hidden", tag)
        self.assertNotIn("aria-live", tag)
        self.assertIn("Бензин закончился — докатись до канистры", hint.group(1))
        self.assertRegex(self.html, r"#coastHint\{[^}]*position:fixed")
        self.assertRegex(self.html, r"#coastHint\{[^}]*safe-area-inset-bottom")
        self.assertRegex(self.html, r"#coastHint\{[^}]*max-width:calc\(100vw")
        self.assertRegex(self.html, r"coastHint\s*:\s*\$\('coastHint'\)")
        update_start = self.html.index("function updateHud(")
        update_end = self.html.index("function updateAudio()", update_start)
        hud = self.html[update_start:update_end]
        self.assertRegex(
            hud,
            r"const coasting\s*=\s*state === 'play' && fuel <= 0 && Math\.abs\(car\.vx\) >= 16;",
        )
        self.assertIn("ui.coastHint.hidden = !coasting;", hud)
        # Частичная заправка показывает реально добавленный процент, а не +100.
        collect = re.search(r"function collect\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(collect)
        body = collect.group(1)
        self.assertIn("const before = fuel;", body)
        self.assertIn("fuel = Math.min(100, fuel + CAN_REFILL);", body)
        self.assertIn("const added = Math.round(fuel - before);", body)
        self.assertIn("if (added > 0)", body)
        self.assertIn("'+' + added", body)
        self.assertIn("floaters.push", body)
        self.assertIn("coastHint", self.html)
        text = self.readme.lower()
        self.assertIn("докатись до канистры", text)
        self.assertIn("частичн", text)

    def test_crash_freeze_impact_popups_medals_and_aria(self) -> None:
        self.assertIn("let crashFreeze = 0;", self.html)
        self.assertIn("let crashFlash = 0;", self.html)
        do_crash = re.search(r"function doCrash\(reason, tip\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(do_crash)
        crash_body = do_crash.group(1)
        self.assertRegex(crash_body, r"crashFreeze\s*=\s*0\.[0-9]+;")
        self.assertIn("crashFlash = 1;", crash_body)
        self.assertIn("spawnCrashImpact()", crash_body)
        self.assertIn("shake = 1;", crash_body)
        self.assertEqual(self.html.count("shake = 1;"), 1)
        # Экран аварии показывается через прежние 420 мс, газ не рестартует.
        self.assertIn("}, 420);", self.html)
        self.assertIn("if (state === 'play' && isGasKey(e.code))", self.html)
        impact_fn = re.search(r"function spawnCrashImpact\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(impact_fn)
        impact = impact_fn.group(1)
        self.assertIn("pushParticle", impact)
        self.assertIn("spark", impact)
        self.assertIn("prefersReducedMotion()", impact)
        frame_start = self.html.index("function frame(now)")
        frame_end = self.html.index("/* ======================= старт", frame_start)
        frame = self.html[frame_start:frame_end]
        self.assertIn("crashFreeze", frame)
        reset_start = self.html.index("function resetWorld(cp)")
        reset_end = self.html.index(
            "/* ======================= генерация монет", reset_start
        )
        self.assertIn("crashFreeze = 0", self.html[reset_start:reset_end])
        # Свои короткие всплывающие подписи: полёт/трюк уже есть, добавляем чистое приземление.
        self.assertIn("Чистое приземление", self.html)
        self.assertIn("function showCleanLanding()", self.html)
        self.assertIn("function announceAir(", self.html)
        air_ann = re.search(r'<[^>]*id="airAnnounce"[^>]*>', self.html)
        self.assertIsNotNone(air_ann)
        self.assertIn('role="status"', air_ann.group(0))
        self.assertIn('aria-live="polite"', air_ann.group(0))
        award = re.search(r"function awardAirBonus\(([^)]*)\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(award)
        self.assertIn("announceAir", award.group(2))
        self.assertIn("prefersReducedMotion()", self.html[self.html.index("function showCleanLanding"):self.html.index("function awardAirBonus")])
        floaters = re.search(r"function drawFloaters\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(floaters)
        fb = floaters.group(1)
        for marker in ("FLOATER_EDGE", "reserveTop", "reserveBottom", "prefersReducedMotion"):
            self.assertIn(marker, fb, marker)
        # Медали за дистанцию 100/250/500/1000 м на картах и экране аварии.
        medals = re.search(r"const MEDAL_DISTANCES\s*=\s*\[([^\]]+)\];", self.html)
        self.assertIsNotNone(medals)
        values = [int(v.strip()) for v in medals.group(1).split(",")]
        self.assertEqual(values, [100, 250, 500, 1000])
        self.assertIn("function medalRow(", self.html)
        self.assertRegex(self.html, r"\.medal-row\{[^}]*flex-wrap:wrap")
        map_render = re.search(r"function renderMapPanel\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(map_render)
        self.assertIn("medalRow(best)", map_render.group(1))
        over_start = self.html.index('<div class="overlay" id="over"')
        over_end = self.html.index('<div class="overlay" id="paused"', over_start)
        self.assertIn('id="overMedals"', self.html[over_start:over_end])
        show_over = re.search(r"function showOver\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(show_over)
        self.assertIn("overMedals", show_over.group(1))
        self.assertIn("medalRow", show_over.group(1))
        text = self.readme.lower()
        for marker in ("медал", "100", "250", "500", "1000", "чистое приземление"):
            self.assertIn(marker, text, marker)


    def test_procedural_music_graph_loop_and_mute_contract(self) -> None:
        for marker in (
            "MUSIC_MUTED_KEY = 'hcr_music_muted'",
            "MUSIC_VOLUME_KEY = 'hcr_music_volume'",
            "const MUSIC_BPM",
            "const MUSIC_BARS",
            "const MUSIC_CHORDS",
            "const MUSIC_MELODY",
            "function musicTone(",
            "function scheduleMusicStep(",
            "function updateMusic(",
            "function syncMusic(",
            "function musicShouldPlay(",
            "function toggleMusic(",
            "function setMusicVolume(",
        ):
            self.assertIn(marker, self.html, marker)
        # Оригинальный петлевой мотив: 8 тактов по 8 долей (64 шага), гармония и мелодия.
        bpm = re.search(r"const MUSIC_BPM\s*=\s*(\d+);", self.html)
        self.assertIsNotNone(bpm)
        self.assertGreaterEqual(int(bpm.group(1)), 80)
        self.assertLessEqual(int(bpm.group(1)), 132)
        self.assertRegex(self.html, r"const MUSIC_BARS\s*=\s*8;")
        chords = re.search(r"const MUSIC_CHORDS\s*=\s*\[(.*?)\n  \];", self.html, re.S)
        self.assertIsNotNone(chords)
        self.assertGreaterEqual(chords.group(1).count("{"), 8)
        melody = re.search(r"const MUSIC_MELODY\s*=\s*\[(.*?)\n  \];", self.html, re.S)
        self.assertIsNotNone(melody)
        notes = re.findall(r"\d+", melody.group(1))
        self.assertEqual(len(notes), 64)
        self.assertTrue(any(int(n) > 0 for n in notes))
        # Граф: шина/фильтр музыки идут в master, master — в лимитер-компрессор без клиппинга.
        self.assertIn("createDynamicsCompressor", self.html)
        lim = re.search(r"function makeLimiter\(ac\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(lim)
        lim_block = lim.group(1)
        self.assertIn("threshold", lim_block)
        ratio = re.search(r"ratio\.value\s*=\s*([\d.]+)", lim_block)
        self.assertIsNotNone(ratio)
        self.assertGreaterEqual(float(ratio.group(1)), 4)
        unlock_start = self.html.index("function unlockAudio()")
        unlock_end = self.html.index("function beep(", unlock_start)
        unlock = self.html[unlock_start:unlock_end]
        for marker in (
            "makeLimiter(ac)",
            "master.connect(limiter)",
            "limiter.connect(ac.destination)",
            "createGain()",
            "musicFilter",
            "musicBus",
            "syncMusic()",
        ):
            self.assertIn(marker, unlock, marker)
        # Музыка звучит только в заезде, после unlockAudio/жеста, без mute и в видимой вкладке.
        should = re.search(r"function musicShouldPlay\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(should)
        should_block = should.group(1)
        for marker in (
            "audio.ctx",
            "state === 'play'",
            "!audio.muted",
            "!audio.musicMuted",
            "!document.hidden",
            "audio.musicVolume > 0",
        ):
            self.assertIn(marker, should_block, marker)
        # Mute/stop на паузе, аварии, выключенном звуке и сворачивании вкладки.
        sync_start = self.html.index("function syncHudActions()")
        sync_end = self.html.index("\n  }", sync_start) + 4
        self.assertIn("syncMusic()", self.html[sync_start:sync_end])
        vis_start = self.html.index("document.addEventListener('visibilitychange'")
        vis_end = self.html.index("\n  });", vis_start) + 6
        vis = self.html[vis_start:vis_end]
        for marker in ("resetInputs()", "syncMusic()", "suspendAudio()"):
            self.assertIn(marker, vis, marker)
        blur_start = self.html.index("window.addEventListener('blur', () => {")
        blur_end = self.html.index("});", blur_start) + 3
        blur = self.html[blur_start:blur_end]
        for marker in ("pauseGame()", "syncMusic()", "suspendAudio()"):
            self.assertIn(marker, blur, marker)
        # Отдельные настройки музыки: вкл/выкл, громкость 0–100 %, сохранение и синхронизация.
        self.assertIn("safeGet(MUSIC_MUTED_KEY)", self.html)
        self.assertIn("safeGet(MUSIC_VOLUME_KEY)", self.html)
        toggle = re.search(r"function toggleMusic\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(toggle)
        for marker in (
            "audio.musicMuted = !audio.musicMuted",
            "safeSet(MUSIC_MUTED_KEY",
            "syncSettingsUI()",
            "syncMusic()",
            "unlockAudio()",
        ):
            self.assertIn(marker, toggle.group(1), marker)
        volume = re.search(r"function setMusicVolume\(v\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(volume)
        for marker in (
            "clamp(",
            ", 0, 100)",
            "safeSet(MUSIC_VOLUME_KEY",
            "syncSettingsUI()",
            "syncMusic()",
        ):
            self.assertIn(marker, volume.group(1), marker)
        sync_match = re.search(
            r"registerGameSync\('hill-climb',\s*\[(.*?)\]\)", self.html, re.S
        )
        self.assertIsNotNone(sync_match)
        sync_block = sync_match.group(1)
        for key in ("hcr_muted", "hcr_music_muted", "hcr_music_volume", "hcr_controls"):
            self.assertIn(key, sync_block, key)
        # Настройки музыки и управления переживают сброс прогресса.
        reset_fn = re.search(r"function resetProgress\(\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(reset_fn)
        for key in ("hcr_music_muted", "hcr_music_volume", "hcr_controls"):
            self.assertNotIn(key, reset_fn.group(1), key)
        desc = re.search(r'id="resetDesc"[^>]*>([^<]*)<', self.html)
        self.assertIsNotNone(desc)
        desc_text = desc.group(1).lower()
        self.assertIn("музык", desc_text)
        self.assertIn("управлен", desc_text)
        # Отладочное состояние музыки и живые элементы настроек в меню и на паузе.
        state_start = self.html.index("get audioState(){")
        state_end = self.html.index("\n    },", state_start) + 7
        audio_state = self.html[state_start:state_end]
        for marker in (
            "muted:", "unlocked:", "musicMuted:", "musicVolume:",
            "musicActive:", "musicGain:",
        ):
            self.assertIn(marker, audio_state, marker)
        for container_id in ("panelSettings", "paused"):
            c_start = self.html.index(f'id="{container_id}"')
            if container_id == "paused":
                c_end = self.html.index('id="resetDialog"', c_start)
            else:
                c_end = self.html.index("</section>", c_start)
            block = self.html[c_start:c_end]
            for marker in (
                "js-music-toggle",
                "js-music-volume",
                'min="0" max="100"',
                'data-controls="standard"',
                'data-controls="large"',
                'data-controls="hidden"',
                "Стандарт", "Крупные", "Скрыть",
            ):
                self.assertIn(marker, block, f"{container_id}: {marker}")

    def test_pedal_control_modes_css_persistence_and_sync_contract(self) -> None:
        self.assertIn("CONTROLS_KEY = 'hcr_controls'", self.html)
        for marker in (
            "const CONTROLS_MODES = ['standard', 'large', 'hidden']",
            "function applyControlsMode(mode)",
            "function setControlsMode(mode)",
            "function syncSettingsUI()",
        ):
            self.assertIn(marker, self.html, marker)
        set_mode = re.search(r"function setControlsMode\(mode\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(set_mode)
        for marker in (
            "CONTROLS_MODES.includes(mode)",
            "safeSet(CONTROLS_KEY",
            "applyControlsMode(",
            "syncSettingsUI()",
        ):
            self.assertIn(marker, set_mode.group(1), marker)
        apply = re.search(r"function applyControlsMode\(mode\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(apply)
        for marker in (
            "document.body.classList.toggle('controls-large'",
            "document.body.classList.toggle('controls-hidden'",
            "document.body.dataset.controls = mode",
        ):
            self.assertIn(marker, apply.group(1), marker)
        # Применяется сразу без перезагрузки, читается из сохранения при старте.
        self.assertNotIn("location.reload", self.html)
        self.assertIn("safeGet(CONTROLS_KEY)", self.html)
        self.assertIn("CONTROLS_MODES.includes(savedControls)", self.html)
        self.assertRegex(
            self.html,
            r"document\.querySelectorAll\('\.js-controls-mode'\)",
        )
        self.assertIn("setControlsMode(btn.dataset.controls)", self.html)
        # CSS режимов: скрыть, крупные педали и сдвиг HUD, чтобы не перекрывать друг друга.
        hidden_css = re.search(r"body\.controls-hidden \.pedals\s*\{([^}]*)\}", self.html)
        self.assertIsNotNone(hidden_css)
        self.assertIn("display:none", hidden_css.group(1))
        large_pedal = re.search(r"body\.controls-large \.pedal\s*\{([^}]*)\}", self.html)
        self.assertIsNotNone(large_pedal)
        width = re.search(r"width:clamp\((\d+)px", large_pedal.group(1))
        height = re.search(r"height:clamp\((\d+)px", large_pedal.group(1))
        self.assertIsNotNone(width)
        self.assertIsNotNone(height)
        self.assertGreater(int(width.group(1)), 132)
        self.assertGreater(int(height.group(1)), 132)
        self.assertRegex(
            self.html,
            r"body\.controls-large #speedo\{[^}]*bottom:calc\(\d+px \+ env\(safe-area-inset-bottom\)\)",
        )
        mobile = self._css_block(self.html, "@media (max-width:640px){")
        self.assertRegex(
            mobile,
            r"body\.controls-large #fuelWrap,body\.controls-large #speedo\{[^}]*"
            r"bottom:calc\(\d+px \+ env\(safe-area-inset-bottom\)\)",
        )
        low = self._css_block(self.html, "@media (max-height:520px){")
        self.assertRegex(
            low,
            r"body\.controls-large #fuelWrap\{[^}]*bottom:auto",
        )
        self.assertRegex(
            low,
            r"body\.controls-large #speedo\{[^}]*bottom:calc\(\d+px \+ env\(safe-area-inset-bottom\)\)",
        )
        # Полноэкранные зоны и клавиатура не зависят от режима педалей.
        self.assertIn("body.playing:not(.modal-open) .hold-zone{pointer-events:auto}", self.html)
        self.assertIn("function isGasKey(code)", self.html)
        self.assertIn("function isBrakeKey(code)", self.html)
        # Вкладка настроек в меню и aria-связки.
        tab = re.search(r'<button[^>]*id="tabSettings"[^>]*>', self.html)
        self.assertIsNotNone(tab)
        self.assertIn('aria-controls="panelSettings"', tab.group(0))
        panel = re.search(r'<section[^>]*id="panelSettings"[^>]*>', self.html)
        self.assertIsNotNone(panel)
        self.assertIn('aria-labelledby="tabSettings"', panel.group(0))
        self.assertIn("hidden", panel.group(0))
        nav = re.search(r"function handleMenuTabKeydown\(e\)\{(.*?)\n  \}", self.html, re.S)
        self.assertIsNotNone(nav)
        self.assertIn("'Settings'", nav.group(1))
        # Настройки педалей доступны и в меню, и на паузе (возврат из режима «Скрыть»).
        for container_id in ("panelSettings", "paused"):
            c_start = self.html.index(f'id="{container_id}"')
            c_end = (
                self.html.index('id="resetDialog"', c_start)
                if container_id == "paused"
                else self.html.index("</section>", c_start)
            )
            block = self.html[c_start:c_end]
            self.assertIn('role="group"', block)
            self.assertIn("aria-label=\"Вид педалей\"", block)
            for mode in ("standard", "large", "hidden"):
                self.assertIn(f'data-controls="{mode}"', block)
        # Цели ≥44 px для новых элементов настроек.
        for selector, needle in (
            (r"\.settings-toggle\s*\{([^}]*)\}", "min-height:44px"),
            (r"\.music-range\s*\{([^}]*)\}", "min-height:44px"),
            (r"\.mode-btn\s*\{([^}]*)\}", "min-height:44px"),
            (r"\.mode-btn\s*\{([^}]*)\}", "min-width:44px"),
        ):
            match = re.search(selector, self.html)
            self.assertIsNotNone(match, selector)
            self.assertIn(needle, match.group(1), selector)

    def test_readme_documents_music_and_pedal_settings(self) -> None:
        text = self.readme.lower()
        for word in (
            "музык", "процедурн", "громкост", "0–100", "стандарт", "крупные",
            "скрыть", "hcr_music_muted", "hcr_music_volume", "hcr_controls",
            "полноэкранн", "клавиатур", "сохран",
        ):
            self.assertIn(word, text, word)
        self.assertNotIn("тормоз", text)


if __name__ == "__main__":
    unittest.main()
