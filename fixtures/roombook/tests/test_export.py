from datetime import date

from roombook.export import export_csv
from roombook.reservations import Booking


def booking(guest: str, room: int = 12) -> Booking:
    return Booking(guest, room, date(2026, 11, 14), date(2026, 11, 18))


def test_export_returns_bytes():
    assert isinstance(export_csv([booking("Okafor")]), bytes)


def test_export_has_header_row():
    first_line = export_csv([]).decode("utf-8").splitlines()[0]
    assert first_line == "guest,room,check_in,check_out"


def test_export_of_no_bookings_is_header_only():
    assert export_csv([]).decode("utf-8") == "guest,room,check_in,check_out\n"


def test_export_has_one_row_per_booking():
    data = export_csv([booking("Okafor"), booking("Haldane", 7)]).decode("utf-8")
    assert len(data.splitlines()) == 3


def test_export_row_content():
    lines = export_csv([booking("Okafor")]).decode("utf-8").splitlines()
    assert lines[1] == "Okafor,12,2026-11-14,2026-11-18"


def test_export_quotes_commas_in_names():
    lines = export_csv([booking("Berg, Jonas")]).decode("utf-8").splitlines()
    assert lines[1].startswith('"Berg, Jonas",')
