FROM rocker/r-ver:4.4.2

# Install system dependencies plus bcftools/tabix for vcf_slicer.sh
RUN apt-get update && apt-get install -y --no-install-recommends \
    libcurl4-openssl-dev \
    libsodium-dev \
    libssl-dev \
    libxml2-dev \
    pkg-config \
    zlib1g-dev \
    bcftools \
    tabix \
    && rm -rf /var/lib/apt/lists/*

# Install required R packages using rocker's preconfigured binary repo and fail closed if missing
RUN Rscript -e "pkgs <- c('plumber', 'dplyr', 'checkmate', 'data.table', 'jsonlite'); install.packages(pkgs); missing <- setdiff(pkgs, rownames(installed.packages())); if (length(missing) > 0) stop('Failed to install packages: ', paste(missing, collapse=', '))"

RUN set -eux; \
    if ! getent group 1000 >/dev/null; then groupadd --gid 1000 appuser; fi; \
    if ! id -u 1000 >/dev/null 2>&1; then useradd --uid 1000 --gid 1000 --create-home appuser; fi

WORKDIR /app
COPY --chown=1000:1000 . .

RUN chmod +x /app/vcf_slicer.sh

USER 1000:1000
EXPOSE 8000
# Sourcing the file only defines the routes; pr_run() starts the HTTP server.
CMD ["Rscript", "-e", "plumber::pr_run(plumber::pr('start_linkage_service.R'), host = '0.0.0.0', port = 8000)"]
