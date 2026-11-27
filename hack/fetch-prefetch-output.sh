#!/usr/bin/env bash
# Download the files the Dockerfile reads from the Hermeto output directly, as Hermeto does in
# Konflux, for building the image outside Konflux:
#
#   hack/fetch-prefetch-output.sh /tmp/prefetch-output
#   podman build -v /tmp/prefetch-output:/prefetch/output:Z -t pipeline-migration-tool-runner .
set -euo pipefail

out_dir=${1:?usage: $0 <output directory>}
repo_root="$(dirname "$0")/.."
srpms=(bash)

download() {
    local url=$1 checksum=$2 dest=$3
    mkdir -p "$(dirname "$dest")"
    curl -fsSL --retry 5 --retry-all-errors -o "$dest" "$url"
    echo "${checksum#sha256:}  $dest" | sha256sum -c -
}

# Prints "<url> <algorithm:hash> <filename>" for every artifact
awk '
    /^  - download_url:/ { url = $3 }
    /^    checksum:/ { checksum = $2 }
    /^    filename:/ { print url, checksum, $2 }
' "$repo_root/artifacts.lock.yaml" | while read -r url checksum filename; do
    download "$url" "$checksum" "$out_dir/deps/generic/$filename"
done

# Prints "<name> <url> <algorithm:hash> <arch> <repoid>" for every SRPM, stored by Hermeto under
# deps/rpm/<arch>/<repoid>/
awk '
    function flush() {
        if (name != "") print name, url, checksum, arch, repoid
        name = url = checksum = repoid = ""
    }
    /^- arch:/ { flush(); arch = $3; in_source = 0; next }
    /^  [a-z_]+:/ { flush(); in_source = ($1 == "source:"); next }
    !in_source { next }
    /^  - url:/ { flush(); url = $3 }
    /^    repoid:/ { repoid = $2 }
    /^    checksum:/ { checksum = $2 }
    /^    name:/ { name = $2 }
    END { flush() }
' "$repo_root/rpms.lock.yaml" | while read -r name url checksum arch repoid; do
    for wanted in "${srpms[@]}"; do
        if [ "$name" = "$wanted" ]; then
            download "$url" "$checksum" "$out_dir/deps/rpm/$arch/$repoid/$(basename "$url")"
        fi
    done
done
