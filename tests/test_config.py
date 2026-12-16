import pytest

from insightflow.config import AppConfig, ConfigError, load_config


def test_defaults_match_approved_limits():
    config = load_config()
    assert (config.max_upload_mb, config.max_rows, config.max_columns) == (10, 100_000, 100)
    assert config.max_upload_bytes == 10 * 1024 * 1024
    assert config.default_currency == "INR"
    assert config.default_date_format == "DD/MM/YYYY"
    assert config.default_reference_mode == "latest_in_data"


def test_overrides_are_applied():
    config = load_config({"max_rows": 50_000, "default_reference_mode": "today", "insight_min_share": 1})
    assert config.max_rows == 50_000
    assert config.default_reference_mode == "today"
    assert config.insight_min_share == 1.0


@pytest.mark.parametrize(
    "overrides",
    [
        {"max_rowz": 5},                        # typo must not be ignored silently
        {"max_rows": "100"},                    # wrong type
        {"max_rows": True},                     # bool is not an int here
        {"max_upload_mb": 0},
        {"max_columns": 1000},
        {"default_reference_mode": "yesterday"},
        {"default_date_format": "DD-MM-YY"},
        {"default_currency": "rupees"},
        {"numeric_parse_ratio": 1.5},
    ],
)
def test_invalid_overrides_are_rejected(overrides):
    with pytest.raises(ConfigError):
        load_config(overrides)


def test_config_is_immutable():
    with pytest.raises(AttributeError):
        AppConfig().max_rows = 1  # type: ignore[misc]


def test_streamlit_upload_cap_matches_config():
    import tomllib
    from pathlib import Path

    toml = tomllib.loads(Path(".streamlit/config.toml").read_text())
    assert toml["server"]["maxUploadSize"] == load_config().max_upload_mb
