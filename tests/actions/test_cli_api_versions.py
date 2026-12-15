import argparse
import logging
import re
import shutil
from pathlib import Path

import pytest
import responses

from pipeline_migration.api_version import ENV_API_VERSION, ENV_IN_MIGRATION, ApiVersion
from pipeline_migration.actions.modify.task import subcmd_description
from pipeline_migration.cli import build_parser, entry_point
from tests.actions.test_add_task_cli import (
    BUNDLE_REF,
    TASK_NAME,
    TEST_TASK_VALUES,
    VerifyUpdatedPipeline,
    mock_get_bundle_image_manifest,
    mock_get_digest_for_specific_tag,
)


def subcommands(parser: argparse.ArgumentParser) -> set[str]:
    actions = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    return set(actions[0].choices)


def run_pmt(monkeypatch, api_version: str | None, *args: str) -> None:
    if api_version is None:
        monkeypatch.delenv(ENV_API_VERSION, raising=False)
    else:
        monkeypatch.setenv(ENV_API_VERSION, api_version)
    monkeypatch.setattr("sys.argv", ["pmt", *args])
    assert entry_point() is None, "pmt command failed"


@pytest.mark.parametrize(
    "api_version,expected",
    [
        (ApiVersion.V1, {"migrate", "add-task", "modify", "format"}),
        (ApiVersion.V2, {"migrate", "task", "pipeline", "generic", "format"}),
    ],
)
def test_subcommands_of_api_version(api_version, expected):
    assert subcommands(build_parser(api_version)) == expected


def test_default_to_api_v1(monkeypatch, capsys):
    monkeypatch.delenv(ENV_API_VERSION, raising=False)
    monkeypatch.setattr("sys.argv", ["pmt", "--help"])
    with pytest.raises(SystemExit):
        entry_point()
    out = capsys.readouterr().out
    assert "{migrate,add-task,modify,format}" in out
    assert "API version 1" in out


@pytest.mark.parametrize(
    "api_version,expected",
    [
        pytest.param(None, "Using CLI API version 1 (default)", id="default"),
        pytest.param("1", "Using CLI API version 1 (set by PMT_API_VERSION)", id="v1"),
        pytest.param("2", "Using CLI API version 2 (set by PMT_API_VERSION)", id="v2"),
    ],
)
def test_log_api_version(api_version, expected, monkeypatch, caplog, tmp_path):
    monkeypatch.delenv(ENV_IN_MIGRATION, raising=False)
    if api_version is None:
        monkeypatch.delenv(ENV_API_VERSION, raising=False)
    else:
        monkeypatch.setenv(ENV_API_VERSION, api_version)
    monkeypatch.setattr("sys.argv", ["pmt", "format", str(tmp_path)])
    caplog.set_level(logging.INFO)
    entry_point()
    assert caplog.text.count("Using CLI API version") == 1
    assert expected in caplog.text


def test_do_not_log_api_version_inside_migration_script(monkeypatch, caplog, tmp_path):
    monkeypatch.setenv(ENV_IN_MIGRATION, "1")
    monkeypatch.setenv(ENV_API_VERSION, "2")
    monkeypatch.setattr("sys.argv", ["pmt", "format", str(tmp_path)])
    caplog.set_level(logging.INFO)
    entry_point()
    assert "Using CLI API version" not in caplog.text


def test_do_not_log_api_version_of_migrate(monkeypatch, caplog, tmp_path):
    monkeypatch.delenv(ENV_IN_MIGRATION, raising=False)
    upgrades_file = tmp_path / "upgrades.json"
    upgrades_file.write_text("[]")
    monkeypatch.setattr("sys.argv", ["pmt", "migrate", "-f", str(upgrades_file)])
    caplog.set_level(logging.INFO)
    entry_point()
    assert "Using CLI API version" not in caplog.text


def test_reject_unsupported_api_version(monkeypatch, capsys):
    monkeypatch.setenv(ENV_API_VERSION, "3")
    monkeypatch.setattr("sys.argv", ["pmt", "format"])
    with pytest.raises(SystemExit) as exc_info:
        entry_point()
    assert exc_info.value.code == 2
    assert "PMT_API_VERSION='3' is not supported" in capsys.readouterr().err


@pytest.mark.parametrize(
    "api_version,args",
    [
        pytest.param("1", ["task", "clone", "add-param", "p", "v"], id="v1-has-no-task"),
        pytest.param("1", ["pipeline", "remove-param", "p"], id="v1-has-no-pipeline"),
        pytest.param("2", ["modify", "task", "clone", "add-param", "p", "v"], id="v2-no-modify"),
        pytest.param("2", ["add-task", BUNDLE_REF], id="v2-has-no-add-task"),
        pytest.param(
            "2", ["task", "-n", "clone", "matrix-add-param", "p", "v"], id="v2-renamed-op"
        ),
        pytest.param(
            "1", ["modify", "task", "clone", "remove-matrix"], id="v1-has-no-remove-matrix"
        ),
        pytest.param("1", ["modify", "task", "clone", "remove"], id="v1-has-no-remove"),
        pytest.param(
            "1",
            ["modify", "task", "clone", "add-param", "--if-not-exists", "p", "v"],
            id="v1-has-no-add-param-if-not-exists",
        ),
    ],
)
def test_commands_unavailable_in_other_api_version(api_version, args, monkeypatch):
    monkeypatch.setenv(ENV_API_VERSION, api_version)
    monkeypatch.setattr("sys.argv", ["pmt", *args])
    with pytest.raises(SystemExit) as exc_info:
        entry_point()
    assert exc_info.value.code == 2


class TestTaskTargetingV2:
    """API v2 'pmt task' selects the targeted task by the -n/--name option"""

    @pytest.fixture
    def parser(self) -> argparse.ArgumentParser:
        return build_parser(ApiVersion.V2)

    @pytest.mark.parametrize("name_option", ["-n", "--name"])
    def test_parse_task_name_and_operation(self, parser, name_option):
        args = parser.parse_args(
            ["task", "-f", "a.yaml", "--dry-run", name_option, "clone"]
            + ["add-param", "-t", "array", "p", "v"]
        )
        assert args.task_name == "clone"
        assert args.file_or_dir == ["a.yaml"]
        assert args.dry_run
        assert args.param_name == "p"
        assert args.param_value == ["v"]

    @pytest.mark.parametrize("task_name", ["add", "rename", "set-bundle"])
    def test_operation_names_are_valid_task_names(self, parser, task_name):
        args = parser.parse_args(["task", "-n", task_name, "rename", "new-name"])
        assert args.task_name == task_name
        assert args.new_name == "new-name"

    def test_parse_add_without_task_name(self, parser, monkeypatch):
        monkeypatch.setattr(
            "pipeline_migration.actions.add_task.validate_bundle_ref", lambda value: value
        )
        args = parser.parse_args(["task", "-f", "a.yaml", "add", BUNDLE_REF, "--finally"])
        assert args.task_name is None
        assert args.bundle_ref == BUNDLE_REF
        assert args.add_to_finally
        assert args.file_or_dir == ["a.yaml"]

    @pytest.mark.parametrize(
        "args,error",
        [
            (["task", "add-param", "p", "v"], "operation 'add-param' requires -n/--name"),
            (["task", "-n", "clone", "add", BUNDLE_REF], "operation 'add' does not accept -n"),
            (["task", "-n", "clone"], "required"),
            (["task", "-n", "clone", "unknown-op"], "invalid choice: 'unknown-op'"),
            (["task", "clone", "add-param", "p", "v"], "invalid choice: 'clone'"),
            (["task", "add-param", "-n", "clone", "p", "v"], "requires -n/--name"),
            (["task", "-n"], "expected one argument"),
            (["task"], "required"),
        ],
    )
    def test_reject_invalid_targeting(self, parser, args, error, capsys):
        with pytest.raises(SystemExit) as exc_info:
            parser.parse_args(args)
        assert exc_info.value.code == 2
        assert error in capsys.readouterr().err

    def test_help_lists_name_option_and_operations(self, capsys):
        with pytest.raises(SystemExit):
            build_parser(ApiVersion.V2).parse_args(["task", "--help"])
        out = capsys.readouterr().out
        assert re.search(r"-n( TASK-NAME)?, --name TASK-NAME", out)
        for operation in ("add", "add-param", "add-matrix-param", "set-bundle"):
            assert operation in out


# Not hosted on quay.io, so the reference is not resolved by the registry
NEW_BUNDLE = f"registry.example.com/org/task-git-clone:0.2@sha256:{'a' * 64}"

ADD_TASK_PARAM = ["modify", "-f", "FILE", "task", "clone", "add-param", "url", "https://x"]
ADD_MATRIX_PARAM = ["modify", "-f", "FILE", "task", "clone", "matrix-add-param", "p", "a"]
ADD_RESULT = ["modify", "-f", "FILE", "pipeline", "add-result", "URL=$(tasks.clone.results.url)"]

# Equivalent commands in API v1 and API v2, preceded by an optional API v1 setup command applied
# to the pipeline before. FILE is replaced by the pipeline file path.
EQUIVALENT_COMMANDS = [
    pytest.param(
        None,
        ["modify", "-f", "FILE", "task", "clone", "add-param", "new-param", "value"],
        ["task", "-f", "FILE", "-n", "clone", "add-param", "new-param", "value"],
        id="task-add-param",
    ),
    pytest.param(
        None,
        ["modify", "-f", "FILE", "task", "clone", "add-param", "-t", "array", "p", "v1", "v2"],
        ["task", "-f", "FILE", "-n", "clone", "add-param", "-t", "array", "p", "v1", "v2"],
        id="task-add-param-array",
    ),
    pytest.param(
        ADD_TASK_PARAM,
        ["modify", "-f", "FILE", "task", "clone", "remove-param", "url"],
        ["task", "-f", "FILE", "-n", "clone", "remove-param", "url"],
        id="task-remove-param",
    ),
    pytest.param(
        None,
        ["modify", "-f", "FILE", "task", "clone", "matrix-add-param", "-t", "array", "p", "a"],
        ["task", "-f", "FILE", "-n", "clone", "add-matrix-param", "-t", "array", "p", "a"],
        id="task-add-matrix-param",
    ),
    pytest.param(
        ADD_MATRIX_PARAM,
        ["modify", "-f", "FILE", "task", "clone", "matrix-remove-param", "p"],
        ["task", "-f", "FILE", "-n", "clone", "remove-matrix-param", "p"],
        id="task-remove-matrix-param",
    ),
    pytest.param(
        None,
        ["modify", "-f", "FILE", "task", "clone", "rename", "fetch", "-r", "git-fetch"],
        ["task", "-f", "FILE", "-n", "clone", "rename", "fetch", "-r", "git-fetch"],
        id="task-rename",
    ),
    pytest.param(
        None,
        ["modify", "-f", "FILE", "task", "clone", "set-bundle", NEW_BUNDLE],
        ["task", "-f", "FILE", "-n", "clone", "set-bundle", NEW_BUNDLE],
        id="task-set-bundle",
    ),
    pytest.param(
        None,
        ["modify", "-f", "FILE", "task", "clone", "set-bundle", NEW_BUNDLE, "-r", "git-clone"],
        ["task", "-f", "FILE", "-n", "clone", "set-bundle", NEW_BUNDLE, "-r", "git-clone"],
        id="task-set-bundle-task-ref-name",
    ),
    pytest.param(
        None,
        ["modify", "-f", "FILE", "pipeline", "add-param", "--default", "", "new-param"],
        ["pipeline", "-f", "FILE", "add-param", "--default", "", "new-param"],
        id="pipeline-add-param",
    ),
    pytest.param(
        None,
        ["modify", "-f", "FILE", "pipeline", "remove-param", "revision"],
        ["pipeline", "-f", "FILE", "remove-param", "revision"],
        id="pipeline-remove-param",
    ),
    pytest.param(
        None,
        ["modify", "-f", "FILE", "pipeline", "add-result", "URL=$(tasks.clone.results.url)"],
        ["pipeline", "-f", "FILE", "add-result", "URL=$(tasks.clone.results.url)"],
        id="pipeline-add-result",
    ),
    pytest.param(
        ADD_RESULT,
        ["modify", "-f", "FILE", "pipeline", "remove-result", "URL"],
        ["pipeline", "-f", "FILE", "remove-result", "URL"],
        id="pipeline-remove-result",
    ),
    pytest.param(
        None,
        ["modify", "-f", "FILE", "generic", "insert", '["metadata"]', '{"labels": {"a": "b"}}'],
        ["generic", "-f", "FILE", "insert", '["metadata"]', '{"labels": {"a": "b"}}'],
        id="generic-insert",
    ),
    pytest.param(
        None,
        ["modify", "-f", "FILE", "generic", "replace", '["metadata"]', '{"name": "new"}'],
        ["generic", "-f", "FILE", "replace", '["metadata"]', '{"name": "new"}'],
        id="generic-replace",
    ),
    pytest.param(
        None,
        ["modify", "-f", "FILE", "generic", "remove", '["metadata"]'],
        ["generic", "-f", "FILE", "remove", '["metadata"]'],
        id="generic-remove",
    ),
]


@pytest.mark.parametrize("setup_args,v1_args,v2_args", EQUIVALENT_COMMANDS)
def test_v1_and_v2_commands_produce_identical_results(
    setup_args, v1_args, v2_args, pipeline_and_run_yaml, tmp_path, monkeypatch
):
    def with_file(args: list[str], file_path: Path) -> list[str]:
        return [str(file_path) if arg == "FILE" else arg for arg in args]

    v1_file = tmp_path / "v1.yaml"
    v1_file.write_text(pipeline_and_run_yaml)
    if setup_args:
        run_pmt(monkeypatch, None, *with_file(setup_args, v1_file))
    v2_file = tmp_path / "v2.yaml"
    shutil.copyfile(v1_file, v2_file)
    origin_content = v1_file.read_text()

    run_pmt(monkeypatch, None, *with_file(v1_args, v1_file))
    run_pmt(monkeypatch, "2", *with_file(v2_args, v2_file))

    assert v1_file.read_text() != origin_content, "the command is expected to modify the file"
    assert v2_file.read_text() == v1_file.read_text()


@pytest.mark.parametrize(
    "resource_args",
    [
        ["task", "-n", "clone", "add-param", "new-param", "value"],
        ["pipeline", "add-param", "--default", "", "new-param"],
        ["generic", "insert", '["metadata"]', '{"labels": {"new-param": "value"}}'],
    ],
)
def test_v2_dry_run_does_not_modify_files(
    resource_args, pipeline_and_run_yaml, tmp_path, monkeypatch, capsys
):
    pipeline_file = tmp_path / "pipeline.yaml"
    pipeline_file.write_text(pipeline_and_run_yaml)
    resource, *resource_options = resource_args

    run_pmt(monkeypatch, "2", resource, "-f", str(pipeline_file), "--dry-run", *resource_options)

    assert pipeline_file.read_text() == pipeline_and_run_yaml
    assert "new-param" in capsys.readouterr().out


def test_v2_task_remove_matrix(pipeline_and_run_yaml, tmp_path, monkeypatch):
    pipeline_file = tmp_path / "pipeline.yaml"
    pipeline_file.write_text(pipeline_and_run_yaml)
    task = ["task", "-f", str(pipeline_file), "-n", "clone"]

    run_pmt(monkeypatch, "2", *task, "add-matrix-param", "-t", "array", "p", "a", "b")
    assert "matrix:" in pipeline_file.read_text()

    run_pmt(monkeypatch, "2", *task, "remove-matrix")
    assert pipeline_file.read_text() == pipeline_and_run_yaml


def test_v2_task_remove_matrix_dry_run(pipeline_and_run_yaml, tmp_path, monkeypatch, capsys):
    pipeline_file = tmp_path / "pipeline.yaml"
    pipeline_file.write_text(pipeline_and_run_yaml)
    task = ["task", "-f", str(pipeline_file), "-n", "clone"]
    run_pmt(monkeypatch, "2", *task, "add-matrix-param", "p", "a")
    content_with_matrix = pipeline_file.read_text()
    capsys.readouterr()

    run_pmt(monkeypatch, "2", *task, "--dry-run", "remove-matrix")

    assert pipeline_file.read_text() == content_with_matrix
    removed_lines = [
        line[1:].strip()
        for line in capsys.readouterr().out.splitlines()
        if line.startswith("-") and not line.startswith("---")
    ]
    assert removed_lines[0] == "matrix:"


def test_v2_task_remove(pipeline_yaml, tmp_path, monkeypatch):
    pipeline_file = tmp_path / "pipeline.yaml"
    pipeline_file.write_text(pipeline_yaml)

    run_pmt(monkeypatch, "2", "task", "-f", str(pipeline_file), "-n", "test", "remove")

    content = pipeline_file.read_text()
    assert "- name: test" not in content
    assert "- name: clone" in content
    assert "- name: build" in content


def test_v2_task_remove_dry_run(pipeline_yaml, tmp_path, monkeypatch, capsys):
    pipeline_file = tmp_path / "pipeline.yaml"
    pipeline_file.write_text(pipeline_yaml)

    run_pmt(monkeypatch, "2", "task", "-f", str(pipeline_file), "-n", "test", "--dry-run", "remove")

    assert pipeline_file.read_text() == pipeline_yaml
    removed_lines = [
        line[1:].strip()
        for line in capsys.readouterr().out.splitlines()
        if line.startswith("-") and not line.startswith("---")
    ]
    assert removed_lines[0] == "- name: test"


def test_v2_task_remove_nonexistent_task(pipeline_and_run_yaml, tmp_path, monkeypatch, caplog):
    pipeline_file = tmp_path / "pipeline.yaml"
    pipeline_file.write_text(pipeline_and_run_yaml)

    run_pmt(monkeypatch, "2", "task", "-f", str(pipeline_file), "-n", "missing", "remove")

    assert pipeline_file.read_text() == pipeline_and_run_yaml
    assert "task 'missing' does not exist" in caplog.text


def test_v2_task_add_param_if_not_exists(pipeline_and_run_yaml, tmp_path, monkeypatch):
    pipeline_file = tmp_path / "pipeline.yaml"
    pipeline_file.write_text(pipeline_and_run_yaml)
    add_param = ["task", "-f", str(pipeline_file), "-n", "clone", "add-param"]

    run_pmt(monkeypatch, "2", *add_param, "--if-not-exists", "timeout", "30m")
    content_with_param = pipeline_file.read_text()
    assert "value: 30m" in content_with_param

    run_pmt(monkeypatch, "2", *add_param, "--if-not-exists", "timeout", "1h")
    assert pipeline_file.read_text() == content_with_param

    # Without the flag, the existing param is updated
    run_pmt(monkeypatch, "2", *add_param, "timeout", "1h")
    assert "value: 1h" in pipeline_file.read_text()


@responses.activate
@pytest.mark.parametrize(
    "v1_options,v2_options,run_after,check_finally",
    [
        pytest.param(["-a", "clone"], ["-a", "clone"], ["clone"], False, id="tasks"),
        # finally tasks cannot run after tasks of the tasks section
        pytest.param(["-f"], ["--finally"], None, True, id="finally"),
    ],
)
def test_v2_task_add_is_equivalent_to_v1_add_task(
    v1_options,
    v2_options,
    run_after,
    check_finally,
    component_a_repo,
    image_manifest,
    tmp_path,
    monkeypatch,
):
    mock_get_digest_for_specific_tag(*TEST_TASK_VALUES)
    mock_get_bundle_image_manifest(BUNDLE_REF, image_manifest)

    v1_file = component_a_repo.tekton_dir / "pr.yaml"
    v2_file = Path(tmp_path / "v2.yaml")
    shutil.copyfile(v1_file, v2_file)

    run_pmt(monkeypatch, None, "add-task", BUNDLE_REF, str(v1_file), *v1_options)
    run_pmt(monkeypatch, "2", "task", "-f", str(v2_file), "add", BUNDLE_REF, *v2_options)

    assert v2_file.read_text() == v1_file.read_text()
    VerifyUpdatedPipeline(
        TASK_NAME, BUNDLE_REF, run_after=run_after, check_finally=check_finally
    ).check(str(v2_file))


@responses.activate
def test_v2_task_add_dry_run(component_a_repo, image_manifest, monkeypatch, capsys):
    mock_get_digest_for_specific_tag(*TEST_TASK_VALUES)
    mock_get_bundle_image_manifest(BUNDLE_REF, image_manifest)
    git_add_calls = []
    monkeypatch.setattr(
        "pipeline_migration.actions.add_task.git_add", lambda *a: git_add_calls.append(a)
    )

    pipeline_file = component_a_repo.tekton_dir / "pr.yaml"
    origin_content = pipeline_file.read_text()

    run_pmt(
        monkeypatch, "2", "task", "-f", str(pipeline_file), "--dry-run", "add", BUNDLE_REF, "-g"
    )

    assert pipeline_file.read_text() == origin_content
    assert f"name: {TASK_NAME}" in capsys.readouterr().out
    assert git_add_calls == []


@pytest.mark.parametrize("api_version", list(ApiVersion))
@pytest.mark.parametrize("resource", ["task", "pipeline", "generic"])
def test_render_resource_description(api_version, resource, capsys):
    """Descriptions are rendered from templates shared by all API versions"""
    prefix = {ApiVersion.V1: ["modify", resource], ApiVersion.V2: [resource]}[api_version]
    with pytest.raises(SystemExit):
        build_parser(api_version).parse_args([*prefix, "--help"])
    out = capsys.readouterr().out

    assert "{{" not in out and "}}" not in out, "unrendered placeholder"
    expected_command = {ApiVersion.V1: f"pmt modify {resource} ", ApiVersion.V2: f"pmt {resource} "}
    assert expected_command[api_version] in out
    other_version = ApiVersion.V2 if api_version == ApiVersion.V1 else ApiVersion.V1
    assert expected_command[other_version] not in out


@pytest.mark.parametrize(
    "api_version,present,absent",
    [
        (
            ApiVersion.V1,
            ["matrix-add-param", "pmt modify task push-dockerfile add-param"],
            [
                "add-matrix-param",
                "remove-matrix:",
                "- remove:",
                "pmt task -n push-dockerfile remove",
                "--if-not-exists",
                "pmt task add",
                " -n ",
            ],
        ),
        (
            ApiVersion.V2,
            [
                "add-matrix-param",
                "remove-matrix:",
                "- remove:",
                "pmt task -n push-dockerfile remove",
                "--if-not-exists",
                "pmt task add",
                "pmt task -n push-dockerfile add-param",
            ],
            ["matrix-add-param"],
        ),
    ],
)
def test_task_description_parts_of_api_version(api_version, present, absent):
    description = subcmd_description(api_version)
    for text in present:
        assert text in description
    for text in absent:
        assert text not in description
