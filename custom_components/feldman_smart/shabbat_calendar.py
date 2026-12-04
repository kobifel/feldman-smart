"""Resolve dates supplied by Home Assistant's Jewish Calendar."""

from datetime import date, datetime, timedelta, timezone

DAY = timedelta(days=1)
LABELS = {
    "yom tov": "holy", "יום טוב": "holy",
    "fast day": "fast", "יום צום": "fast",
    "candle lighting": "entry", "הדלקת נרות": "entry",
    "havdalah": "exit", "הבדלה": "exit",
}
PERMITTED = {"melacha permitted holiday", "melacha permitted", "חג מותר במלאכה",
             "חג שמותרת בו מלאכה", "חג (מלאכה מותרת)", "חג שמלאכה מותרת בו",
             "חג שבו מותרת מלאכה"}


def civil_time(day, hour, zone):
    """Return a local timestamp only when the wall time has one meaning."""
    wall = datetime.combine(day, hour)
    candidates = {
        instant
        for fold in (0, 1)
        if (instant := wall.replace(tzinfo=zone, fold=fold).astimezone(timezone.utc))
        .astimezone(zone).replace(tzinfo=None) == wall
    }
    if len(candidates) != 1:
        raise ValueError("ambiguous_local_time")
    return candidates.pop()


def calendar_events(events, zone):
    """Read the integration's dated holidays and timed boundary events."""
    holidays = {}
    boundaries = {}
    for event in events:
        start = event.get("start")
        title = event.get("summary", "").strip()
        if not start or not title:
            continue
        if len(start) == 10:
            lines = event.get("description", "").splitlines()
            types = [line.partition(":")[2].strip().casefold() for line in lines
                     if line.partition(":")[0].strip().casefold() in {"holiday type", "סוג החג"}]
            if not types:
                continue
            category = LABELS.get(types[0], "calendar_holiday")
            if types[0] in PERMITTED:
                category = "permitted"
            holidays.setdefault(date.fromisoformat(start), []).append((title, category))
        elif kind := LABELS.get(title.casefold()):
            if kind not in {"entry", "exit"}:
                continue
            instant = datetime.fromisoformat(start)
            if instant.tzinfo is None:
                raise ValueError("calendar_timezone_missing")
            boundaries.setdefault((instant.astimezone(zone).date(), kind), set()).add(
                instant.astimezone(timezone.utc))
    return holidays, boundaries


def occurrences(rule, events, zone, start, end):
    """Translate event dates and authoritative boundaries to execution times."""
    holidays, boundaries = calendar_events(events, zone)
    days = [start + DAY * index for index in range((end - start).days + 1)]
    holy = {day for day in days if day.weekday() == 5 or
            any(kind == "holy" for _, kind in holidays.get(day, ()))}
    category = rule["event"]
    if category == "specific":
        matched = {day for day in days if
                   any(name == rule["holiday"] for name, _ in holidays.get(day, ()))}
    elif category == "fast":
        matched = {day for day in days if
                   any(kind == "fast" for _, kind in holidays.get(day, ()))}
    elif category == "shabbat":
        matched = {day for day in holy if day.weekday() == 5}
    elif category == "holy":
        matched = {day for day in holy if
                   any(kind == "holy" for _, kind in holidays.get(day, ()))}
    else:
        matched = holy

    result = set()
    problems = set()
    for first in sorted(day for day in matched if day - DAY not in matched):
        last = first
        while last + DAY in matched:
            last += DAY
        day = first + DAY * (rule["day"] - 1)
        if day > last:
            continue
        timing = rule["timing"]
        if timing == "fixed":
            hour = datetime.strptime(rule["time"], "%H:%M").time()
            try:
                result.add(civil_time(day, hour, zone))
            except ValueError as error:
                problems.add(str(error))
            continue
        if day not in holy or category == "fast" or (
            category == "specific" and not any(name == rule["holiday"] and kind == "holy"
                                               for name, kind in holidays.get(day, ()))
        ):
            problems.add("fixed_time_required")
            continue
        left = right = day
        while left - DAY in holy:
            left -= DAY
        while right + DAY in holy:
            right += DAY
        if left == start or right == end:
            continue
        boundary = (left - DAY, "entry") if timing.endswith("entry") else (right, "exit")
        values = boundaries.get(boundary, set())
        if len(values) != 1:
            problems.add("boundary_unavailable")
            continue
        minutes = rule["minutes"] * (-1 if timing.startswith("before") else 1)
        result.add(next(iter(values)) + timedelta(minutes=minutes))
    return sorted(result), sorted(problems)
