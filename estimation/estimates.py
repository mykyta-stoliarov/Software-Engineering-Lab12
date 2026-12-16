"""Back-of-the-envelope estimation for the cinema chain booking system (variant 4).

Run:  python -m estimation.estimates
Every value is computed from the assumptions below and printed with its formula.
"""
from dataclasses import dataclass

# ------------------------------------------------------------- assumptions
USERS = 10_000_000
DAU = 1_000_000
REQ_PER_USER_DAY = 20
SECONDS_PER_DAY = 86_400
PEAK_FACTOR = 5                  # evenings 18-22 + Friday releases

CINEMAS = 120
HALLS_PER_CINEMA = 10
SESSIONS_PER_HALL_DAY = 6
AVG_SOLD_PER_SESSION = 60        # average occupancy ~40 % of a 150-seat hall
AVG_SEATS_PER_HALL = 150

PREMIERE_SESSIONS = 600          # 120 cinemas x 5 halls on premiere night
PREMIERE_SEATS_PER_SESSION = 200
FLASH_USERS = 1_000_000
FLASH_REQ_PER_USER = 2           # minimum from the task (page + seat map)
FLASH_REQ_REALISTIC = 5          # page, seat map, refresh, hold, payment
FLASH_WINDOW_S = 60

TICKET_BYTES = 1_000             # ticket + order share + payment ref + audit
SEAT_ROW_BYTES = 100             # seat-session state row
INDEX_OVERHEAD = 1.5
REPLICATION = 3
YEARS = 5

NEW_FILMS_PER_YEAR = 500
FILM_IMAGES_MB = 7               # posters in 3 sizes (2 MB) + 10 stills (5 MB)
TRAILER_MB = 60                  # 1080p + 720p renditions
HALL_SCHEME_KB = 200             # SVG seat map

API_RESPONSE_KB = 20             # JSON incl. seat map
PAGE_WEIGHT_KB = 500             # HTML + JS + poster, served by CDN


@dataclass
class Line:
    name: str
    formula: str
    value: float
    unit: str


def compute():
    out = []

    def add(name, formula, value, unit):
        out.append(Line(name, formula, value, unit))
        return value

    # 1. average QPS
    req_day = add("requests/day", f"{DAU:,} x {REQ_PER_USER_DAY}", DAU * REQ_PER_USER_DAY, "req")
    avg_qps = add("average QPS", f"{req_day:,.0f} / {SECONDS_PER_DAY:,}", req_day / SECONDS_PER_DAY, "QPS")
    # 2. peak
    peak_qps = add("normal peak QPS", f"{avg_qps:,.0f} x {PEAK_FACTOR}", avg_qps * PEAK_FACTOR, "QPS")
    # 3. flash
    flash_req = add("flash-sale requests", f"{FLASH_USERS:,} x {FLASH_REQ_PER_USER}", FLASH_USERS * FLASH_REQ_PER_USER,
                    "req")
    flash_qps = add("flash-sale QPS", f"{flash_req:,.0f} / {FLASH_WINDOW_S}", flash_req / FLASH_WINDOW_S, "QPS")
    add("flash / normal peak", f"{flash_qps:,.0f} / {peak_qps:,.0f}", flash_qps / peak_qps, "x")
    add("flash / average", f"{flash_qps:,.0f} / {avg_qps:,.0f}", flash_qps / avg_qps, "x")
    flash_real = add("flash QPS (5 req/user)", f"{FLASH_USERS:,} x {FLASH_REQ_REALISTIC} / {FLASH_WINDOW_S}",
                     FLASH_USERS * FLASH_REQ_REALISTIC / FLASH_WINDOW_S, "QPS")
    seats = add("premiere seats", f"{PREMIERE_SESSIONS} x {PREMIERE_SEATS_PER_SESSION}",
                PREMIERE_SESSIONS * PREMIERE_SEATS_PER_SESSION, "seats")
    add("buyers per seat", f"{FLASH_USERS:,} / {seats:,.0f}", FLASH_USERS / seats, "")

    # 4. transactional storage
    sessions_year = add("sessions/year", f"{CINEMAS} x {HALLS_PER_CINEMA} x {SESSIONS_PER_HALL_DAY} x 365",
                        CINEMAS * HALLS_PER_CINEMA * SESSIONS_PER_HALL_DAY * 365, "sessions")
    tickets_year = add("tickets/year", f"{sessions_year:,.0f} x {AVG_SOLD_PER_SESSION}",
                       sessions_year * AVG_SOLD_PER_SESSION, "tickets")
    t_raw = add("tickets raw, 5 years", f"{tickets_year:,.0f} x {TICKET_BYTES} B x {YEARS}",
                tickets_year * TICKET_BYTES * YEARS / 1e9, "GB")
    s_raw = add("seat rows raw, 5 years", f"{sessions_year:,.0f} x {AVG_SEATS_PER_HALL} x {SEAT_ROW_BYTES} B x {YEARS}",
                sessions_year * AVG_SEATS_PER_HALL * SEAT_ROW_BYTES * YEARS / 1e9, "GB")
    raw = add("raw total", f"{t_raw:,.0f} + {s_raw:,.0f}", t_raw + s_raw, "GB")
    idx = add("with indexes", f"{raw:,.0f} x {INDEX_OVERHEAD}", raw * INDEX_OVERHEAD, "GB")
    add("with replication", f"{idx:,.0f} x {REPLICATION}", idx * REPLICATION / 1000, "TB")

    # 5. media
    img = add("film images/year", f"{NEW_FILMS_PER_YEAR} x {FILM_IMAGES_MB} MB", NEW_FILMS_PER_YEAR * FILM_IMAGES_MB / 1000,
              "GB")
    trl = add("trailers/year", f"{NEW_FILMS_PER_YEAR} x {TRAILER_MB} MB", NEW_FILMS_PER_YEAR * TRAILER_MB / 1000, "GB")
    halls = add("hall schemes", f"{CINEMAS * HALLS_PER_CINEMA} x {HALL_SCHEME_KB} KB",
                CINEMAS * HALLS_PER_CINEMA * HALL_SCHEME_KB / 1e6, "GB")
    add("media/year", f"{img:,.1f} + {trl:,.1f} + {halls:,.2f}", img + trl + halls, "GB")

    # 6. bandwidth (1 KB = 1000 B, 1 byte = 8 bit)
    add("API bandwidth, average", f"{avg_qps:,.0f} x {API_RESPONSE_KB} KB x 8",
        avg_qps * API_RESPONSE_KB * 8 / 1000, "Mbit/s")
    add("API bandwidth, normal peak", f"{peak_qps:,.0f} x {API_RESPONSE_KB} KB x 8",
        peak_qps * API_RESPONSE_KB * 8 / 1000, "Mbit/s")
    add("API bandwidth, flash-sale", f"{flash_qps:,.0f} x {API_RESPONSE_KB} KB x 8",
        flash_qps * API_RESPONSE_KB * 8 / 1e6, "Gbit/s")
    add("CDN bandwidth, flash-sale", f"{FLASH_USERS:,} x {PAGE_WEIGHT_KB} KB x 8 / {FLASH_WINDOW_S}",
        FLASH_USERS * PAGE_WEIGHT_KB * 8 / FLASH_WINDOW_S / 1e6, "Gbit/s")
    return out


if __name__ == "__main__":
    for line in compute():
        print(f"{line.name:28} = {line.formula:52} = {line.value:>14,.1f} {line.unit}")
