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
DAYTIME_FASTS = {
    "asara b’tevet", "asara b'tevet", "tzom gedaliah", "ta’anit esther", "ta'anit esther",
    "tzom tammuz", "צום עשרה בטבת", "צום גדליה", "תענית אסתר", "צום שבעה עשר בתמוז",
}
FAST_ZMANIM = {
    "עלות השחר": "start", "alot hashachar": "start", "alot hashachar (dawn)": "start",
    "צאת הכוכבים (18 דק)": "end", "t'set hakochavim (18 min)": "end",
    "tset hakochavim (18 min)": "end", "tseit hakochavim (18 min)": "end",
}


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


def daily_data(daily, zone):
    hebrew_dates = {}
    fast_zmanim = {}
    for event in daily:
        start = event.get("start", "")
        if len(start) == 10 and event.get("summary"):
            hebrew_dates.setdefault(start, set()).add(event["summary"])
        elif start and (slot := FAST_ZMANIM.get(event.get("summary", "").casefold().strip())):
            moment = datetime.fromisoformat(start)
            if moment.tzinfo is not None:
                local = moment.astimezone(zone)
                fast_zmanim.setdefault((local.date(), slot), set()).add(local)
    return hebrew_dates, fast_zmanim


def event_details(yearly, daily, zone, today, now):
    """Return display-only dates and verified boundaries from the two calendars."""
    holidays, boundaries = calendar_events(yearly, zone)
    hebrew_dates, fast_zmanim = daily_data(daily, zone)

    def holy(day):
        return day.weekday() == 5 or any(kind == "holy" for _, kind in holidays.get(day, ()))

    result = []
    for index in range(366):
        day = today + DAY * index
        names = holidays.get(day, ())
        if not names and day.weekday() != 5:
            continue
        date_key = day.isoformat()
        dates = hebrew_dates.get(date_key, set())
        entry = exit_time = None
        if holy(day):
            first = last = day
            while holy(first - DAY):
                first -= DAY
            while holy(last + DAY):
                last += DAY
            for side, values in (
                ("entry", boundaries.get((first - DAY, "entry"), set())),
                ("exit", boundaries.get((last, "exit"), set())),
            ):
                if len(values) == 1:
                    value = next(iter(values)).astimezone(zone)
                    if side == "entry":
                        entry = value
                    else:
                        exit_time = value
            if exit_time is not None and exit_time <= now:
                continue
        options = list(names)
        if day.weekday() == 5:
            options.insert(0, ("", "shabbat"))
        for title, kind in options:
            with_times = kind in {"shabbat", "holy"}
            start_value = entry if with_times else None
            end_value = exit_time if with_times else None
            if kind == "fast" and title.casefold() in DAYTIME_FASTS:
                dawn = fast_zmanim.get((day, "start"), set())
                nightfall = fast_zmanim.get((day, "end"), set())
                start_value = next(iter(dawn)) if len(dawn) == 1 else None
                end_value = next(iter(nightfall)) if len(nightfall) == 1 else None
            result.append({
                "title": title, "kind": kind, "date": date_key,
                "hebrew_date": next(iter(dates)) if len(dates) == 1 else None,
                "entry": start_value.isoformat() if start_value else None,
                "exit": end_value.isoformat() if end_value else None,
            })
    return result


def occurrences(rule, events, zone, start, end, daily=()):
    """Translate event dates and authoritative boundaries to execution times."""
    holidays, boundaries = calendar_events(events, zone)
    _, fast_zmanim = daily_data(daily, zone)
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
        selected_fasts = [name for name, kind in holidays.get(day, ()) if kind == "fast" and (
            category == "fast" or category == "specific" and name == rule["holiday"])]
        if selected_fasts and all(name.casefold() in DAYTIME_FASTS for name in selected_fasts):
            side = "start" if timing.endswith("entry") else "end"
            values = fast_zmanim.get((day, side), set())
            if len(values) != 1:
                problems.add("boundary_unavailable")
                continue
            minutes = rule["minutes"] * (-1 if timing.startswith("before") else 1)
            result.add(next(iter(values)).astimezone(timezone.utc) + timedelta(minutes=minutes))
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
