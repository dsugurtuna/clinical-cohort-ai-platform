"""Tests for VTEExtractor and synthetic benchmark evaluation."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

SERVICE_DIR = Path(__file__).resolve().parent.parent
if str(SERVICE_DIR) not in sys.path:
    sys.path.insert(0, str(SERVICE_DIR))

try:
    import spacy
except ImportError:  # pragma: no cover - lightweight env without spaCy
    spacy = None

from eval_vte import SYNTHETIC_BENCHMARK, evaluate_benchmark
from vte_extractor import VTEExtractor, load_pipeline


@pytest.fixture(scope="module")
def extractor() -> VTEExtractor:
    if spacy is not None:
        return VTEExtractor(nlp=spacy.blank("en"))
    return VTEExtractor(model_name="builtin:regex")


class TestVTEExtractor:
    def test_positive_detection(self, extractor: VTEExtractor) -> None:
        results = extractor.process_batch(["Patient has a massive pulmonary embolism in the left lung."])
        assert len(results) == 1
        assert results[0]["status"] == "POSITIVE_VTE"

    def test_negated_finding(self, extractor: VTEExtractor) -> None:
        results = extractor.process_batch(["No evidence of PE or DVT."])
        assert len(results) == 1
        assert results[0]["status"] == "NEGATIVE_VTE"

    def test_no_mention(self, extractor: VTEExtractor) -> None:
        results = extractor.process_batch(["Patient presents with mild headache and fatigue."])
        assert results[0]["status"] == "NO_MENTION"
        assert results[0]["evidence"] is None

    def test_batch_processing(self, extractor: VTEExtractor) -> None:
        reports = [
            "Suspicion of deep vein thrombosis in the right leg.",
            "Lung fields are clear, no thrombus detected.",
            "Normal chest X-ray, no abnormalities.",
        ]
        results = extractor.process_batch(reports)
        assert [r["status"] for r in results] == ["POSITIVE_VTE", "NEGATIVE_VTE", "NO_MENTION"]

    def test_confidence_on_positive(self, extractor: VTEExtractor) -> None:
        results = extractor.process_batch(["CT scan reveals filling defect in the pulmonary artery."])
        assert results[0]["status"] == "POSITIVE_VTE"
        assert results[0]["confidence"] > 0

    def test_evidence_populated(self, extractor: VTEExtractor) -> None:
        results = extractor.process_batch(["Confirmed pulmonary embolism on CT angiography."])
        assert results[0]["status"] == "POSITIVE_VTE"
        assert results[0]["evidence"] == "pulmonary embolism"


class TestProcessClinicalText:
    """The single-note method used by the /extract/vte endpoint."""

    def test_positive_note(self, extractor: VTEExtractor) -> None:
        result = extractor.process_clinical_text("Patient has PE")
        assert result == {
            "status": "POSITIVE_VTE",
            "has_vte": True,
            "confidence_score": 0.95,
            "extracted_terms": ["PE"],
        }

    def test_negated_note(self, extractor: VTEExtractor) -> None:
        result = extractor.process_clinical_text("CT ruled out pulmonary embolism.")
        assert result["status"] == "NEGATIVE_VTE"
        assert result["has_vte"] is False
        assert result["confidence_score"] == 0.0
        assert result["extracted_terms"] == []

    def test_no_mention_note(self, extractor: VTEExtractor) -> None:
        result = extractor.process_clinical_text("Routine follow-up, no concerns.")
        assert result["status"] == "NO_MENTION"
        assert result["has_vte"] is False

    def test_repeated_term_reported_once(self, extractor: VTEExtractor) -> None:
        result = extractor.process_clinical_text("DVT in the left leg. DVT also in the right leg.")
        assert result["extracted_terms"] == ["DVT"]

    def test_case_insensitive_evidence_deduplicated(self, extractor: VTEExtractor) -> None:
        result = extractor.process_clinical_text("Patient has PE on CT. Repeat note confirms pe.")
        assert result["status"] == "POSITIVE_VTE"
        assert result["extracted_terms"] == ["PE"]


class TestNegation:
    def test_ruled_out(self, extractor: VTEExtractor) -> None:
        doc = extractor.nlp("CT ruled out pulmonary embolism.")
        matches = extractor.matcher(doc)
        assert matches
        for _, start, end in matches:
            span = doc[start:end]
            assert extractor._is_negated(span, doc)

    def test_no_negation_present(self, extractor: VTEExtractor) -> None:
        doc = extractor.nlp("Large pulmonary embolism found.")
        matches = extractor.matcher(doc)
        assert matches
        for _, start, end in matches:
            span = doc[start:end]
            assert not extractor._is_negated(span, doc)

    @pytest.mark.parametrize(
        "text",
        [
            "Known pulmonary embolism, on anticoagulation.",  # "known" contains "no"
            "Diagnosis: DVT of the left leg.",  # "diagnosis" contains "no"
            "Normal liver. Acute DVT in the right calf.",  # "normal" contains "no"
            "Nodular thickening with thrombus in the IVC.",  # "nodular" contains "no"
        ],
    )
    def test_cue_inside_another_word_does_not_negate(self, extractor: VTEExtractor, text: str) -> None:
        assert extractor.process_clinical_text(text)["status"] == "POSITIVE_VTE"

    @pytest.mark.parametrize(
        "text",
        [
            "No evidence of DVT.",
            "Findings are not consistent with pulmonary embolism.",
            "Scan is negative for PE.",
            "Ruled  out PE on repeat CT.",
            "Ruled\nout PE after clinical review.",
            "No\nevidence\nof\nDVT.",
        ],
    )
    def test_whole_word_and_wrapped_cues_negate(self, extractor: VTEExtractor, text: str) -> None:
        assert extractor.process_clinical_text(text)["status"] == "NEGATIVE_VTE"

    @pytest.mark.parametrize(
        "text",
        [
            "Patient has no fever. Acute PE.",
            "No cough today; Acute DVT found.",
            "No chest pain!\nAcute pulmonary embolism.",
            "No pleural effusion.\n\nSubsegmental thrombus noted.",
        ],
    )
    def test_negation_does_not_cross_sentence_boundaries(self, extractor: VTEExtractor, text: str) -> None:
        result = extractor.process_clinical_text(text)
        assert result["status"] == "POSITIVE_VTE"
        assert result["has_vte"] is True


class TestMatcherSetup:
    def test_terms_loaded(self, extractor: VTEExtractor) -> None:
        assert len(extractor.terms) == 9
        assert "pulmonary embolism" in extractor.terms
        assert "dvt" in extractor.terms


class TestPipelineLoading:
    def test_falls_back_when_model_missing(self) -> None:
        nlp, name = load_pipeline("model_that_is_not_installed")
        assert name in ("en_core_web_sm", "blank:en", "builtin:regex")
        assert nlp.meta["lang"] == "en"

    def test_builtin_regex_fallback_matches_consistently(self) -> None:
        fallback = VTEExtractor(model_name="builtin:regex")
        assert fallback.process_clinical_text("No fever. Acute PE.")["status"] == "POSITIVE_VTE"
        assert fallback.process_clinical_text("Ruled\nout PE.")["status"] == "NEGATIVE_VTE"


class TestSyntheticBenchmark:
    def test_eval_vte_benchmark_runs(self, extractor: VTEExtractor) -> None:
        report = evaluate_benchmark(extractor)
        assert report["total"] == len(SYNTHETIC_BENCHMARK)
        assert report["total"] == 50
        assert report["precision"] >= 0.90
        assert report["recall"] == 1.0
        assert report["f1"] >= 0.94
