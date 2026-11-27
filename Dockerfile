FROM quay.io/konflux-ci/task-runner:4.0.0@sha256:ab7440e1101af1ff0418e16badede2f1590664d3189099030bf3f782371bd9da AS task-runner

FROM quay.io/konflux-ci/rust-builder:1.94.1@sha256:8e84d5507f664cd2d3c6dfa1ad5ac33c3fd13480d6571c4ec1b9c3d26a28f0bc AS rust-builder

FROM registry.access.redhat.com/ubi10/python-312-minimal:10.3-1795233144@sha256:8ebb48643da2280b7897b0f618b425d9b5ae417a7b398bb529627d23f3849607 AS base
USER 0
RUN microdnf install -y --nodocs --setopt=install_weak_deps=0 gcc && microdnf clean all
WORKDIR /src
COPY requirements.txt requirements-build.txt ./
COPY --from=rust-builder /usr/local/share/rust /usr/local/share/rust
ENV PATH="/usr/local/share/rust/bin:${PATH}"

# Use pip from the base image to install the requirements.
# The bundled pip is older than the one in the base image and does not include this:
# https://github.com/pypa/pip/pull/12449
# So the build fails with missing wheel package when installing oras from requirements.txt which does
# not have `build-system` metadata in pyproject.toml.
RUN python3.12 -m venv --without-pip /venv && pip --python=/venv/bin/python install --no-cache-dir -r requirements.txt
COPY . .
RUN pip --python=/venv/bin/python install --no-cache-dir .

FROM registry.access.redhat.com/ubi10/ubi-minimal:10.3-1796082554@sha256:efc1809513c1aa04dd47391d475daef594d386c9f7400a2d35ec0e8a3a25f257 AS bash-build
USER 0
RUN microdnf install -y --nodocs --setopt=install_weak_deps=0 \
        autoconf gcc gnupg2 make ncurses-devel rpm-build redhat-rpm-config && \
    microdnf clean all
COPY hack/build-bash-from-srpm.sh /tmp/
RUN /tmp/build-bash-from-srpm.sh /usr/local/bin/bash

FROM registry.access.redhat.com/ubi10/ubi-minimal:10.3-1796082554@sha256:efc1809513c1aa04dd47391d475daef594d386c9f7400a2d35ec0e8a3a25f257 AS runtime
LABEL maintainer="Red Hat"
LABEL io.k8s.display-name="pipeline-migration-tool"
LABEL io.openshift.tags="konflux, pipeline-migration-tool, cli"
LABEL summary="pipeline-migration-tool"
LABEL name="pipeline-migration-tool"
LABEL com.redhat.component="pipeline-migration-tool"

USER 0

RUN microdnf install -y --nodocs --setopt=install_weak_deps=0 jq python3 skopeo && \
    microdnf clean all && rm -rf /var/lib/dnf

COPY --from=bash-build /usr/local/bin/bash /usr/local/bin/bash

COPY --from=task-runner /usr/local/bin/yq /usr/bin/yq

COPY --from=base /venv /venv
COPY LICENSE /licenses/
RUN ln -s /venv/bin/pipeline-migration-tool /usr/local/bin/pipeline-migration-tool && \
    ln -s /venv/bin/pmt /usr/local/bin/pmt

USER 1001

ENTRYPOINT [ "/usr/local/bin/pipeline-migration-tool" ]
