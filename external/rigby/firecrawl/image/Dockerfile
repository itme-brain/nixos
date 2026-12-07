FROM docker.io/library/rust@sha256:e8e9a26557403bec5a37ba8b0c3f57ec0992f984ade7dee820071ab418a86b85 AS build
RUN cargo install --locked --jobs 8 --version 0.1.1 --root /opt/firecrawl firecrawl-local

FROM docker.io/library/debian@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates chromium \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /opt/firecrawl/bin/firecrawl-local /usr/local/bin/firecrawl-local
ENV HOME=/tmp FIRECRAWL_CHROME_PATH=/usr/bin/chromium
USER 1006:1006
ENTRYPOINT ["/usr/local/bin/firecrawl-local"]
