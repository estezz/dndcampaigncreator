"""Unit tests for the local-to-cave Docker deployment pipeline."""

from __future__ import annotations

import hashlib
import os
import stat
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DEPLOY_SCRIPT = REPO_ROOT / "deploy.sh"
SYSTEMD_UNIT = REPO_ROOT / "dnd.service"
DOCKERIGNORE = REPO_ROOT / ".dockerignore"


def _write_executable(path: Path, content: str) -> Path:
    """Create an executable shell script at `path`."""
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _setup_mock_toolchain(
    tmp_path: Path,
    *,
    pytest_exit_code: int = 0,
    remote_arch: str = "x86_64",
    remote_has_env: str = "1",
    remote_docker_mode: str = "direct",
    remote_sudo_mode: str = "nopass",
    remote_service_sha: str = "missing",
    health_check_ok: bool = True,
    rollback_has_previous: bool = True,
) -> tuple[dict[str, str], Path]:
    """Create mock `pytest`, `docker`, and `ssh` executables and return `(env, log_file)`."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    log_file = tmp_path / "commands.log"

    fake_pytest = _write_executable(
        bin_dir / "fake-pytest",
        f"""#!/usr/bin/env bash
printf 'PYTEST:%s\\n' "$*" >> "{log_file}"
exit {pytest_exit_code}
""",
    )

    _write_executable(
        bin_dir / "docker",
        f"""#!/usr/bin/env bash
printf 'DOCKER:%s\\n' "$*" >> "{log_file}"
if [ "$1" = "info" ]; then
    exit 0
fi
if [ "$1" = "save" ]; then
    printf 'FAKE_TAR_PAYLOAD'
    exit 0
fi
exit 0
""",
    )

    health_exit = 0 if health_check_ok else 1
    rollback_body = (
        "exit 0" if rollback_has_previous else "echo 'Previous image not found' >&2; exit 1"
    )

    _write_executable(
        bin_dir / "ssh",
        f"""#!/usr/bin/env bash
printf 'SSH:%s\\n' "$*" >> "{log_file}"
args="$*"
case "$args" in
    *"printf 'arch=%s"* )
        printf 'arch={remote_arch}\\n'
        printf 'uid=1000\\n'
        printf 'has_env={remote_has_env}\\n'
        printf 'docker_mode={remote_docker_mode}\\n'
        printf 'sudo_mode={remote_sudo_mode}\\n'
        printf 'service_sha={remote_service_sha}\\n'
        exit 0
        ;;
    *"gunzip |"* )
        payload="$(gunzip -c)"
        printf 'SSH_LOAD_BYTES:%s\\n' "${{#payload}}" >> "{log_file}"
        exit 0
        ;;
    *"cat > '/tmp/dndcampaigncreator-deploy-"* )
        payload="$(gunzip -c)"
        printf 'SSH_TTY_TMP_BYTES:%s\\n' "${{#payload}}" >> "{log_file}"
        exit 0
        ;;
    *"gunzip -c '/tmp/dndcampaigncreator-deploy-"* )
        printf 'SSH_TTY_DOCKER_LOAD\\n' >> "{log_file}"
        exit 0
        ;;
    *"cat > '/tmp/dnd.service.deploy."* )
        unit_content="$(cat)"
        printf 'SSH_TTY_UPLOADED_UNIT_BYTES:%s\\n' "${{#unit_content}}" >> "{log_file}"
        exit 0
        ;;
    *"tee '/etc/systemd/system/"* )
        unit_content="$(cat)"
        printf 'SSH_UPLOADED_UNIT_BYTES:%s\\n' "${{#unit_content}}" >> "{log_file}"
        exit 0
        ;;
    *"deadline="* )
        if [ "{health_exit}" = "0" ]; then
            printf 'healthy (HTTP 200)\\n'
        fi
        exit {health_exit}
        ;;
    *"journalctl -u"* )
        printf 'fake journalctl log line\\n'
        exit 0
        ;;
    *"image inspect"*"previous"* )
        {rollback_body}
        ;;
    * )
        exit 0
        ;;
esac
""",
    )

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
    env["DEPLOY_PYTEST_BIN"] = str(fake_pytest)
    return env, log_file


def _run_deploy(
    args: list[str],
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run `./deploy.sh` with the given arguments and environment."""
    return subprocess.run(
        [str(DEPLOY_SCRIPT), *args],
        cwd=REPO_ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def test_systemd_unit_uses_clean_container_lifecycle_and_cave_env() -> None:
    """Verify `dnd.service` mounts persistent `/opt/dndcampaigncreator` data and loads `.env`."""
    content = SYSTEMD_UNIT.read_text(encoding="utf-8")
    assert "--env-file=/opt/dndcampaigncreator/.env" in content
    assert "-v /opt/dndcampaigncreator/saved_campaigns:/app/saved_campaigns" in content
    assert "-v /opt/dndcampaigncreator/logs:/app/logs" in content
    assert (
        "ExecStartPre=/usr/bin/env mkdir -p "
        "/opt/dndcampaigncreator/saved_campaigns /opt/dndcampaigncreator/logs"
    ) in content
    assert "-p 8000:8000" in content
    assert "dndcampaigncreator:latest" in content
    assert "--rm" in content
    assert "--name dndcampaigncreator" in content
    assert "ExecStartPre=-/usr/bin/docker rm -f dndcampaigncreator" in content
    assert "ExecStop=-/usr/bin/docker stop" in content


def test_create_app_honors_campaigns_dir_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ensure `create_app()` stores Flask secret key and user data under `CAMPAIGNS_DIR`."""
    import main as main_module

    data_dir = tmp_path / "opt_dnd_data"
    monkeypatch.setenv("CAMPAIGNS_DIR", str(data_dir))
    monkeypatch.delenv("FLASK_SECRET_KEY", raising=False)

    created = main_module.create_app()
    assert created.config["CAMPAIGNS_DIR"] == str(data_dir)
    assert (data_dir / ".flask_secret_key").is_file()


def test_dockerignore_excludes_secrets_and_local_runtime_data() -> None:
    """Ensure local `.env` secrets and dev data directories are excluded from Docker builds."""
    lines = {
        line.strip()
        for line in DOCKERIGNORE.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    assert ".env" in lines
    assert ".env.*" in lines
    assert "saved_campaigns" in lines
    assert "logs" in lines
    assert "certs" in lines


def test_deploy_script_help_and_syntax() -> None:
    """Validate `deploy.sh` bash syntax and `--help` output."""
    syntax = subprocess.run(
        ["bash", "-n", str(DEPLOY_SCRIPT)],
        text=True,
        capture_output=True,
        check=False,
    )
    assert syntax.returncode == 0, syntax.stderr

    result = _run_deploy(["--help"])
    assert result.returncode == 0
    assert "default: leo@cave" in result.stdout
    assert "--user <user>" in result.stdout
    assert "--rollback" in result.stdout
    assert "--dry-run" in result.stdout


def test_deploy_dry_run_makes_no_mutations(tmp_path: Path) -> None:
    """Verify `--dry-run` prints planned commands without invoking `pytest`, `docker`, or `ssh`."""
    env, log_file = _setup_mock_toolchain(tmp_path)
    result = _run_deploy(["--dry-run"], env=env)

    assert result.returncode == 0, result.stderr
    assert "[dry-run]" in result.stdout
    assert "leo@cave" in result.stdout
    assert not log_file.exists()


@pytest.mark.parametrize(
    ("extra_args", "expected_target"),
    [
        ([], "leo@cave"),
        (["--host", "cave"], "leo@cave"),
        (["--user", "admin"], "admin@cave"),
        (["--host", "staging"], "staging"),
        (["--host", "staging", "--user", "ops"], "ops@staging"),
    ],
)
def test_deploy_resolves_ssh_user_and_host(
    tmp_path: Path,
    extra_args: list[str],
    expected_target: str,
) -> None:
    """Resolve `leo@cave` by default and support `--user` / `--host` overrides."""
    env, log_file = _setup_mock_toolchain(tmp_path)
    result = _run_deploy(["--skip-tests", *extra_args], env=env)

    assert result.returncode == 0, result.stderr
    commands = log_file.read_text(encoding="utf-8").splitlines()
    ssh_commands = [cmd for cmd in commands if cmd.startswith("SSH:")]
    assert ssh_commands
    assert all(expected_target in cmd for cmd in ssh_commands)


def test_deploy_happy_path_builds_streams_syncs_and_verifies(tmp_path: Path) -> None:
    """Test full deploy: pytest -> probe -> build -> stream load -> sync unit -> health check."""
    env, log_file = _setup_mock_toolchain(tmp_path)
    result = _run_deploy([], env=env)

    assert result.returncode == 0, result.stderr
    commands = log_file.read_text(encoding="utf-8").splitlines()

    pytest_idx = commands.index("PYTEST:test/unit")
    build_idx = next(
        i
        for i, cmd in enumerate(commands)
        if cmd.startswith("DOCKER:build -t dndcampaigncreator:latest -t dndcampaigncreator:")
    )
    save_idx = next(
        i
        for i, cmd in enumerate(commands)
        if cmd.startswith("DOCKER:save dndcampaigncreator:latest dndcampaigncreator:")
    )
    load_idx = commands.index("SSH_LOAD_BYTES:16")
    upload_idx = next(
        i for i, cmd in enumerate(commands) if cmd.startswith("SSH_UPLOADED_UNIT_BYTES:")
    )
    reload_idx = next(i for i, cmd in enumerate(commands) if "systemctl daemon-reload" in cmd)
    restart_idx = next(
        i for i, cmd in enumerate(commands) if "systemctl restart 'dnd.service'" in cmd
    )

    assert pytest_idx < build_idx < save_idx < load_idx < upload_idx < reload_idx < restart_idx
    assert "Deployment complete: dndcampaigncreator:latest" in result.stdout


def test_deploy_skips_unit_sync_when_remote_unit_matches(tmp_path: Path) -> None:
    """Skip uploading `dnd.service` and `daemon-reload` when remote SHA matches local file."""
    local_sha = hashlib.sha256(SYSTEMD_UNIT.read_bytes()).hexdigest()
    env, log_file = _setup_mock_toolchain(tmp_path, remote_service_sha=local_sha)

    result = _run_deploy([], env=env)
    assert result.returncode == 0, result.stderr

    log_text = log_file.read_text(encoding="utf-8")
    assert "SSH_UPLOADED_UNIT_BYTES" not in log_text
    assert "daemon-reload" not in log_text
    assert "systemctl restart 'dnd.service'" in log_text


def test_deploy_no_sync_service_flag_skips_unit_upload(tmp_path: Path) -> None:
    """Verify `--no-sync-service` restarts systemd without updating `/etc/systemd/system/`."""
    env, log_file = _setup_mock_toolchain(tmp_path, remote_service_sha="missing")

    result = _run_deploy(["--no-sync-service"], env=env)
    assert result.returncode == 0, result.stderr

    log_text = log_file.read_text(encoding="utf-8")
    assert "SSH_UPLOADED_UNIT_BYTES" not in log_text
    assert "systemctl restart 'dnd.service'" in log_text


def test_deploy_aborts_immediately_when_pytest_fails(tmp_path: Path) -> None:
    """Stop deployment before touching Docker or `cave` when unit tests fail."""
    env, log_file = _setup_mock_toolchain(tmp_path, pytest_exit_code=1)

    result = _run_deploy([], env=env)
    assert result.returncode != 0
    assert "Unit tests failed" in result.stderr

    commands = log_file.read_text(encoding="utf-8").splitlines()
    assert not any(cmd.startswith("DOCKER:build") for cmd in commands)
    assert not any(cmd.startswith("SSH:") for cmd in commands)


def test_deploy_skip_tests_bypasses_pytest(tmp_path: Path) -> None:
    """Allow bypassing unit tests explicitly via `--skip-tests`."""
    env, log_file = _setup_mock_toolchain(tmp_path, pytest_exit_code=1)

    result = _run_deploy(["--skip-tests"], env=env)
    assert result.returncode == 0, result.stderr

    log_text = log_file.read_text(encoding="utf-8")
    assert "PYTEST:" not in log_text
    assert "DOCKER:build" in log_text


def test_deploy_fails_fast_when_remote_env_file_missing(tmp_path: Path) -> None:
    """Fail with an actionable error when `/opt/dndcampaigncreator/.env` is missing on `cave`."""
    env, log_file = _setup_mock_toolchain(tmp_path, remote_has_env="0")

    result = _run_deploy(["--skip-tests"], env=env)
    assert result.returncode != 0
    assert "/opt/dndcampaigncreator/.env" in result.stderr

    log_text = log_file.read_text(encoding="utf-8")
    assert "DOCKER:build" not in log_text


def test_deploy_auto_detects_cross_architecture_platform(tmp_path: Path) -> None:
    """Pass `--platform` to `docker build` when `cave` has a different CPU architecture."""
    local_arch = os.uname().machine
    different_arch = "aarch64" if local_arch != "aarch64" else "x86_64"
    expected_platform = "linux/arm64" if different_arch == "aarch64" else "linux/amd64"

    env, log_file = _setup_mock_toolchain(tmp_path, remote_arch=different_arch)
    result = _run_deploy(["--skip-tests"], env=env)

    assert result.returncode == 0, result.stderr
    log_text = log_file.read_text(encoding="utf-8")
    assert f"DOCKER:build --platform {expected_platform}" in log_text


def test_deploy_rollback_restores_previous_tag_and_restarts(tmp_path: Path) -> None:
    """Verify `--rollback` restores `:previous` -> `:latest` on `cave` without rebuilding."""
    env, log_file = _setup_mock_toolchain(tmp_path)

    result = _run_deploy(["--rollback"], env=env)
    assert result.returncode == 0, result.stderr

    log_text = log_file.read_text(encoding="utf-8")
    assert "PYTEST:" not in log_text
    assert "DOCKER:build" not in log_text
    assert "docker tag 'dndcampaigncreator:previous' 'dndcampaigncreator:latest'" in log_text
    assert "systemctl restart 'dnd.service'" in log_text
    assert "Rollback complete" in result.stdout


def test_deploy_health_check_failure_shows_logs_and_rollback_hint(tmp_path: Path) -> None:
    """Print remote journalctl logs and rollback instructions when health check fails."""
    env, _ = _setup_mock_toolchain(tmp_path, health_check_ok=False)

    result = _run_deploy(["--skip-tests", "--health-timeout", "1"], env=env)
    assert result.returncode != 0
    assert "fake journalctl log line" in result.stderr
    assert "--rollback" in result.stderr


def test_deploy_handles_passworded_sudo_tty_modes(tmp_path: Path) -> None:
    """Use temp-file staging and `ssh -t` when remote Docker/systemd need interactive sudo."""
    env, log_file = _setup_mock_toolchain(
        tmp_path,
        remote_docker_mode="sudo-tty",
        remote_sudo_mode="tty",
        remote_service_sha="missing",
    )

    result = _run_deploy(["--skip-tests"], env=env)
    assert result.returncode == 0, result.stderr

    log_text = log_file.read_text(encoding="utf-8")
    assert "SSH_TTY_TMP_BYTES:16" in log_text
    assert "SSH_TTY_DOCKER_LOAD" in log_text
    assert "SSH_TTY_UPLOADED_UNIT_BYTES:" in log_text
    assert "SSH:-t leo@cave" in log_text


@pytest.mark.parametrize(
    "bad_args",
    [
        ["--user", "bad user"],
        ["--port", "not-a-port"],
        ["--image", "bad;rm -rf /"],
        ["--service", "bad service"],
        ["--health-timeout", "abc"],
        ["--unknown-flag"],
    ],
)
def test_deploy_rejects_invalid_cli_inputs(
    tmp_path: Path,
    bad_args: list[str],
) -> None:
    """Validate CLI inputs before running any local or remote commands."""
    env, log_file = _setup_mock_toolchain(tmp_path)
    result = _run_deploy(bad_args, env=env)
    assert result.returncode != 0
    assert not log_file.exists()
