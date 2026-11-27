# Pipeline Migration Tool

Pipeline migration tool is command line tool applying migrations for Konflux pipelines. It also
allows to modify Konflux build pipelines locally.

## Installation

Install with pipx from the main branch:

```bash
pipx install git+https://github.com/konflux-ci/pipeline-migration-tool
```

Or, choose a version from [releases], for example:

```bash
pipx install https://github.com/konflux-ci/pipeline-migration-tool/archive/refs/tags/v0.5.0.tar.gz
```


## Commands

### To apply migrations with `migrate`

Applying migrations is the major feature of pipeline-migration-tool. It auto-discovers migrations
for given task bundle upgrades and applies found migrations to build pipelines. The pipeline can be
either included in a `PipelineRun` definition as `spec.pipelineSpec` or a single `Pipeline`
defintion.

To make it work, migrations must be attached to corresponding task bundles as OCI artifacts,
typically with `oras attach`. Let's go deep dive a bit.

* If a task bundle has a migration, it must be annotated with `dev.konflux-ci.task.has-migration: true`
* A migration must be attached to the bundle with artifact type `text/x-shellscript` and annotated
  with `dev.konflux-ci.task.is-migration: true`.
* A task bundle has only one migration.
* A migration is written as a normal Bash script. Generally, it invokes `yq` to modify the pipelines.

Document [Task Migration] of konflux-ci/build-definitions describes the migrations in detail.
build-definitions provides a rich tool chain and CI for creation, validation and ensuring migrations
are available to pipeline-migration-tool.

pipeline-migration-tool is configured in Konflux Mintmaker as a Renovate post-upgrade command and
Renovate is responsible for invoke migration tool properly. Then, in general, it is unnecessary for
Konflux users to run `migrate` by themselves.

To apply migrations, run command:

```bash
cd path/to/repo
pmt migrate -u '<upgrades>'
```

`upgrades` is a JSON string encoded from a list of mappings. Each mapping includes data for a
single task bundle upgrade, for example:

```jsonc
[
  {
    "depName": "quay.io/konflux-ci/tekton-catalog/task-init",
    "currentValue": "0.1",
    "currentDigest": "sha256:...",
    "newValue": "0.1",
    "newDigest": "sha256:...",
    "packageFile": ".tekton/component-name-pull.yaml",
    "parentDir": ".tekton",
    "depTypes": ["tekton-bundle"]
  },
  // ...
]
```

The field names map to the [Renovate template fields] directly:

* `depName`: `{{depName}}`
* `currentValue`: `{{currentValue}}`
* `currentDigest`: `{{currentDigest}}`
* `newValue`: `{{newValue}}`
* `newDigest`: `{{newDigest}}`
* `packageFile`: `{{packageFile}}`
* `parentDir`: `{{parentDir}}`
* `depTypes`: `{{depTypes}}`

To generate the list, handlebars built-in `each` helper of Renovate is used.

### Manual task bundles updates

Use `--new-bundle` argument to do manual bundles updates:

```bash
pmt migrate \
--new-bundle quay.io/konflux-ci/tekton-catalog/task-push-dockerfile-oci-ta:0.1@sha256:08bba4a659ecd48f871bef00b80af58954e5a09fcbb28a1783ddd640c4f6535e \
--new-bundle quay.io/konflux-ci/tekton-catalog/task-init@sha256:4072de81ade0a75ad1eaa5449a7ff02bba84757064549a81b48c28fab3aeca59
```

`--new-bundle` accepts a full bundle reference with both tag and digest.

By default, `migrate` searches Pipeline/PipelineRun YAML files from directory `.tekton/`. Alternatively, use `--pipeline-file` to specify a specific one.

### Restricting image organizations with `--allowlist`

Images must come from `quay.io`. Use `--allowlist` to further restrict which image repositories
are accepted. Each value is **a glob pattern** matched against the image repository (Renovate
`depName`): `*` matches within a single path segment (no `/`) and `**` matches any characters including `/`. The option
can be specified multiple times. If omitted, all `quay.io` images are accepted.

```bash
pmt migrate -u '<upgrades>' \
  --allowlist 'quay.io/konflux-ci/tekton-catalog/**' \
  --allowlist 'quay.io/app-team/**'
```

In the above example, only images from `quay.io/konflux-ci/tekton-catalog/` and `quay.io/app-team/` are handled.
Individual image repositories can also be specified:

```bash
pmt migrate -u '<upgrades>' --allowlist 'quay.io/konflux-ci/tekton-catalog/task-init'
```

> [!NOTE]
> Use `**` to match any depth of sub-paths (e.g. `quay.io/konflux-ci/**`).
> Use `*` to match a single path segment (e.g. `quay.io/konflux-ci/tekton-catalog/*`).
> A pattern without wildcards matches only the exact image repository name.

### Migration script sandbox

Migration scripts are downloaded from registries. They are normally trusted, but a compromised or
buggy script must not be able to harm the host, so `migrate` runs each one in a rootless `crun`
container built from the runner image, which is the PMT image built from the `Dockerfile`. The
environment variable `PMT_SANDBOX` selects the policy:

- `auto` (default): use the sandbox when `crun` and `crane` are installed, otherwise warn and run
  the scripts directly on the host.
- `on`: require the sandbox.
- `off`: never use the sandbox.

`PMT_RUNNER_IMAGE` overrides the runner image, which defaults to the image of the running
`pmt` version.

Inside the sandbox, a migration script:

- runs as `bash <script> <pipeline file>`. The pipeline file is a copy in a private, writable work
  directory, which is also the working directory. The original file is updated only when the
  script succeeds, and only with a regular file.
- sees only `PATH`, `HOME`, `PMT_API_VERSION` and `PMT_IN_MIGRATION` in its environment, as
  set by `pmt migrate`.
- has no `/proc`, so `/proc/self/...`, `/dev/stdin` and `/dev/fd/...` do not exist. Bash process
  substitution `<(...)` works.
- can write only to the work directory, `/tmp` and `HOME`.
- can use only the tools of the runner image: `bash`, `pmt`, `yq`, `jq`, `python3`, coreutils,
  `find`, `awk`, `grep` and `sed`.
- has network access.

### Test a migration script in the sandbox with `run-migration`

`run-migration` runs a migration script on a pipeline file in the sandbox exactly as `migrate`
does, whatever `PMT_SANDBOX` is set to. Task repositories use it to check their migration scripts
before releasing them:

```bash
pmt run-migration task/hello/0.2/migrations/0.2.1.sh .tekton/component-pull-request.yaml
```

The script output is written to stdout. The exit status is the one of the script, except:

- `1`: the script left no usable pipeline file (removed it or replaced it by a symlink), or exited
  with `124` or `125` itself.
- `124`: the script did not finish within `--timeout` seconds (default 600).
- `125`: the sandbox cannot be used on this machine, e.g. `crun` is missing or user namespaces are
  not allowed. This is not a problem of the script.

### Add a task to build pipeline with `add-task`

Sub-command `add-task` provides rich options to add a task via bundle reference to build pipelines in local
Component repositories. Let's take the task `sast-coverity-check` as an example to see a few
command usages:

> [!NOTE]
> Tasks are added via bundle reference. For `quay.io`, you can provide just a tag, and the tool will automatically resolve the digest.
> For all other registries, a full reference (tag + digest) is required.

* Add task using a tag (digest is resolved automatically for quay.io):

  ```bash
  pmt add-task quay.io/konflux-ci/tekton-catalog/task-sast-coverity-check:0.1
  ```

* Add task with latest bundle to pipelines from inside a repository:

  ```bash
  pmt add-task quay.io/konflux-ci/tekton-catalog/task-sast-coverity-check:0.1@sha256:...
  ```

  where `./.tekton/` is the default location to search pipelines.

* Add task to multiple locations:

  ```bash
  pmt add-task quay.io/konflux-ci/tekton-catalog/task-sast-coverity-check:0.1@sha256:... \
    /path/to/repo1/pipeline.yaml /path/to/repo2/pipeline-run.yaml ...
  ```

* Specify an alternative name for the task configured in the pipeline:

  ```bash
  pmt add-task quay.io/konflux-ci/tekton-catalog/task-sast-coverity-check:0.1@sha256:... \
    /path/to/repo1/pipeline.yaml /path/to/repo2/pipeline-run.yaml ... \
    --pipeline-task-name sast-coverity-check
  ```

Get more information by `pmt add-task -h`

### To modify Konflux pipelines with `modify`

Sub-command `modify` provides rich options to modify existing pipeline/pipeline runs YAML files,
mainly for automatic migrations.
This command is designed to do as minimal as possible changes to the file,
making the minimal git diff output, compared for example with `yq -i` command that may change
the structure of the whole YAML file.

pipeline-migration-tool (`pmt` command) is configured in Konflux Mintmaker to allow usage in migrations.

* Example of adding new parameter:

with yq (discouraged):

```bash
  yq -i "(.spec.tasks[] | select(.name == \"sast-coverity-check\")).params += \
    [{\"name\": \"image-url\", \"value\": \"$image_url_value\"}]" "$pipeline_file"
```

the same with `pmt modify`:

```bash
  pmt modify -f "$pipeline_file" task sast-coverity-check add-param image-url "$image_url_value"
```

#### Dry-run

`--dry-run` prints a unified diff of the changes that would be made and leaves
the original pipeline file unchanged. It applies to all `modify` subcommands.

```bash
  pmt modify --dry-run -f "$pipeline_file" task sast-coverity-check add-param image-url "$image_url_value"
```

Get more information about supported resources by `pmt modify -h`, and supported commands
for the given resource by `pmt modify RESOURCE -h` (for example `pmt modify task -h`).

#### Modifying tasks

The `pmt modify task` command contains a number of subcommands for specific task modifications. Some
of those modifications are described below.

##### rename

The `rename` subcommand will rename a given task. It will also update all `runAfter` references to the
task with the new task name. The optional parameter `--task-ref-name` sets the bundle name as well.

```bash
  pmt modify task old-name rename new-name
```

##### set-bundle

The `set-bundle` subcommand will set the value of the bundle for the given task. Unlike `pmt-migrate`, the
new bundle value does not have to share a repo and image name with the current bundle. The optional parameter
`--task-ref-name` sets the bundle name as well

```bash
  pmt modify task old-task set-bundle quay.io/sample-repo/sample-bundle@sha256:a12c9... --task-ref-name bundle-name
``` 

#### Modifying pipelines

The `pmt modify pipeline` command supports adding and removing pipeline-level parameters and results.

##### add-param

Add a parameter to the pipeline. If the parameter already exists, this is a no-op.
The `--default` option is required (see [Limitations](#limitations)).

```bash
pmt modify pipeline add-param --default "" --description "Git repository URL" git-url
```

Options:
- `--type`: Parameter type (`string` or `array`). Defaults to `string`.
- `--description`: Parameter description. Defaults to an empty string. Multiline descriptions are
  added as YAML literal strings.
- `--default` (**required**): Default value. For array type, specify elements as a JSON array
  (e.g. `'["val1","val2"]'`). An empty string `""` is interpreted as an empty array.

##### remove-param

Remove a parameter from the pipeline.

```bash
pmt modify pipeline remove-param git-url
```

##### add-result

Add a result to the pipeline. If the result already exists, this is a no-op.

```bash
pmt modify pipeline add-result \
    --description "Image digest" \
    'IMAGE_DIGEST=$(tasks.build.results.IMAGE_DIGEST)'
```

For array results, the value can be a JSON array:

```bash
pmt modify pipeline add-result --type array \
    'IMAGES=["$(tasks.foo.results.bar)","$(tasks.spam.results.egg)"]'
```

For object results, the value can be a JSON object:

```bash
pmt modify pipeline add-result --type object \
    'BUILD_OUTPUT={"image_url":"$(tasks.build.results.IMAGE_URL)"}'
```

Options:
- `--type`: Result type (`string`, `array`, or `object`). Defaults to `string`.
- `--description`: Result description. Defaults to an empty string. Multiline descriptions are
  added as YAML literal strings.

##### remove-result

Remove a result from the pipeline.

```bash
pmt modify pipeline remove-result IMAGE_DIGEST
```

#### Unsupported resource?

When resource you need is not supported by `pmt modify` you can use `generic` subcommand
which processes raw YAML text without semantic validation but tries to keep minimal changes
done to the YAML file.

It's not recommended to use this subcommand if specific resource subcommand exists.

Sub-command `generic` supports following operations: `insert`, `replace`, and `remove`.

Each operation requires a YAML path to the target item.
Yaml path is sequence of indexes (compatible with `yq`'s `path` function):

```yaml
- spec
- tasks
- 5
```

Also singleline notation using YAML flow style can be used:`["spec", "tasks", 5]`.
Item to be updated must be sequence or map type.

Example using yq:
```bash
    pmt modify \\
      -f .tekton/pr.yaml \\
      generic remove \\
      "$(yq '.spec.pipelineSpec.tasks[] | select(.name == "prefetch-dependencies") | \\
         path' .tekton/pr.yaml)"
```

#### Limitations

* **`add-param` requires `--default`**: The tool operates on individual files and cannot discover
  separate `PipelineRun` files that reference a `Pipeline` via `pipelineRef`. A Tekton parameter
  without a default is "required", meaning the `PipelineRun` must supply a value. Since the tool cannot
  add values to referencing `PipelineRun` files, omitting the default would create an unsatisfied
  required parameter. Requiring `--default` avoids this: a parameter with a default is never
  "required" in Tekton, so no `PipelineRun` breaks from a missing value.

#### Known issues

Subcommand `modify` has following known issues

* Indentation of inline comment may not be preserved when value on the same line us updated
Example when value change:

```yaml
key: value  # comment
```

```yaml
key: replaced-value      # comment
```

* YAML Flow style has limited support, to ensure safe modification,
 flow style will be regenerated to block style on affected keys.

For example, adding item `{"item": "test"}` into flow style list:

```yaml
---
start:
  flow: [{item: one, ...}, {item: two, ...}]
```

will result into:

```yaml
---
start:
  flow:
  - {item: one, ...}
  - {item: two, ...}
  - item: test
```

### Command structure API versions

`pmt` supports two command structures, selected by the environment variable `PMT_API_VERSION`.
The sections above describe API version 1, which is the default, so already released migration
scripts keep working unchanged.

API version 2 groups operations by the resource they modify:

| API version 1 | API version 2 |
|---|---|
| `pmt add-task BUNDLE [FILE...]` | `pmt task [-f FILE] add BUNDLE` |
| `pmt add-task BUNDLE -f` | `pmt task add BUNDLE --finally` |
| `pmt modify -f F task N add-param P V` | `pmt task -f F -n N add-param P V` |
| `pmt modify -f F task N remove-param P` | `pmt task -f F -n N remove-param P` |
| `pmt modify -f F task N matrix-add-param P V` | `pmt task -f F -n N add-matrix-param P V` |
| `pmt modify -f F task N matrix-remove-param P` | `pmt task -f F -n N remove-matrix-param P` |
| `pmt modify -f F task N rename NEW` | `pmt task -f F -n N rename NEW` |
| `pmt modify -f F task N set-bundle B` | `pmt task -f F -n N set-bundle B` |
| `pmt modify -f F pipeline OPERATION ...` | `pmt pipeline -f F OPERATION ...` |
| `pmt modify -f F generic OPERATION ...` | `pmt generic -f F OPERATION ...` |

`-f`/`--file` and `--dry-run` are options of `task`, `pipeline` and `generic`, so they precede
the operation. Likewise, `task` selects the targeted pipeline task by its `-n`/`--name` option,
required by all task operations except `add`. `migrate` and `format` are the same in both versions.

#### Opting into API version 2

A migration script opts into API version 2 by setting the variable in its own process:

```bash
#!/usr/bin/env bash
pipeline=$1
export PMT_API_VERSION=2
pmt task -f "$pipeline" -n clone add-param git-url "https://github.com/org/app"
```

The choice applies only to the script that sets it. `pmt migrate` runs every migration script
with `PMT_API_VERSION=1`, overriding any value set in its own environment, so a script that does
not set the variable always uses API version 1. Scripts using different API versions can be
applied in the same `migrate` run (e.g. when an old script uses the default v1, but a new script
can use v2).

Declare the API version once, at the top of the script, with a literal value as shown above.
`pmt migrate` reads the declaration from the script text and logs it before running the script,
e.g. `(pmt API version 2)` or `(pmt API version 1, default)`. When `pmt` is run directly, e.g.
`PMT_API_VERSION=2 pmt task ...` in a terminal, it logs the API version it uses and where it comes
from: `Using CLI API version 2 (set by PMT_API_VERSION)`.

#### Operations available only in API version 2

##### remove-matrix

Remove the whole `matrix` block from a task, together with everything it contains, such as its
`params`. If the task has no matrix, this is a no-op.

```bash
PMT_API_VERSION=2 pmt task -f "$pipeline_file" -n clair-scan remove-matrix
```

To remove a single matrix parameter, use `remove-matrix-param` instead.

## Development environment management

* Create a virtual environment: `make venv/create`
* Re-create the virtual environment: `make venv/recreate`
* Update requirements after adding dependencies: `make deps/compile`
* Upgrade dependencies: `make deps/upgrade`

> [!NOTE]
> If you create a virtual environment by yourself, please ensure create it with
> python3.12 explicitly: `python3.12 -m venv .venv`
>
> When contributing dependency changes, open pull requests for adding and
> upgrading dependencies separately.

## Run tests

```bash
make venv/create
source .venv/bin/activate
tox
```

The sandbox e2e tests in `tests/sandbox_e2e/` run the sandbox for real. They are skipped unless
`PMT_SANDBOX_E2E=1` is set, and need `crun` and `crane` in `PATH`, unprivileged user namespaces
and a runner image:

```bash
PMT_SANDBOX_E2E=1 PMT_RUNNER_IMAGE=<runner image> tox -e py312 -- tests/sandbox_e2e
```

## Integration test

pipeline-migration-tool relies on task bundles are annotated and migrations are attached properly.
This integration test sets up a testing environment, inside which tasks are built and pushed by the
`build-and-push.sh` script.

Prerequisite:

- A local clone of [konflux-ci/build-definitions] and checkout to `main` branch.
- Create public image repositories `task-clone` and `task-lint` under specified `QUAY_NAMESPACE`.
- Log into Quay.io in order to make `tkn-bundle-push` work.

For different test scenarios, the task bundles can be customized by setting `RECIPE` environment
variable for `hack/integration-test/setup.sh`. A recipe is a multi-lines text and each line consists
of three fields in order, task name, task version, and marker indicating whether the task bundle
build should have a migration. For example:

```bash
RECIPE="
clone 0.3 M
lint 0.3 -
"
```

Example steps to run the test:

```bash
python3 -m venv venv
source ./venv/bin/activate
python3 -m pip install -r requirements.txt
python3 -m pip install -e .

git checkout -b <test branch>  # setup.sh commits changes to the repo

# Empty the image repositories of task-clone and task-lint

# Log in to quay.io

# For example, QUAY_NAMESPACE="mytestworkload" results in images like quay.io/mytestworkload/task-*
BUILD_DEFS_REPO="<absolute path to build-definitions>" \
QUAY_NAMESPACE="<quay namespace passed to build-definitions/hack/build-and-push.sh>" \
./hack/integration-test/setup.sh

cd ./hack/integration-test/app
pmt migrate -u "$(cat /tmp/pmt-test-upgrades.txt)"

# Check if the tool works as expected.
```

## Make a release

### Versioning

Releases are versioned in the form of `major.minor.patch`.

- Major version remains 0.
- Minor version is incremented when new feature and backward incompatible changes are introduced.
- Patch version is incremented when backward compatible changes are introduced.

For example:

- Code refactor: `++patch`
- Non-code change: `++patch`
- Add a new command line argument: `++minor`
- A bug fix that does not introduce changes to the original behavior and command line interface:
  `++patch`, otherwise `++minor`

### Release process

Follow these steps to release the container image and publish the GitHub release so MintMaker
can pick it up. Version `0.4.2` is used as an example.

1. Determine what has changed since the last release and choose the next version.
2. Synchronize with the `main` branch and check out a release branch, such as `release-0.4.2`.
3. Update the root `VERSION` file, commit the change with the title `Release 0.4.2`, and open
   a pull request.
4. Review and merge the pull request. Merging triggers a Konflux on-push pipeline, which
   automatically releases the version when the `VERSION` file changes on `main`. This creates
   an image in the [quay.io repository](https://quay.io/repository/konflux-ci/pipeline-migration-tool-runner?tab=tags).
5. Wait until the image for the new version is present in the Quay repository linked above
   before publishing the GitHub release.
6. Go to the
   [new GitHub release page](https://github.com/konflux-ci/pipeline-migration-tool/releases/new).
7. Create a tag in the form `v{version}`, such as `v0.4.2`, and ensure the target is `main`.
8. Click `Generate release notes` and refine the release notes if necessary.
9. Check `Set as the latest release` and click `Publish release`.

Then, Renovate will send an update pull request to [konflux-ci/mintmaker-renovate-image]
automatically in order to upgrade pipeline-migration-tool to the new version.

Post-release steps:

- Linking the Renovate update pull request to the release story is highly recommended.
- If there is no release story for the new release, optionally link it to the major feature
  or bugfix JIRA issue.
- Open a pull request to MintMaker [Renovate configuration] when necessary
  to use the new command line interface.

### Run script alternatively

The helper updates `VERSION`, opens the version-bump pull request, and publishes the GitHub release.
It does not trigger or wait for a Konflux release. Run the following commands in order, completing
the container image release after the pull request is merged:

```bash
./hack/make-release.sh make_release_for_review version issue-key
# Once pull request gets approved, it can be either merged via GitHub web UI or the following step
./hack/make-release.sh merge_and_publish_release version
```

> [!NOTE]
> If customization is required based on the auto-generated notes, please do manual release creation
  via repository Releases page.

## License

Copyright 2024.

Licensed under the Apache License, Version 2.0 (the "License");
you may not use this file except in compliance with the License.
You may obtain a copy of the License at

    http://www.apache.org/licenses/LICENSE-2.0

Unless required by applicable law or agreed to in writing, software
distributed under the License is distributed on an "AS IS" BASIS,
WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
See the License for the specific language governing permissions and
limitations under the License.


[releases]: https://github.com/konflux-ci/pipeline-migration-tool/releases
[konflux-ci/mintmaker-renovate-image]: https://github.com/konflux-ci/mintmaker-renovate-image
[Task Migration]: https://github.com/konflux-ci/build-definitions/?tab=readme-ov-file#task-migration
[Renovate template fields]: https://docs.renovatebot.com/templates/#other-available-fields
[Renovate configuration]: https://github.com/konflux-ci/mintmaker/blob/main/config/renovate/renovate.json
[konflux-ci/build-definitions]: https://github.com/konflux-ci/build-definitions
