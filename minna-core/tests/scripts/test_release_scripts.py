"""Characterization tests for the release-check scripts touched in Phase 2.

These tests describe behaviour that must survive the refactor; they are not
assertions about the implementation that is about to be replaced.
"""
from __future__ import annotations

import importlib.util
import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
CORE_DIR = REPO_ROOT / "minna-core"
PROD_VERIFY = REPO_ROOT / "scripts" / "e2e_prod_verify.py"
RUN_DOMAIN_TESTS = CORE_DIR / "scripts" / "run_domain_tests.sh"


def _load_prod_verify():
    spec = importlib.util.spec_from_file_location("e2e_prod_verify", PROD_VERIFY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_check_warn_is_recorded_without_failing():
    module = _load_prod_verify()
    check = module.Check(6, "memory observation")

    check.warn("available memory", "1.1Gi below 1.2Gi line")

    assert check.passed is True
    assert "[WARN] available memory — 1.1Gi below 1.2Gi line" in [
        line.strip() for line in check.render()
    ]


def test_check_fail_is_recorded_and_reported():
    module = _load_prod_verify()
    check = module.Check(1, "login")

    check.expect("token issued", False, "issued", "HTTP 401")

    assert check.passed is False
    assert "[FAIL] token issued — HTTP 401" in [line.strip() for line in check.render()]
    assert check.render()[-1] == "Check 1 result: FAIL"


def test_mask_token_never_exposes_long_secret():
    module = _load_prod_verify()
    token = "eyJhbGciOiJIUzI1NiJ9.payload.signature-abcdefghijklmnop"

    masked = module.mask_token(token)

    assert token not in masked
    assert masked.startswith("eyJhbGciOiJI…")
    assert masked.endswith("klmnop")


def test_mask_token_fully_hides_short_secret():
    module = _load_prod_verify()

    assert module.mask_token("short") == "…"


def test_multipart_body_contains_field_and_file_parts():
    module = _load_prod_verify()

    body, content_type = module.multipart_body(
        {"title": "probe"}, "file", "probe.wav", b"RIFFdata", "audio/wav"
    )

    assert content_type.startswith("multipart/form-data; boundary=")
    assert b'name="title"' in body
    assert b"probe\r\n" in body
    assert b'name="file"; filename="probe.wav"' in body
    assert b"RIFFdata" in body


def test_business_url_prefixes_only_relative_paths():
    module = _load_prod_verify()

    assert module._business_url("https://example.test", "/api/v1/catalog/media?x=1") == (
        "https://example.test/business-api/api/v1/catalog/media?x=1"
    )
    assert module._business_url("https://example.test", "api/v1/x") == (
        "https://example.test/api/v1/x"
    )
    assert module._business_url("https://example.test", "https://cdn.test/a.mp4") == (
        "https://cdn.test/a.mp4"
    )


def test_run_domain_tests_brain_target_points_to_existing_test_file():
    source = RUN_DOMAIN_TESTS.read_text(encoding="utf-8")
    brain_line = next(line for line in source.splitlines() if line.strip().startswith("brain)"))

    referenced = re.findall(r"tests/domains/[A-Za-z0-9_]+\.py", brain_line)
    assert referenced
    for rel in referenced:
        assert (CORE_DIR / rel).is_file()


def test_run_domain_tests_all_gate_covers_security_and_scripts():
    """WP0.1 (A11): the `all` target must run security and script tests too,
    not only domains + integration."""
    source = RUN_DOMAIN_TESTS.read_text(encoding="utf-8")
    all_block = source.split("  all)", 1)[1]
    assert "tests/security" in all_block
    assert "tests/scripts" in all_block


def test_run_domain_tests_refuses_dev_database():
    """Test fixtures wipe all business tables, so the script must never point
    at minna_dev by default and must refuse an explicit minna_dev override."""
    source = RUN_DOMAIN_TESTS.read_text(encoding="utf-8")
    assert "postgres@127.0.0.1:5432/minna_test" in source  # default is the test db
    assert "/minna_dev" in source and "exit 2" in source  # guard exists


def test_verify_stage_defaults_to_test_database_and_refuses_dev():
    """WP0.1 (G-24): verify_stage.sh used to run pytest with no database URL
    (fixtures then hit minna_dev) and a redline scanning a deleted plugin file."""
    source = (CORE_DIR / "scripts" / "verify_stage.sh").read_text(encoding="utf-8")
    assert "MINNA_DATABASE_URL:-postgresql+psycopg://postgres@127.0.0.1:5432/minna_test" in source
    assert "/minna_dev" in source and "exit 2" in source  # refuses minna_dev
    assert "tests/security" in source  # security tests are part of L2
    assert "voiceCloneCN" in source  # redline 7 scans the live constants
    assert "minimax_tts.py" in source
    assert "minimax_tts_plugin.py" not in source  # deleted file is gone from the script
    assert "_log_deep_latency" in source  # zero-raw-text audit binds a real writer
    assert "_log_latency({" not in source  # the always-true audit is gone


def test_run_domain_tests_rejects_unknown_target_with_exit_code_two():
    result = subprocess.run(
        ["bash", str(RUN_DOMAIN_TESTS), "definitely-not-a-target"],
        cwd=CORE_DIR,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )

    assert result.returncode == 2
    assert b"Unknown target" in result.stdout
