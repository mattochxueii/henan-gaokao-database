"""Offline unit tests for Grok Build host installation and xAI Responses API integration."""

import contextlib
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import bootstrap  # noqa: F401
from core import exam_qa, external_review, external_review_api, review_board
from gaokao import read_json
from gaokao_platform import main
from install_skill import HOST_DESTINATIONS, resolve_destination
from mathgen.ai_provider import ProviderError, XAIProvider, select_provider


class _BytesResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class GrokBuildHostTests(TestCase):
    def test_agents_md_exists_at_repo_root(self):
        agents_doc = ROOT / "AGENTS.md"
        self.assertTrue(agents_doc.is_file())
        content = agents_doc.read_text(encoding="utf-8")
        self.assertIn("Grok Build", content)
        self.assertIn("skills/gaokao-platform/SKILL.md", content)

    def test_host_preset_resolution_and_conflict_guard(self):
        self.assertEqual(
            resolve_destination(ROOT, host="grok"),
            ROOT / ".grok" / "skills" / "gaokao-platform",
        )
        self.assertEqual(
            resolve_destination(ROOT, host="codex"),
            ROOT / ".agents" / "skills" / "gaokao-platform",
        )
        self.assertIn("grok", HOST_DESTINATIONS)
        with self.assertRaisesRegex(ValueError, "不能同时指定"):
            resolve_destination(ROOT, destination=ROOT / ".grok/skills", host="grok")

    def test_cli_host_grok_installs_and_launches(self):
        with TemporaryDirectory() as temp:
            fake_root = Path(temp)
            (fake_root / "skills").mkdir()
            import shutil

            shutil.copytree(
                ROOT / "skills/gaokao-platform",
                fake_root / "skills/gaokao-platform",
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
            dest = resolve_destination(fake_root, host="grok")
            from install_skill import install

            info = install(ROOT, dest)
            self.assertTrue(info["installed"])
            self.assertEqual(dest, fake_root / ".grok/skills/gaokao-platform")
            runner = dest / "scripts/run.py"
            result = subprocess.run(
                [sys.executable, str(runner), "subjects"],
                cwd=temp,
                capture_output=True,
                encoding="utf-8",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('"math"', result.stdout)


class XAIProviderTests(TestCase):
    def test_endpoint_resolution_and_https_requirement(self):
        provider = XAIProvider()
        self.assertEqual(provider.model, "grok-4.7")
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(provider.endpoint_url(), "https://api.x.ai/v1/responses")
        with patch.dict(os.environ, {"XAI_BASE_URL": "https://us.api.x.ai/v1/"}, clear=True):
            self.assertEqual(provider.endpoint_url(), "https://us.api.x.ai/v1/responses")
        bad = XAIProvider(base_url="http://insecure.example/v1")
        with self.assertRaises(ProviderError):
            bad.endpoint_url()

    def test_select_provider_routes_grok_models_to_xai(self):
        with patch.dict(os.environ, {"XAI_API_KEY": "synthetic"}, clear=True):
            chosen = select_provider("ai", model="grok-4.7")
            self.assertIsInstance(chosen, XAIProvider)
            self.assertEqual(chosen.name, "xai_responses")
            explicit = select_provider("ai", provider="xai")
            self.assertIsInstance(explicit, XAIProvider)
            self.assertEqual(explicit.model, "grok-4.7")

    def test_xai_provider_propose_uses_xai_endpoint_and_records_provenance(self):
        document = read_json(ROOT / "tests/fixtures/phase3/proposals/acceptance5.json")
        captured = {}

        def fake_transport(request, timeout=None):
            captured["url"] = request.full_url
            captured["auth"] = request.get_header("Authorization")
            captured["body"] = json.loads(request.data.decode("utf-8"))
            envelope = {
                "id": "resp_xai_unit_1",
                "status": "completed",
                "output": [
                    {
                        "content": [
                            {"type": "output_text", "text": json.dumps(document)}
                        ]
                    }
                ],
                "usage": {"input_tokens": 120, "output_tokens": 340},
            }
            return _BytesResponse(json.dumps(envelope).encode("utf-8"))

        provider = XAIProvider("grok-4.7", max_calls=1, transport=fake_transport)
        with patch.dict(os.environ, {"XAI_API_KEY": "synthetic-xai-token"}, clear=True):
            result = provider.propose({"subject": "math"}, "JSON test")

        self.assertEqual(captured["url"], "https://api.x.ai/v1/responses")
        self.assertEqual(captured["auth"], "Bearer synthetic-xai-token")
        self.assertEqual(captured["body"]["model"], "grok-4.7")
        self.assertFalse(captured["body"]["store"])
        self.assertEqual(captured["body"]["text"]["format"]["type"], "json_object")
        self.assertEqual(result["provenance"]["provider"], "xai_responses")
        self.assertEqual(result["provenance"]["model"], "grok-4.7")
        self.assertEqual(result["provenance"]["response_id"], "resp_xai_unit_1")

    def test_xai_provider_timeout_never_leaks_secret(self):
        secret = "unit-test-xai-secret-do-not-log"

        def fail(*args, **kwargs):
            raise TimeoutError(secret)

        provider = XAIProvider("grok-4.7", max_calls=1, transport=fail)
        with patch.dict(os.environ, {"XAI_API_KEY": secret}, clear=True):
            with self.assertRaises(ProviderError) as ctx:
                provider.propose({}, "JSON test")
        self.assertNotIn(secret, str(ctx.exception))


class ExternalReviewAPITests(TestCase):
    def _export_english_blind(self, target):
        source = ROOT / "tests/fixtures/phase26/english/final"
        with contextlib.redirect_stdout(io.StringIO()):
            rc = main(["export-external-review", str(source), str(target)])
        self.assertEqual(rc, 0)
        return target

    def test_cli_dry_run_verifies_packet_without_api_key(self):
        with TemporaryDirectory() as temp:
            blind = self._export_english_blind(Path(temp) / "blind")
            reply_out = Path(temp) / "grok-reply.json"
            buf = io.StringIO()
            with patch.dict(os.environ, {}, clear=True), contextlib.redirect_stdout(buf):
                rc = main(
                    [
                        "run-external-review",
                        str(blind),
                        str(reply_out),
                        "--provider",
                        "xai",
                        "--dry-run",
                    ]
                )
            self.assertEqual(rc, 0)
            info = json.loads(buf.getvalue())
            self.assertEqual(info["state"], "dry_run")
            self.assertEqual(info["provider"], "xai")
            self.assertEqual(info["model"], "grok-4.7")
            self.assertEqual(info["endpoint"], "https://api.x.ai/v1/responses")
            self.assertFalse(info["api_key_configured"])
            self.assertIn("student.md", info["included_files"])
            self.assertIn("listening.md", info["included_files"])
            self.assertFalse(reply_out.exists())

    def test_rejects_solution_leak_and_pdf_tampering(self):
        with TemporaryDirectory() as temp:
            blind = self._export_english_blind(Path(temp) / "blind")
            (blind / "solutions.pdf").write_bytes(b"%PDF-leak")
            with self.assertRaisesRegex(ValueError, "禁止出现的答案文件"):
                external_review_api.load_blind_packet(blind)
            (blind / "solutions.pdf").unlink()
            (blind / "student.pdf").write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError, "校验值不一致"):
                external_review_api.load_blind_packet(blind)

    def test_mocked_xai_blind_review_writes_and_auto_imports(self):
        with TemporaryDirectory() as temp:
            blind = self._export_english_blind(Path(temp) / "blind")
            template = read_json(blind / "findings-template.json")
            paper_dir = Path(temp) / "paper"
            paper_dir.mkdir()

            state = {
                "protocol": review_board.VERSION,
                "subject": "english",
                "ids": ["a", "b"],
                "version": template["paper_version"],
                "pdf_sha256": template["pdf_sha256"],
                "pages": 1,
                "item_versions": {"1": "first", "2": "second"},
                "rules": exam_qa.policies(ROOT, "english"),
                "preflight": {"passed": True, "issues": [], "coverage": {}},
                "choice_keys": {"1": "A"},
            }
            items = [
                {
                    "number": n,
                    "answer": "A",
                    "reasoning": "Test solution",
                    "comparison": "Test position",
                    "steps": ["read and infer"],
                    "concepts": ["cohesion"],
                }
                for n in (1, 2)
            ]
            reports = [
                {
                    "identity": "fixture-" + role,
                    "role": role,
                    "pdf_sha256": state["pdf_sha256"],
                    "items": deepcopy(items),
                    "findings": [],
                    "pages": [{"number": 1, "note": "fixture page"}],
                }
                for role in review_board.ROLES
            ]

            mocked_reply = {
                **template,
                "model_family": "",
                "model": "",
                "findings": [
                    {
                        "number": 1,
                        "rule": "english.distractor",
                        "severity": "major",
                        "evidence": "Option B repeats the stem verbatim.",
                        "revision": "Replace option B with a plausible distractor.",
                    }
                ],
            }
            captured = {}

            def fake_transport(request, timeout=None):
                captured["url"] = request.full_url
                captured["body"] = json.loads(request.data.decode("utf-8"))
                envelope = {
                    "id": "resp_xai_review_1",
                    "status": "completed",
                    "output_text": json.dumps(mocked_reply, ensure_ascii=False),
                    "usage": {"input_tokens": 500, "output_tokens": 180},
                }
                return _BytesResponse(json.dumps(envelope).encode("utf-8"))

            reply_out = Path(temp) / "grok-findings.json"
            with (
                patch("core.review_board.evidence", return_value=state),
                patch.dict(os.environ, {"XAI_API_KEY": "synthetic-xai-token"}, clear=True),
            ):
                review_board.record(ROOT, paper_dir, reports)
                result = external_review_api.run_review(
                    ROOT,
                    blind,
                    reply_out,
                    provider="xai",
                    model="grok-4.7",
                    import_to=paper_dir,
                    transport=fake_transport,
                )

            self.assertEqual(captured["url"], "https://api.x.ai/v1/responses")
            self.assertEqual(captured["body"]["model"], "grok-4.7")
            self.assertEqual(result["state"], "external_review_completed")
            self.assertEqual(result["model_family"], "xai")
            self.assertEqual(result["model"], "grok-4.7")
            self.assertEqual(result["findings_count"], 1)
            self.assertEqual(result["import"]["state"], "external_review_recorded")
            self.assertEqual(
                result["import"]["decision"]["review_state"], "EXTERNAL_REVIEW_RETURNED"
            )
            self.assertEqual(result["import"]["decision"]["rewrite"], [1])
            self.assertEqual(result["import"]["decision"]["locked"], [2])
            saved = read_json(reply_out)
            self.assertEqual(saved["model_family"], "xai")
            self.assertEqual(saved["model"], "grok-4.7")

    def test_missing_key_and_secret_redaction_on_transport_error(self):
        with TemporaryDirectory() as temp:
            blind = self._export_english_blind(Path(temp) / "blind")
            out = Path(temp) / "reply.json"
            with patch.dict(os.environ, {}, clear=True):
                with self.assertRaisesRegex(ProviderError, "XAI_API_KEY"):
                    external_review_api.run_review(ROOT, blind, out, provider="xai")

            secret = "unit-test-review-secret-do-not-log"

            def fail(*args, **kwargs):
                raise TimeoutError(secret)

            with patch.dict(os.environ, {"XAI_API_KEY": secret}, clear=True):
                with self.assertRaises(ProviderError) as ctx:
                    external_review_api.run_review(
                        ROOT, blind, out, provider="xai", transport=fail
                    )
            self.assertNotIn(secret, str(ctx.exception))

    def test_rejects_mismatched_hash_or_unknown_rule_from_api(self):
        with TemporaryDirectory() as temp:
            blind = self._export_english_blind(Path(temp) / "blind")
            template = read_json(blind / "findings-template.json")
            out = Path(temp) / "bad-reply.json"

            bad_hash_reply = {**template, "pdf_sha256": "0" * 64, "model_family": "xai", "model": "grok-4.7"}
            bad_rule_reply = {
                **template,
                "model_family": "xai",
                "model": "grok-4.7",
                "findings": [
                    {
                        "number": 1,
                        "rule": "nonexistent.rule.id",
                        "severity": "major",
                        "evidence": "synthetic",
                        "revision": "synthetic",
                    }
                ],
            }

            def make_transport(body):
                def _send(*args, **kwargs):
                    env = {"id": "resp_bad", "status": "completed", "output_text": json.dumps(body)}
                    return _BytesResponse(json.dumps(env).encode("utf-8"))
                return _send

            with patch.dict(os.environ, {"XAI_API_KEY": "synthetic"}, clear=True):
                with self.assertRaisesRegex(ValueError, "校验值不符"):
                    external_review_api.run_review(
                        ROOT, blind, out, provider="xai", transport=make_transport(bad_hash_reply)
                    )
                with self.assertRaisesRegex(ValueError, "规则或严重度无效"):
                    external_review_api.run_review(
                        ROOT, blind, out, provider="xai", transport=make_transport(bad_rule_reply)
                    )
            self.assertFalse(out.exists())


if __name__ == "__main__":
    import unittest

    unittest.main()
