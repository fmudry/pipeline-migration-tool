FROM quay.io/konflux-ci/rust-builder:1.94.1@sha256:8e84d5507f664cd2d3c6dfa1ad5ac33c3fd13480d6571c4ec1b9c3d26a28f0bc AS rust-builder
# need to use ubi9 images as rust needs gcc and ubi9 has it installed
FROM registry.access.redhat.com/ubi9/python-312:latest@sha256:5a0471c98fc10017d011c16b7615cd1d7f157d796f89eb4900ca0dc6c87384cf AS base
USER 0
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

FROM registry.access.redhat.com/ubi9/python-312-minimal:9.9-1795231781@sha256:3c3413652c3cf6aab00587926949ca8884f06b7d28dbbe69508e29aade34e2fe AS runtime
LABEL maintainer="Red Hat"
LABEL io.k8s.display-name="pipeline-migration-tool"
LABEL io.openshift.tags="konflux, pipeline-migration-tool, cli"
LABEL summary="pipeline-migration-tool"
LABEL name="pipeline-migration-tool"
LABEL com.redhat.component="pipeline-migration-tool"

COPY --from=base /venv /venv
USER 0
COPY LICENSE /licenses/
RUN ln -s /venv/bin/pipeline-migration-tool /usr/local/bin/pipeline-migration-tool && \
    ln -s /venv/bin/pmt /usr/local/bin/pmt

USER 1001

ENTRYPOINT [ "/usr/local/bin/pipeline-migration-tool" ]
