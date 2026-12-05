#!/usr/bin/env bash
set -euo pipefail

: "${RUNNER_TEMP:?RUNNER_TEMP is required}"
: "${GITHUB_PATH:?GITHUB_PATH is required}"
: "${GITHUB_ENV:?GITHUB_ENV is required}"
: "${KUBE_CONFIG_DATA:?KUBE_CONFIG_DATA is required}"

# Preserve the versions used by the existing deployment action. Upgrade kubectl
# separately against the cluster version; do not silently select latest.
kubectl_version="${KUBECTL_VERSION:-v1.22.0}"
authenticator_version="${IAM_VERSION:-0.6.11}"
[[ "$kubectl_version" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]
[[ "$authenticator_version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
case "$(uname -m)" in
  x86_64) arch=amd64 ;;
  aarch64|arm64) arch=arm64 ;;
  *) echo 'Unsupported runner architecture' >&2; exit 1 ;;
esac

umask 077
tool_dir="$(mktemp -d "$RUNNER_TEMP/obf-deploy-tools.XXXXXX")"
cd "$tool_dir"
download() {
  curl --fail --show-error --silent --location --retry 3 \
    --connect-timeout 10 --max-time 120 --output "$2" "$1"
}

kubectl_url="https://dl.k8s.io/release/$kubectl_version/bin/linux/$arch/kubectl"
download "$kubectl_url" kubectl
download "$kubectl_url.sha256" kubectl.sha256
printf '%s  kubectl\n' "$(cat kubectl.sha256)" | sha256sum --check --strict

authenticator_asset="aws-iam-authenticator_${authenticator_version}_linux_${arch}"
authenticator_url="https://github.com/kubernetes-sigs/aws-iam-authenticator/releases/download/v${authenticator_version}"
download "$authenticator_url/$authenticator_asset" "$authenticator_asset"
download "$authenticator_url/authenticator_${authenticator_version}_checksums.txt" authenticator-checksums.txt
awk -v asset="$authenticator_asset" '$2 == asset { print }' authenticator-checksums.txt | sha256sum --check --strict
mv "$authenticator_asset" aws-iam-authenticator
chmod 700 kubectl aws-iam-authenticator

kubeconfig="$tool_dir/kubeconfig"
trap 'rm -f -- "$kubeconfig"' ERR
printf '%s' "$KUBE_CONFIG_DATA" | base64 --decode > "$kubeconfig"
test -s "$kubeconfig"
printf '%s\n' "$tool_dir" >> "$GITHUB_PATH"
printf 'KUBECONFIG=%s\n' "$kubeconfig" >> "$GITHUB_ENV"
./kubectl version --client=true --short
./aws-iam-authenticator version
