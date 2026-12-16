import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from booking.seat_inventory import HOLD_TTL_S, SeatInventory, SeatUnavailable
from booking.waiting_room import WaitingRoom, gateway_allows
from estimation.estimates import compute

S = "ses_premiere"


class Clock:
    def __init__(self):
        self.now = 1_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def inv(tmp_path):
    clock = Clock()
    inv = SeatInventory(str(tmp_path / "shard.db"), clock=clock)
    inv.add_session(S, "AB", 5)
    return inv, clock


def test_concurrent_holds_single_winner(inv):
    inv, _ = inv

    def attempt(i):
        try:
            return inv.hold(S, "A1", f"u{i}", f"k{i}")
        except SeatUnavailable:
            return None

    with ThreadPoolExecutor(32) as pool:
        results = list(pool.map(attempt, range(200)))
    assert sum(r is not None for r in results) == 1


def test_hold_is_idempotent(inv):
    inv, _ = inv
    assert inv.hold(S, "A2", "u1", "same") == inv.hold(S, "A2", "u1", "same")


def test_expired_hold_releases_seat(inv):
    inv, clock = inv
    first = inv.hold(S, "B1", "u1", "k1")
    with pytest.raises(SeatUnavailable):
        inv.hold(S, "B1", "u2", "k2")
    clock.now += HOLD_TTL_S + 1
    assert inv.hold(S, "B1", "u2", "k3") != first
    with pytest.raises(SeatUnavailable):
        inv.confirm(first, "pay-1")               # late payment -> refund, not a second ticket


def test_confirm_idempotent_and_unique_ticket(inv):
    inv, _ = inv
    h = inv.hold(S, "B2", "u1", "k1")
    assert inv.confirm(h, "pay") == inv.confirm(h, "pay")
    assert inv.tickets_for(S, "B2") == 1
    with pytest.raises(sqlite3.IntegrityError):
        inv.raw_insert_ticket(S, "B2", "u9")


def test_sold_seat_cannot_be_held(inv):
    inv, _ = inv
    inv.confirm(inv.hold(S, "A3", "u1", "k1"), "p1")
    with pytest.raises(SeatUnavailable):
        inv.hold(S, "A3", "u2", "k2")


def test_waiting_room_tokens():
    room = WaitingRoom("film", rate_per_s=10)
    room.open_sale([f"v{i}" for i in range(35)])
    assert room.eta_seconds("v0") <= 3.5
    tokens = room.admit_tick(now=0)
    assert len(tokens) == 10 and room.admitted == 10
    assert gateway_allows(tokens[0], 5)
    assert not gateway_allows(tokens[0], 601)                  # expired
    assert not gateway_allows(dict(tokens[0], film_id="other"), 5)


def test_estimates():
    v = {line.name: line.value for line in compute()}
    assert v["average QPS"] == pytest.approx(231.5, abs=0.1)
    assert v["flash-sale QPS"] == pytest.approx(33_333, abs=1)
    assert v["flash / normal peak"] == pytest.approx(28.8, abs=0.1)
    assert v["with replication"] == pytest.approx(4.43, abs=0.01)
    assert v["CDN bandwidth, flash-sale"] == pytest.approx(66.7, abs=0.1)
