from __future__ import annotations

import base64
import json
import logging
import math
import os
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

MAX_IMAGE_BYTES = 10 * 1024 * 1024
HIGH_RISK_THRESHOLD = 0.5


# Model identifiers the auditor is designed for. None are called while MOCKED is True.
class VLMProvider(Enum):
    OPENAI_GPT4V = "gpt-4-vision-preview"
    LLAVA_1_5 = "llava-v1.5-7b"
    LLAVA_NEXT = "llava-v1.6-34b"


def resolve_vlm_model(model: VLMProvider | str | None) -> tuple[VLMProvider, str]:
    """Resolve a VLMProvider enum or env-var model string into a provider and display name."""
    if model is None or (isinstance(model, str) and not model.strip()):
        return VLMProvider.OPENAI_GPT4V, VLMProvider.OPENAI_GPT4V.value
    if isinstance(model, VLMProvider):
        return model, model.value
    cleaned = model.strip()
    for provider in VLMProvider:
        if provider.value == cleaned:
            return provider, provider.value
    return VLMProvider.LLAVA_NEXT, cleaned


@dataclass
class AuditResult:
    is_safe: bool
    risk_score: float
    detected_pii: list[str]
    reasoning: str

    def __post_init__(self) -> None:
        if type(self.is_safe) is not bool:
            raise TypeError("is_safe must be a strict boolean")
        if type(self.risk_score) not in (int, float) or not math.isfinite(float(self.risk_score)):
            raise TypeError("risk_score must be a finite number")
        self.risk_score = float(self.risk_score)
        if not 0.0 <= self.risk_score <= 1.0:
            raise ValueError("risk_score must be between 0.0 and 1.0")
        if not isinstance(self.detected_pii, list) or not all(isinstance(item, str) for item in self.detected_pii):
            raise TypeError("detected_pii must be a list of strings")
        if not isinstance(self.reasoning, str) or not self.reasoning.strip():
            raise ValueError("reasoning must be a non-empty string")

        # Fail-closed safety invariant: any detected issue or high risk score forces is_safe=False.
        if self.detected_pii or self.risk_score >= HIGH_RISK_THRESHOLD:
            self.is_safe = False


class VisualPIIAuditor:
    """Visual PII auditor: design for checking redacted documents before airlock release.

    Reference implementation: the model call is mocked. ``_call_vlm_api`` returns
    the same canned response for every input. The prompt, file encoding when present,
    strict response validation, and fail-closed parser handling are real.
    """

    # There is no real VLM client yet, with or without an API key.
    MOCKED = True

    def __init__(
        self,
        model: VLMProvider | str | None = None,
        api_key: str | None = None,
    ):
        provider, model_name = resolve_vlm_model(model if model is not None else os.getenv("VLM_MODEL"))
        self.model = provider
        self.model_name = model_name
        self.api_key = api_key or os.getenv("VLM_API_KEY")
        self.logger = logging.getLogger("VisualGovernance")
        self.logger.setLevel(logging.INFO)

        self.logger.warning(
            "VLM calls are mocked (%s): every document gets the same canned response.",
            self.model_name,
        )

    def audit_document(self, image_path: str) -> AuditResult:
        """Audit a single document page for visible PII without logging sensitive paths."""
        suffix = Path(image_path).suffix[:12] or "no-ext"
        self.logger.info("Starting visual audit for uploaded artifact (%s)", suffix)

        encoded_image = self._encode_image(image_path)
        prompt = self._get_audit_prompt()
        response = self._call_vlm_api(encoded_image, prompt)
        return self._parse_vlm_response(response)

    def _encode_image(self, image_path: str) -> str:
        """Base64-encode a local artifact up to MAX_IMAGE_BYTES; fall back only in mock mode."""
        path = Path(image_path)
        if path.is_file():
            raw = path.read_bytes()
            if len(raw) > MAX_IMAGE_BYTES:
                raise ValueError(f"Artifact exceeds maximum size of {MAX_IMAGE_BYTES} bytes")
            return base64.b64encode(raw).decode("ascii")
        if self.MOCKED:
            return "mock_base64_encoded_placeholder"
        raise FileNotFoundError(f"Document file not found for extension {path.suffix or 'none'}")

    def _get_audit_prompt(self) -> str:
        return """
        You are a strict Privacy Compliance Officer.
        Analyze this document image for any visible Personally Identifiable Information (PII).

        Look specifically for:
        1. Patient Names (e.g., "John Doe")
        2. Dates of Birth (DOB)
        3. NHS Numbers or Hospital IDs
        4. Unredacted faces in medical photos
        5. Text visible *under* a black redaction box (failed redaction)

        Return a JSON object with:
        - "is_safe": boolean
        - "risk_score": 0.0 to 1.0
        - "detected_pii": list of strings
        - "reasoning": brief explanation
        """

    def _call_vlm_api(self, image_data: str, prompt: str) -> dict[str, Any]:
        """Simulate the API call to a vision-language model."""
        _ = (image_data, prompt)
        self.logger.info("Simulating VLM request via %s (mocked=%s)", self.model_name, self.MOCKED)

        return {
            "choices": [
                {
                    "message": {
                        "content": """
                    {
                        "is_safe": false,
                        "risk_score": 0.95,
                        "detected_pii": ["Patient Name: Sarah Jones", "DOB: 12/05/1980"],
                        "reasoning": "Found unredacted patient name in the top-left header and DOB in the footer. Redaction box on the diagnosis section is transparent."
                    }
                    """
                    }
                }
            ]
        }

    def _parse_vlm_response(self, api_response: dict[str, Any]) -> AuditResult:
        """Parse and strictly validate VLM JSON, failing closed on any type or schema error."""
        try:
            content = api_response["choices"][0]["message"]["content"]
            if not isinstance(content, str):
                raise TypeError("VLM message content must be a JSON string")
            data = json.loads(content)
            if not isinstance(data, dict):
                raise TypeError("VLM JSON payload must be an object")

            return AuditResult(
                is_safe=data["is_safe"],
                risk_score=data["risk_score"],
                detected_pii=data["detected_pii"],
                reasoning=data["reasoning"],
            )
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            # Fail closed: a response we cannot strictly validate is treated as unsafe.
            self.logger.error("Failed to parse VLM response (%s)", type(exc).__name__)
            return AuditResult(False, 1.0, ["Error"], "Parser Failure")


if __name__ == "__main__":
    logging.basicConfig(format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")

    auditor = VisualPIIAuditor()
    result = auditor.audit_document("outputs/redacted_reports/sample_page1.png")

    print("\n--- AUDIT REPORT ---")
    print(f"Safe to Release: {result.is_safe}")
    print(f"Risk Score: {result.risk_score}")
    print(f"Findings: {result.detected_pii}")
    print(f"Analysis: {result.reasoning}")

    if not result.is_safe:
        print("\n[BLOCKING] File has been quarantined. Alerting Data Governance Team.")
