library(testthat)
library(dplyr)
library(stringr)
library(checkmate)

# The rules the service uses (trust_data_harmonizer.R sources the same file).
# testthat runs this file with the tests/ directory as the working directory.
source(file.path("..", "harmonizer_rules.R"))

# ---------------------------------------------------------------------------
# Test: Drug-name standardisation regex logic
# ---------------------------------------------------------------------------

test_that("drug names are correctly standardised", {
  expect_equal(standardise_drug("Infliximab 100mg"),  "Infliximab")
  expect_equal(standardise_drug("Remicade IV"),       "Infliximab")
  expect_equal(standardise_drug("Adalimumab SC"),     "Adalimumab")
  expect_equal(standardise_drug("Humira Pen"),        "Adalimumab")
  expect_equal(standardise_drug("Vedolizumab 300mg"), "Vedolizumab")
  expect_equal(standardise_drug("Entyvio Infusion"),  "Vedolizumab")
  expect_equal(standardise_drug("Ustekinumab"),       "Ustekinumab")
  expect_equal(standardise_drug("Stelara 45mg"),      "Ustekinumab")
  expect_equal(standardise_drug("Paracetamol"),       "Other")
})

test_that("drug matching is case-insensitive", {
  expect_equal(standardise_drug("INFLIXIMAB"),  "Infliximab")
  expect_equal(standardise_drug("humira"),      "Adalimumab")
  expect_equal(standardise_drug("ENTYVIO"),     "Vedolizumab")
  expect_equal(standardise_drug("stelara"),     "Ustekinumab")
})

# ---------------------------------------------------------------------------
# Test: Harmonisation pipeline (columns, UK/ISO dates, QC filtering)
# ---------------------------------------------------------------------------

test_that("harmonise_prescribing_df parses UK/ISO dates and drops invalid/non-target rows", {
  raw <- tibble::tibble(
    "Patient ID" = c("P1", "P2", "P3", "P4"),
    "Drug"       = c("Humira Pen", "Remicade", "Paracetamol", "Entyvio"),
    "Rx Date"    = c("15-06-2021", "2021-06-01", "01-07-2021", "06/15/2021"),
    "Dose"       = c("40mg", "100mg", "500mg", "300mg"),
    "Frequency"  = c("Q2W", "Q8W", "PRN", "Q8W")
  )

  out <- harmonise_prescribing_df(raw, "SITE_A")
  expect_equal(nrow(out), 2)
  expect_equal(out$patient_id, c("P1", "P2"))
  expect_equal(out$drug_name_std, c("Adalimumab", "Infliximab"))
  expect_true(all(out$trust_id == "SITE_A"))
})

test_that("missing required prescribing columns trigger assertion error", {
  incomplete <- tibble::tibble(patient_id = "P1", drug = "Humira")
  expect_error(harmonise_prescribing_df(incomplete, "SITE_A"))
})

# ---------------------------------------------------------------------------
# Test: trust_id & safe path validation
# ---------------------------------------------------------------------------

test_that("only synthetic site IDs pass checkmate assertion", {
  expect_true(test_choice("SITE_A", VALID_TRUST_IDS))
  expect_true(test_choice("SITE_B", VALID_TRUST_IDS))
  expect_true(test_choice("SITE_C", VALID_TRUST_IDS))
  expect_true(test_choice("SITE_D", VALID_TRUST_IDS))
  expect_false(test_choice("INVALID", VALID_TRUST_IDS))
})

test_that("path resolver rejects directory traversal and external paths", {
  expect_error(resolve_safe_clinical_path("../etc/passwd", "/data/clinical"))
  expect_error(resolve_safe_clinical_path("/etc/passwd", "/data/clinical"))
  expect_equal(
    resolve_safe_clinical_path("site_a/prescribing.xlsx", "/data/clinical"),
    "/data/clinical/site_a/prescribing.xlsx"
  )
})

test_that("column names are normalised", {
  expect_equal(normalise_column_names(c("Patient ID", "Rx Date", "drug")),
               c("patient_id", "rx_date", "drug"))
})

test_that("vectorised drug mapping keeps length and order", {
  expect_equal(standardise_drug(c("Entyvio", "aspirin", "REMICADE")),
               c("Vedolizumab", "Other", "Infliximab"))
})
