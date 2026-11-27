"""Statistical Disclosure Control (SDC) validator for tabular export candidates.

Checks both univariate categorical distributions and pairwise (2-way) cross-tabulations
for non-zero cell counts below the configured anonymity threshold (default: 5).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from itertools import combinations
from typing import Any


@dataclass(frozen=True)
class SDCViolation:
    columns: list[str]
    flagged_cells: int
    min_cell_count: int


@dataclass(frozen=True)
class SDCResult:
    is_safe: bool
    threshold: int
    row_count: int
    checked_columns: list[str]
    univariate_violations: list[SDCViolation]
    crosstab_violations: list[SDCViolation]


def _infer_categorical_columns(records: list[dict[str, Any]]) -> list[str]:
    ordered_cols: list[str] = []
    seen: set[str] = set()
    for row in records:
        for key in row:
            if key not in seen:
                seen.add(key)
                ordered_cols.append(key)

    categorical: list[str] = []
    for col in ordered_cols:
        values = [row.get(col) for row in records if row.get(col) is not None]
        if any(isinstance(v, (str, bool)) for v in values):
            categorical.append(col)
    return categorical


def check_disclosure_risk(
    records: list[dict[str, Any]],
    threshold: int = 5,
    columns: list[str] | None = None,
) -> SDCResult:
    """Evaluate 1-way and 2-way categorical small-cell disclosure risk.

    Non-zero cells with ``1 <= count < threshold`` are flagged without echoing raw
    identifying cell values in the returned summary.
    """
    if threshold < 2:
        raise ValueError("threshold must be at least 2")
    if not records:
        return SDCResult(
            is_safe=False,
            threshold=threshold,
            row_count=0,
            checked_columns=list(columns or []),
            univariate_violations=[],
            crosstab_violations=[],
        )

    checked_cols = list(columns) if columns is not None else _infer_categorical_columns(records)
    univariate_violations: list[SDCViolation] = []
    crosstab_violations: list[SDCViolation] = []

    for col in checked_cols:
        counts = Counter(str(row[col]) for row in records if row.get(col) is not None and str(row[col]) != "")
        low_counts = [cnt for cnt in counts.values() if 0 < cnt < threshold]
        if low_counts:
            univariate_violations.append(
                SDCViolation(
                    columns=[col],
                    flagged_cells=len(low_counts),
                    min_cell_count=min(low_counts),
                )
            )

    for col_a, col_b in combinations(checked_cols, 2):
        pair_counts = Counter(
            (str(row[col_a]), str(row[col_b]))
            for row in records
            if row.get(col_a) is not None
            and row.get(col_b) is not None
            and str(row[col_a]) != ""
            and str(row[col_b]) != ""
        )
        low_pairs = [cnt for cnt in pair_counts.values() if 0 < cnt < threshold]
        if low_pairs:
            crosstab_violations.append(
                SDCViolation(
                    columns=[col_a, col_b],
                    flagged_cells=len(low_pairs),
                    min_cell_count=min(low_pairs),
                )
            )

    is_safe = len(univariate_violations) == 0 and len(crosstab_violations) == 0
    return SDCResult(
        is_safe=is_safe,
        threshold=threshold,
        row_count=len(records),
        checked_columns=checked_cols,
        univariate_violations=univariate_violations,
        crosstab_violations=crosstab_violations,
    )
