library(dplyr)
library(stringr)
library(readxl)
library(checkmate)
source("harmonizer_rules.R")

#' Trust Data Harmonizer
#'
#' Reads one hospital prescribing extract (Excel), standardises column names,
#' drug names and dates, and keeps rows that pass two data-quality checks.
#' The output is a flat table, not an OMOP CDM table.
#'
#' @param file_path Path to the raw Excel file.
#' @param trust_id Synthetic site code accepted by VALID_TRUST_IDS.
#' @return A cleaned, harmonised dataframe.
process_trust_prescribing <- function(file_path, trust_id) {
  assert_file_exists(file_path)
  assert_choice(trust_id, VALID_TRUST_IDS)

  message(sprintf("[%s] Starting ingestion for site: %s", Sys.time(), trust_id))

  raw_data <- tryCatch({
    read_excel(file_path)
  }, error = function(e) {
    stop(sprintf("Failed to read prescribing extract for site %s", trust_id))
  })

  final_cohort <- harmonise_prescribing_df(raw_data, trust_id)

  dropped_count <- nrow(raw_data) - nrow(final_cohort)
  if (dropped_count > 0) {
    warning(sprintf("QC Alert: Dropped %d records due to invalid dates or non-target drugs.", dropped_count))
  }

  message(sprintf("[%s] Ingestion complete. Valid records: %d", Sys.time(), nrow(final_cohort)))
  return(final_cohort)
}

# --- Execution Example (Commented out for library usage) ---
# site_a <- process_trust_prescribing("inputs/site_a/prescribing_extract.xlsx", "SITE_A")
# site_b <- process_trust_prescribing("inputs/site_b/prescribing_extract.xlsx", "SITE_B")
# combined_cohort <- bind_rows(site_a, site_b)
# write.csv(combined_cohort, "outputs/harmonized_prescribing_cohort.csv", row.names = FALSE)
