from songbird.services.server_settings_validation import ChannelFact, RoleFact, auto_roles_error, log_channel_error

ROLES = {
    1: RoleFact(id=1, label="@everyone", is_default=True, managed=False, position=0),
    2: RoleFact(id=2, label="@Members", is_default=False, managed=False, position=1),
    3: RoleFact(id=3, label="@Bots", is_default=False, managed=True, position=2),
    4: RoleFact(id=4, label="@Mods", is_default=False, managed=False, position=5),
}


def test_auto_roles_accepts_assignable_roles() -> None:
    assert auto_roles_error([2], ROLES, bot_can_manage_roles=True, bot_top_role_position=3) is None
    assert auto_roles_error([], ROLES, bot_can_manage_roles=False, bot_top_role_position=0) is None


def test_auto_roles_requires_manage_roles() -> None:
    error = auto_roles_error([2], ROLES, bot_can_manage_roles=False, bot_top_role_position=3)
    assert error is not None and "Manage Roles" in error


def test_auto_roles_rejects_missing_default_managed_and_high_roles() -> None:
    missing = auto_roles_error([99], ROLES, bot_can_manage_roles=True, bot_top_role_position=3)
    assert missing is not None and "no longer exist" in missing

    for role_id in (1, 3, 4):
        error = auto_roles_error([role_id], ROLES, bot_can_manage_roles=True, bot_top_role_position=3)
        assert error is not None
        assert ROLES[role_id].label in error


def test_log_channel_accepts_clean_text_channel() -> None:
    fact = ChannelFact(
        id=10,
        label="#logs",
        text_like=True,
        is_thread=False,
        archived=False,
        locked=False,
        missing_permissions=(),
    )
    assert log_channel_error(10, fact, ("view_channel", "send_messages")) is None


def test_log_channel_rejects_missing_non_text_and_archived() -> None:
    missing = log_channel_error(10, None, ("view_channel",))
    assert missing is not None and "does not exist" in missing

    voice = ChannelFact(
        id=11, label="#voice", text_like=False, is_thread=False, archived=False, locked=False, missing_permissions=()
    )
    assert log_channel_error(11, voice, ("view_channel",)) is not None

    archived = ChannelFact(
        id=12, label="#thread", text_like=True, is_thread=True, archived=True, locked=False, missing_permissions=()
    )
    assert "archived" in str(log_channel_error(12, archived, ("view_channel",)))

    locked = ChannelFact(
        id=13, label="#thread", text_like=True, is_thread=True, archived=False, locked=True, missing_permissions=()
    )
    assert "locked" in str(log_channel_error(13, locked, ("view_channel",)))


def test_thread_requires_thread_send_permission_instead() -> None:
    thread = ChannelFact(
        id=14,
        label="#thread",
        text_like=True,
        is_thread=True,
        archived=False,
        locked=False,
        missing_permissions=("send_messages_in_threads",),
    )
    error = log_channel_error(14, thread, ("send_messages",))
    assert error is not None
    assert "Send Messages In Threads" in error

    thread_ok = ChannelFact(
        id=15, label="#thread", text_like=True, is_thread=True, archived=False, locked=False, missing_permissions=("send_messages",)
    )
    assert log_channel_error(15, thread_ok, ("send_messages",)) is None


def test_missing_permissions_are_named() -> None:
    fact = ChannelFact(
        id=16,
        label="#logs",
        text_like=True,
        is_thread=False,
        archived=False,
        locked=False,
        missing_permissions=("embed_links", "attach_files"),
    )
    error = log_channel_error(16, fact, ("view_channel", "embed_links", "attach_files"))
    assert error is not None
    assert "Embed Links" in error
    assert "Attach Files" in error
    assert "View Channel" not in error
