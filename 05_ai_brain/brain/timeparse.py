"""Durations ("5 minute", "dedh ghanta", "1 ghante 20 minute", "two minutes") and clock
times ("subah 6 baje", "saade 7 baje", "sawa 8", "paune 9", "7:30 pm", "kal shaam 6 baje")."""
import datetime as dt
import re
from .text import number, kw, squeeze

SEC = kw("second", "seconds", "sec", "secs", "sekand", "sekend", "secand", "सेकंड", "सेकेंड", "सैकंड")
MIN = kw("minute", "minutes", "min", "mins", "minat", "mint", "मिनट", "मिनिट", "मिनट्स")
HOUR = kw("hour", "hours", "hr", "hrs", "ghanta", "ghante", "ghanton", "घंटा", "घंटे", "घंटों")
UNIT = {**{w: 1 for w in SEC}, **{w: 60 for w in MIN}, **{w: 3600 for w in HOUR}}


def duration(toks):
    """total seconds and the token indexes used, or (None, set())"""
    total, used, i = 0.0, set(), 0
    while i < len(toks):
        t = toks[i]
        if t in UNIT and i > 0 and number(toks[i - 1]) is not None:
            n = number(toks[i - 1])
            if i > 1 and toks[i - 2] in ("saade", "sade", "साढ़े") and n >= 1:
                n += 0.5; used.add(i - 2)
            total += n * UNIT[t]; used |= {i - 1, i}
        elif t in UNIT and i > 0 and toks[i - 1] in ("a", "an", "ek"):
            total += UNIT[t]; used |= {i - 1, i}
        elif t in UNIT and t in HOUR and (i == 0 or number(toks[i - 1]) is None) and \
                i > 0 and toks[i - 1] in ("half", "adha", "आधा", "आधे", "adhe"):
            total += 1800; used |= {i - 1, i}
        i += 1
    return (total, used) if total > 0 else (None, set())


MORNING = kw("subah", "subha", "savere", "sawere", "morning", "सुबह", "सवेरे", "am", "a.m")
NOON = kw("dopahar", "dopehar", "afternoon", "दोपहर")
EVENING = kw("shaam", "sham", "evening", "शाम")
NIGHT = kw("raat", "rat", "night", "tonight", "रात", "pm", "p.m")
BAJE = kw("baje", "bajke", "bajkar", "baj", "o'clock", "oclock", "बजे", "बजकर", "बज", "at")
TOMORROW = kw("kal", "tomorrow", "कल")
DAY_AFTER = kw("parso", "परसों", "parson")


def clock_time(toks, now: dt.datetime):
    """-> (datetime, used token idx) for a clock time in the text, else (None, set())"""
    hour = minute = None
    used = set()
    for i, t in enumerate(toks):
        m = re.fullmatch(r"(\d{1,2})[:.](\d\d)", t)
        if m:
            hour, minute = int(m.group(1)), int(m.group(2)); used.add(i); break
        n = number(t)
        nxt = toks[i + 1] if i + 1 < len(toks) else ""
        prev = toks[i - 1] if i else ""
        if n is not None and float(n).is_integer() and 0 <= n <= 23 and (nxt in BAJE or nxt in MORNING | NIGHT
                                                                        or prev in BAJE or prev in MORNING | NOON | EVENING | NIGHT):
            hour, minute = int(n), 0; used |= {i}
            if nxt in BAJE: used.add(i + 1)
            if prev in ("saade", "sade", "साढ़े"): minute = 30; used.add(i - 1)
            elif prev in ("sava", "sawa", "सवा"): minute = 15; used.add(i - 1)
            elif prev in ("paune", "पौने"): hour, minute = (hour - 1) % 24, 45; used.add(i - 1)
            # "6 baj kar 20 minute" / "6 bajkar 20"
            if nxt in ("bajkar", "बजकर", "bajke", "baj") and i + 2 < len(toks):
                k = i + 2 + (toks[i + 2] in ("kar", "कर"))
                mm = number(toks[k]) if k < len(toks) else None
                if mm is not None: minute = int(mm); used |= set(range(i + 1, min(k + 2, len(toks))))
            break
    if hour is None:
        return None, set()
    period = None
    for i, t in enumerate(toks):
        if t in MORNING: period = "am"; used.add(i)
        elif t in NOON: period = "noon"; used.add(i)
        elif t in EVENING: period = "pm"; used.add(i)
        elif t in NIGHT: period = "night"; used.add(i)
    day = 0
    for i, t in enumerate(toks):
        if t in TOMORROW: day = 1; used.add(i)
        elif t in DAY_AFTER: day = 2; used.add(i)
    h = hour
    if period == "am" and h == 12: h = 0
    elif period == "noon" and h < 12: h = h + 12 if h <= 5 else h      # "dopahar 2 baje" -> 14
    elif period == "pm" and h < 12: h += 12
    elif period == "night":
        if 5 <= h < 12: h += 12                                          # "raat 9 baje" -> 21
        elif h == 12: h = 0
    base = now.replace(second=0, microsecond=0)
    if period is None and h <= 12:
        if day:   # "kal 6 baje": 5..11 -> morning, 1..4 -> afternoon, 12 -> noon
            hh = h if 5 <= h <= 12 else h + 12
            when = base.replace(hour=hh % 24, minute=minute) + dt.timedelta(days=day)
        else:     # next time the clock shows h:mm (12 h clock)
            cands = [base.replace(hour=(h % 12) + a, minute=minute) + dt.timedelta(days=d)
                     for d in (0, 1) for a in (0, 12)]
            when = min(c for c in cands if c > now)
    else:
        when = base.replace(hour=h % 24, minute=minute) + dt.timedelta(days=day)
        if day == 0 and when <= now:
            when += dt.timedelta(days=1)
    return when, used


def say_duration(sec, dev=False):
    sec = int(round(sec))
    h, r = divmod(sec, 3600); m, s = divmod(r, 60)
    if dev:
        parts = ([f"{h} घंटे"] if h else []) + ([f"{m} मिनट"] if m else []) + ([f"{s} सेकंड"] if s and not h else [])
        return " ".join(parts) or "0 सेकंड"
    parts = ([f"{h} ghante"] if h else []) + ([f"{m} minute"] if m else []) + ([f"{s} second"] if s and not h else [])
    return " ".join(parts) or "0 second"


def say_clock(t: dt.datetime, now: dt.datetime, dev=False):
    h12 = t.hour % 12 or 12
    if dev:
        part = "सुबह" if t.hour < 12 else "दोपहर" if t.hour < 16 else "शाम" if t.hour < 20 else "रात"
        day = "" if t.date() == now.date() else "कल " if (t.date() - now.date()).days == 1 else t.strftime("%d/%m ")
        return f"{day}{part} {h12} बजकर {t.minute} मिनट" if t.minute else f"{day}{part} {h12} बजे"
    part = "subah" if t.hour < 12 else "dopahar" if t.hour < 16 else "shaam" if t.hour < 20 else "raat"
    day = "" if t.date() == now.date() else "kal " if (t.date() - now.date()).days == 1 else t.strftime("%d/%m ")
    return f"{day}{part} {h12} baj kar {t.minute} minute" if t.minute else f"{day}{part} {h12} baje"
