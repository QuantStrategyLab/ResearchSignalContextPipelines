from __future__ import annotations

import datetime as dt

from research_signal_context_pipelines.price_history import PriceRow
from research_signal_context_pipelines.theme_momentum import (
    build_theme_momentum_snapshot,
    validate_theme_momentum_snapshot,
)
from research_signal_context_pipelines.theme_universe import SymbolThemeExposure, ThemeDefinition


def _trend_rows(symbol: str, *, start_close: float, daily_step: float, days: int = 280) -> list[PriceRow]:
    start = dt.date(2025, 1, 1)
    return [
        PriceRow(date=start + dt.timedelta(days=idx), symbol=symbol, close=start_close + daily_step * idx)
        for idx in range(days)
    ]


def test_theme_momentum_ranks_strong_broad_theme_first() -> None:
    themes = {
        "hbm_memory": ThemeDefinition(
            taxonomy_version="test-v1",
            theme_id="hbm_memory",
            theme_name="HBM and memory",
            sector="technology",
            horizon="6-24 months",
            description="memory theme",
            source_policy="primary evidence required",
        ),
        "energy_security": ThemeDefinition(
            taxonomy_version="test-v1",
            theme_id="energy_security",
            theme_name="Energy security",
            sector="energy",
            horizon="6-24 months",
            description="energy theme",
            source_policy="primary evidence required",
        ),
    }
    exposures = {
        "MU": SymbolThemeExposure("MU", ("hbm_memory",), "high", "memory exposure"),
        "HBM2": SymbolThemeExposure("HBM2", ("hbm_memory",), "medium", "memory exposure"),
        "XOM": SymbolThemeExposure("XOM", ("energy_security",), "high", "energy exposure"),
        "CVX": SymbolThemeExposure("CVX", ("energy_security",), "high", "energy exposure"),
    }
    rows = (
        _trend_rows("MU", start_close=50, daily_step=0.22)
        + _trend_rows("HBM2", start_close=40, daily_step=0.10)
        + _trend_rows("XOM", start_close=100, daily_step=-0.02)
        + _trend_rows("CVX", start_close=90, daily_step=0.00)
    )

    snapshot = build_theme_momentum_snapshot(
        rows,
        themes=themes,
        exposures=exposures,
        generated_at=dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc),
    )

    ranked = snapshot["theme_ranks"]
    assert snapshot["artifact_type"] == "medium_horizon_theme_context"
    assert snapshot["schema_version"] == "2"
    assert snapshot["expires_at"] == "2025-12-30"
    assert snapshot["model_version"] == "theme-momentum-v1"
    assert snapshot["scoring_version"] == "theme-momentum-rules-v1"
    assert snapshot["horizon"] == "medium"
    assert snapshot["horizon_window"] == "2-12 weeks"
    assert snapshot["horizon_window_label"] == "2-12周"
    assert ranked[0]["theme_id"] == "hbm_memory"
    assert ranked[0]["rank"] == 1
    assert ranked[0]["breadth_3m"] == 1.0
    assert [item["symbol"] for item in ranked[0]["top_symbols"]] == ["MU", "HBM2"]
    assert ranked[0]["momentum_score"] > ranked[1]["momentum_score"]
    assert snapshot["policy"]["execution_allowed"] is False
    assert snapshot["data_quality"]["coverage"]["price_coverage_ratio"] == 1.0


def test_theme_momentum_records_missing_price_coverage() -> None:
    themes = {
        "ai_server_infrastructure": ThemeDefinition(
            taxonomy_version="test-v1",
            theme_id="ai_server_infrastructure",
            theme_name="AI server",
            sector="technology",
            horizon="6-24 months",
            description="server theme",
            source_policy="primary evidence required",
        )
    }
    exposures = {
        "DELL": SymbolThemeExposure("DELL", ("ai_server_infrastructure",), "high", "server exposure"),
        "SMCI": SymbolThemeExposure("SMCI", ("ai_server_infrastructure",), "high", "server exposure"),
    }
    rows = _trend_rows("DELL", start_close=80, daily_step=0.1)

    snapshot = build_theme_momentum_snapshot(rows, themes=themes, exposures=exposures)

    assert snapshot["data_quality"]["missing_price_symbols"] == ["SMCI"]
    assert snapshot["data_quality"]["coverage"]["configured_symbol_count"] == 2
    assert snapshot["data_quality"]["coverage"]["priced_symbol_count"] == 1
    assert snapshot["data_quality"]["coverage"]["price_coverage_ratio"] == 0.5
    assert snapshot["theme_ranks"][0]["component_count"] == 2
    assert snapshot["theme_ranks"][0]["priced_symbol_count"] == 1


def test_theme_momentum_validator_reads_v1_and_v2_metadata() -> None:
    themes = {
        "hbm_memory": ThemeDefinition(
            taxonomy_version="test-v1",
            theme_id="hbm_memory",
            theme_name="HBM and memory",
            sector="technology",
            horizon="6-24 months",
            description="memory theme",
            source_policy="primary evidence required",
        )
    }
    exposures = {"MU": SymbolThemeExposure("MU", ("hbm_memory",), "high", "memory exposure")}
    snapshot = build_theme_momentum_snapshot(
        _trend_rows("MU", start_close=50, daily_step=0.22),
        themes=themes,
        exposures=exposures,
        generated_at=dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc),
    )

    validate_theme_momentum_snapshot(snapshot)
    legacy = dict(snapshot)
    legacy["schema_version"] = "1"
    for key in ("expires_at", "model_version", "scoring_version"):
        legacy.pop(key)
    validate_theme_momentum_snapshot(legacy)


def test_parse_generated_at_normalizes_utc_and_rejects_naive_or_future() -> None:
    import importlib.util
    from pathlib import Path
    import pytest

    script_path = Path(__file__).resolve().parents[1] / "scripts" / "build_theme_momentum_snapshot.py"
    spec = importlib.util.spec_from_file_location("build_theme_momentum_snapshot", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert module.parse_generated_at(None) is None
    assert module.parse_generated_at("2026-05-31T08:00:00+08:00") == dt.datetime(2026, 5, 31, 0, 0, tzinfo=dt.timezone.utc)
    with pytest.raises(ValueError, match="timezone"):
        module.parse_generated_at("2026-05-31T00:00:00")
    with pytest.raises(ValueError, match="future"):
        module.parse_generated_at("2099-01-01T00:00:00Z")
