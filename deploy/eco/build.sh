#!/bin/sh
# Build one image in the capped "eco-builder" (1 CPU, 2 GB RAM) so the other projects on this
# server keep their CPU and memory. Usage: ./build.sh backend|admin|storefront [tag]
# The tag defaults to "latest" (production). Build "next" to try a release on staging first.
set -eu
cd "$(dirname "$0")/../.."
tag="${2:-latest}"
case "$tag" in *[!a-z0-9._-]*|"") echo "invalid tag: $tag" >&2; exit 2 ;; esac
case "$1" in
  backend)
    docker buildx build --builder eco-builder --load -f infra/docker/backend.Dockerfile \
      --target prod -t "eco-commerce-backend:$tag" . ;;
  admin|storefront)
    docker buildx build --builder eco-builder --load -f infra/docker/web.Dockerfile \
      --target prod --build-arg "APP=$1" -t "eco-commerce-$1:$tag" . ;;
  *) echo "usage: $0 backend|admin|storefront [tag]" >&2; exit 2 ;;
esac
