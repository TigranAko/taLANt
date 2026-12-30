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


class SemanticReleaseConfigTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.path = ROOT / "pyproject.toml"

    def test_pyproject_configures_semantic_release(self) -> None:
        self.assertTrue(self.path.is_file(), self.path)
        text = self.path.read_text(encoding="utf-8")
        for marker in (
            "[tool.semantic_release]",
            'tag_format = "v{version}"',
            'commit_parser = "conventional"',
            'commit_message = "chore(release): {version} [skip ci]"',
            '"android/version.properties:versionName:nf"',
            "[tool.semantic_release.branches.main]",
            'match = "(main|master)"',
            "prerelease = false",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, text)

    def test_semantic_release_has_no_runtime_dependencies(self) -> None:
        text = self.path.read_text(encoding="utf-8")
        self.assertNotIn("[project]", text)
        self.assertNotIn("dependencies", text)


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

    def test_android_release_workflow_uses_semantic_release_cd(self) -> None:
        path = ROOT / ".github" / "workflows" / "android-release.yml"
        self.assertTrue(path.is_file(), path)
        text = path.read_text(encoding="utf-8")
        for marker in (
            "name: Android Release",
            "push:",
            "branches:",
            "main",
            "workflow_dispatch:",
            "force:",
            "default: auto",
            "- auto",
            "- patch",
            "- minor",
            "- major",
            "contents: write",
            "concurrency:",
            "fetch-depth: 0",
            "python-semantic-release/python-semantic-release@v10.7.0",
            "github_token: ${{ secrets.GITHUB_TOKEN }}",
            "no_operation_mode: 'true'",
            "build: 'false'",
            "commit: 'false'",
            "tag: 'false'",
            "push: 'false'",
            "changelog: 'false'",
            "vcs_release: 'false'",
            "steps.secrets.outputs.ready == 'true'",
            "steps.plan.outputs.released == 'true'",
            "ANDROID_HOME",
            "sdkmanager --install \"platforms;android-34\" \"build-tools;34.0.0\"",
            "gradle :app:assembleRelease",
            "ANDROID_KEYSTORE_BASE64",
            "ANDROID_KEYSTORE_PASSWORD",
            "ANDROID_KEY_ALIAS",
            "ANDROID_KEY_PASSWORD",
            "android/version-from-tag.sh",
            "ANDROID_VERSION_NAME=$VERSION_NAME",
            "ANDROID_VERSION_CODE=$VERSION_CODE",
            "apksigner",
            "verify --verbose --print-certs",
            '"dist/games-lan-${VERSION}-release.apk"',
            "games-lan-${{ steps.plan.outputs.version }}-apk",
            "actions/upload-artifact",
            "gh release upload",
            "--clobber",
            "::error::",
            "::warning::",
            "exit 1",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, text)

    def test_release_workflow_builds_and_verifies_apk_before_publishing(self) -> None:
        text = (ROOT / ".github" / "workflows" / "android-release.yml").read_text(
            encoding="utf-8"
        )
        plan_pos = text.index("Plan semantic release")
        build_pos = text.index("gradle :app:assembleRelease")
        verify_pos = text.index("Verify release APK signature")
        prepare_pos = text.index("Prepare release artifacts")
        publish_pos = text.index("Publish semantic release")
        upload_pos = text.index("Attach APK to GitHub Release")
        self.assertLess(plan_pos, build_pos)
        self.assertLess(build_pos, verify_pos)
        self.assertLess(verify_pos, prepare_pos)
        self.assertLess(prepare_pos, publish_pos)
        self.assertLess(publish_pos, upload_pos)

    def test_release_workflow_drops_legacy_manual_tag_and_debug_paths(self) -> None:
        text = (ROOT / ".github" / "workflows" / "android-release.yml").read_text(
            encoding="utf-8"
        )
        for marker in (
            "gradle :app:assembleDebug",
            "release_tag:",
            "softprops/action-gh-release",
            "version-from-file.sh",
            "tags:",
            "paths:",
        ):
            with self.subTest(marker=marker):
                self.assertNotIn(marker, text)

    def test_release_workflow_requires_signing_secrets(self) -> None:
        text = (ROOT / ".github" / "workflows" / "android-release.yml").read_text(
            encoding="utf-8"
        )
        self.assertIn("Check release signing secrets", text)
        self.assertIn("missing+=(\"$name\")", text)
        self.assertIn("Для ручного релиза не заданы secrets", text)
        self.assertIn("echo \"ready=false\" >> \"$GITHUB_OUTPUT\"", text)
        self.assertIn("echo \"ready=true\" >> \"$GITHUB_OUTPUT\"", text)
        self.assertIn("\"$EVENT_NAME\" = \"push\"", text)
        self.assertIn("Релиз пропущен: не заданы secrets подписи Android", text)

    def test_release_workflow_defaults_semantic_release_to_main(self) -> None:
        text = (ROOT / ".github" / "workflows" / "android-release.yml").read_text(
            encoding="utf-8"
        )
        for marker in (
            "Ensure release runs from main",
            "github.ref_name != 'main'",
            "git_committer_name: \"github-actions\"",
            "git_committer_email: \"actions@users.noreply.github.com\"",
            "commit: 'true'",
            "tag: 'true'",
            "push: 'true'",
            "vcs_release: 'true'",
            "Verify released tag matches plan",
            "steps.release.outputs.tag",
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
            "pyproject.toml",
            "python-semantic-release",
            "v10.7.0",
            "Conventional Commits",
            "CHANGELOG.md",
            "force",
            "apksigner",
            "games-lan-<version>-release.apk",
            "push в `main`",
            "::warning::",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, text)


if __name__ == "__main__":
    unittest.main()
