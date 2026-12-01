"""Unit tests for the deployed observer, watchdog and driver modules."""
import json

from prop_production.driver import write_heartbeat
from prop_production.observer import observation_record
from prop_production.watchdog import assess


def test_observation_record_flattens_dict_result():
    record = observation_record({"account_bound": True, "financial_complete": True,
                                 "account_source": "challenge",
                                 "financial": {"equity": {"value": "4999.225661"}}}, now_ms=1000)
    assert record["healthy"] is True
    assert record["account_bound"] is True
    assert record["equity"] == "4999.225661"
    assert record["reconciliation"] == "RECONCILIATION_UNCERTAIN"
    assert record["history_complete"] is False
    assert record["ledger_cash"] == "UNKNOWN"


def test_observation_record_defaults_stay_unknown():
    record = observation_record({}, now_ms=1000)
    assert record["healthy"] is False
    assert record["account_source"] == "UNKNOWN"
    assert "equity" not in record  # no invented financial fields without provider evidence


def test_watchdog_blocks_on_stale_guardian(tmp_path):
    (tmp_path / "health").mkdir()
    reasons = assess(tmp_path, now_ms=10_000_000)["reasons"]
    assert "GUARDIAN_STALE_OR_UNKNOWN" in reasons
    assert "OBSERVER_STALE_OR_UNKNOWN" in reasons


def test_watchdog_blocks_on_unhealthy_observer(tmp_path):
    health = tmp_path / "health"
    (health / "guardian").mkdir(parents=True)
    (health / "observer").mkdir(parents=True)
    (health / "guardian" / "heartbeat.json").write_text(json.dumps({
        "heartbeat_ms": 9_000, "last_progress_ms": 9_000, "journal_sequence": 3,
        "certainty": "COHERENT", "halts": []}))
    (health / "observer" / "heartbeat.json").write_text(json.dumps({"heartbeat_ms": 9_000, "healthy": False}))
    assert "OBSERVER_UNHEALTHY" in assess(tmp_path, now_ms=10_000)["reasons"]


def test_watchdog_healthy_when_fresh(tmp_path):
    health = tmp_path / "health"
    (health / "guardian").mkdir(parents=True)
    (health / "observer").mkdir(parents=True)
    (health / "guardian" / "heartbeat.json").write_text(json.dumps({
        "heartbeat_ms": 9_000, "last_progress_ms": 9_000, "journal_sequence": 3,
        "certainty": "COHERENT", "halts": []}))
    (health / "observer" / "heartbeat.json").write_text(json.dumps({"heartbeat_ms": 9_000, "healthy": True}))
    assessment = assess(tmp_path, now_ms=10_000)
    # Market source is not connected: the honest ceiling is OPERATIONAL_BUT_BLOCKED.
    assert assessment["status"] == "OPERATIONAL_BUT_BLOCKED"
    assert "MARKET_SOURCE_UNKNOWN" in assessment["reasons"]
    assert assessment["guardian_heartbeat_ms"] == 9_000


def test_watchdog_propagates_latched_halts(tmp_path):
    health = tmp_path / "health"
    (health / "guardian").mkdir(parents=True)
    (health / "observer").mkdir(parents=True)
    (health / "guardian" / "heartbeat.json").write_text(json.dumps({"heartbeat_ms": 9_000,
                                                      "halts": ["BROKER_UNREACHABLE"]}))
    (health / "observer" / "heartbeat.json").write_text(json.dumps({"heartbeat_ms": 9_000, "healthy": True}))
    assert "HALT:BROKER_UNREACHABLE" in assess(tmp_path, now_ms=10_000)["reasons"]


def test_driver_heartbeat_writes_evidence(tmp_path):
    import subprocess

    from prop_production.driver import BoundedReader

    worker = subprocess.Popen(["cat"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    assert worker.stdin is not None and worker.stdout is not None
    try:
        write_heartbeat(tmp_path, worker, BoundedReader(worker.stdout.fileno()))
    finally:
        worker.stdin.close()
        worker.stdout.close()
        worker.terminate()
        worker.wait()
    record = json.loads((tmp_path / "health" / "guardian" / "heartbeat.json").read_text())
    assert record["schema"] == "guardian_heartbeat_v2"
    assert record["halts"] == []
    assert type(record["heartbeat_ms"]) is int


def test_recover_requires_existing_halt(tmp_path):
    from prop_production.journal import Journal
    journal = Journal(tmp_path / "account.sqlite", "fixture-account", initialize=True)
    try:
        journal.recover("BROKER_UNREACHABLE", 1000, operator="op",
                        incident_id="INC-1", evidence_sha="0" * 64)
        assert False, "recovery without a latched halt must fail"
    except ValueError as error:
        assert "HALT_NOT_PRESENT" in str(error)
    finally:
        journal.close()


def test_recover_requires_operator_and_incident(tmp_path):
    from prop_production.journal import Journal
    journal = Journal(tmp_path / "account.sqlite", "fixture-account", initialize=True)
    try:
        journal.halt("BROKER_UNREACHABLE", 1000)
        for kwargs in ({"operator": "", "incident_id": "INC-1", "evidence_sha": "0" * 64},
                       {"operator": "op", "incident_id": "", "evidence_sha": "0" * 64},
                       {"operator": "op", "incident_id": "INC-1", "evidence_sha": ""},
                       {"operator": "op", "incident_id": "INC-1", "evidence_sha": "forged"},
                       {"operator": "op", "incident_id": "INC-1", "evidence_sha": "g" * 64}):
            try:
                journal.recover(
                    "BROKER_UNREACHABLE", 1000, operator=kwargs["operator"],
                    incident_id=kwargs["incident_id"], evidence_sha=kwargs["evidence_sha"],
                )
                assert False, f"invalid recovery evidence accepted: {kwargs}"
            except ValueError as error:
                assert ("RECOVERY_IDENTITY_REQUIRED" in str(error)
                        or "RECOVERY_EVIDENCE_DIGEST_INVALID" in str(error))
    finally:
        journal.close()


def test_recover_preserves_unrelated_halts(tmp_path):
    from prop_production.journal import Journal
    journal = Journal(tmp_path / "account.sqlite", "fixture-account", initialize=True)
    try:
        journal.halt("BROKER_UNREACHABLE", 1000)
        journal.halt("UNKNOWN_OUTCOME", 1100)
        journal.recover("BROKER_UNREACHABLE", 2000, operator="op",
                        incident_id="INC-3", evidence_sha="b" * 64)
        state = journal.snapshot()
        # Unrelated HALT keeps the runtime HALTED; only a clean sheet disarms.
        assert state["halts"] == ["UNKNOWN_OUTCOME"]
        assert state["runtime"]["state"] == "HALTED"
        assert state["runtime"]["permit"] is None
        journal.recover("UNKNOWN_OUTCOME", 2100, operator="op",
                        incident_id="INC-4", evidence_sha="c" * 64)
        state = journal.snapshot()
        assert state["halts"] == []
        assert state["runtime"]["state"] == "DISARMED"
    finally:
        journal.close()


def test_recover_revokes_permits_and_advances_epoch(tmp_path):
    from prop_production.journal import Journal
    journal = Journal(tmp_path / "account.sqlite", "fixture-account", initialize=True)
    try:
        journal.halt("BROKER_UNREACHABLE", 1000)
        epoch_before = journal.snapshot()["runtime"]["boot_epoch"]
        journal.recover("BROKER_UNREACHABLE", 2000, operator="op",
                        incident_id="INC-2", evidence_sha="a" * 64)
        state = journal.snapshot()
        assert state["halts"] == []
        assert state["runtime"]["boot_epoch"] == epoch_before + 1  # fresh epoch, stale permits dead
        assert state["runtime"]["permit"] is None
        assert state["runtime"]["last_recovery"]["incident_id"] == "INC-2"
    finally:
        journal.close()


def test_watchdog_detects_frozen_journal(tmp_path):
    """Same sequence + boot epoch across two windows: hung worker, not quiet."""
    from prop_production.watchdog import assess, write_evidence
    health = tmp_path / "health"
    (health / "guardian").mkdir(parents=True)
    (health / "observer").mkdir(parents=True)
    heartbeat = {"heartbeat_ms": 9_000, "last_progress_ms": 9_000,
                 "journal_sequence": 7, "certainty": "COHERENT",
                 "boot_epoch": 3, "halts": []}
    (health / "guardian" / "heartbeat.json").write_text(json.dumps(heartbeat))
    (health / "observer" / "heartbeat.json").write_text(json.dumps({"heartbeat_ms": 9_000, "healthy": True}))
    first = assess(tmp_path, now_ms=10_000)
    write_evidence(tmp_path / "watchdog", first)
    second = assess(tmp_path, now_ms=15_000)  # same sequence, same boot epoch
    assert "SEQUENCE_NOT_ADVANCING" in second["reasons"]


def test_watchdog_allows_restart_and_quiet(tmp_path):
    """A restart (new boot epoch) or a gap outside the window is not a hang."""
    from prop_production.watchdog import assess, write_evidence
    health = tmp_path / "health"
    (health / "guardian").mkdir(parents=True)
    (health / "observer").mkdir(parents=True)
    (health / "guardian" / "heartbeat.json").write_text(json.dumps({
        "heartbeat_ms": 9_000, "last_progress_ms": 9_000, "journal_sequence": 7,
        "certainty": "COHERENT", "boot_epoch": 3, "halts": []}))
    (health / "observer" / "heartbeat.json").write_text(json.dumps({"heartbeat_ms": 9_000, "healthy": True}))
    first = assess(tmp_path, now_ms=10_000)
    write_evidence(tmp_path / "watchdog", first)
    # Restart: boot epoch advances, sequence unchanged — legitimate.
    (health / "guardian" / "heartbeat.json").write_text(json.dumps({
        "heartbeat_ms": 14_000, "last_progress_ms": 14_000, "journal_sequence": 7,
        "certainty": "COHERENT", "boot_epoch": 4, "halts": []}))
    after_restart = assess(tmp_path, now_ms=15_000)
    assert "SEQUENCE_NOT_ADVANCING" not in after_restart["reasons"]


def test_watchdog_detects_stale_financial_progress(tmp_path):
    """A fresh heartbeat with stale journal progress is an incident."""
    health = tmp_path / "health"
    (health / "guardian").mkdir(parents=True)
    (health / "observer").mkdir(parents=True)
    (health / "guardian" / "heartbeat.json").write_text(json.dumps({
        "heartbeat_ms": 9_000, "last_progress_ms": 9_000 - 500_000,
        "journal_sequence": 7, "certainty": "COHERENT", "boot_epoch": 3, "halts": []}))
    (health / "observer" / "heartbeat.json").write_text(json.dumps({"heartbeat_ms": 9_000, "healthy": True}))
    assert "FINANCIAL_PROGRESS_STALE" in assess(tmp_path, now_ms=10_000)["reasons"]


def test_recover_resets_stale_daily_baseline_for_midnight_incident(tmp_path):
    """A skipped UTC day cannot satisfy the +1 rollover: recovery discards the
    stale baseline (audited) so the next boundary-aligned reconcile bootstraps."""
    from prop_production.journal import Journal
    journal = Journal(tmp_path / "account.sqlite", "fixture-account", initialize=True)
    try:
        journal.halt("MIDNIGHT_BASELINE_UNKNOWN", 1000)
        journal.recover("MIDNIGHT_BASELINE_UNKNOWN", 2000, operator="op",
                        incident_id="INC-5", evidence_sha="d" * 64,
                        reset_daily_baseline=True)
        state = journal.snapshot()
        assert state["halts"] == []
        assert state["finance"] == {}  # stale baseline gone; boundary re-bootstraps
        assert state["runtime"]["last_recovery"]["daily_baseline_reset"] is True
    finally:
        journal.close()


def test_daily_baseline_reset_rejected_for_other_reasons(tmp_path):
    from prop_production.journal import Journal
    journal = Journal(tmp_path / "account.sqlite", "fixture-account", initialize=True)
    try:
        journal.halt("BROKER_UNREACHABLE", 1000)
        try:
            journal.recover("BROKER_UNREACHABLE", 2000, operator="op",
                            incident_id="INC-6", evidence_sha="e" * 64,
                            reset_daily_baseline=True)
            assert False, "reset accepted for a non-midnight incident"
        except ValueError as error:
            assert "DAILY_BASELINE_RESET_ONLY_FOR_MIDNIGHT_INCIDENTS" in str(error)
    finally:
        journal.close()


def test_driver_startup_timeout_defaults_and_bounds(monkeypatch, tmp_path):
    import sys

    from prop_production import driver

    called = {}

    def fake_drive(role, root, *, interval_s):
        called["role"] = role
        called["root"] = root
        called["interval_s"] = interval_s
        called["startup_timeout_s"] = driver.STARTUP_TIMEOUT_S

    monkeypatch.setattr(driver, "drive", fake_drive)
    monkeypatch.setattr(sys, "argv", ["driver.py", "guardian", str(tmp_path)])
    monkeypatch.delenv("PROP_DRIVER_STARTUP_TIMEOUT", raising=False)
    monkeypatch.setattr(driver, "STARTUP_TIMEOUT_S", 90)
    driver.main()
    assert called["startup_timeout_s"] == 90

    monkeypatch.setenv("PROP_DRIVER_STARTUP_TIMEOUT", "120")
    driver.main()
    assert called["startup_timeout_s"] == 120

    monkeypatch.setenv("PROP_DRIVER_STARTUP_TIMEOUT", "999")
    try:
        driver.main()
        assert False, "out-of-bounds PROP_DRIVER_STARTUP_TIMEOUT accepted"
    except SystemExit as error:
        assert "OUT_OF_BOUNDS" in str(error)
    finally:
        monkeypatch.setattr(driver, "STARTUP_TIMEOUT_S", 90)
