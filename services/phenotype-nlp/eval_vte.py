"""Synthetic benchmark evaluation for VTEExtractor.

Runs VTEExtractor over a curated set of 50 synthetic clinical notes with binary
document-level VTE labels (has_vte: True/False) and reports precision, recall,
F1, and error cases. Uses synthetic text only; never processes real records.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from typing import Any

from vte_extractor import VTEExtractor


@dataclass(frozen=True)
class SyntheticSample:
    note_id: str
    text: str
    expected_has_vte: bool
    category: str


SYNTHETIC_BENCHMARK: list[SyntheticSample] = [
    # --- True Positives (25) ---
    SyntheticSample("SYN-001", "CTPA confirms acute pulmonary embolism in the right main artery.", True, "positive_pe"),
    SyntheticSample("SYN-002", "Patient developed PE post-operatively requiring anticoagulation.", True, "positive_pe"),
    SyntheticSample(
        "SYN-003", "Duplex ultrasound positive for proximal DVT in left femoral vein.", True, "positive_dvt"
    ),
    SyntheticSample("SYN-004", "Deep vein thrombosis diagnosed in right lower extremity.", True, "positive_dvt"),
    SyntheticSample(
        "SYN-005", "Imaging demonstrates occlusive thrombus within the popliteal vein.", True, "positive_thrombus"
    ),
    SyntheticSample("SYN-006", "Large clot identified in segmental pulmonary branch.", True, "positive_clot"),
    SyntheticSample("SYN-007", "Saddle embolus seen at pulmonary bifurcation.", True, "positive_embolus"),
    SyntheticSample(
        "SYN-008", "Venous thrombosis confirmed on venous Doppler study.", True, "positive_venous_thrombosis"
    ),
    SyntheticSample(
        "SYN-009", "Intraluminal filling defect noted in left lower lobe artery.", True, "positive_filling_defect"
    ),
    SyntheticSample("SYN-010", "No fever. Acute PE confirmed on CT.", True, "cross_sentence_positive"),
    SyntheticSample("SYN-011", "Patient had no cough; urgent scan revealed DVT.", True, "clause_boundary_positive"),
    SyntheticSample(
        "SYN-012", "No pleural effusion.\n\nSubsegmental pulmonary embolism present.", True, "paragraph_break_positive"
    ),
    SyntheticSample("SYN-013", "Known pulmonary embolism, continuing therapeutic LMWH.", True, "substring_known"),
    SyntheticSample("SYN-014", "Diagnosis: DVT of the left calf.", True, "substring_diagnosis"),
    SyntheticSample("SYN-015", "Normal renal function. Acute DVT in right leg.", True, "substring_normal"),
    SyntheticSample("SYN-016", "Nodular lung opacity with incidental thrombus in IVC.", True, "substring_nodular"),
    SyntheticSample("SYN-017", "PE noted on morning scan; pe also referenced in addendum.", True, "case_dedup"),
    SyntheticSample(
        "SYN-018", "Bilateral deep vein thrombosis with no pericardial effusion.", True, "post_positive_negated_other"
    ),
    SyntheticSample("SYN-019", "CT shows acute pulmonary embolism. No DVT.", True, "mixed_sentence_positive"),
    SyntheticSample(
        "SYN-020", "Suspicion of pulmonary embolism, urgent heparin started, CT positive for PE.", True, "positive_pe"
    ),
    SyntheticSample("SYN-021", "Recurrent DVT on repeat duplex ultrasound.", True, "positive_dvt"),
    SyntheticSample(
        "SYN-022", "Extensive venous thrombosis extending to common iliac vein.", True, "positive_venous_thrombosis"
    ),
    SyntheticSample(
        "SYN-023", "Segmental filling defect consistent with acute embolus.", True, "positive_filling_defect"
    ),
    SyntheticSample("SYN-024", "Not febrile. CTPA shows clot in right upper lobe.", True, "cross_sentence_positive"),
    SyntheticSample("SYN-025", "Right atrial thrombus extending toward pulmonary trunk.", True, "positive_thrombus"),
    # --- True Negatives: Negated Mentions & No Mentions (25) ---
    SyntheticSample("SYN-026", "No evidence of PE or DVT on CT pulmonary angiogram.", False, "negated_no_evidence"),
    SyntheticSample("SYN-027", "CTPA ruled out pulmonary embolism.", False, "negated_ruled_out"),
    SyntheticSample("SYN-028", "Ruled\nout PE after D-dimer and imaging.", False, "negated_newline_wrap"),
    SyntheticSample("SYN-029", "Ruled  out DVT on serial compression ultrasound.", False, "negated_multispace"),
    SyntheticSample("SYN-030", "Scan is negative for PE.", False, "negated_negative_for"),
    SyntheticSample("SYN-031", "Pulmonary vasculature free of thrombus.", False, "negated_free_of"),
    SyntheticSample("SYN-032", "Absence of deep vein thrombosis on bilateral scan.", False, "negated_absence_of"),
    SyntheticSample("SYN-033", "Findings are not consistent with pulmonary embolism.", False, "negated_not"),
    SyntheticSample(
        "SYN-034", "Unlikely PE given clear chest imaging and low pretest score.", False, "negated_unlikely"
    ),
    SyntheticSample("SYN-035", "Doubtful DVT based on normal Doppler compression.", False, "negated_doubtful"),
    SyntheticSample(
        "SYN-036", "No\nevidence\nof\nfilling defect in main pulmonary arteries.", False, "negated_wrapped_phrase"
    ),
    SyntheticSample("SYN-037", "No acute thrombus or embolus demonstrated.", False, "negated_coordinated"),
    SyntheticSample("SYN-038", "No clot seen in femoral or popliteal veins.", False, "negated_no"),
    SyntheticSample("SYN-039", "Negative for venous thrombosis on today's study.", False, "negated_negative_for"),
    SyntheticSample("SYN-040", "Routine outpatient follow-up; stable vital signs.", False, "no_mention"),
    SyntheticSample("SYN-041", "Mild headache and fatigue, no respiratory distress.", False, "no_mention"),
    SyntheticSample("SYN-042", "Normal chest radiograph, clear lung fields.", False, "no_mention"),
    SyntheticSample("SYN-043", "Community-acquired pneumonia treated with oral antibiotics.", False, "no_mention"),
    SyntheticSample("SYN-044", "Chronic knee osteoarthritis, referred to physiotherapy.", False, "no_mention"),
    SyntheticSample("SYN-045", "Type 2 diabetes review, HbA1c improved.", False, "no_mention"),
    SyntheticSample("SYN-046", "Acute bronchitis without hypoxia.", False, "no_mention"),
    SyntheticSample("SYN-047", "ECG shows normal sinus rhythm without ischaemic change.", False, "no_mention"),
    SyntheticSample("SYN-048", "Abdominal ultrasound unremarkable, no gallstones.", False, "no_mention"),
    # Known documented rule limitations (post-term cue and hedge phrase)
    SyntheticSample("SYN-049", "Chest pain improving; PE unlikely on repeat review.", False, "known_limit_post_term"),
    SyntheticSample("SYN-050", "Cannot exclude DVT clinically without repeat scan.", False, "known_limit_hedge"),
]


def evaluate_benchmark(extractor: VTEExtractor | None = None) -> dict[str, Any]:
    """Run VTEExtractor over SYNTHETIC_BENCHMARK and compute classification metrics."""
    runner = extractor or VTEExtractor(model_name="builtin:regex")
    predictions = runner.process_batch([sample.text for sample in SYNTHETIC_BENCHMARK])

    tp = fp = fn = tn = 0
    errors: list[dict[str, Any]] = []

    for sample, pred in zip(SYNTHETIC_BENCHMARK, predictions):
        predicted_positive = pred["status"] == "POSITIVE_VTE"
        if predicted_positive and sample.expected_has_vte:
            tp += 1
        elif predicted_positive and not sample.expected_has_vte:
            fp += 1
            errors.append(
                {
                    "note_id": sample.note_id,
                    "type": "false_positive",
                    "category": sample.category,
                    "predicted_terms": pred["terms"],
                }
            )
        elif not predicted_positive and sample.expected_has_vte:
            fn += 1
            errors.append(
                {
                    "note_id": sample.note_id,
                    "type": "false_negative",
                    "category": sample.category,
                    "predicted_status": pred["status"],
                }
            )
        else:
            tn += 1

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    accuracy = (tp + tn) / len(SYNTHETIC_BENCHMARK)

    return {
        "dataset": "synthetic_benchmark_v1",
        "pipeline": runner.model_name,
        "total": len(SYNTHETIC_BENCHMARK),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "accuracy": round(accuracy, 4),
        "errors": errors,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate VTEExtractor on synthetic benchmark notes.")
    parser.add_argument("--model", default="en_core_web_sm", help="spaCy model name or builtin:regex")
    args = parser.parse_args()

    extractor = VTEExtractor(model_name=args.model)
    report = evaluate_benchmark(extractor)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
