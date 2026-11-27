library(plumber)
library(checkmate)
source("trust_data_harmonizer.R")

#* @apiTitle Clinical Ingestion Service
#* @apiDescription Standardises drug names and dates in hospital prescribing extracts.

#* Health Check
#* @get /health
function() {
  list(status = "online", backend = "R 4.2.0")
}

#* Harmonise one prescribing extract
#* @post /harmonize
#* @param input_file Relative path inside CLINICAL_DATA_DIR to the raw Excel (.xlsx) extract
#* @param trust_id Synthetic site code accepted by process_trust_prescribing()
function(input_file = "", trust_id = "", res) {
  if (!test_choice(trust_id, VALID_TRUST_IDS)) {
    res$status <- 400L
    return(list(status = "error", message = "Invalid trust_id"))
  }

  safe_path <- tryCatch(
    resolve_safe_clinical_path(input_file),
    error = function(e) {
      res$status <- 400L
      NULL
    }
  )
  if (is.null(safe_path)) {
    return(list(status = "error", message = "Invalid input_file path"))
  }

  if (!file.exists(safe_path)) {
    res$status <- 404L
    return(list(status = "error", message = "Input extract not found"))
  }

  tryCatch({
    message(sprintf("Starting harmonisation for site %s", trust_id))
    result <- process_trust_prescribing(safe_path, trust_id)

    return(list(
      status = "success",
      rows_processed = nrow(result),
      records = result,
      message = "Drug names standardised and rows passing QC kept (flat table, not OMOP CDM)"
    ))
  }, error = function(e) {
    res$status <- 500L
    return(list(status = "error", message = "Harmonisation failed"))
  })
}

# The container starts the API with:
#   Rscript -e "plumber::pr_run(plumber::pr('start_api.R'), host = '0.0.0.0', port = 8000)"
