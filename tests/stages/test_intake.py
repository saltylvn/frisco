from datetime import date

import pytest

from frisco.adapters.storage import LocalFolderStorage
from frisco.stages.intake import (
    CallRecord,
    IntakeError,
    PublishFailed,
    parse_call_date,
    receive_call,
    validate_deal_id,
)

TODAY = date(2026, 12, 22)


class FakeStore:
    def __init__(self) -> None:
        self.rows: dict[tuple[str, str], dict] = {}
        self.order: list[str] = []

    def find(self, deal_id, content_hash):
        row = self.rows.get((deal_id, content_hash))
        return CallRecord(row["call_id"], row["published"], row["call_date"]) if row else None

    def create(self, call_id, audio_key, deal_id, content_hash, call_date):
        self.order.append("create")
        row = self.rows.setdefault(
            (deal_id, content_hash),
            {
                "call_id": call_id,
                "audio_key": audio_key,
                "call_date": call_date,
                "published": False,
            },
        )
        return CallRecord(row["call_id"], row["published"], row["call_date"])

    def mark_published(self, call_id):
        self.order.append("mark")
        for row in self.rows.values():
            if row["call_id"] == call_id:
                row["published"] = True


class FakePublisher:
    def __init__(self, fail: int = 0) -> None:
        self.sent: list[str] = []
        self.fail = fail
        self.store: FakeStore | None = None
        self.row_existed_at_publish: list[bool] = []

    def publish(self, call_id):
        if self.store is not None:
            self.row_existed_at_publish.append(bool(self.store.rows))
        if self.fail:
            self.fail -= 1
            raise ConnectionError("amqp://user:secret@host down")
        self.sent.append(call_id)


@pytest.fixture
def parts(tmp_path):
    store, pub = FakeStore(), FakePublisher()
    pub.store = store
    return LocalFolderStorage(tmp_path), store, pub


def receive(parts, data, **kw):
    storage, store, pub = parts
    args = {"deal_id": "D-1", "call_date": None, "today": TODAY, "max_minutes": 60}
    return receive_call(data, **{**args, **kw}, storage=storage, store=store, publisher=pub)


def test_stereo_wav_is_stored_committed_then_published_with_ids_only(parts, make_wav):
    data = make_wav()
    receipt = receive(parts, data)
    storage, store, pub = parts
    assert receipt.created
    assert pub.sent == [receipt.call_id]
    assert pub.row_existed_at_publish == [True]  # row committed before the publish
    assert store.order == ["create", "mark"]
    key = f"calls/{receipt.call_id}.wav"
    assert storage.get(key) == data


@pytest.mark.parametrize("value", [None, "", "a b", "../x", "x" * 65, "d;drop", "id\n1"])
def test_missing_or_malformed_deal_id_is_a_400(value):
    with pytest.raises(IntakeError) as err:
        validate_deal_id(value)
    assert err.value.status == 400
    assert "deal_id" in err.value.message


def test_non_stereo_is_rejected_and_nothing_is_stored(parts, make_wav, tmp_path):
    with pytest.raises(IntakeError) as err:
        receive(parts, make_wav(channels=1))
    assert err.value.status == 422
    assert "stereo" in err.value.message
    assert not list(tmp_path.rglob("*.wav"))
    assert parts[2].sent == []


def test_not_a_wav_is_415_and_wrong_width_is_422(parts, make_wav):
    with pytest.raises(IntakeError) as bad:
        receive(parts, b"RIFFnot really audio")
    assert bad.value.status == 415
    with pytest.raises(IntakeError) as wide:
        receive(parts, make_wav(width=1))
    assert wide.value.status == 422


def test_over_the_minutes_limit_is_413(parts, make_wav):
    with pytest.raises(IntakeError) as err:
        receive(parts, make_wav(seconds=61), max_minutes=1)
    assert err.value.status == 413
    assert "1 minutes" in err.value.message
    receive(parts, make_wav(seconds=59), max_minutes=1)  # under it is fine


@pytest.mark.parametrize("rate", [8000, 44100, 48000])
def test_a_sample_rate_other_than_16khz_is_a_422_naming_16khz(parts, make_wav, rate):
    with pytest.raises(IntakeError) as err:
        receive(parts, make_wav(rate=rate))
    assert err.value.status == 422
    assert "16 kHz" in err.value.message
    assert parts[2].sent == []


def test_a_repeated_upload_returns_the_same_call_and_publishes_once(parts, make_wav):
    data = make_wav()
    first = receive(parts, data)
    again = receive(parts, data)
    assert again.call_id == first.call_id
    assert first.created and not again.created
    assert parts[2].sent == [first.call_id]
    other_deal = receive(parts, data, deal_id="D-2")
    assert other_deal.call_id != first.call_id


def test_a_failed_publish_is_recovered_by_repeating_the_upload(parts, make_wav):
    parts[2].fail = 1
    data = make_wav()
    with pytest.raises(PublishFailed) as err:
        receive(parts, data)
    assert "secret" not in str(err.value)  # type name only, never the broker's text
    assert parts[2].sent == []
    again = receive(parts, data)
    assert parts[2].sent == [again.call_id]  # the saved call got its message
    assert len(parts[1].rows) == 1  # no second call


@pytest.mark.parametrize(
    "value", ["2026-13-01", "22/12/2026", "2026-1-5", "yesterday", "2026-12-24"]
)
def test_invalid_or_future_call_date_is_a_400(value):
    with pytest.raises(IntakeError) as err:
        parse_call_date(value, TODAY)
    assert err.value.status == 400


def test_call_date_is_stored_and_never_guessed(parts, make_wav):
    assert parse_call_date("2026-12-22", TODAY) == TODAY  # today is allowed
    assert parse_call_date(None, TODAY) is None
    receive(parts, make_wav(tag=1), call_date="2026-12-01")
    receive(parts, make_wav(tag=2))
    dates = [row["call_date"] for row in parts[1].rows.values()]
    assert dates == [date(2026, 12, 1), None]


def test_the_storage_key_never_comes_from_user_input(parts, make_wav):
    receipt = receive(parts, make_wav(), deal_id="evil-deal_1")
    row = next(iter(parts[1].rows.values()))
    assert row["audio_key"] == f"calls/{receipt.call_id}.wav"


def test_call_date_may_be_one_day_ahead_of_utc_but_no_more():
    assert parse_call_date("2026-12-23", TODAY) == date(2026, 12, 23)  # ahead-of-UTC callers
    with pytest.raises(IntakeError) as err:
        parse_call_date("2026-12-24", TODAY)
    assert err.value.status == 400


def test_a_repeat_with_a_different_call_date_is_a_409_and_changes_nothing(parts, make_wav):
    data = make_wav()
    first = receive(parts, data, call_date="2026-12-01")
    with pytest.raises(IntakeError) as err:
        receive(parts, data, call_date="2026-12-02")
    assert err.value.status == 409
    assert "call_date" in err.value.message
    row = next(iter(parts[1].rows.values()))
    assert row["call_date"] == date(2026, 12, 1)
    assert receive(parts, data, call_date="2026-12-01").call_id == first.call_id  # same date
    assert receive(parts, data).call_id == first.call_id  # omitted: a normal repeat


def test_adding_a_call_date_to_a_repeat_that_had_none_is_a_409(parts, make_wav):
    data = make_wav()
    receive(parts, data)
    with pytest.raises(IntakeError) as err:
        receive(parts, data, call_date="2026-12-01")
    assert err.value.status == 409
    assert next(iter(parts[1].rows.values()))["call_date"] is None
    assert receive(parts, data).call_id  # none on both is a normal repeat


def test_a_409_does_not_publish_an_unpublished_call(parts, make_wav):
    parts[2].fail = 1
    data = make_wav()
    with pytest.raises(PublishFailed):
        receive(parts, data, call_date="2026-12-01")
    with pytest.raises(IntakeError):
        receive(parts, data, call_date="2026-12-02")
    assert parts[2].sent == []
