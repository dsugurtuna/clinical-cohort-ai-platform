library(dplyr)

#' Statistical Disclosure Control (SDC) Validator (Standalone R Helper)
#'
#' Checks potential tabular export files for small-cell disclosure risks across
#' both univariate categorical columns and pairwise (2-way) cross-tabulations.
#'
#' Note: The governance-auditor container runs Python only and exposes the same
#' 1-way + 2-way check at POST /audit/sdc (see sdc_check.py). This script is kept
#' for analysts running R inside an analytical TRE session.
#'
#' @param output_dataframe The data intended for release.
#' @param threshold The minimum non-zero count required for release (default: 5).
#' @return Boolean (TRUE if safe, FALSE if small-cell risk detected).
check_for_disclosure_risk <- function(output_dataframe, threshold = 5) {
  if (!is.data.frame(output_dataframe) || nrow(output_dataframe) == 0) {
    warning("ALERT: Empty or invalid data frame cannot be cleared for release.")
    return(FALSE)
  }

  message(sprintf("Running SDC Governance Check. Threshold: < %d", threshold))

  # 1. Identify categorical columns (character or factor)
  categorical_cols <- output_dataframe %>%
    dplyr::select(dplyr::where(is.character) | dplyr::where(is.factor)) %>%
    names()

  risk_flags <- list()

  # 2. Check low counts in univariate distributions
  for (col in categorical_cols) {
    low_counts <- output_dataframe %>%
      dplyr::filter(!is.na(.data[[col]])) %>%
      dplyr::count(.data[[col]], name = "cell_n") %>%
      dplyr::filter(cell_n > 0 & cell_n < threshold)

    if (nrow(low_counts) > 0) {
      risk_msg <- sprintf(
        "ALERT: Found %d small cell(s) in column '%s' with 0 < n < %d",
        nrow(low_counts), col, threshold
      )
      risk_flags[[col]] <- risk_msg
      warning(risk_msg)
    }
  }

  # 3. Check low counts in pairwise (2-way) cross-tabulations
  if (length(categorical_cols) >= 2) {
    col_pairs <- utils::combn(categorical_cols, 2, simplify = FALSE)
    for (pair in col_pairs) {
      col_a <- pair[1]
      col_b <- pair[2]
      low_crosstab <- output_dataframe %>%
        dplyr::filter(!is.na(.data[[col_a]]), !is.na(.data[[col_b]])) %>%
        dplyr::count(.data[[col_a]], .data[[col_b]], name = "cell_n") %>%
        dplyr::filter(cell_n > 0 & cell_n < threshold)

      if (nrow(low_crosstab) > 0) {
        pair_key <- paste(col_a, col_b, sep = "__x__")
        risk_msg <- sprintf(
          "ALERT: Found %d small cell(s) in cross-tab '%s x %s' with 0 < n < %d",
          nrow(low_crosstab), col_a, col_b, threshold
        )
        risk_flags[[pair_key]] <- risk_msg
        warning(risk_msg)
      }
    }
  }

  # 4. Final Verdict
  if (length(risk_flags) > 0) {
    message("\n[FAILED] Disclosure Risk Detected. Do not release this file.")
    return(FALSE)
  }

  message("\n[PASSED] No 1-way or 2-way small cell counts detected. Eligible for Airlock review.")
  return(TRUE)
}
