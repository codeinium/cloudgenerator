#!/bin/sh
set -eu
: "${YC_TOKEN:?Set YC_TOKEN to a Yandex Cloud IAM token}"

# Keep registry credentials out of the user's Docker configuration.
if [ -z "${DOCKER_HOST:-}" ]; then
  DOCKER_HOST=$(docker context inspect --format "{{.Endpoints.docker.Host}}")
  export DOCKER_HOST
fi
unset DOCKER_CONTEXT
export DOCKER_CONFIG
DOCKER_CONFIG=$(mktemp -d)
trap 'rm -rf "$DOCKER_CONFIG"' EXIT
printf '%s\n' "$YC_TOKEN" | docker login cr.yandex --username iam --password-stdin
docker buildx build --platform linux/amd64 --provenance=false --sbom=false --push --tag "$IMAGE" "$SOURCE_DIR"
