from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace

from songbird.db.models.base import BaseDBModel
from songbird.models.currency import CurrencyError, RateResult
from songbird.models.exception import SongbirdException
from songbird.models.llm import LLMContextMessage, LLMRequest


class _Point(BaseDBModel):
    x: int


def test_base_db_model_reads_attributes_and_ignores_extras() -> None:
    point = _Point.model_validate(SimpleNamespace(x=3, y=4))

    assert point == _Point(x=3)


def test_rate_result_parses_date_and_decimal() -> None:
    result = RateResult.model_validate({"date": "2026-01-02", "base": "USD", "quote": "EUR", "rate": "0.91"})

    assert result.date == datetime(2026, 1, 2).date()
    assert result.rate == Decimal("0.91")


def test_currency_error_carries_data_as_a_songbird_exception() -> None:
    error = CurrencyError("conversion failed", {"base": "USD"})

    assert isinstance(error, SongbirdException)
    assert str(error) == "conversion failed"
    assert error.data == {"base": "USD"}


def test_llm_request_accepts_context_messages() -> None:
    message = LLMContextMessage(role="user", content="hi")

    request = LLMRequest(user_prompt="hello", context_messages=[message])

    assert request.context_messages == [message]


def test_songbird_exception_defaults_to_empty_data() -> None:
    error = SongbirdException("boom")

    assert str(error) == "boom"
    assert error.data == {}


def test_songbird_exception_data_is_per_instance() -> None:
    first = SongbirdException("one")
    second = SongbirdException("two")

    assert first.data is not second.data


def test_songbird_exception_exposes_passed_data() -> None:
    data: dict[str, object] = {"guild_id": 1, "reason": "spam"}

    assert SongbirdException("boom", data).data == data


def test_songbird_exception_with_explicit_none_data() -> None:
    assert SongbirdException("boom", None).data == {}
