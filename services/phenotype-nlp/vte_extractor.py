from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any, ClassVar

try:
    import spacy
    from spacy.language import Language
    from spacy.matcher import PhraseMatcher
    from spacy.tokens import Doc, Span

    _SPACY_AVAILABLE = True
except ImportError:  # pragma: no cover - exercised in lightweight environments without spaCy
    spacy = None
    Language = Any
    PhraseMatcher = Any
    Doc = Any
    Span = Any
    _SPACY_AVAILABLE = False

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger("NLP_Pipeline")

# Placeholder score returned for a positive finding. It is a constant, not a
# calibrated probability: the extractor is rule-based rather than a trained classifier.
POSITIVE_CONFIDENCE = 0.95

# Lookback window size (in non-whitespace tokens within the current sentence/clause).
NEGATION_WINDOW_TOKENS = 6

# Sentence/clause boundary punctuation where negation lookback must stop.
_BOUNDARY_TOKENS = frozenset({".", "!", "?", ";"})

# Cue phrases that negate a VTE mention when they appear in the lookback window before it.
NEGATION_TRIGGERS = [
    "no",
    "not",
    "negative for",
    "free of",
    "ruled out",
    "absence of",
    "no evidence of",
    "unlikely",
    "doubtful",
]
_NEGATION_PATTERN = re.compile(
    r"\b(?:"
    + "|".join(r"\s+".join(re.escape(part) for part in trigger.split()) for trigger in NEGATION_TRIGGERS)
    + r")\b"
)

_TOKEN_RE = re.compile(r"\n{2,}|\w+|[^\w\s]")


@dataclass(frozen=True)
class _FallbackToken:
    text: str
    idx: int
    end_idx: int
    is_sent_start: bool = False


class _FallbackSpan:
    def __init__(self, doc: _FallbackDoc, start: int, end: int) -> None:
        self._doc = doc
        self.start = start
        self.end = end

    @property
    def text(self) -> str:
        tokens = self._doc._tokens[self.start : self.end]
        if not tokens:
            return ""
        return self._doc.text[tokens[0].idx : tokens[-1].end_idx]


class _FallbackDoc:
    def __init__(self, text: str) -> None:
        self.text = text
        self._tokens: list[_FallbackToken] = []
        sent_start = True
        for match in _TOKEN_RE.finditer(text):
            tok_text = match.group(0)
            self._tokens.append(
                _FallbackToken(
                    text=tok_text,
                    idx=match.start(),
                    end_idx=match.end(),
                    is_sent_start=sent_start and tok_text not in _BOUNDARY_TOKENS and "\n\n" not in tok_text,
                )
            )
            sent_start = tok_text in _BOUNDARY_TOKENS or "\n\n" in tok_text

    def __len__(self) -> int:
        return len(self._tokens)

    def __getitem__(self, item: int | slice) -> Any:
        if isinstance(item, slice):
            start = 0 if item.start is None else max(0, item.start)
            stop = len(self._tokens) if item.stop is None else min(len(self._tokens), item.stop)
            return _FallbackSpan(self, start, stop)
        return self._tokens[item]


class _FallbackPhraseMatcher:
    """Pure-Python case-insensitive token phrase matcher mirroring spaCy PhraseMatcher."""

    def __init__(self, _vocab: Any = None, attr: str = "LOWER") -> None:
        if attr.upper() != "LOWER":
            raise ValueError(f"Unsupported matcher attr: {attr}")
        self._patterns: list[tuple[int, tuple[str, ...]]] = []

    def add(self, name: str, docs: list[_FallbackDoc]) -> None:
        match_id = hash(name)
        for doc in docs:
            toks = tuple(t.text.lower() for t in doc._tokens if t.text.strip())
            if toks:
                self._patterns.append((match_id, toks))

    def __call__(self, doc: _FallbackDoc) -> list[tuple[int, int, int]]:
        lowered = [t.text.lower() for t in doc._tokens]
        matches: list[tuple[int, int, int]] = []
        n_tokens = len(lowered)
        for idx in range(n_tokens):
            for match_id, pattern in self._patterns:
                plen = len(pattern)
                if idx + plen <= n_tokens and tuple(lowered[idx : idx + plen]) == pattern:
                    matches.append((match_id, idx, idx + plen))
        return matches


class _FallbackNLP:
    """Lightweight regex-tokenized pipeline used when spaCy is unavailable."""

    vocab = None
    meta: ClassVar[dict[str, str]] = {"lang": "en", "name": "builtin_regex"}

    def __call__(self, text: str) -> _FallbackDoc:
        return _FallbackDoc(text)

    def make_doc(self, text: str) -> _FallbackDoc:
        return _FallbackDoc(text)

    def pipe(self, texts: Iterable[str], batch_size: int = 50) -> Iterator[_FallbackDoc]:
        _ = batch_size
        for text in texts:
            yield _FallbackDoc(text)


def load_pipeline(model_name: str) -> tuple[Any, str]:
    """Load a spaCy pipeline, falling back to smaller ones or a built-in tokenizer.

    Order when spaCy is installed: ``model_name`` (unless ``blank:en`` / ``builtin:regex``),
    then ``en_core_web_sm``, then ``spacy.blank("en")``. When spaCy is absent in lightweight
    environments, falls back to ``_FallbackNLP`` (``builtin:regex``).
    """
    if not _SPACY_AVAILABLE or model_name in {"builtin:regex", "fallback:regex"}:
        if not _SPACY_AVAILABLE:
            logger.warning("spaCy is not installed; using built-in regex tokenizer.")
        return _FallbackNLP(), "builtin:regex"

    if model_name == "blank:en":
        return spacy.blank("en"), "blank:en"

    for candidate in dict.fromkeys([model_name, "en_core_web_sm"]):
        try:
            return spacy.load(candidate), candidate
        except OSError:
            logger.warning("spaCy model %s is not installed; trying the next fallback.", candidate)
    logger.warning("No spaCy model installed; using a blank English tokenizer.")
    return spacy.blank("en"), "blank:en"


class VTEExtractor:
    """Rule-based extractor for venous thromboembolism (VTE) mentions in free-text reports.

    How it works:
    - A PhraseMatcher finds nine VTE terms (case-insensitive).
    - A mention is treated as negated if a cue such as "no" or "ruled out" appears,
      as a whole word, in up to six non-whitespace tokens before it within the same sentence.
    - Matched terms are deduplicated case-insensitively while preserving first-seen casing.
    - The result is a document-level flag with the matched terms as evidence.
    """

    def __init__(self, model_name: str = "en_core_web_sm", nlp: Any = None):
        if nlp is not None:
            self.nlp = nlp
            meta = getattr(nlp, "meta", {})
            self.model_name = f"{meta.get('lang', 'xx')}_{meta.get('name', 'custom')}"
        else:
            logger.info("Initialising NLP pipeline, requested model: %s", model_name)
            self.nlp, self.model_name = load_pipeline(model_name)
        logger.info("Using NLP pipeline: %s", self.model_name)
        self._setup_matcher()

    def _setup_matcher(self) -> None:
        """Configure the PhraseMatcher with the VTE term list."""
        if _SPACY_AVAILABLE and not isinstance(self.nlp, _FallbackNLP):
            self.matcher: Any = PhraseMatcher(self.nlp.vocab, attr="LOWER")
        else:
            self.matcher = _FallbackPhraseMatcher(getattr(self.nlp, "vocab", None), attr="LOWER")

        self.terms = [
            "pulmonary embolism",
            "pe",
            "dvt",
            "deep vein thrombosis",
            "thrombus",
            "clot",
            "embolus",
            "venous thrombosis",
            "filling defect",
        ]
        self.patterns = [self.nlp.make_doc(text) for text in self.terms]
        self.matcher.add("VTE_TERMS", self.patterns)
        logger.info("Loaded %d VTE terms.", len(self.terms))

    def process_batch(self, reports: list[str]) -> list[dict[str, Any]]:
        """Analyse several reports, streaming them through ``nlp.pipe``."""
        return [self._analyze_doc(doc) for doc in self.nlp.pipe(reports, batch_size=50)]

    def process_clinical_text(self, text: str) -> dict[str, Any]:
        """Analyse one report and return the fields used by the HTTP API."""
        result = self._analyze_doc(self.nlp(text))
        return {
            "status": result["status"],
            "has_vte": result["status"] == "POSITIVE_VTE",
            "confidence_score": result.get("confidence", 0.0),
            "extracted_terms": result["terms"],
        }

    def _analyze_doc(self, doc: Any) -> dict[str, Any]:
        """Match VTE terms and drop the negated ones."""
        matches = self.matcher(doc)

        if not matches:
            return {"status": "NO_MENTION", "evidence": None, "terms": []}

        positive_terms: list[str] = []
        seen_lower: set[str] = set()
        for _match_id, start, end in matches:
            span = doc[start:end]
            if self._is_negated(span, doc):
                continue
            key = span.text.lower()
            if key not in seen_lower:
                seen_lower.add(key)
                positive_terms.append(span.text)

        if positive_terms:
            return {
                "status": "POSITIVE_VTE",
                "evidence": "; ".join(positive_terms),
                "terms": positive_terms,
                "confidence": POSITIVE_CONFIDENCE,
            }

        return {"status": "NEGATIVE_VTE", "evidence": "Negated findings only", "terms": []}

    def _is_negated(self, span: Any, doc: Any) -> bool:
        """Return True if a negation cue appears in up to six tokens before the span in the same sentence.

        Stops at sentence/clause boundaries ('.', '!', '?', ';', or blank lines) and normalises
        whitespace so wrapped multi-word cues such as ``ruled\\nout`` still match.
        """
        if span.start <= 0:
            return False

        window_tokens: list[str] = []
        idx = span.start - 1
        consecutive_newlines = 0
        while idx >= 0 and len(window_tokens) < NEGATION_WINDOW_TOKENS:
            tok_text = doc[idx].text
            if tok_text in _BOUNDARY_TOKENS or "\n\n" in tok_text or tok_text.count("\n") >= 2:
                break

            stripped = tok_text.strip()
            if not stripped:
                consecutive_newlines += tok_text.count("\n")
                if consecutive_newlines >= 2:
                    break
            else:
                consecutive_newlines = 0
                window_tokens.append(stripped)
            idx -= 1

        if not window_tokens:
            return False

        window_text = re.sub(r"\s+", " ", " ".join(reversed(window_tokens))).strip().lower()
        return _NEGATION_PATTERN.search(window_text) is not None


if __name__ == "__main__":
    import json

    extractor = VTEExtractor()

    test_batch = [
        "Patient has a massive pulmonary embolism in the left lung.",
        "Lung fields are clear. No evidence of PE or DVT.",
        "CT scan shows no sign of thrombus.",
        "Suspicion of deep vein thrombosis in the right leg.",
    ]

    print(json.dumps(extractor.process_batch(test_batch), indent=2))
