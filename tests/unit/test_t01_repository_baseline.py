"""T01 verification tests for repository baseline, documentation, and policies."""

from __future__ import annotations

import pathlib
import sys
import unittest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


class TestT01RepositoryBaseline(unittest.TestCase):
    """Verify all T01 deliverables and acceptance criteria."""

    def test_required_repository_structure_exists(self) -> None:
        required_paths = [
            "README.md",
            "Java_Architecture_Explorer_Project_Plan.md",
            "pyproject.toml",
            ".gitignore",
            "src/java_architecture_explorer/__init__.py",
            "src/java_architecture_explorer/app.py",
            "src/java_architecture_explorer/setup/__init__.py",
            "src/java_architecture_explorer/core/__init__.py",
            "src/java_architecture_explorer/analyzers/__init__.py",
            "src/java_architecture_explorer/graph/__init__.py",
            "src/java_architecture_explorer/storage/__init__.py",
            "src/java_architecture_explorer/reporting/__init__.py",
            "src/java_architecture_explorer/ui/__init__.py",
            "src/java_architecture_explorer/assets/__init__.py",
            "tests/unit/__init__.py",
            "tests/integration/__init__.py",
            "tests/fixtures",
            "tests/golden",
            "scripts",
            "docs/SUPPORT_MATRIX.md",
            "docs/TOOLCHAIN_ACQUISITION_POLICY.md",
            "docs/DESIGN_DECISIONS.md",
            "docs/TEST_POLICY.md",
        ]
        for rel in required_paths:
            with self.subTest(path=rel):
                self.assertTrue((REPO_ROOT / rel).exists(), f"Missing required path: {rel}")

    def test_no_cicd_or_docker_files_present(self) -> None:
        forbidden_paths = [
            ".github/workflows",
            ".gitlab-ci.yml",
            "Jenkinsfile",
            "azure-pipelines.yml",
            "Dockerfile",
            "docker-compose.yml",
            "docker-compose.yaml",
        ]
        for rel in forbidden_paths:
            with self.subTest(path=rel):
                self.assertFalse(
                    (REPO_ROOT / rel).exists(),
                    f"Forbidden CI/CD or Docker artifact present: {rel}",
                )

    def test_gitignore_excludes_local_runtime_and_venv_files(self) -> None:
        gitignore_text = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
        for expected_pattern in [
            ".venv/",
            "__pycache__/",
            ".pytest_cache/",
            ".local_evidence/",
            "*.sqlite",
            "*.log",
        ]:
            with self.subTest(pattern=expected_pattern):
                self.assertIn(expected_pattern, gitignore_text)

    def test_pyproject_metadata_and_src_layout(self) -> None:
        pyproject_text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        for expected in [
            'name = "java-architecture-explorer"',
            'requires-python = ">=3.10,<3.13"',
            'where = ["src"]',
            'java-architecture-explorer = "java_architecture_explorer.app:main"',
        ]:
            with self.subTest(expected=expected):
                self.assertIn(expected, pyproject_text)

    def test_package_imports_and_entrypoint_stub(self) -> None:
        import java_architecture_explorer
        from java_architecture_explorer import app

        self.assertTrue(bool(java_architecture_explorer.__version__))
        self.assertEqual(app.main(["--version"]), 0)

    def test_support_matrix_covers_required_platforms_python_and_toolchains(self) -> None:
        text = (REPO_ROOT / "docs" / "SUPPORT_MATRIX.md").read_text(encoding="utf-8")
        for expected in [
            "Windows 10",
            "Windows 11",
            "Ubuntu 22.04",
            "Ubuntu 24.04",
            "x86_64",
            "3.10",
            "3.12",
            "Eclipse Temurin",
            "Java 8",
            "Java 21",
            "Apache Maven",
            "3.9.9",
            "Static-Only",
        ]:
            with self.subTest(expected=expected):
                self.assertIn(expected, text)

    def test_toolchain_policy_covers_licensing_endpoints_and_integrity(self) -> None:
        text = (REPO_ROOT / "docs" / "TOOLCHAIN_ACQUISITION_POLICY.md").read_text(encoding="utf-8")
        for expected in [
            "GPLv2 with Classpath Exception",
            "Apache License 2.0",
            "https://github.com/adoptium/",
            "https://dlcdn.apache.org/maven/",
            "https://archive.apache.org/dist/maven/",
            "SHA-256",
            "SHA-512",
            "Zip-Slip",
            "%LOCALAPPDATA%\\JavaArchitectureExplorer\\",
            "XDG_DATA_HOME",
        ]:
            with self.subTest(expected=expected):
                self.assertIn(expected, text)

    def test_design_decisions_covers_scope_readonly_offline_and_repo_separation(self) -> None:
        text = (REPO_ROOT / "docs" / "DESIGN_DECISIONS.md").read_text(encoding="utf-8")
        for expected in [
            "Read-Only Policy",
            "Offline Behavior",
            "Synthetic Java Upgrade",
            "No CI/CD",
            "declared",
            "maven_resolved",
            "archive_observed",
            "statically_inferred",
            "runtime_observed",
            "unknown",
            "defusedxml",
        ]:
            with self.subTest(expected=expected):
                self.assertIn(expected, text)

    def test_test_policy_covers_dual_platform_scripts_and_matrix(self) -> None:
        text = (REPO_ROOT / "docs" / "TEST_POLICY.md").read_text(encoding="utf-8")
        for expected in [
            "scripts\\test.ps1",
            "scripts/test.sh",
            "Missing / unsupported Python",
            "Java 8",
            "Java 21",
            "bytecode versions 52",
            "WebLogic",
            "Malicious archives",
        ]:
            with self.subTest(expected=expected):
                self.assertIn(expected, text)


if __name__ == "__main__":
    unittest.main()
