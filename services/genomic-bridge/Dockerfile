FROM rocker/r-ver:4.2.0

# Install system dependencies plus bcftools/tabix for vcf_slicer.sh
RUN apt-get update && apt-get install -y --no-install-recommends \
    libcurl4-openssl-dev \
    libssl-dev \
    libxml2-dev \
    bcftools \
    tabix \
    && rm -rf /var/lib/apt/lists/*

# Install required R packages and fail the build if any package fails to install
RUN Rscript -e "pkgs <- c('plumber', 'dplyr', 'checkmate', 'data.table', 'jsonlite'); install.packages(pkgs, repos='https://cloud.r-project.org'); missing <- setdiff(pkgs, rownames(installed.packages())); if (length(missing) > 0) stop('Failed to install packages: ', paste(missing, collapse=', '))"

RUN groupadd --gid 1000 appuser \
    && useradd --uid 1000 --gid 1000 --create-home appuser

WORKDIR /app
COPY --chown=1000:1000 . .

RUN chmod +x /app/vcf_slicer.sh

USER 1000:1000
EXPOSE 8000
# Sourcing the file only defines the routes; pr_run() starts the HTTP server.
CMD ["Rscript", "-e", "plumber::pr_run(plumber::pr('start_linkage_service.R'), host = '0.0.0.0', port = 8000)"]
