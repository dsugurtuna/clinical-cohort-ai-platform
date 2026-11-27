# Pure harmonisation rules, kept apart from file I/O so the unit tests can
# exercise the same code the service runs. Needs only dplyr, stringr, checkmate.
library(dplyr)
library(stringr)
library(checkmate)

# Synthetic site codes accepted by process_trust_prescribing().
VALID_TRUST_IDS <- c("SITE_A", "SITE_B", "SITE_C", "SITE_D")

# Required columns after column-name normalisation.
REQUIRED_PRESCRIBING_COLS <- c("patient_id", "drug", "rx_date", "dose", "frequency")

#' Parse UK and ISO dates unambiguously (rejects US month-first formats).
parse_uk_iso_dates <- function(date_values) {
  chars <- trimws(as.character(date_values))
  parsed <- as.Date(rep(NA_character_, length(chars)))
  specs <- list(
    list(pattern = "^[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}:[0-9]{2}$", fmt = "%Y-%m-%d %H:%M:%S"),
    list(pattern = "^[0-9]{2}-[0-9]{2}-[0-9]{4}[ T][0-9]{2}:[0-9]{2}:[0-9]{2}$", fmt = "%d-%m-%Y %H:%M:%S"),
    list(pattern = "^[0-9]{4}-[0-9]{2}-[0-9]{2}$", fmt = "%Y-%m-%d"),
    list(pattern = "^[0-9]{4}/[0-9]{2}/[0-9]{2}$", fmt = "%Y/%m/%d"),
    list(pattern = "^[0-9]{2}-[0-9]{2}-[0-9]{4}$", fmt = "%d-%m-%Y"),
    list(pattern = "^[0-9]{2}/[0-9]{2}/[0-9]{4}$", fmt = "%d/%m/%Y")
  )
  for (spec in specs) {
    idx <- is.na(parsed) & !is.na(chars) & grepl(spec$pattern, chars)
    if (any(idx)) {
      normalized <- sub("T", " ", chars[idx], fixed = TRUE)
      parsed[idx] <- as.Date(normalized, format = spec$fmt)
    }
  }
  parsed
}

#' Map free-text drug names to a standard name.
#'
#' Case-insensitive regex match on generic and brand names for four biologics
#' used in chronic inflammatory conditions. Anything else becomes "Other".
#'
#' @param drug Character vector of drug names as written in the source extract.
#' @return Character vector of the same length.
standardise_drug <- function(drug) {
  dplyr::case_when(
    stringr::str_detect(drug, stringr::regex("inflix|remicade", ignore_case = TRUE)) ~ "Infliximab",
    stringr::str_detect(drug, stringr::regex("adali|humira", ignore_case = TRUE)) ~ "Adalimumab",
    stringr::str_detect(drug, stringr::regex("vedo|entyvio", ignore_case = TRUE)) ~ "Vedolizumab",
    stringr::str_detect(drug, stringr::regex("uste|stelara", ignore_case = TRUE)) ~ "Ustekinumab",
    TRUE ~ "Other"
  )
}

#' Lower-case column names and replace spaces with underscores.
normalise_column_names <- function(names) {
  tolower(gsub(" ", "_", names))
}

#' Validate that a prescribing extract contains all required columns.
validate_prescribing_columns <- function(df) {
  checkmate::assert_data_frame(df)
  checkmate::assert_subset(REQUIRED_PRESCRIBING_COLS, names(df))
  invisible(TRUE)
}

#' Apply column normalisation, drug mapping, unambiguous UK/ISO date parsing, and QC filters.
#'
#' Output is a flat harmonised table (not OMOP CDM).
harmonise_prescribing_df <- function(raw_data, trust_id) {
  checkmate::assert_choice(trust_id, VALID_TRUST_IDS)

  clean_data <- raw_data %>%
    dplyr::rename_with(normalise_column_names)

  validate_prescribing_columns(clean_data)

  transformed <- clean_data %>%
    dplyr::mutate(
      trust_id = trust_id,
      drug_name_std = standardise_drug(.data$drug),
      start_date = parse_uk_iso_dates(.data$rx_date),
      dq_valid_date = !is.na(.data$start_date),
      dq_target_drug = .data$drug_name_std != "Other"
    )

  transformed %>%
    dplyr::filter(.data$dq_valid_date & .data$dq_target_drug) %>%
    dplyr::select("trust_id", "patient_id", "drug_name_std", "start_date", "dose", "frequency")
}

#' Resolve an input filename safely inside base_dir, rejecting path traversal.
resolve_safe_clinical_path <- function(input_file, base_dir = Sys.getenv("CLINICAL_DATA_DIR", unset = "/data/clinical")) {
  if (!is.character(input_file) || length(input_file) != 1L || !nzchar(trimws(input_file))) {
    stop("Invalid input_file parameter")
  }
  if (grepl("(^|[\\\\/])\\.\\.([\\\\/]|$)", input_file)) {
    stop("Path traversal is not permitted")
  }

  base_norm <- normalizePath(base_dir, winslash = "/", mustWork = FALSE)
  candidate <- if (startsWith(input_file, "/")) input_file else file.path(base_norm, input_file)
  cand_norm <- normalizePath(candidate, winslash = "/", mustWork = FALSE)

  prefix <- if (endsWith(base_norm, "/")) base_norm else paste0(base_norm, "/")
  if (cand_norm != base_norm && !startsWith(cand_norm, prefix)) {
    stop("Access outside configured clinical data directory is not permitted")
  }
  cand_norm
}
