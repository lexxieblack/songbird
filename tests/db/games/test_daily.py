"""Daily transmission persistence: answers, plays, streaks, bonuses, and posting."""

import asyncio
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import text

from songbird.db.models.games.daily import DailyStatus
from songbird.db.session import Database
from songbird.games.base import DailyFinished, InvalidGuess, NotAWord
from songbird.games.words import load_words
from tests.support.games import make_harness

pytestmark = pytest.mark.db


async def _solve_yesterday(db: Database, user_id: int, streak: int, today: date) -> None:
    yesterday = today - timedelta(days=1)
    async with db.session() as repos:
        await repos.users.ensure(user_id)
        await repos.daily_plays.lock(user_id, yesterday)
        await repos.daily_plays.update(
            user_id,
            yesterday,
            guesses=["CRANE"],
            solved=True,
            finished_at=datetime.now(UTC) - timedelta(days=1),
            streak_after=streak,
        )


async def test_the_served_answer_is_pinned(db: Database) -> None:
    harness = make_harness(db)
    day = date(2026, 12, 9)

    first = await harness.daily.answer(day)
    second = await harness.daily.answer(day)

    assert first.answer == second.answer
    async with db.session() as repos:
        await repos.session.execute(
            text("UPDATE daily_result SET answer = 'crane' WHERE puzzle_date = :day"),
            {"day": day},
        )

    third = await harness.daily.answer(day)
    assert third.answer == "crane"


async def test_start_creates_one_row_and_an_empty_board(db: Database) -> None:
    harness = make_harness(db)

    first = await harness.daily.start(1)
    second = await harness.daily.start(1)

    assert first.rows == []
    assert first.finished is False
    assert first.max_guesses == 6
    assert second.day == first.day

    async with db.session() as repos:
        play = await repos.daily_plays.find(1, first.day)
    assert play is not None
    assert play.guesses == []


async def test_guesses_reject_bad_input_and_finish_once(db: Database) -> None:
    harness = make_harness(db)
    today = harness.daily.today()
    answer = (await harness.daily.answer(today)).answer
    allowed = set(load_words("allowed.txt"))

    await harness.daily.start(1)
    with pytest.raises(InvalidGuess):
        await harness.daily.guess(1, "four")

    bad_word = next(candidate for candidate in ("zzzzz", "xxxxx", "wwwww") if candidate not in allowed)
    with pytest.raises(NotAWord):
        await harness.daily.guess(1, bad_word)

    wrong = next(word for word in sorted(allowed) if word != answer)
    status = await harness.daily.guess(1, wrong)
    assert len(status.rows) == 1
    assert status.rows[0].guess == wrong.upper()
    assert status.finished is False

    solved = await harness.daily.guess(1, answer)
    assert solved.solved is True
    assert solved.finished is True
    assert solved.streak == 1
    assert solved.bonus == 25
    assert (await harness.wallet.get(1)).balance == 525

    with pytest.raises(DailyFinished):
        await harness.daily.guess(1, answer)

    assert (await harness.wallet.get(1)).balance == 525


async def test_reopening_rebuilds_the_board_from_persisted_guesses(db: Database) -> None:
    harness = make_harness(db)
    today = harness.daily.today()
    answer = (await harness.daily.answer(today)).answer
    allowed = set(load_words("allowed.txt"))
    wrong = next(word for word in sorted(allowed) if word != answer)

    await harness.daily.start(1)
    await harness.daily.guess(1, wrong)
    reopened = await harness.daily.start(1)

    assert len(reopened.rows) == 1
    assert reopened.rows[0].guess == wrong.upper()


async def test_a_fail_resets_the_streak_and_pays_nothing(db: Database) -> None:
    harness = make_harness(db)
    today = harness.daily.today()
    answer = (await harness.daily.answer(today)).answer
    allowed = set(load_words("allowed.txt"))
    max_guesses = harness.settings.daily_max_guesses
    wrong_words = [word for word in sorted(allowed) if word != answer][:max_guesses]
    if len(wrong_words) < max_guesses:
        pytest.skip("the configured allowed list has fewer than six wrong words")

    await _solve_yesterday(db, 1, streak=2, today=today)
    await harness.daily.start(1)

    status: DailyStatus | None = None
    for word in wrong_words:
        status = await harness.daily.guess(1, word)

    assert status is not None
    assert status.finished is True
    assert status.solved is False
    assert status.streak == 0
    assert status.answer == answer
    assert (await harness.wallet.get(1)).balance == 500


async def test_a_solve_after_yesterday_continues_the_streak(db: Database) -> None:
    harness = make_harness(db)
    today = harness.daily.today()
    answer = (await harness.daily.answer(today)).answer

    await _solve_yesterday(db, 1, streak=2, today=today)
    await harness.daily.start(1)
    solved = await harness.daily.guess(1, answer)

    assert solved.streak == 3
    assert solved.bonus == 75
    assert (await harness.wallet.get(1)).balance == 575


async def test_leaderboard_ranks_current_streaks_and_filters_users(db: Database) -> None:
    harness = make_harness(db)
    today = harness.daily.today()
    yesterday = today - timedelta(days=1)
    now = datetime.now(UTC)

    async with db.session() as repos:
        for user_id in (1, 2, 3):
            await repos.users.ensure(user_id)

        await repos.daily_plays.lock(1, yesterday)
        await repos.daily_plays.update(
            1, yesterday, guesses=["CRANE"], solved=True, finished_at=now - timedelta(days=1), streak_after=4
        )
        await repos.daily_plays.lock(1, today)
        await repos.daily_plays.update(1, today, guesses=["CRANE"], solved=True, finished_at=now, streak_after=5)

        await repos.daily_plays.lock(2, today)
        await repos.daily_plays.update(
            2, today, guesses=["CRANE"], solved=True, finished_at=now + timedelta(seconds=1), streak_after=2
        )

        await repos.daily_plays.lock(3, yesterday)
        await repos.daily_plays.update(
            3, yesterday, guesses=["CRANE"], solved=True, finished_at=now - timedelta(days=1), streak_after=3
        )
        await repos.daily_plays.lock(3, today)
        await repos.daily_plays.update(3, today, guesses=["ABCDE"], solved=False, finished_at=now, streak_after=0)

    rows = await harness.daily.leaderboard(limit=10)
    assert [(row.user_id, row.current_streak) for row in rows] == [(1, 5), (2, 2), (3, 0)]

    filtered = await harness.daily.leaderboard(user_ids=[2, 3], limit=10)
    assert [row.user_id for row in filtered] == [2, 3]


async def test_leaderboard_breaks_ties_and_pages_in_sql(db: Database) -> None:
    harness = make_harness(db)
    today = harness.daily.today()
    yesterday = today - timedelta(days=1)
    now = datetime.now(UTC)

    async with db.session() as repos:
        for user_id in (1, 2, 3, 4):
            await repos.users.ensure(user_id)

        await repos.daily_plays.lock(4, today)
        await repos.daily_plays.update(4, today, guesses=["CRANE"], solved=True, finished_at=now, streak_after=5)

        await repos.daily_plays.lock(1, today)
        await repos.daily_plays.update(1, today, guesses=["CRANE"], solved=True, finished_at=now, streak_after=3)

        await repos.daily_plays.lock(2, today)
        await repos.daily_plays.update(
            2, today, guesses=["CRANE"], solved=True, finished_at=now - timedelta(minutes=1), streak_after=3
        )

        await repos.daily_plays.lock(3, yesterday)
        await repos.daily_plays.update(
            3, yesterday, guesses=["CRANE"], solved=True, finished_at=now - timedelta(days=1), streak_after=3
        )

    first_page = await harness.daily.leaderboard(limit=2, offset=0)
    second_page = await harness.daily.leaderboard(limit=2, offset=2)

    assert [row.user_id for row in first_page] == [4, 2]
    assert [row.user_id for row in second_page] == [1, 3]


async def test_double_submit_settles_and_pays_once(db: Database) -> None:
    harness = make_harness(db)
    today = harness.daily.today()
    answer = (await harness.daily.answer(today)).answer

    await harness.daily.start(1)
    results = await asyncio.gather(
        harness.daily.guess(1, answer),
        harness.daily.guess(1, answer),
        return_exceptions=True,
    )

    assert sum(isinstance(result, DailyStatus) for result in results) == 1
    assert sum(isinstance(result, DailyFinished) for result in results) == 1
    assert (await harness.wallet.get(1)).balance == 525

    async with db.session() as repos:
        history = await repos.wallets.history(1, 20)
    assert sum(1 for entry in history if entry.reason == "daily_streak") == 1


async def test_posting_targets_respect_the_date_channel_and_toggle(db: Database) -> None:
    harness = make_harness(db)
    today = date(2026, 12, 9)

    await harness.daily.set_channel(1, 100)
    targets = await harness.daily.post_targets(today)
    assert [target.guild_id for target in targets] == [1]

    await harness.daily.mark_posted(1, today)
    assert await harness.daily.post_targets(today) == []

    await harness.daily.set_channel(1, None)
    assert await harness.daily.post_targets(today + timedelta(days=1)) == []

    await harness.daily.set_channel(1, 100)
    await harness.game.set_guild_enabled(1, False)
    assert await harness.daily.post_targets(today + timedelta(days=1)) == []


async def test_prune_deletes_old_answers_and_stale_drafts(db: Database) -> None:
    harness = make_harness(db)
    now = datetime.now(UTC)
    old_day = now.date() - timedelta(days=401)
    harness.daily.type_letter(1, old_day, "A")

    async with db.session() as repos:
        await repos.daily_results.get_or_create(old_day, "crane")
        await repos.daily_results.get_or_create(now.date(), "crane")

    removed = await harness.daily.prune(now)

    assert removed == 1
    assert harness.daily.draft(1, old_day) == ""
    async with db.session() as repos:
        assert await repos.daily_results.find(old_day) is None
        assert await repos.daily_results.find(now.date()) is not None


async def test_drafts_are_bounded_to_five_letters(db: Database) -> None:
    harness = make_harness(db)
    day = date(2026, 12, 9)

    for letter in "ABCDEF":
        draft = harness.daily.type_letter(1, day, letter)

    assert draft == "ABCDE"
    assert harness.daily.backspace(1, day) == "ABCD"
    harness.daily.clear_draft(1, day)
    assert harness.daily.draft(1, day) == ""
