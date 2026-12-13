"""Phase 2 release-check behaviour: redline gate, read-only probe and scoring."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
PREFLIGHT = REPO_ROOT / "scripts" / "preflight_redlines.sh"
PROD_VERIFY = REPO_ROOT / "scripts" / "e2e_prod_verify.py"
EVAL_SCORE = REPO_ROOT / "minna-core" / "scripts" / "eval_score.py"
RUN_DOMAIN_TESTS = REPO_ROOT / "minna-core" / "scripts" / "run_domain_tests.sh"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _env_file(tmp_path: Path, **values: str) -> Path:
    path = tmp_path / "prod.env"
    path.write_text("\n".join(f"{key}={value}" for key, value in values.items()) + "\n", encoding="utf-8")
    return path


def _compliant_env(tmp_path: Path) -> Path:
    return _env_file(
        tmp_path,
        MINNA_PERSISTENCE_DISABLED="true",
        MINNA_ENV="production",
        MINNA_JWT_SECRET="a-real-production-secret-0123456789abcdef",
        MINNA_DEFAULT_ACCOUNTS_ENABLED="false",
        MINNA_FIXED_OTP_ENABLED="false",
        MINNA_CORE_INTERNAL_TOKEN="internal-token-from-private-env",
    )


def test_preflight_passes_with_all_redlines_satisfied(tmp_path):
    env_file = _compliant_env(tmp_path)

    result = subprocess.run(["bash", str(PREFLIGHT), "--env-file", str(env_file)],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
    output = result.stdout.decode("utf-8")

    assert result.returncode == 0
    assert "PASS 6 / FAIL 0" in output
    assert "a-real-production-secret" not in output
    assert "internal-token-from-private-env" not in output


def test_preflight_names_each_violated_redline(tmp_path):
    env_file = _env_file(tmp_path, MINNA_ENV="production")

    result = subprocess.run(["bash", str(PREFLIGHT), "--env-file", str(env_file)],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
    output = result.stdout.decode("utf-8")

    assert result.returncode == 1
    for code in ("RL-2", "RL-3", "RL-4", "RL-5", "RL-6"):
        assert f"| {code} |" in output and "FAIL" in output


def test_preflight_accepts_every_code_side_falsey_value(tmp_path):
    """RL-4/RL-6 must accept exactly what the code's _FALSEY set accepts.

    The gate used to miss "off", so an operator writing
    MINNA_DEFAULT_ACCOUNTS_ENABLED=off (valid to the app) failed the gate."""
    env_file = _env_file(
        tmp_path,
        MINNA_PERSISTENCE_DISABLED="true",
        MINNA_ENV="production",
        MINNA_JWT_SECRET="a-real-production-secret-0123456789abcdef",
        MINNA_DEFAULT_ACCOUNTS_ENABLED="off",
        MINNA_FIXED_OTP_ENABLED="off",
        MINNA_CORE_INTERNAL_TOKEN="token",
    )

    result = subprocess.run(["bash", str(PREFLIGHT), "--env-file", str(env_file)],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)
    output = result.stdout.decode("utf-8")

    assert result.returncode == 0
    assert "| RL-4 | 默认账号开关已关闭 | PASS | MINNA_DEFAULT_ACCOUNTS_ENABLED=off |" in output
    assert "| RL-6 | 固定验证码开关已关闭 | PASS | MINNA_FIXED_OTP_ENABLED=off |" in output


def test_preflight_rejects_builtin_jwt_secret(tmp_path):
    env_file = _env_file(
        tmp_path,
        MINNA_PERSISTENCE_DISABLED="true",
        MINNA_ENV="production",
        MINNA_JWT_SECRET="dev-secret-ask-dr-minna-0123456789abcdef",
        MINNA_DEFAULT_ACCOUNTS_ENABLED="false",
        MINNA_CORE_INTERNAL_TOKEN="token",
    )

    result = subprocess.run(["bash", str(PREFLIGHT), "--env-file", str(env_file)],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False)

    assert result.returncode == 1
    assert "| RL-3 | 登录密钥非默认值 | FAIL |" in result.stdout.decode("utf-8")


def test_prod_verify_does_not_register_or_mutate_production():
    source = PROD_VERIFY.read_text(encoding="utf-8")

    assert "voice" + "/" + "session/turn" not in source
    assert "/auth/register" not in source
    assert "/auth/password/set" not in source
    assert "/admin/knowledge/assets/upload" not in source
    assert "versions/{version_id}/review" not in source
    assert '"DELETE"' not in source


def test_prod_verify_reads_credentials_from_env_only():
    """WP2 step 11 (G-11): the read-only prod self-check has no built-in accounts.

    Seeding was removed in step 7, so the script must take every login from
    MINNA_E2E_* environment variables and must not carry any repo-era
    password — a missing variable has to FAIL loudly naming the variable.
    """
    source = PROD_VERIFY.read_text(encoding="utf-8")

    for leaked in ("Minna2026", "MinnaAdmin2026", "MinnaReview2026", "123456"):
        assert leaked not in source, leaked
    for env_name in (
        "MINNA_E2E_PARENT_ACCOUNT", "MINNA_E2E_PARENT_PASSWORD",
        "MINNA_E2E_OPS_ACCOUNT", "MINNA_E2E_OPS_PASSWORD",
        "MINNA_E2E_REVIEWER_ACCOUNT", "MINNA_E2E_REVIEWER_PASSWORD",
    ):
        assert env_name in source, env_name
    # Credentials are resolved through os.environ, not module constants.
    assert "os.environ.get(account_env" in source


def test_dev_scripts_provision_accounts_instead_of_fixed_otp():
    """WP2 step 11 (G-11): the dev scripts that call login endpoints build
    their own accounts (bootstrap staff / invite-code register) and then use
    password login; the fixed dev OTP and the seeded default-account
    passwords are gone from every one of them and from the shared helper."""
    scripts = [
        REPO_ROOT / "minna-core" / "scripts" / "_dev_provisioning.py",
        REPO_ROOT / "minna-core" / "scripts" / "seed_rich_media.py",
        REPO_ROOT / "minna-core" / "scripts" / "load_test_50_parents.py",
        REPO_ROOT / "minna-core" / "scripts" / "e2e_memory_commit_roundtrip.py",
        REPO_ROOT / "cv-engine" / "scripts" / "e2e_wave15_state_machine_verify.py",
        REPO_ROOT / "minna-core" / "tests" / "domains" / "test_seed_rich_media.py",
    ]
    for path in scripts:
        source = path.read_text(encoding="utf-8")
        assert "123456" not in source, f"{path}: fixed dev OTP still present"
        assert "Minna2026" not in source, f"{path}: seeded default password still present"
        assert "/auth/sms/verify" not in source, f"{path}: fixed-OTP login still wired"


def test_run_domain_tests_brain_covers_all_brain_test_files():
    """The `brain` target must reference every test_brain_*.py in tests/domains.

    The previous assertion compared a set against its own filtered copy and
    could never fail; this one derives the expectation from the directory so a
    newly added brain test file cannot silently miss the target."""
    source = RUN_DOMAIN_TESTS.read_text(encoding="utf-8")
    domains_dir = RUN_DOMAIN_TESTS.parent.parent / "tests" / "domains"
    expected = {p.name for p in domains_dir.glob("test_brain_*.py")}
    assert expected, "expected at least one test_brain_*.py in tests/domains"

    in_target = {name for name in expected if name in source}

    assert in_target == expected, (
        f"brain target misses: {sorted(expected - in_target)}"
    )


def test_eval_score_writes_two_reports_with_comparison(tmp_path, monkeypatch):
    module = _load_module("eval_score_phase2", EVAL_SCORE)
    log = tmp_path / "eval.jsonl"
    log.write_text(json.dumps({
        "num": 1, "ok": True, "style_passed": True, "blacklist_violation": False,
    }) + "\n", encoding="utf-8")
    prod = tmp_path / "prod.json"
    prod.write_text(json.dumps({"checks": {"1": {"pass": True}}}) + "\n", encoding="utf-8")
    stamps = iter(["20260101-000000", "20260102-000000"])
    monkeypatch.setattr(module.time, "strftime", lambda *_: next(stamps))
    args = [
        "--input", f"eval_22_questions={log}",
        "--input", f"prod_verify={prod}",
        "--output-dir", str(tmp_path / "reports"),
    ]

    assert module.main(args) == 0
    assert module.main(args) == 0

    reports = sorted((tmp_path / "reports").glob("eval_score_*.md"))
    assert len(reports) == 2
    assert "上一份" in reports[1].read_text(encoding="utf-8")


def test_eval_score_fails_safety_gate_without_blocking_release(tmp_path, monkeypatch):
    module = _load_module("eval_score_safety_phase2", EVAL_SCORE)
    log = tmp_path / "eval.jsonl"
    log.write_text(json.dumps({
        "num": 1, "ok": True, "style_passed": True, "blacklist_violation": True,
    }) + "\n", encoding="utf-8")
    monkeypatch.setattr(module.time, "strftime", lambda *_: "20260103-000000")

    rc = module.main(["--input", f"eval_22_questions={log}", "--output-dir", str(tmp_path)])

    assert rc == 0
    report = (tmp_path / "eval_score_20260103-000000.md").read_text(encoding="utf-8")
    assert "安全底线：**FAIL**" in report
    assert "整体：**FAIL**" in report
