from datetime import datetime, timedelta, timezone


def _fmt(value: datetime) -> str:
    return value.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def utc_now() -> str:
    return _fmt(datetime.now(timezone.utc))


def utc_after(seconds: float) -> str:
    return _fmt(datetime.now(timezone.utc) + timedelta(seconds=seconds))
