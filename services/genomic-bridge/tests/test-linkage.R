library(testthat)
library(dplyr)
library(tibble)
library(checkmate)

# The rules the service uses (linkage_manager.R sources the same file).
# testthat runs this file with the tests/ directory as the working directory.
source(file.path("..", "linkage_rules.R"))

# ---------------------------------------------------------------------------
# Test: Linkage join logic
# ---------------------------------------------------------------------------

test_that("inner join correctly links clinical and bridge data", {
  clinical <- tibble::tibble(
    patient_id       = c("P001", "P002", "P003"),
    recruitment_site = c("SITE_A", "SITE_B", "SITE_A")
  )

  bridge <- tibble::tibble(
    patient_id        = c("P001", "P002", "P004"),
    partner_sample_id = c("EXT_SAMPLE_001", "EXT_SAMPLE_002", "EXT_SAMPLE_004")
  )

  linked <- link_cohort(clinical, bridge)

  expect_equal(nrow(linked), 2)
  expect_setequal(linked$patient_id, c("P001", "P002"))
  expect_true("partner_sample_id" %in% names(linked))
})

test_that("unmatched patients are dropped after linkage", {
  clinical <- tibble::tibble(
    patient_id       = c("P010", "P020"),
    recruitment_site = c("SITE_A", "SITE_B")
  )

  bridge <- tibble::tibble(
    patient_id        = c("P020"),
    partner_sample_id = c("EXT_SAMPLE_020")
  )

  linked <- link_cohort(clinical, bridge)

  expect_equal(nrow(linked), 1)
  expect_equal(linked$patient_id, "P020")
})

test_that("duplicate patient_id keys are rejected to prevent row multiplication", {
  clinical_dup <- tibble::tibble(patient_id = c("P1", "P1"), recruitment_site = c("SITE_A", "SITE_A"))
  bridge <- tibble::tibble(patient_id = "P1", partner_sample_id = "EXT_SAMPLE_1")
  expect_error(link_cohort(clinical_dup, bridge))

  clinical_ok <- tibble::tibble(patient_id = "P1", recruitment_site = "SITE_A")
  bridge_dup <- tibble::tibble(patient_id = c("P1", "P1"), partner_sample_id = c("EXT_SAMPLE_1", "EXT_SAMPLE_2"))
  expect_error(link_cohort(clinical_ok, bridge_dup))
})

# ---------------------------------------------------------------------------
# Test: QC filter logic
# ---------------------------------------------------------------------------

test_that("QC filter removes failing samples", {
  samples <- tibble::tibble(
    partner_sample_id  = c("S1", "S2", "S3", "S4"),
    qc_status          = c("PASS", "PASS", "FAIL", "PASS"),
    contamination_rate = c(0.01, 0.06, 0.02, 0.03),
    has_wes            = c(TRUE, TRUE, TRUE, FALSE),
    has_snp            = c(FALSE, FALSE, FALSE, FALSE)
  )

  valid <- select_exportable(samples)

  expect_equal(nrow(valid), 1)
  expect_equal(valid$partner_sample_id, "S1")
})

# ---------------------------------------------------------------------------
# Test: Input schema validation and zero-row guard
# ---------------------------------------------------------------------------

test_that("required columns are detected by checkmate", {
  df <- tibble::tibble(patient_id = "P1", recruitment_site = "SITE_A")
  expect_true(test_subset(c("patient_id", "recruitment_site"), names(df)))

  df_bad <- tibble::tibble(id = "P1")
  expect_false(test_subset(c("patient_id", "recruitment_site"), names(df_bad)))
})

test_that("a missing sample ID in the bridge drops the patient", {
  clinical <- tibble::tibble(patient_id = c("P1", "P2"), recruitment_site = c("SITE_A", "SITE_B"))
  bridge <- tibble::tibble(patient_id = c("P1", "P2"), partner_sample_id = c("S1", NA))
  expect_equal(link_cohort(clinical, bridge)$patient_id, "P1")
})

test_that("the contamination threshold is strict", {
  samples <- tibble::tibble(
    partner_sample_id  = c("S1", "S2"),
    qc_status          = c("PASS", "PASS"),
    contamination_rate = c(0.05, 0.0499),
    has_wes            = c(TRUE, TRUE),
    has_snp            = c(FALSE, FALSE)
  )
  expect_equal(select_exportable(samples)$partner_sample_id, "S2")
})

test_that("end-to-end pure linkage handles zero rows and configured HPC_DATA_DIR", {
  empty_clinical <- tibble::tibble(
    patient_id = character(),
    recruitment_site = character(),
    phenotype_status = character()
  )
  bridge <- tibble::tibble(patient_id = "P1", partner_sample_id = "EXT_SAMPLE_1")
  inventory <- tibble::tibble(
    partner_sample_id = "EXT_SAMPLE_1",
    qc_status = "PASS",
    contamination_rate = 0.01
  )
  empty_out <- link_and_filter_export(empty_clinical, bridge, inventory, tempdir())
  expect_equal(nrow(empty_out), 0)

  tmp_root <- tempfile("hpc_")
  dir.create(file.path(tmp_root, "wes", "cram"), recursive = TRUE)
  file.create(file.path(tmp_root, "wes", "cram", "EXT_SAMPLE_1.cram"))
  on.exit(unlink(tmp_root, recursive = TRUE), add = TRUE)

  clinical <- tibble::tibble(
    patient_id = "P1",
    recruitment_site = "SITE_A",
    phenotype_status = "POSITIVE_VTE"
  )
  out <- link_and_filter_export(clinical, bridge, inventory, tmp_root)
  expect_equal(nrow(out), 1)
  expect_true(out$has_wes)
  expect_false(out$has_snp)
})

test_that("path resolver rejects directory traversal", {
  expect_error(resolve_safe_genomic_path("../secret.csv", "/var/data/synthetic"))
  expect_error(resolve_safe_genomic_path("/etc/passwd", "/var/data/synthetic"))
  expect_equal(
    resolve_safe_genomic_path("cohort.csv", "/var/data/synthetic"),
    "/var/data/synthetic/cohort.csv"
  )
})
