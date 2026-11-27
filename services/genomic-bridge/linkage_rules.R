# Pure linkage rules, kept apart from file I/O so the unit tests can exercise
# the same code the service runs. Needs only dplyr and checkmate.
library(dplyr)
library(checkmate)

# Maximum contamination rate for a sample to count as usable.
MAX_CONTAMINATION_RATE <- 0.05

#' Join a clinical cohort to the pseudonymised bridge table.
#'
#' Validates required columns and key uniqueness to prevent silent row multiplication,
#' then keeps only patients with a non-empty partner_sample_id.
link_cohort <- function(clinical_data, bridge) {
  checkmate::assert_subset(c("patient_id", "recruitment_site"), names(clinical_data))
  checkmate::assert_subset(c("patient_id", "partner_sample_id"), names(bridge))

  if (anyDuplicated(clinical_data$patient_id) > 0) {
    stop("Duplicate patient_id values detected in clinical_data")
  }
  if (anyDuplicated(bridge$patient_id) > 0) {
    stop("Duplicate patient_id values detected in bridge")
  }

  clinical_data %>%
    dplyr::inner_join(bridge, by = "patient_id") %>%
    dplyr::filter(!is.na(.data$partner_sample_id) & nzchar(trimws(as.character(.data$partner_sample_id))))
}

#' Keep samples that pass QC and have at least one data file.
#'
#' Expects qc_status, contamination_rate, has_wes and has_snp columns.
select_exportable <- function(samples, max_contamination = MAX_CONTAMINATION_RATE) {
  checkmate::assert_subset(c("qc_status", "contamination_rate", "has_wes", "has_snp"), names(samples))

  samples %>%
    dplyr::filter(
      .data$qc_status == "PASS" &
        !is.na(.data$contamination_rate) &
        .data$contamination_rate < max_contamination &
        (.data$has_wes | .data$has_snp)
    )
}

#' End-to-end pure linkage and QC selection over pre-loaded tables.
link_and_filter_export <- function(
  clinical_data,
  bridge,
  genomic_inventory,
  hpc_data_dir = Sys.getenv("HPC_DATA_DIR", unset = "/var/data/synthetic")
) {
  checkmate::assert_subset(c("partner_sample_id", "qc_status", "contamination_rate"), names(genomic_inventory))
  if (anyDuplicated(genomic_inventory$partner_sample_id) > 0) {
    stop("Duplicate partner_sample_id values detected in genomic_inventory")
  }

  linked_cohort <- link_cohort(clinical_data, bridge)
  if (!"phenotype_status" %in% names(linked_cohort)) {
    stop("Missing required column 'phenotype_status' in linked clinical cohort")
  }

  if (nrow(clinical_data) == 0L || nrow(linked_cohort) == 0L) {
    return(
      dplyr::tibble(
        patient_id = character(),
        partner_sample_id = character(),
        phenotype_status = character(),
        has_wes = logical(),
        has_snp = logical()
      )
    )
  }

  final_export_list <- linked_cohort %>%
    dplyr::inner_join(genomic_inventory, by = "partner_sample_id") %>%
    dplyr::mutate(
      has_wes = file.exists(file.path(hpc_data_dir, "wes", "cram", paste0(.data$partner_sample_id, ".cram"))),
      has_snp = file.exists(file.path(hpc_data_dir, "snp", "plink", paste0(.data$partner_sample_id, ".bed")))
    )

  select_exportable(final_export_list) %>%
    dplyr::select("patient_id", "partner_sample_id", "phenotype_status", "has_wes", "has_snp")
}

#' Resolve an input filename safely inside base_dir, rejecting path traversal.
resolve_safe_genomic_path <- function(input_path, base_dir = Sys.getenv("GENOMIC_DATA_DIR", unset = "/var/data/synthetic")) {
  if (!is.character(input_path) || length(input_path) != 1L || !nzchar(trimws(input_path))) {
    stop("Invalid input path parameter")
  }
  if (grepl("(^|[\\\\/])\\.\\.([\\\\/]|$)", input_path)) {
    stop("Path traversal is not permitted")
  }

  base_norm <- normalizePath(base_dir, winslash = "/", mustWork = FALSE)
  candidate <- if (startsWith(input_path, "/")) input_path else file.path(base_norm, input_path)
  cand_norm <- normalizePath(candidate, winslash = "/", mustWork = FALSE)

  prefix <- if (endsWith(base_norm, "/")) base_norm else paste0(base_norm, "/")
  if (cand_norm != base_norm && !startsWith(cand_norm, prefix)) {
    stop("Access outside configured genomic data directory is not permitted")
  }
  cand_norm
}
