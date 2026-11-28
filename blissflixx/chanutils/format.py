"""Display formatting: sizes, counts, dates and durations."""

import datetime


def byte_size(num, suffix="B"):
    for unit in ["", "K", "M", "G", "T", "P", "E", "Z"]:
        if abs(num) < 1024.0:
            return f"{num:3.1f} {unit}{suffix}"
        num /= 1024.0
    return f"{num:.1f} Y{suffix}"


def number_commas(x):
    if type(x) not in [type(0), type(0)]:
        return "0"
    if x < 0:
        return "-" + number_commas(-x)
    result = ""
    while x >= 1000:
        x, r = divmod(x, 1000)
        result = f",{r:03d}{result}"
    return f"{x}{result}"


def convert_date(iso8601):
    dt = datetime.datetime.fromisoformat(iso8601)
    return f"{dt.year}-{dt.month:02d}-{dt.day:02d}"


def convert_duration(iso8601):
    """
    "duration": "PT4M13S",
    The time is formatted as an ISO 8601 string. PT stands for Time Duration, 4M is
    4 minutes, and 13S is 13 seconds.
    For example, "P3Y6M4DT12H30M5S" represents a duration of "three years, six months,
    four days, twelve hours, thirty minutes, and five seconds".
    """
    per_pos = iso8601.find("T")
    per = ""
    if per_pos > 0:
        per = iso8601[1:per_pos]
        iso8601 = iso8601[per_pos + 1 :]
    h_pos = iso8601.find("H")
    h = ""
    if h_pos > 0:
        h = iso8601[:h_pos]
        iso8601 = iso8601[h_pos + 1 :]
    m = ""
    m_pos = iso8601.find("M")
    if m_pos > 0:
        m = iso8601[:m_pos]
        iso8601 = iso8601[m_pos + 1 :]
    if h:
        if len(m) == 0:
            m = "00"
        if len(m) == 1:
            m = "0" + m
    else:
        if not m:
            m = "0"
    s = ""
    s_pos = iso8601.find("S")
    if s_pos > 0:
        s = iso8601[:s_pos]
    if len(s) == 0:
        s = "00"
    elif len(s) == 1:
        s = "0" + s
    if per:
        return f"{per} {h}:{m}:{s}" if h else f"{per} {m}:{s}"
    return f"{h}:{m}:{s}" if h else f"{m}:{s}"
