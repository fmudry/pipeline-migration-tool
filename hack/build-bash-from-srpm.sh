#!/usr/bin/env bash
# Build bash from the Red Hat bash SRPM with process substitution implemented via named pipes
# instead of /dev/fd, because the migration script sandbox has no /proc.
#
# Applies the patches the way the spec's %prep does (upstream patch levels, then the Red Hat
# patches in spec order) and builds with the spec's preprocessor flags.
#
#   hack/build-bash-from-srpm.sh <directory containing bash-*.src.rpm> <installed bash path>
set -euo pipefail

srpm_dir=${1:?usage: $0 <directory containing bash-*.src.rpm> <installed bash path>}
dest=${2:?usage: $0 <directory containing bash-*.src.rpm> <installed bash path>}

mapfile -t srpms < <(find "$srpm_dir" -name 'bash-[0-9]*.src.rpm')
if [ "${#srpms[@]}" -ne 1 ]; then
    echo "expected exactly one bash SRPM in $srpm_dir, found: ${srpms[*]:-none}" >&2
    exit 1
fi

topdir=$(mktemp -d)
rpm -i --define "_topdir $topdir" "${srpms[0]}"
spec="$topdir/SPECS/bash.spec"
cd "$topdir/SOURCES"

version=$(sed -n 's/^%define baseversion //p' "$spec")
patchlevel=$(sed -n 's/^%define patchlevel //p' "$spec")
tar xzf "bash-${version}.tar.gz"
cd "bash-${version}"

# The spec generates the PatchN lines of the upstream patch levels
for i in $(seq 1 "$patchlevel"); do
    patch -s -p1 <"../bash-${version}-patch-${i}.patch"
done

mapfile -t rh_patches < <(awk '/^Patch[0-9]+:/ { print $2 }' "$spec")
for p in "${rh_patches[@]}"; do
    patch -s -p1 <"../$p"
    # make regenerates y.tab.c from a newer parse.y, which needs bison, not in UBI. Apply parse.y
    # hunks to y.tab.c too: they change only C code bison copies verbatim, patch fails otherwise.
    if grep -qE '^\+\+\+ \S*parse\.y' "../$p" && ! grep -qE '^\+\+\+ \S*y\.tab\.c' "../$p"; then
        awk '
            /^diff / { in_parse_y = ($NF ~ /(^|\/)parse\.y$/); headers = 2; if (in_parse_y) print; next }
            in_parse_y && headers > 0 && /^(---|\+\+\+) / { sub(/parse\.y/, "y.tab.c"); headers--; print; next }
            in_parse_y { print }
        ' "../$p" | patch -s -p1
    fi
done

autoconf
bash_cv_dev_fd=absent ./configure --without-bash-malloc
make -j"$(nproc)" CPPFLAGS="-D_GNU_SOURCE -DRECYCLES_PIDS $(getconf LFS_CFLAGS)"
install -m 0755 bash "$dest"

rm -rf "$topdir"
