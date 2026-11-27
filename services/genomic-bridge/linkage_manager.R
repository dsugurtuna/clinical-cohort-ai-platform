library(dplyr)
library(data.table)
library(checkmate)
source("linkage_rules.R")

#' Genomic Linkage Manager
#'
#' Bridges the air gap between the clinical Trusted Research Environment (TRE)
#' and the High Performance Computing (HPC) cluster using a pseudonymised
#' external partner sample ID bridge.
link_clinical_to_genomic <- function(
  clinical_cohort_file,
  linkage_key_file,
  genomic_manifest_file,
  hpc_data_dir = Sys.getenv("HPC_DATA_DIR", unset = "/var/data/synthetic")
) {
  message(sprintf("[%s] Initiating Secure Linkage Protocol...", Sys.time()))

  # --- 1. Input Validation ---
  assert_file_exists(c(clinical_cohort_file, linkage_key_file, genomic_manifest_file))

  # --- 2. Load Clinical Cohort (TRE) ---
  clinical_data <- fread(clinical_cohort_file)
  assert_subset(c("patient_id", "recruitment_site", "phenotype_status"), names(clinical_data))
  message(sprintf("Clinical Cohort Size: %d patients", nrow(clinical_data)))

  # --- 3. Load Bridge File (MPI) ---
  # STRICT ACCESS CONTROL: Maps internal IDs to external partner sample IDs.
  bridge <- fread(linkage_key_file)
  assert_subset(c("patient_id", "partner_sample_id"), names(bridge))

  # --- 4. Perform Linkage & Check Genomic Availability ---
  genomic_inventory <- fread(genomic_manifest_file)
  linked_cohort <- link_cohort(clinical_data, bridge)

  match_rate <- if (nrow(clinical_data) > 0L) {
    (nrow(linked_cohort) / nrow(clinical_data)) * 100
  } else {
    0.0
  }
  message(sprintf("Successfully Linked Patients: %d (Match Rate: %.1f%%)", nrow(linked_cohort), match_rate))

  valid_export <- link_and_filter_export(
    clinical_data = clinical_data,
    bridge = bridge,
    genomic_inventory = genomic_inventory,
    hpc_data_dir = hpc_data_dir
  )

  message(sprintf("Final Validated Cohort for Export: %d", nrow(valid_export)))
  return(valid_export)
}

# --- Usage Example ---
# target_list <- link_clinical_to_genomic(
#   "/var/data/synthetic/requests/REQ001/clinical_cohort.csv",
#   "/var/data/synthetic/secure/id_bridge.csv",
#   "/var/data/synthetic/manifests/sample_manifest.csv"
# )
# write.csv(target_list, "outputs/REQ001_genomic_pull_list.csv", row.names = FALSE)
