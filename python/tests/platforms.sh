#!/bin/sh
# Run on a Linux Buildx host with native builders or binfmt emulation.
set -eu
cd "$(dirname "$0")/.."
for platform in linux/amd64 linux/arm64 linux/arm/v7; do
  tag=$(printf '%s' "$platform" | tr / -)
  for service in monitor radio; do
    context=.
    if [ "$service" = monitor ]; then context=..; fi
    image="amr-check-$service:$tag"
    docker buildx build --platform "$platform" --load -t "$image" -f "$service.Dockerfile" "$context"
    docker image inspect --format '{{.Os}}/{{.Architecture}} {{.Variant}}' "$image"
    if [ "$service" = monitor ]; then
      docker run --rm --platform "$platform" --entrypoint python "$image" -c \
        'import platform, sqlite3, amr.store, amr.web, subprocess; print(platform.machine(), sqlite3.sqlite_version); subprocess.check_call(["rtlamr", "-version"])'
    else
      docker run --rm --platform "$platform" --entrypoint sh "$image" -c \
        'command -v rtl_tcp && rtl_tcp -h 2>&1 | grep -i usage'
    fi
  done
done
