#!/usr/bin/env bash

: "${SCRIPT_DIR:?SCRIPT_DIR must be set before sourcing compose-common.sh}"

PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.override.yml)
# Optional RTSP relay for the cameras, enabled by scripts/restart-camera-hub.sh.
if [[ -f "${SCRIPT_DIR}/../runtime/camera-hub/enabled" ]]; then
  COMPOSE+=(-f docker-compose.camera-hub.yml)
fi
DEFAULT_APP_BUILD_SERVICES=(mscl-collector redlab-collector graf-lite service-controller almemo-collector pyrometer-collector ap-control)

# shellcheck disable=SC1091
source "${SCRIPT_DIR}/lib/setup-common.sh"

bms_cd_project() {
  cd "${PROJECT_ROOT}"
  # Bind-mounted by Compose: create them as the current user, not as root.
  mkdir -p runtime/camera-manager runtime/cameras-extra runtime/pi-camera
}

# Docker Hub images of services whose Compose image name is local-only.
bms_hub_image_for_local() {
  case "$1" in
    camera-media) echo "nomad375/bms-camera-media:latest bms-cameras:local" ;;
    camera-analysis) echo "nomad375/bms-camera-analysis:latest bms-camera-analysis:local" ;;
  esac
}

# Build (or, with BMS_IMAGE_SOURCE=pull, download) app images: [--profile NAME]... SERVICE...
# A service whose prebuilt image cannot be pulled is built locally instead.
bms_build_services() {
  local profile_args=()
  while [[ "${1:-}" == "--profile" ]]; do
    profile_args+=("$1" "$2")
    shift 2
  done
  local image_source
  image_source="$(bms_image_source)" || return 1
  local to_build=("$@")
  if [[ "$image_source" == "pull" ]]; then
    to_build=()
    local service hub_image local_image
    for service in "$@"; do
      read -r hub_image local_image <<<"$(bms_hub_image_for_local "$service")"
      echo ">>> Pulling prebuilt image for ${service} (BMS_IMAGE_SOURCE=pull)"
      if [[ -n "$hub_image" ]]; then
        docker pull "$hub_image" && docker tag "$hub_image" "$local_image" && continue
      else
        "${COMPOSE[@]}" "${profile_args[@]}" pull "$service" && continue
      fi
      echo "WARN: no prebuilt image for ${service}; building it locally." >&2
      to_build+=("$service")
    done
    [[ "${#to_build[@]}" -eq 0 ]] && return 0
  fi
  local args=()
  if [[ "${NO_CACHE:-0}" == "1" ]]; then
    args+=(--no-cache)
  fi
  local service runtime_image
  for service in "${to_build[@]}"; do
    if [[ "$service" == "camera-analysis" ]]; then
      runtime_image="$(bms_camera_onnx_runtime_image)"
      if [[ "$runtime_image" == "bms-onnx-xnnpack:local" ]]; then
        # The Docker driver can resolve images from the host's image store.
        BUILDX_BUILDER=default "${COMPOSE[@]}" "${profile_args[@]}" build "${args[@]}" "${to_build[@]}"
      else
        CAMERA_ONNX_RUNTIME_IMAGE="$runtime_image" "${COMPOSE[@]}" "${profile_args[@]}" build "${args[@]}" "${to_build[@]}"
      fi
      return
    fi
  done
  "${COMPOSE[@]}" "${profile_args[@]}" build "${args[@]}" "${to_build[@]}"
}

bms_up_services() {
  "${COMPOSE[@]}" up -d "$@"
}

bms_up_services_no_deps() {
  "${COMPOSE[@]}" up -d --no-deps "$@"
}

bms_verify_services_created() {
  verify_stack_services_created "$@"
}

# Resolve the legacy local tag to a registry reference that BuildKit can pull.
bms_camera_onnx_runtime_image() {
  local image="${CAMERA_ONNX_RUNTIME_IMAGE:-$(read_env_var CAMERA_ONNX_RUNTIME_IMAGE)}"
  local prebuilt="${CAMERA_ONNX_PREBUILT_IMAGE-nomad375/bms-onnx-xnnpack:ort-1.31.1-arm64}"
  if [[ "$image" == "bms-onnx-xnnpack:local" && -n "$prebuilt" && "$(uname -m)" =~ ^(aarch64|arm64)$ ]]; then
    # Prefer the published image unless only a locally compiled fallback exists.
    if docker image inspect "$prebuilt" >/dev/null 2>&1 || ! docker image inspect "$image" >/dev/null 2>&1; then
      image="$prebuilt"
    fi
  fi
  printf '%s\n' "${image:-onnx-cpu}"
}

# Prepare the optional XNNPACK ONNX Runtime wheel image before camera analysis
# images are built from it. A shell value overrides .env, as in Docker Compose.
# Remove the image (docker image rm bms-onnx-xnnpack:local) to force a rebuild.
bms_ensure_camera_onnx_runtime() {
  local image
  image="$(bms_camera_onnx_runtime_image)"
  if [[ "$image" == "onnx-cpu" ]]; then
    return 0
  fi
  if [[ "$(bms_image_source)" == "pull" ]] \
    && docker pull nomad375/bms-camera-analysis:latest >/dev/null 2>&1; then
    # The prebuilt camera-analysis image already contains ONNX Runtime with XNNPACK.
    return 0
  fi
  if docker image inspect "$image" >/dev/null 2>&1; then
    echo ">>> ONNX Runtime image present: $image"
    return 0
  fi
  if [[ "$image" != "bms-onnx-xnnpack:local" ]]; then
    echo ">>> Pulling ONNX Runtime image: $image"
    if docker pull "$image"; then
      return 0
    fi
    local configured="${CAMERA_ONNX_RUNTIME_IMAGE:-$(read_env_var CAMERA_ONNX_RUNTIME_IMAGE)}"
    if [[ "$configured" != "bms-onnx-xnnpack:local" ]]; then
      echo "ERROR: CAMERA_ONNX_RUNTIME_IMAGE=$image could not be pulled." >&2
      return 1
    fi
    # The published image stands in for bms-onnx-xnnpack:local; compile that instead.
    echo ">>> Published image unavailable; compiling bms-onnx-xnnpack:local instead."
    image="bms-onnx-xnnpack:local"
  fi
  echo ">>> Building $image once: compiling ONNX Runtime with XNNPACK."
  echo ">>> This is a one-time step and can take a long time on a Raspberry Pi."
  docker build --builder default -f Dockerfile.camera-onnx-xnnpack -t "$image" .
}

bms_restart_service() {
  "${COMPOSE[@]}" restart "$1"
}

bms_logs() {
  if [[ "${1:-}" == "" ]]; then
    "${COMPOSE[@]}" logs -f
    return
  fi
  "${COMPOSE[@]}" logs -f "$1"
}
