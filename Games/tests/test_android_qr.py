"""Проверки встроенного QR-генератора и UI диалога в Android-приложении."""

from __future__ import annotations

import re
import unittest
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[2]
ANDROID_MAIN = ROOT / "android" / "app" / "src" / "main"
JAVA_DIR = ANDROID_MAIN / "java" / "ru" / "talant" / "gameslan"
RES_DIR = ANDROID_MAIN / "res"


class AndroidQrGeneratorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.qr_path = JAVA_DIR / "QrCodeGenerator.kt"
        self.source = self.qr_path.read_text(encoding="utf-8")

    def test_qr_generator_exists_and_is_pure_kotlin(self) -> None:
        self.assertTrue(self.qr_path.is_file(), self.qr_path)
        self.assertIn("package ru.talant.gameslan", self.source)
        self.assertIn("import android.graphics.Bitmap", self.source)
        self.assertNotIn("zxing", self.source.lower())
        self.assertNotIn("androidx.", self.source.lower())

    def test_qr_generator_implements_standard_algorithm_markers(self) -> None:
        for marker in (
            "object QrCodeGenerator",
            "data class QrCode",
            "fun encodeText(",
            "fun renderBitmap(",
            "QUIET_ZONE = 4",
            "Charsets.UTF_8",
            "ECC_PER_BLOCK_M",
            "NUM_BLOCKS_M",
            "MAX_VERSION",
            "addEccAndInterleave",
            "reedSolomonComputeDivisor",
            "reedSolomonComputeRemainder",
            "reedSolomonMultiply",
            "0x11D",
            "alignmentPatternPositions",
            "drawFunctionPatterns",
            "drawFormatBits",
            "0x537",
            "drawCodewords",
            "applyMask",
            "maskBit",
            "penaltyScore",
            "Bitmap.Config.ARGB_8888",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, self.source)

    def test_qr_generator_uses_semver_independent_ecc_tables(self) -> None:
        # Версия 1-M вмещает 14 байт данных, версия 10-M — 214 байт.
        self.assertRegex(
            self.source,
            r"ECC_PER_BLOCK_M\s*=\s*intArrayOf\(\s*0,\s*10,\s*16,\s*26,",
        )
        self.assertRegex(
            self.source,
            r"NUM_BLOCKS_M\s*=\s*intArrayOf\(\s*0,\s*1,\s*1,\s*1,\s*2,\s*2,\s*4,\s*4,\s*4,\s*5,\s*5,?\s*\)",
        )
        self.assertIn("version <= 9", self.source)
        self.assertIn("val countBits = if (version <= 9) 8 else 16", self.source)

    def test_no_new_android_dependencies_were_added(self) -> None:
        gradle = (ROOT / "android" / "app" / "build.gradle.kts").read_text(
            encoding="utf-8"
        )
        lower = gradle.lower()
        self.assertNotIn("zxing", lower)
        self.assertNotIn("androidx", lower)
        self.assertNotIn("dependencies {", gradle)


class AndroidQrUiTests(unittest.TestCase):
    def test_main_layout_has_qr_button_with_touch_target(self) -> None:
        root = ElementTree.parse(RES_DIR / "layout" / "activity_main.xml").getroot()
        ns = "{http://schemas.android.com/apk/res/android}"
        buttons = root.findall(".//Button")
        qr_button = next(
            (
                b
                for b in buttons
                if b.attrib.get(f"{ns}id") == "@+id/qr_button"
            ),
            None,
        )
        self.assertIsNotNone(qr_button)
        self.assertEqual(qr_button.attrib.get(f"{ns}text"), "@string/show_qr")
        self.assertEqual(qr_button.attrib.get(f"{ns}minHeight"), "48dp")
        self.assertEqual(qr_button.attrib.get(f"{ns}layout_width"), "match_parent")

    def test_qr_dialog_layout_is_scrollable_and_adaptive(self) -> None:
        path = RES_DIR / "layout" / "dialog_qr.xml"
        self.assertTrue(path.is_file(), path)
        text = path.read_text(encoding="utf-8")
        root = ElementTree.parse(path).getroot()
        self.assertEqual(root.tag, "ScrollView")
        ns = "{http://schemas.android.com/apk/res/android}"
        self.assertEqual(root.attrib.get(f"{ns}layout_width"), "match_parent")
        self.assertNotIn('android:scrollbars="horizontal"', text)
        ids = {
            element.attrib.get(f"{ns}id")
            for element in root.iter()
        }
        self.assertIn("@+id/qr_image", ids)
        self.assertIn("@+id/qr_url", ids)
        self.assertIn("@+id/qr_close_button", ids)
        close_button = next(
            element
            for element in root.iter()
            if element.attrib.get(f"{ns}id") == "@+id/qr_close_button"
        )
        self.assertEqual(close_button.attrib.get(f"{ns}minHeight"), "48dp")
        image = next(
            element
            for element in root.iter()
            if element.attrib.get(f"{ns}id") == "@+id/qr_image"
        )
        self.assertEqual(image.attrib.get(f"{ns}adjustViewBounds"), "true")
        self.assertEqual(image.attrib.get(f"{ns}scaleType"), "fitCenter")

    def test_qr_strings_and_drawable_exist(self) -> None:
        strings = ElementTree.parse(RES_DIR / "values" / "strings.xml").getroot()
        names = {item.attrib.get("name") for item in strings.findall("string")}
        for name in (
            "show_qr",
            "qr_dialog_title",
            "qr_dialog_hint",
            "qr_code_description",
            "qr_url_label",
            "qr_unavailable",
            "close",
        ):
            with self.subTest(name=name):
                self.assertIn(name, names)
        dialog_bg = RES_DIR / "drawable" / "bg_dialog.xml"
        self.assertTrue(dialog_bg.is_file(), dialog_bg)

    def test_main_activity_wires_qr_dialog_to_first_lan_url(self) -> None:
        activity = (JAVA_DIR / "MainActivity.kt").read_text(encoding="utf-8")
        for marker in (
            "qr_button",
            "qrButton",
            "showQrDialog",
            "QrCodeGenerator.renderBitmap",
            "status.lanUrls.firstOrNull()",
            "R.layout.dialog_qr",
            "R.id.qr_image",
            "R.id.qr_url",
            "R.id.qr_close_button",
            "R.string.qr_unavailable",
            "qrButton.isEnabled = status.running && status.lanUrls.isNotEmpty()",
            "onConfigurationChanged",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, activity)

    def test_docs_describe_qr_dialog(self) -> None:
        android_docs = (ROOT / "android" / "README.md").read_text(encoding="utf-8")
        games_docs = (ROOT / "Games" / "README.md").read_text(encoding="utf-8")
        for marker in ("QR-код", "QrCodeGenerator.kt", "dialog_qr.xml"):
            with self.subTest(doc="android", marker=marker):
                self.assertIn(marker, android_docs)
        self.assertIn("QR-код", games_docs)

    def test_qr_dialog_references_use_valid_strings(self) -> None:
        strings_text = (RES_DIR / "values" / "strings.xml").read_text(
            encoding="utf-8"
        )
        for layout_name in ("activity_main.xml", "dialog_qr.xml"):
            layout_text = (RES_DIR / "layout" / layout_name).read_text(
                encoding="utf-8"
            )
            for ref in set(re.findall(r"@string/([A-Za-z0-9_]+)", layout_text)):
                with self.subTest(layout=layout_name, string=ref):
                    self.assertIn(f'name="{ref}"', strings_text)
            for ref in set(re.findall(r"@color/([A-Za-z0-9_]+)", layout_text)):
                colors_text = (RES_DIR / "values" / "colors.xml").read_text(
                    encoding="utf-8"
                )
                with self.subTest(color=ref):
                    self.assertIn(f'name="{ref}"', colors_text)


if __name__ == "__main__":
    unittest.main()
