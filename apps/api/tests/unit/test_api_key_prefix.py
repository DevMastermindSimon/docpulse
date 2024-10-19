from core.security import api_key_prefix


def test_prefix_can_contain_underscores() -> None:
    assert api_key_prefix("dp_ab_cd_ef_secret_with_underscores") == "dp_ab_cd_ef"
    assert api_key_prefix("dp_short_secret") is None
