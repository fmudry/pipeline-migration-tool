#!/usr/bin/env bash
# Build bash from the Red Hat bash SRPM with process substitution implemented via named pipes
# instead of /dev/fd, because the migration script sandbox has no /proc.
#
# Builds with the spec file of the SRPM, so the Red Hat patches and build flags apply.
#
#   hack/build-bash-from-srpm.sh <installed bash path>
set -euo pipefail

dest=${1:?usage: $0 <installed bash path>}

topdir=$(mktemp -d)
cd "$topdir"
microdnf download --source --enablerepo='*-source-rpms' --setopt='*-source-rpms.gpgcheck=0' bash
rpm -i --define '_pkgverify_level signature' --define "_topdir $topdir" bash-*.src.rpm

spec=SPECS/bash.spec
# The spec deletes the pre-generated parser (y.tab.*) so make regenerates it with bison, which is
# not installed. Touching the files instead makes make treat the shipped parser as up to date.
sed -i 's/^rm y\.tab\.\*$/touch y.tab.*/' "$spec"
grep -qx 'touch y.tab.\*' "$spec" || { echo "$spec: 'rm y.tab.*' not found" >&2; exit 1; }
bash_cv_dev_fd=absent rpmbuild -bc --nodeps --without tests --define "_topdir $topdir" "$spec"
install -m 0755 BUILD/bash-*/bash "$dest"

rm -rf "$topdir"
