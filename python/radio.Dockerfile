FROM debian:trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends rtl-sdr \
    && rm -rf /var/lib/apt/lists/*
ENTRYPOINT ["rtl_tcp"]
CMD ["-a", "0.0.0.0", "-p", "1234"]
