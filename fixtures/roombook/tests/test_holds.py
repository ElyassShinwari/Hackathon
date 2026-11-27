from datetime import date, datetime, timedelta

from roombook.holds import HoldBoard, recurring_dates


class FakeClock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 1, 9, 0)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, minutes: int) -> None:
        self.now += timedelta(minutes=minutes)


def make_board() -> tuple[HoldBoard, FakeClock]:
    clock = FakeClock()
    return HoldBoard(clock), clock


def test_new_hold_expires_after_ttl():
    board, clock = make_board()
    hold = board.place("Okafor", 12, timedelta(minutes=30))
    assert hold.expires_at == clock.now + timedelta(minutes=30)


def test_hold_is_active_before_expiry():
    board, clock = make_board()
    hold = board.place("Okafor", 12, timedelta(minutes=30))
    clock.advance(10)
    assert board.is_active(hold) is True


def test_hold_is_inactive_after_expiry():
    board, clock = make_board()
    hold = board.place("Okafor", 12, timedelta(minutes=30))
    clock.advance(45)
    assert board.is_active(hold) is False


def test_active_lists_only_holds_of_the_room():
    board, _ = make_board()
    board.place("Okafor", 12, timedelta(minutes=30))
    board.place("Haldane", 7, timedelta(minutes=30))
    assert [h.guest for h in board.active(12)] == ["Okafor"]


def test_active_skips_expired_holds():
    board, clock = make_board()
    board.place("Okafor", 12, timedelta(minutes=10))
    board.place("Haldane", 12, timedelta(minutes=60))
    clock.advance(30)
    assert [h.guest for h in board.active(12)] == ["Haldane"]


def test_purge_drops_expired_holds():
    board, clock = make_board()
    board.place("Okafor", 12, timedelta(minutes=10))
    board.place("Haldane", 12, timedelta(minutes=60))
    clock.advance(30)
    assert board.purge() == 1
    assert len(board.active(12)) == 1


def test_recurring_dates_daily():
    result = list(recurring_dates(date(2026, 11, 1), 1, 3))
    assert result == [date(2026, 11, 1), date(2026, 11, 2), date(2026, 11, 3)]


def test_recurring_dates_weekly():
    result = list(recurring_dates(date(2026, 11, 1), 7, 3))
    assert result == [date(2026, 11, 1), date(2026, 11, 8), date(2026, 11, 15)]


def test_recurring_dates_count_zero_is_empty():
    assert list(recurring_dates(date(2026, 11, 1), 3, 0)) == []


def test_recurring_dates_single_date():
    assert list(recurring_dates(date(2026, 11, 1), 2, 1)) == [date(2026, 11, 1)]


def test_recurring_dates_cross_month_end():
    result = list(recurring_dates(date(2026, 11, 29), 2, 3))
    assert result[-1] == date(2026, 12, 3)
