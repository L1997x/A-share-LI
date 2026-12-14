"""Shanghai sessions and independently timestamped, executable quote checks."""
from bisect import bisect_right
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path

CN = timezone(timedelta(hours=8))
CALENDAR = Path(__file__).with_name("sessions.json")
DAYS = json.loads(CALENDAR.read_text(encoding="utf-8"))


def mainboard(code):
    return (isinstance(code, str) and len(code) == 6 and code.isascii() and code.isdigit()
            and code.startswith(("000", "001", "002", "003", "600", "601", "603", "605")))


def refresh_calendar():
    import akshare as ak
    fetch = getattr(ak, "calendar_trade_date_hist_sina", None) or ak.tool_trade_date_hist_sina
    dates = sorted({str(d)[:10] for d in fetch()["trade_date"] if str(d) >= "2018"})
    if len(dates) >= len(DAYS) and dates[-1] > DAYS[-1]:
        DAYS[:] = dates


def shift(day, n):
    i = bisect_right(DAYS, day) - 1 + n
    return DAYS[i] if 0 <= i < len(DAYS) else None


def elapsed(start, end):
    return max(0, bisect_right(DAYS, end) - bisect_right(DAYS, start))


def local_time(text):
    dt = datetime.fromisoformat(str(text))
    if dt.tzinfo is None:
        raise ValueError("缺少报价时区")
    return dt.astimezone(CN)


def expected_date(dt):
    if dt.date().isoformat() > DAYS[-1]:
        raise ValueError("超出已核实的交易日历")
    cutoff = dt.date() - timedelta(days=int(dt.strftime("%H:%M") < "09:30"))
    return shift(cutoff.isoformat(), 0)


def session(dt):
    hm = dt.strftime("%H:%M:%S")
    return "09:30:00" <= hm < "11:30:00" or "13:00:00" <= hm < "14:57:00"


def can_trade(payload):
    try:
        dt = local_time(payload.get("generated_at"))
        day = dt.date().isoformat()
        return (not (payload.get("source_status") or {}).get("fallback")
                and day in DAYS and day == payload.get("as_of_date") and session(dt))
    except ValueError:
        return False


def execution_price(payload, row, side):
    """A decision cannot fill at an old review price or at a locked book."""
    if not can_trade(payload) or not row:
        return None
    try:
        now = local_time(payload["generated_at"])
        date = payload["as_of_date"]
        if row.get("live_quote_date") != date:
            return None
        stamp = local_time(f"{date}T{row['live_quote_time']}+08:00")
        if not session(stamp) or not 0 <= (now - stamp).total_seconds() <= 120:
            return None
        if payload.get("signal_at") and stamp <= local_time(payload["signal_at"]):
            return None
        book = float(row["ask" if side == "buy" else "bid"])
        last = float(row["live_quote_price"])
        if not (math.isfinite(last) and math.isfinite(book) and book > 0 and last > 0
                and float(row["volume"]) > 0 and row.get("quote_status") == "00"):
            return None
        return max(last, book) if side == "buy" else min(last, book)
    except (KeyError, TypeError, ValueError):
        return None
