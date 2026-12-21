"""Daily transmission: answer pinning, plays, streaks, and posting targets."""

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from string import ascii_uppercase

from cachetools import TTLCache
from structlog import BoundLogger

from songbird.config import GamesSettings
from songbird.db.models.games.daily import (
    DailyLeaderboardRow,
    DailyPlay,
    DailyResult,
    DailyRow,
    DailyStats,
    DailyStatus,
)
from songbird.db.models.games.settings import GuildGamesSettings
from songbird.db.models.games.wallet import LedgerReason
from songbird.db.session import Database, Repositories
from songbird.games.base import DailyFinished, GameDisabled, InvalidGuess, NotAWord
from songbird.games.daily import WORD_LENGTH, score, select_answer
from songbird.games.words import load_word_lists
from songbird.services.games.wallet import WalletService
from songbird.utils.logging import get_logger


class DailyService:
    def __init__(
        self,
        db: Database,
        settings: GamesSettings,
        wallet: WalletService,
        logger: BoundLogger | None = None,
    ) -> None:
        self.db = db
        self.settings = settings
        self.wallet = wallet
        self.logger = logger or get_logger(__name__)
        # Draft letters are deliberately in memory: confirmed guesses are the durable part.
        self._drafts: TTLCache[tuple[int, date], str] = TTLCache(maxsize=2048, ttl=36 * 60 * 60)

    @staticmethod
    def today() -> date:
        return datetime.now(UTC).date()

    async def answer(self, day: date) -> DailyResult:
        async with self.db.session() as repos:
            return await self._answer_within(repos, day)

    async def status(self, user_id: int) -> DailyStatus:
        now = datetime.now(UTC)
        day = now.date()
        async with self.db.session() as repos:
            answer = await self._answer_within(repos, day)
            play = await repos.daily_plays.find(user_id, day)
            return await self._status_within(repos, user_id, day, answer.answer, play)

    async def start(self, user_id: int) -> DailyStatus:
        if not self.settings.enabled:
            raise GameDisabled("Games are currently disabled.")
        now = datetime.now(UTC)
        day = now.date()
        async with self.db.session() as repos:
            await repos.users.ensure(user_id)
            answer = await self._answer_within(repos, day)
            play = await repos.daily_plays.lock(user_id, day)
            return await self._status_within(repos, user_id, day, answer.answer, play)

    async def guess(self, user_id: int, word: str) -> DailyStatus:
        if not self.settings.enabled:
            raise GameDisabled("Games are currently disabled.")
        now = datetime.now(UTC)
        day = now.date()
        guess = word.strip().lower()
        if len(guess) != WORD_LENGTH or not guess.isascii() or not guess.isalpha():
            raise InvalidGuess
        answers, allowed = load_word_lists(self.settings.answer_list, self.settings.allowed_list)
        if guess not in allowed:
            raise NotAWord

        async with self.db.session() as repos:
            await repos.users.ensure(user_id)
            answer = await self._answer_within(repos, day, answers)
            play = await repos.daily_plays.lock(user_id, day)
            if play.finished_at is not None:
                raise DailyFinished
            if len(play.guesses) >= self.settings.daily_max_guesses:
                raise DailyFinished

            guesses = [entry.upper() for entry in play.guesses] + [guess.upper()]
            solved = guess == answer.answer
            finished = solved or len(guesses) >= self.settings.daily_max_guesses
            finished_at: datetime | None = None
            streak_after = play.streak_after
            bonus = 0

            if finished:
                finished_at = now
                if solved:
                    streak_after = await self._previous_streak_within(repos, user_id, day) + 1
                    bonus = min(
                        self.settings.streak_bonus * streak_after,
                        self.settings.streak_bonus_cap,
                    )
                    if bonus:
                        await self.wallet.payout_within(
                            repos,
                            user_id,
                            bonus,
                            None,
                            LedgerReason.DAILY_STREAK,
                        )
                else:
                    streak_after = 0

            play = await repos.daily_plays.update(
                user_id,
                day,
                guesses=guesses,
                solved=solved,
                finished_at=finished_at,
                streak_after=streak_after,
            )
            result = await self._status_within(
                repos,
                user_id,
                day,
                answer.answer,
                play,
                bonus=bonus,
            )

        self._drafts.pop((user_id, day), None)
        return result

    async def streak(self, user_id: int) -> int:
        day = datetime.now(UTC).date()
        async with self.db.session() as repos:
            play = await repos.daily_plays.find(user_id, day)
            return await self._streak_within(repos, user_id, day, play)

    async def stats(self, user_id: int) -> DailyStats:
        day = datetime.now(UTC).date()
        async with self.db.session() as repos:
            play = await repos.daily_plays.find(user_id, day)
            return DailyStats(
                current_streak=await self._streak_within(repos, user_id, day, play),
                total_solved=await repos.daily_plays.count_solved(user_id),
            )

    async def leaderboard(
        self,
        *,
        user_ids: list[int] | None = None,
        limit: int = 10,
        offset: int = 0,
    ) -> list[DailyLeaderboardRow]:
        now = datetime.now(UTC)
        day = now.date()
        async with self.db.session() as repos:
            seeds = await repos.daily_plays.leaderboard_seeds(user_ids)
            today = await repos.daily_plays.today_plays(day, user_ids)

        today_by_user = {play.user_id: play for play in today}
        rows: list[DailyLeaderboardRow] = []
        for seed in seeds:
            today_play = today_by_user.get(seed.user_id)
            if today_play is not None and today_play.finished_at is not None and not today_play.solved:
                current = 0
            elif seed.last_solved in {day, day - timedelta(days=1)}:
                current = seed.last_streak
            else:
                current = 0

            rows.append(
                DailyLeaderboardRow(
                    user_id=seed.user_id,
                    current_streak=current,
                    total_solved=seed.total_solved,
                    finished_today=seed.last_finished_at if seed.last_solved == day else None,
                )
            )

        # ponytail: ranks in Python over every solved user in scope. Fine for an early
        # population; move the ordering into SQL if the leaderboard grows past cache size.
        never = datetime.max.replace(tzinfo=UTC)
        rows.sort(
            key=lambda row: (
                -row.current_streak,
                -row.total_solved,
                row.finished_today or never,
            )
        )
        return rows[offset : offset + limit]

    async def set_channel(self, guild_id: int, channel_id: int | None) -> GuildGamesSettings:
        async with self.db.session() as repos:
            await repos.guilds.mark_joined(guild_id)
            await repos.games_settings.ensure(guild_id)
            return await repos.games_settings.set_daily_channel(guild_id, channel_id)

    async def post_targets(self, today: date) -> list[GuildGamesSettings]:
        if not self.settings.enabled:
            return []
        async with self.db.session() as repos:
            return await repos.games_settings.daily_targets(today)

    async def mark_posted(self, guild_id: int, today: date) -> None:
        async with self.db.session() as repos:
            await repos.games_settings.set_last_posted_on(guild_id, today)

    async def prune(self, now: datetime) -> int:
        cutoff = now.date() - timedelta(days=400)
        async with self.db.session() as repos:
            removed = await repos.daily_results.prune_before(cutoff)
        self.prune_drafts(now.date())
        return removed

    def draft(self, user_id: int, day: date) -> str:
        return self._drafts.get((user_id, day), "")

    def type_letter(self, user_id: int, day: date, letter: str) -> str:
        value = letter.strip().upper()
        if len(value) != 1 or value not in ascii_uppercase:
            raise InvalidGuess
        draft = self.draft(user_id, day)
        if len(draft) < WORD_LENGTH:
            draft += value
            self._drafts[(user_id, day)] = draft
        return draft

    def backspace(self, user_id: int, day: date) -> str:
        draft = self.draft(user_id, day)[:-1]
        key = (user_id, day)
        if draft:
            self._drafts[key] = draft
        else:
            self._drafts.pop(key, None)
        return draft

    def clear_draft(self, user_id: int, day: date) -> None:
        self._drafts.pop((user_id, day), None)

    def prune_drafts(self, day: date) -> None:
        for key in list(self._drafts):
            if key[1] != day:
                self._drafts.pop(key, None)

    async def _answer_within(
        self,
        repos: Repositories,
        day: date,
        answers: Sequence[str] | None = None,
    ) -> DailyResult:
        if answers is None:
            answers, _ = load_word_lists(self.settings.answer_list, self.settings.allowed_list)
        return await repos.daily_results.get_or_create(day, select_answer(day, answers))

    async def _status_within(
        self,
        repos: Repositories,
        user_id: int,
        day: date,
        answer_word: str,
        play: DailyPlay | None,
        *,
        bonus: int = 0,
    ) -> DailyStatus:
        guesses = play.guesses if play is not None else []
        finished = play is not None and play.finished_at is not None
        return DailyStatus(
            day=day,
            rows=[DailyRow(guess=entry.upper(), results=score(entry, answer_word)) for entry in guesses],
            solved=play.solved if play is not None else False,
            finished=finished,
            streak=await self._streak_within(repos, user_id, day, play),
            max_guesses=self.settings.daily_max_guesses,
            answer=answer_word if finished else None,
            bonus=bonus,
        )

    async def _streak_within(
        self,
        repos: Repositories,
        user_id: int,
        day: date,
        play: DailyPlay | None,
    ) -> int:
        if play is not None and play.finished_at is not None:
            return play.streak_after if play.solved else 0

        latest = await repos.daily_plays.latest_solved(user_id)
        if latest is not None and latest.puzzle_date in {day, day - timedelta(days=1)}:
            return latest.streak_after
        return 0

    async def _previous_streak_within(self, repos: Repositories, user_id: int, day: date) -> int:
        yesterday = await repos.daily_plays.find(user_id, day - timedelta(days=1))
        if yesterday is not None and yesterday.solved:
            return yesterday.streak_after
        return 0
