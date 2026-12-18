from dashboard.discord_api import ADMINISTRATOR, MANAGE_ROLES, VIEW_CHANNEL, _apply_overwrites, _permissions

GUILD = {"id": "1", "owner_id": "99"}
ROLES = [
    {"id": "1", "permissions": str(VIEW_CHANNEL)},
    {"id": "2", "permissions": str(MANAGE_ROLES)},
]
MEMBER = {"user": {"id": "50"}, "roles": ["2"]}


def test_owner_and_administrator_get_all_permissions() -> None:
    assert _permissions(GUILD, ROLES, {"user": {"id": "99"}, "roles": []}) == ADMINISTRATOR

    admin_role = [{"id": "5", "permissions": str(ADMINISTRATOR)}]
    assert _permissions(GUILD, admin_role, {"user": {"id": "50"}, "roles": ["5"]}) == ADMINISTRATOR


def test_base_permissions_union_everyone_and_member_roles() -> None:
    assert _permissions(GUILD, ROLES, MEMBER) == VIEW_CHANNEL | MANAGE_ROLES


def test_channel_overwrites_apply_in_order_with_allow_winning() -> None:
    channel = {
        "permission_overwrites": [
            {"id": "1", "type": 0, "allow": "0", "deny": str(VIEW_CHANNEL)},
            {"id": "2", "type": 0, "allow": str(VIEW_CHANNEL), "deny": "0"},
        ]
    }
    perms = _apply_overwrites(VIEW_CHANNEL | MANAGE_ROLES, channel, 1, MEMBER, {"2"})
    assert perms & VIEW_CHANNEL


def test_member_overwrite_beats_role_overwrite() -> None:
    channel = {
        "permission_overwrites": [
            {"id": "2", "type": 0, "allow": str(VIEW_CHANNEL), "deny": "0"},
            {"id": "50", "type": 1, "allow": "0", "deny": str(VIEW_CHANNEL)},
        ]
    }
    perms = _apply_overwrites(VIEW_CHANNEL | MANAGE_ROLES, channel, 1, MEMBER, {"2"})
    assert not (perms & VIEW_CHANNEL)
    assert perms & MANAGE_ROLES


def test_administrator_bypasses_overwrites() -> None:
    channel = {"permission_overwrites": [{"id": "1", "type": 0, "allow": "0", "deny": str(VIEW_CHANNEL)}]}
    assert _apply_overwrites(ADMINISTRATOR, channel, 1, MEMBER, {"2"}) == ADMINISTRATOR
