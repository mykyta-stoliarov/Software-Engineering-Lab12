"""Demo: 500 buyers click the same premiere seat at the same moment.

Run:  python -m booking.demo
"""
import os
import sqlite3
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

from booking.seat_inventory import SeatInventory, SeatUnavailable
from booking.waiting_room import WaitingRoom, gateway_allows

BUYERS = 500


def main() -> None:
    path = os.path.join(tempfile.mkdtemp(), "shard_07.db")
    inv = SeatInventory(path)
    inv.add_session("ses_premiere_kyiv_imax_1900", "ABCDEFGHIJ", 20)     # 200 seats

    def attempt(i: int):
        try:
            return inv.hold("ses_premiere_kyiv_imax_1900", "F12", f"user_{i}", f"hold-user_{i}-F12")
        except SeatUnavailable:
            return None

    started = time.monotonic()
    with ThreadPoolExecutor(64) as pool:
        holds = list(pool.map(attempt, range(BUYERS)))
    winners = [h for h in holds if h]
    print(f"{BUYERS} concurrent holds on seat F12: {len(winners)} succeeded, "
          f"{BUYERS - len(winners)} rejected ({time.monotonic() - started:.2f} s)")

    hold_id = winners[0]
    t1 = inv.confirm(hold_id, "pay-confirm-" + hold_id)
    t2 = inv.confirm(hold_id, "pay-confirm-" + hold_id)                # retry after a network timeout
    print(f"confirm twice with the same idempotency key -> {t1} / {t2}, same ticket: {t1 == t2}")
    try:
        inv.raw_insert_ticket("ses_premiere_kyiv_imax_1900", "F12", "user_bug")
    except sqlite3.IntegrityError as e:
        print(f"buggy direct insert of a second ticket -> IntegrityError: {e}")
    print(f"tickets for F12: {inv.tickets_for('ses_premiere_kyiv_imax_1900', 'F12')}")

    room = WaitingRoom("film_dune3", rate_per_s=2000)
    room.open_sale([f"v{i}" for i in range(100_000)])
    print(f"waiting room: 100,000 visitors, admit 2,000/s -> last visitor ETA "
          f"{room.eta_seconds(room.queue[-1]):.0f} s")
    tokens = room.admit_tick(now=0)
    print(f"tick 1: {len(tokens)} tokens issued; gateway accepts token: {gateway_allows(tokens[0], 1)}, "
          f"forged token: {gateway_allows(dict(tokens[0], visitor_id='intruder'), 1)}, "
          f"no token: {gateway_allows(None, 1)}")


if __name__ == "__main__":
    main()
