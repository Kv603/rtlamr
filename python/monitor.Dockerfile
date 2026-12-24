# syntax=docker/dockerfile:1
FROM --platform=$BUILDPLATFORM golang:1.26-bookworm AS builder
WORKDIR /src
COPY . .
ARG TARGETOS TARGETARCH TARGETVARIANT
RUN if [ "$TARGETARCH" = arm ]; then export GOARM="${TARGETVARIANT#v}"; fi && \
    CGO_ENABLED=0 GOOS="$TARGETOS" GOARCH="$TARGETARCH" \
    go build -trimpath -mod=vendor -o /out/rtlamr .

FROM python:3.13-slim-trixie
WORKDIR /app
COPY --from=builder /out/rtlamr /usr/local/bin/rtlamr
COPY python/monitor.py ./
COPY python/amr ./amr/
COPY python/web ./web/
COPY LICENSE ./
USER 1000:1000
ENTRYPOINT ["python", "-B", "-u", "monitor.py"]
CMD ["--config", "/config/monitor.toml"]
