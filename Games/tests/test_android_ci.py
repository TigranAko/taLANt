"""Проверки конфигурации CI/CD для Android APK."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def parse_version_lines(output: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for line in output.strip().splitlines():
        key, sep, value = line.partition("=")
        if not sep:
            raise AssertionError(f"Unexpected version line: {line!r}")
        result[key] = value
    return result


class ReleaseVersionScriptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.script = ROOT / "android" / "version-from-tag.sh"

    def run_script(self, tag: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(self.script), tag],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_script_exists(self) -> None:
        self.assertTrue(self.script.is_file(), self.script)

    def test_derives_version_name_and_code_from_semver_tag(self) -> None:
        cases = {
            "v1.2.3": ("1.2.3", "10203"),
            "v2.0.10": ("2.0.10", "20010"),
            "v0.1.0": ("0.1.0", "100"),
            "v1.2.3-rc.1": ("1.2.3-rc.1", "10203"),
        }
        for tag, (expected_name, expected_code) in cases.items():
            with self.subTest(tag=tag):
                result = self.run_script(tag)
                self.assertEqual(result.returncode, 0, result.stderr)
                parsed = parse_version_lines(result.stdout)
                self.assertEqual(
                    parsed,
                    {
                        "version_name": expected_name,
                        "version_code": expected_code,
                    },
                )

    def test_rejects_invalid_tags(self) -> None:
        for tag in (
            "",
            "1.2.3",
            "v1.2",
            "v1.2.3.4",
            "v1.100.0",
            "v1.2.100",
            "v-1.2.3",
        ):
            with self.subTest(tag=tag):
                result = self.run_script(tag)
                self.assertNotEqual(result.returncode, 0)
                self.assertTrue(result.stderr.strip())


class VersionFileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.script = ROOT / "android" / "version-from-file.sh"
        cls.version_file = ROOT / "android" / "version.properties"

    def test_version_properties_exists_with_semver_name(self) -> None:
        self.assertTrue(self.version_file.is_file(), self.version_file)
        text = self.version_file.read_text(encoding="utf-8")
        self.assertIn("versionName=1.0.0", text)

    def test_derives_version_from_properties(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "version.properties"
            path.write_text("versionName=2.3.4\n", encoding="utf-8")
            result = subprocess.run(
                ["bash", str(self.script), str(path)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                parse_version_lines(result.stdout),
                {"version_name": "2.3.4", "version_code": "20304"},
            )

    def test_reads_default_version_file(self) -> None:
        result = subprocess.run(
            ["bash", str(self.script)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            parse_version_lines(result.stdout),
            {"version_name": "1.0.0", "version_code": "10000"},
        )

    def test_rejects_missing_or_invalid_version_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "version.properties"
            for content in ("", "other=1.2.3\n", "versionName=1.2\n"):
                with self.subTest(content=content):
                    path.write_text(content, encoding="utf-8")
                    result = subprocess.run(
                        ["bash", str(self.script), str(path)],
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertNotEqual(result.returncode, 0)
                    self.assertTrue(result.stderr.strip())
            missing = Path(tmp) / "missing.properties"
            result = subprocess.run(
                ["bash", str(self.script), str(missing)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue(result.stderr.strip())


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
            "branches:",
            "main",
            "android/version.properties",
            "workflow_dispatch:",
            "release_tag:",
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
            "android/version-from-tag.sh",
            "android/version-from-file.sh",
            "ANDROID_VERSION_NAME: ${{ needs.plan.outputs.version_name }}",
            "ANDROID_VERSION_CODE: ${{ needs.plan.outputs.version_code }}",
            "EVENT_NAME: ${{ github.event_name }}",
            "REF_NAME: ${{ github.ref_name }}",
            "INPUT_RELEASE_TAG: ${{ inputs.release_tag }}",
            "fetch-depth: 2",
            "git ls-remote",
            "git cat-file -e",
            "steps.signing.outputs.signed != 'true'",
            "apksigner",
            "verify --verbose --print-certs",
            '"dist/games-lan-${VERSION}-release.apk"',
            "games-lan-${{ needs.plan.outputs.version_name }}-apk",
            "tag_name: ${{ needs.plan.outputs.release_tag }}",
            "target_commitish: ${{ github.sha }}",
            "fail_on_unmatched_files: true",
            "::error::",
            "exit 1",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, text)

    def test_release_workflow_requires_signing_for_tags(self) -> None:
        text = (ROOT / ".github" / "workflows" / "android-release.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("Verify release signing secrets", text)
        self.assertIn("missing+=(\"$name\")", text)
        self.assertIn("Для release-тега", text)
        self.assertIn(
            "if: needs.plan.outputs.is_release == 'true'",
            text,
        )
        self.assertIn(
            "if: steps.signing.outputs.signed != 'true' && needs.plan.outputs.is_release != 'true'",
            text,
        )

    def test_release_workflow_is_cd_for_main_version_bumps(self) -> None:
        text = (ROOT / ".github" / "workflows" / "android-release.yml").read_text(
            encoding="utf-8"
        )
        for marker in (
            "needs: plan",
            "if: needs.plan.outputs.should_build == 'true'",
            "IS_RELEASE=true",
            "SHOULD_BUILD=false",
            "::warning::",
            "secrets подписи Android",
            "RELEASE_TAG=\"v${VERSION_NAME}\"",
            "Релиз версии",
            "не изменилась",
            "уже существует",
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
            "ANDROID_VERSION_NAME",
            "ANDROID_VERSION_CODE",
            "version.properties",
            "defaultVersionName",
            "defaultVersionCode",
            "versionCode = androidVersionCode",
            "versionName = androidVersionName",
            "GradleException",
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
            "version-from-tag.sh",
            "version-from-file.sh",
            "version.properties",
            "apksigner",
            "games-lan-<version>-release.apk",
            "fallback",
            "release_tag",
            "push в `main`",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, text)


if __name__ == "__main__":
    unittest.main()
