"""Pure-unittest tests for stdlib XML safety, redaction, subprocess controls, and evidence model."""

from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import threading
import time
import unittest

from java_architecture_explorer.core import (
    AnalysisRunLogger,
    CancellationToken,
    ConsentGate,
    ConsentRequiredError,
    EvidenceRecord,
    EvidenceSource,
    Observation,
    ObservationStatus,
    REDACTED_TOKEN,
    RunState,
    SecretRedactor,
    UnsafeXMLError,
    compute_directory_sha256_manifest,
    run_safe_subprocess,
    safe_parse_xml_file,
    safe_parse_xml_string,
)
from java_architecture_explorer.setup import resolve_app_storage_paths


class TestCoreSafetyAndStdlibXml(unittest.TestCase):
    def test_evidence_and_observation_serialization_roundtrip(self) -> None:
        rec = EvidenceRecord(
            source=EvidenceSource.MAVEN_RESOLVED,
            provenance="pom.xml:42",
            status=ObservationStatus.VERIFIED,
            tool_version="Apache Maven 3.9.9 / Java 21.0.5",
            command="mvn -o dependency:tree",
            limitation="Offline local repository only",
        )
        obs = Observation(
            observation_id="dep-conflict-1",
            category="dependency_conflict",
            title="Version conflict on commons-io",
            summary="2.11.0 selected over 2.6",
            severity="warning",
            source=EvidenceSource.MAVEN_RESOLVED,
            status=ObservationStatus.VERIFIED,
            evidence=(rec,),
            attributes={"resolved": "2.11.0", "conflicting": ["2.6"]},
        )
        restored = Observation.from_dict(obs.to_dict())
        self.assertEqual(restored, obs)
        self.assertEqual(restored.evidence[0].source, EvidenceSource.MAVEN_RESOLVED)
        self.assertEqual(restored.evidence[0].status, ObservationStatus.VERIFIED)

    def test_stdlib_xml_blocks_xxe_billion_laughs_malformed_and_oversize(self) -> None:
        xxe = (
            '<?xml version="1.0"?>'
            '<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
            "<project><name>&xxe;</name></project>"
        )
        with self.assertRaises(UnsafeXMLError):
            safe_parse_xml_string(xxe, "xxe.xml")

        billion_laughs = (
            '<?xml version="1.0"?>'
            '<!DOCTYPE lolz ['
            '<!ENTITY lol "lol">'
            '<!ENTITY lol2 "&lol;&lol;&lol;&lol;">'
            "]><project>&lol2;</project>"
        )
        with tempfile.TemporaryDirectory() as td:
            tmp = pathlib.Path(td)
            bomb_file = tmp / "bomb.xml"
            bomb_file.write_text(billion_laughs, encoding="utf-8")
            with self.assertRaises(UnsafeXMLError):
                safe_parse_xml_file(bomb_file)

            bad_file = tmp / "malformed.xml"
            bad_file.write_text("<project><unclosed>", encoding="utf-8")
            with self.assertRaises(UnsafeXMLError):
                safe_parse_xml_file(bad_file)

            big_file = tmp / "big.xml"
            big_file.write_text("<project>" + ("a" * 500) + "</project>", encoding="utf-8")
            with self.assertRaises(UnsafeXMLError):
                safe_parse_xml_file(big_file, max_bytes=128)

            good_file = tmp / "good.xml"
            good_file.write_text(
                '<project xmlns="http://maven.apache.org/POM/4.0.0"><artifactId>demo</artifactId></project>',
                encoding="utf-8",
            )
            root = safe_parse_xml_file(good_file)
            self.assertTrue(root.tag.endswith("project"))

    def test_consent_gate_blocks_unapproved_subprocess(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = pathlib.Path(td)
            sentinel = tmp / "should_not_exist.txt"
            gate = ConsentGate(tool_name="mvn", approved=False)
            with self.assertRaises(ConsentRequiredError):
                run_safe_subprocess(
                    [sys.executable, "-c", f"open(r'{sentinel}', 'w').write('ran')"],
                    cwd=tmp,
                    consent_gate=gate,
                )
            self.assertFalse(sentinel.exists())

    def test_safe_subprocess_timeout_cancellation_bounds_and_redaction(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = pathlib.Path(td)
            secret_val = "SuperSecretToken_987654321"
            redactor = SecretRedactor(extra_secrets=[secret_val])
            gate = ConsentGate(tool_name="python-test", approved=True)

            res = run_safe_subprocess(
                [
                    sys.executable,
                    "-c",
                    f"print('https://alice:mypass@repo.internal/m2 token={secret_val}'); print('X' * 5000)",
                ],
                cwd=tmp,
                max_output_bytes=2048,
                consent_gate=gate,
                redactor=redactor,
            )
            self.assertEqual(res.returncode, 0)
            self.assertTrue(res.truncated)
            self.assertNotIn(secret_val, res.stdout)
            self.assertNotIn("mypass", res.stdout)
            self.assertIn(REDACTED_TOKEN, res.stdout)

            timeout_res = run_safe_subprocess(
                [sys.executable, "-c", "import time; time.sleep(10)"],
                cwd=tmp,
                timeout_seconds=0.3,
                consent_gate=gate,
            )
            self.assertTrue(timeout_res.timed_out)

            token = CancellationToken()

            def _cancel() -> None:
                time.sleep(0.2)
                token.cancel()

            threading.Thread(target=_cancel, daemon=True).start()
            cancel_res = run_safe_subprocess(
                [sys.executable, "-c", "import time; time.sleep(10)"],
                cwd=tmp,
                timeout_seconds=10.0,
                cancel_token=token,
                consent_gate=gate,
            )
            self.assertTrue(cancel_res.cancelled)

    def test_redaction_and_run_logger_keep_analyzed_source_untouched(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = pathlib.Path(td)
            source_repo = tmp / "analyzed_java_repo"
            source_repo.mkdir()
            (source_repo / "pom.xml").write_text("<project/>", encoding="utf-8")
            before_hashes = compute_directory_sha256_manifest(source_repo)

            storage = resolve_app_storage_paths(
                config_dir_override=tmp / "app_cfg",
                data_dir_override=tmp / "app_data",
            )
            redactor = SecretRedactor(extra_secrets=["SEEDED_SECRET_XYZ_123"])
            logger = AnalysisRunLogger(storage_paths=storage, redactor=redactor)
            logger.log_event(
                "INFO",
                "Using Authorization: Bearer abc.def.ghi and <password>topsecret</password> SEEDED_SECRET_XYZ_123",
                {"repo_url": "https://user:pass123@nexus.local/maven", "api_key": "k-99999"},
            )
            log_path = logger.finish(RunState.PARTIAL, "Static scan complete; Maven not run.")

            self.assertTrue(log_path.is_file())
            self.assertNotIn(source_repo, log_path.parents)
            log_text = log_path.read_text(encoding="utf-8")
            for leaked in ("abc.def.ghi", "topsecret", "SEEDED_SECRET_XYZ_123", "pass123", "k-99999"):
                self.assertNotIn(leaked, log_text)
            self.assertIn(REDACTED_TOKEN, log_text)
            lines = [json.loads(line) for line in log_text.splitlines() if line.strip()]
            self.assertEqual(lines[-1]["details"]["run_state"], "partial")
            self.assertEqual(compute_directory_sha256_manifest(source_repo), before_hashes)


if __name__ == "__main__":
    unittest.main()
