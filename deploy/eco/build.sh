#!/bin/sh
# Build one image in the capped "eco-builder" (1 CPU, 2 GB RAM) so the other projects on this
# server keep their CPU and memory. Usage: ./build.sh backend|admin|storefront
set -eu
cd "$(dirname "$0")/../.."
case "$1" in
  backend)
    docker buildx build --builder eco-builder --load -f infra/docker/backend.Dockerfile \
      --target prod -t eco-commerce-backend:latest . ;;
  admin|storefront)
    docker buildx build --builder eco-builder --load -f infra/docker/web.Dockerfile \
      --target prod --build-arg "APP=$1" -t "eco-commerce-$1:latest" . ;;
  *) echo "usage: $0 backend|admin|storefront" >&2; exit 2 ;;
esac
