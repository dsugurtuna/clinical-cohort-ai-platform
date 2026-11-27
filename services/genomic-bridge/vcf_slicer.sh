#!/bin/bash
# ==============================================================================
# Genomic Variant Extraction Pipeline (VCF Slicer)
# ==============================================================================
# Description:
#   Extracts requested genomic regions and sample subsets for Data Access
#   Applications (DAA) using bcftools. Designed for synthetic/HPC batch runs.
#
# Usage:
#   ./vcf_slicer.sh [DAA_ID] [GENE_REGION]
#
# Example:
#   ./vcf_slicer.sh REQ001 chr1:1000-2000
# ==============================================================================

set -euo pipefail

DAA_ID="${1:-}"
REGION="${2:-}"

INPUT_VCF="${INPUT_VCF:-/var/data/synthetic/genetics/release_v3/all_samples_imputed.vcf.gz}"
OUTPUT_BASE="${OUTPUT_BASE:-/var/data/synthetic/outputs}"

# Validate inputs strictly to prevent path traversal or shell/filename issues
if [[ -z "$DAA_ID" || -z "$REGION" ]]; then
    echo "Usage: $0 [DAA_ID] [GENE_REGION]" >&2
    exit 1
fi

if [[ ! "$DAA_ID" =~ ^[A-Za-z0-9_-]{1,64}$ ]]; then
    echo "Error: Invalid DAA_ID format. Use alphanumeric, '-', or '_' characters only." >&2
    exit 1
fi

if [[ ! "$REGION" =~ ^(chr)?[A-Za-z0-9_]+:[0-9]+-[0-9]+$ ]]; then
    echo "Error: Invalid REGION format. Expected e.g. chr1:1000-2000." >&2
    exit 1
fi

for cmd in bcftools bgzip tabix; do
    if ! command -v "$cmd" >/dev/null 2>&1; then
        echo "Error: Required tool '$cmd' is not installed on PATH." >&2
        exit 1
    fi
done

OUTPUT_DIR="${OUTPUT_BASE}/${DAA_ID}"
SAMPLE_LIST="${OUTPUT_DIR}/sample_list.txt"
SAFE_REGION="${REGION//:/_}"
RAW_VCF="${OUTPUT_DIR}/${DAA_ID}_${SAFE_REGION}_raw.vcf.gz"
CLEAN_VCF="${OUTPUT_DIR}/${DAA_ID}_final_clean.vcf"

mkdir -p "$OUTPUT_DIR"

if [[ ! -f "$SAMPLE_LIST" ]]; then
    echo "Error: Sample list not found at $SAMPLE_LIST. Run linkage_manager.R first." >&2
    exit 1
fi

if [[ ! -f "$INPUT_VCF" ]]; then
    echo "Error: Input VCF not found at $INPUT_VCF." >&2
    exit 1
fi

trap 'rm -f "$RAW_VCF"' EXIT

echo "Starting Variant Extraction for Project: $DAA_ID"
echo "Region: $REGION"

# 1. Extract requested samples and region without adding bcftools version/command headers
bcftools view \
  --no-version \
  --samples-file "$SAMPLE_LIST" \
  --regions "$REGION" \
  --min-ac 1 \
  --output-type z \
  --output "$RAW_VCF" \
  "$INPUT_VCF"

# 2. Strip identifying/leaky fields and version/command metadata from headers
bcftools annotate \
  --no-version \
  --remove "ID,QUAL,INFO/AF,INFO/AC" \
  "$RAW_VCF" \
  | grep -v '^##bcftools_' \
  > "$CLEAN_VCF"

# 3. Compress and index for downstream verification
bgzip -f "$CLEAN_VCF"
tabix -p vcf "${CLEAN_VCF}.gz"

echo "Extraction complete: ${CLEAN_VCF}.gz"
