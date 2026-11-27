library(plumber)
source("linkage_manager.R")

#* @apiTitle Genomic Bridge Service
#* @apiDescription Manages pseudonymised linkage between Clinical TRE and Genomic HPC manifests.

#* Health Check
#* @get /health
function() {
  list(status = "online")
}

#* Check Linkage Status (mock: always reports a synthetic link)
#* @get /status/<patient_id>
function(patient_id) {
  # Mock: does not look anything up.
  list(
    mocked = TRUE,
    patient_id = patient_id,
    has_linkage = TRUE,
    partner_sample_id = paste0("EXT_SAMPLE_", patient_id)
  )
}

#* Execute Cohort Linkage
#* @post /link-cohort
#* @param cohort_file Path inside GENOMIC_DATA_DIR to the clinical cohort CSV definition
function(cohort_file = "", res) {
  safe_cohort_file <- tryCatch(
    resolve_safe_genomic_path(cohort_file),
    error = function(e) {
      res$status <- 400L
      NULL
    }
  )
  if (is.null(safe_cohort_file)) {
    return(list(status = "error", message = "Invalid cohort_file path"))
  }

  bridge_file <- Sys.getenv("LINKAGE_BRIDGE_FILE", unset = "/var/data/synthetic/secure/mpi_bridge.csv")
  manifest_file <- Sys.getenv("GENOMIC_MANIFEST_FILE", unset = "/var/data/synthetic/manifests/genomic_inventory.csv")
  export_dir <- Sys.getenv("GENOMIC_EXPORT_DIR", unset = "/tmp/exports")

  if (!file.exists(safe_cohort_file) || !file.exists(bridge_file) || !file.exists(manifest_file)) {
    res$status <- 404L
    return(list(status = "error", message = "Required linkage input file not found"))
  }

  tryCatch({
    linked_data <- link_clinical_to_genomic(safe_cohort_file, bridge_file, manifest_file)

    dir.create(export_dir, recursive = TRUE, showWarnings = FALSE)
    stem <- gsub("[^A-Za-z0-9_-]", "_", tools::file_path_sans_ext(basename(safe_cohort_file)))
    export_path <- file.path(export_dir, paste0(stem, "_linked.csv"))
    utils::write.csv(linked_data, export_path, row.names = FALSE)

    return(list(
      status = "success",
      linked_count = nrow(linked_data),
      export_path = export_path
    ))
  }, error = function(e) {
    res$status <- 500L
    list(status = "error", message = "Cohort linkage failed")
  })
}

# The container starts the API with:
#   Rscript -e "plumber::pr_run(plumber::pr('start_linkage_service.R'), host = '0.0.0.0', port = 8000)"
