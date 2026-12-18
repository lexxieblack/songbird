from dashboard.access import ADMINISTRATOR, VIEW_CHANNEL, resolve_access

USER = {"id": 42, "username": "lexxie"}


def test_member_with_view_channel_gets_access() -> None:
    access = resolve_access({"10": VIEW_CHANNEL}, USER, 10, active=True)

    assert access is not None
    assert access.is_admin is False
    assert access.user_id == 42


def test_administrator_gets_access_without_view_channel() -> None:
    access = resolve_access({"10": ADMINISTRATOR}, USER, 10, active=True)

    assert access is not None
    assert access.is_admin is True


def test_missing_guild_or_permission_is_denied() -> None:
    assert resolve_access({}, USER, 10, active=True) is None
    assert resolve_access({"10": 0}, USER, 10, active=True) is None
    assert resolve_access({"11": ADMINISTRATOR}, USER, 10, active=True) is None


def test_inactive_guild_or_missing_user_is_denied() -> None:
    assert resolve_access({"10": ADMINISTRATOR}, USER, 10, active=False) is None
    assert resolve_access({"10": ADMINISTRATOR}, None, 10, active=True) is None
