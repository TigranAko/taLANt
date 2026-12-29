"""Проверки конфигурации CI/CD для Android APK."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class AndroidCiConfigTests(unittest.TestCase):
    def test_android_ci_workflow_builds_and_uploads_debug_apk(self) -> None:
        path = ROOT / ".github" / "workflows" / "android-ci.yml"
        self.assertTrue(path.is_file(), path)
        text = path.read_text(encoding="utf-8")
        for marker in (
            "pull_request:",
            "push:",
            "workflow_dispatch:",
            "'android/**'",
            "'Games/**'",
            "java-version: '17'",
            "python-version: '3.10'",
            "ANDROID_HOME",
            "sdkmanager --install \"platforms;android-34\" \"build-tools;34.0.0\"",
            "gradle/actions/setup-gradle",
            "gradle-version: '8.7'",
            "gradle :app:assembleDebug",
            "actions/upload-artifact",
            "app-debug.apk",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, text)

    def test_android_release_workflow_publishes_apks_on_tags(self) -> None:
        path = ROOT / ".github" / "workflows" / "android-release.yml"
        self.assertTrue(path.is_file(), path)
        text = path.read_text(encoding="utf-8")
        for marker in (
            "tags:",
            "'v*'",
            "contents: write",
            "ANDROID_HOME",
            "sdkmanager --install \"platforms;android-34\" \"build-tools;34.0.0\"",
            "gradle :app:assembleDebug",
            "gradle :app:assembleRelease",
            "ANDROID_KEYSTORE_BASE64",
            "ANDROID_KEYSTORE_PASSWORD",
            "ANDROID_KEY_ALIAS",
            "ANDROID_KEY_PASSWORD",
            "softprops/action-gh-release",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, text)

    def test_release_signing_config_uses_environment(self) -> None:
        path = ROOT / "android" / "app" / "build.gradle.kts"
        text = path.read_text(encoding="utf-8")
        for marker in (
            "signingConfigs",
            "ANDROID_KEYSTORE_PATH",
            "ANDROID_KEYSTORE_PASSWORD",
            "ANDROID_KEY_ALIAS",
            "ANDROID_KEY_PASSWORD",
            "signingConfigs.getByName(\"release\")",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, text)

    def test_gradle_declares_generated_source_dependencies(self) -> None:
        text = (ROOT / "android" / "app" / "build.gradle.kts").read_text(
            encoding="utf-8"
        )
        for marker in (
            'endsWith("PythonSources")',
            "dependsOn(preparePythonSources)",
            'endsWith("Assets")',
            "dependsOn(prepareGameAssets, preparePythonAssets)",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, text)

    def test_android_bridge_detects_lan_addresses_via_network_interfaces(self) -> None:
        text = (
            ROOT
            / "android"
            / "app"
            / "src"
            / "main"
            / "java"
            / "ru"
            / "talant"
            / "gameslan"
            / "ServerBridge.kt"
        ).read_text(encoding="utf-8")
        for marker in (
            "java.net.Inet4Address",
            "java.net.NetworkInterface",
            "NetworkInterface.getNetworkInterfaces()",
            "isLoopbackAddress",
            "isLinkLocalAddress",
            "localLanUrls()",
            "urls.addAll(localLanUrls())",
            "lanUrls = ServerBridge.localLanUrls()",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, text)

    def test_android_docs_describe_ci_and_secrets(self) -> None:
        text = (ROOT / "android" / "README.md").read_text(encoding="utf-8")
        for marker in (
            "GitHub Actions",
            "android-ci.yml",
            "android-release.yml",
            "ANDROID_KEYSTORE_BASE64",
            "ANDROID_KEYSTORE_PASSWORD",
            "ANDROID_KEY_ALIAS",
            "ANDROID_KEY_PASSWORD",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, text)


if __name__ == "__main__":
    unittest.main()
