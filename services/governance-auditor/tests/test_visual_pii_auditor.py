"""Tests for VisualPIIAuditor and Statistical Disclosure Control checks."""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

import pytest

SERVICE_DIR = Path(__file__).resolve().parent.parent
if str(SERVICE_DIR) not in sys.path:
    sys.path.insert(0, str(SERVICE_DIR))

from sdc_check import check_disclosure_risk
from visual_pii_auditor import AuditResult, VisualPIIAuditor, VLMProvider


@pytest.fixture
def auditor() -> VisualPIIAuditor:
    """Create auditor in mock mode (no API key)."""
    return VisualPIIAuditor(api_key="mock_key")


class TestVisualPIIAuditor:
    def test_audit_returns_result(self, auditor: VisualPIIAuditor) -> None:
        result = auditor.audit_document("fake_image.png")
        assert isinstance(result, AuditResult)

    def test_mock_result_is_unsafe(self, auditor: VisualPIIAuditor) -> None:
        result = auditor.audit_document("fake_image.png")
        assert result.is_safe is False
        assert result.risk_score > 0.5

    def test_detected_pii_not_empty(self, auditor: VisualPIIAuditor) -> None:
        result = auditor.audit_document("fake_image.png")
        assert len(result.detected_pii) > 0

    def test_reasoning_populated(self, auditor: VisualPIIAuditor) -> None:
        result = auditor.audit_document("fake_image.png")
        assert len(result.reasoning) > 0

    def test_encode_image_mock_fallback(self, auditor: VisualPIIAuditor) -> None:
        encoded = auditor._encode_image("test.png")
        assert isinstance(encoded, str)
        assert len(encoded) > 0

    def test_encode_image_reads_real_file(self, auditor: VisualPIIAuditor, tmp_path: Path) -> None:
        sample = tmp_path / "sample.png"
        payload = b"\x89PNG\r\n\x1a\nfake-bytes"
        sample.write_bytes(payload)
        encoded = auditor._encode_image(str(sample))
        assert base64.b64decode(encoded) == payload

    def test_audit_prompt_content(self, auditor: VisualPIIAuditor) -> None:
        prompt = auditor._get_audit_prompt()
        assert "PII" in prompt
        assert "NHS" in prompt
        assert "redaction" in prompt.lower()

    def test_audit_document_does_not_log_sensitive_filename(
        self, auditor: VisualPIIAuditor, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level("INFO")
        auditor.audit_document("/secure/exports/patient_001_john_smith.png")
        assert "patient_001_john_smith" not in caplog.text
        assert "/secure/exports" not in caplog.text


class TestVLMProvider:
    def test_openai_provider(self) -> None:
        assert VLMProvider.OPENAI_GPT4V.value == "gpt-4-vision-preview"

    def test_llava_provider(self) -> None:
        assert VLMProvider.LLAVA_NEXT.value == "llava-v1.6-34b"
        assert VLMProvider.LLAVA_1_5.value == "llava-v1.5-7b"

    def test_env_vlm_model_respected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("VLM_MODEL", "llava-v1.5-7b")
        env_auditor = VisualPIIAuditor(api_key="mock")
        assert env_auditor.model == VLMProvider.LLAVA_1_5
        assert env_auditor.model_name == "llava-v1.5-7b"


class TestResponseParsing:
    def test_parse_valid_response(self) -> None:
        auditor = VisualPIIAuditor(api_key="mock")
        response = {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "is_safe": True,
                                "risk_score": 0.1,
                                "detected_pii": [],
                                "reasoning": "Document is clean.",
                            }
                        )
                    }
                }
            ]
        }
        result = auditor._parse_vlm_response(response)
        assert result.is_safe is True
        assert result.risk_score == 0.1
        assert result.detected_pii == []

    def test_parse_malformed_response(self) -> None:
        auditor = VisualPIIAuditor(api_key="mock")
        result = auditor._parse_vlm_response({"bad": "data"})
        assert isinstance(result, AuditResult)
        assert result.is_safe is False
        assert result.risk_score == 1.0

    @pytest.mark.parametrize(
        "payload",
        [
            {"is_safe": "false", "risk_score": 0.1, "detected_pii": [], "reasoning": "String bool"},
            {"is_safe": "true", "risk_score": 0.1, "detected_pii": [], "reasoning": "String true"},
            {"is_safe": True, "risk_score": True, "detected_pii": [], "reasoning": "Bool risk"},
            {"is_safe": True, "risk_score": 1.5, "detected_pii": [], "reasoning": "Out of range"},
            {"is_safe": True, "risk_score": 0.1, "detected_pii": [123], "reasoning": "Bad list type"},
        ],
    )
    def test_parse_rejects_invalid_types_and_fails_closed(self, payload: dict[str, object]) -> None:
        auditor = VisualPIIAuditor(api_key="mock")
        response = {"choices": [{"message": {"content": json.dumps(payload)}}]}
        result = auditor._parse_vlm_response(response)
        assert result.is_safe is False
        assert result.risk_score == 1.0
        assert result.reasoning == "Parser Failure"

    def test_parse_forces_unsafe_when_pii_present_or_high_risk(self) -> None:
        auditor = VisualPIIAuditor(api_key="mock")
        with_pii = {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "is_safe": True,
                                "risk_score": 0.2,
                                "detected_pii": ["Patient Name: Sample"],
                                "reasoning": "Inconsistent model claim.",
                            }
                        )
                    }
                }
            ]
        }
        res_pii = auditor._parse_vlm_response(with_pii)
        assert res_pii.is_safe is False

        high_risk = {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "is_safe": True,
                                "risk_score": 0.85,
                                "detected_pii": [],
                                "reasoning": "High risk score.",
                            }
                        )
                    }
                }
            ]
        }
        res_risk = auditor._parse_vlm_response(high_risk)
        assert res_risk.is_safe is False


class TestStatisticalDisclosureControl:
    def test_safe_table_passes(self) -> None:
        rows = [{"site": "SITE_A", "group": "A"} for _ in range(5)] + [
            {"site": "SITE_B", "group": "B"} for _ in range(5)
        ]
        result = check_disclosure_risk(rows, threshold=5)
        assert result.is_safe is True
        assert result.univariate_violations == []
        assert result.crosstab_violations == []

    def test_detects_crosstab_risk_even_when_univariate_passes(self) -> None:
        # Univariate: SITE_A=6, SITE_B=6; group A=6, group B=6 (all >= 5)
        # Cross-tab: SITE_A x B = 1 and SITE_B x A = 1 (< 5!)
        rows = (
            [{"site": "SITE_A", "group": "A"} for _ in range(5)]
            + [{"site": "SITE_B", "group": "B"} for _ in range(5)]
            + [{"site": "SITE_A", "group": "B"}, {"site": "SITE_B", "group": "A"}]
        )
        result = check_disclosure_risk(rows, threshold=5)
        assert result.is_safe is False
        assert result.univariate_violations == []
        assert len(result.crosstab_violations) == 1
        assert result.crosstab_violations[0].columns == ["site", "group"]
        assert result.crosstab_violations[0].min_cell_count == 1
