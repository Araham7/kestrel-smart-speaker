"""Fast rule-based understanding (no LLM): covers the everyday commands in a few ms.

parse(text, devices, now, state) -> Intent(name, slots) or None (None = ask the LLM).

Order matters: the most specific intents are checked first ("light band karo" must be
device control, not "stop"; "5 minute baad yaad dilana" is a reminder, not a timer).
"""
import datetime as dt
from dataclasses import dataclass, field
from .text import tokens, raw_tokens, kw, has, number
from .timeparse import duration, clock_time

ON = kw("on", "chalu", "chala", "chalao", "jala", "jalao", "jalado", "khol", "kholo", "start", "chaalu",
        "चालू", "चला", "चलाओ", "जला", "जलाओ", "ऑन", "खोलो", "चलादो")
OFF = kw("off", "band", "bujha", "bujhao", "bujhado", "bandh", "बंद", "बुझा", "बुझाओ", "ऑफ", "ऑफ़")
ALL = kw("sab", "sabhi", "sare", "saari", "all", "everything", "सब", "सभी", "सारे")
TIMER = kw("timer", "taimar", "टाइमर", "टायमर")
ALARM = kw("alarm", "alaram", "अलार्म", "अलार्म", "jagana", "jaga", "उठाना", "जगाना", "utha", "wake")
REMIND = kw("yaad", "remind", "reminder", "याद", "रिमाइंडर")
DILANA = kw("dilana", "dila", "dilaana", "dilado", "dilaiye", "दिलाना", "दिला", "दिलाओ", "दिलाइए", "me", "remind",
            "reminder", "रिमाइंडर")
REMEMBER = kw("rakhna", "rakho", "rakhiye", "rakhlo", "रखना", "रखो", "रखिए", "remember")
CANCEL = kw("cancel", "hatao", "hata", "mita", "mitao", "delete", "remove", "radd", "हटाओ", "हटा", "रद्द",
            "कैंसल", "बंद", "band", "off")
QUERY = kw("kitna", "kitne", "kitni", "how", "baki", "bacha", "बाकी", "बचा", "कितना", "kab", "list", "kaun", "konse",
           "कौन", "कब", "कितने")
TIME = kw("time", "samay", "baje", "baj", "टाइम", "समय", "बजे", "बज", "clock")
DATE = kw("date", "tarikh", "tareekh", "din", "तारीख", "तारीख़", "दिन", "day")
WEATHER = kw("mausam", "weather", "barish", "baarish", "rain", "temperature", "garmi", "thand", "tapman",
             "मौसम", "बारिश", "तापमान", "गर्मी", "ठंड", "forecast")
MUSIC = kw("gana", "gane", "song", "songs", "music", "geet", "bhajan", "गाना", "गाने", "गीत", "म्यूज़िक",
           "म्यूजिक", "भजन", "सॉन्ग")
PLAY = kw("play", "chalao", "chala", "bajao", "baja", "sunao", "suna", "lagao", "चलाओ", "बजाओ", "सुनाओ", "लगाओ", "चला")
NEXT = kw("next", "agla", "agala", "dusra", "skip", "अगला", "दूसरा")
STOP = kw("stop", "ruko", "ruk", "bas", "chup", "shant", "pause", "रुको", "बस", "चुप", "रुक", "स्टॉप")
VOLUME = kw("volume", "awaz", "awaaz", "aawaz", "sound", "आवाज़", "आवाज", "वॉल्यूम")
UP = kw("badhao", "badha", "up", "zyada", "jyada", "tez", "loud", "louder", "increase", "बढ़ाओ", "बढ़ा", "तेज़", "तेज")
DOWN = kw("kam", "ghatao", "down", "dheere", "dhire", "low", "lower", "decrease", "कम", "घटाओ", "धीरे")
NAME = kw("naam", "name", "नाम")
FORGET = kw("bhool", "bhul", "forget", "भूल")
HELLO = kw("hello", "hi", "namaste", "namaskar", "hey", "नमस्ते", "हेलो", "नमस्कार")
THANKS = kw("thanks", "thank", "shukriya", "dhanyavad", "धन्यवाद", "शुक्रिया")
HELP = kw("help", "madad", "मदद")
CAN = ("kya kar sakte", "kya kar sakta", "क्या कर सकते", "what can you do")
STATUS = kw("status", "halat", "haal", "state", "स्थिति", "हालत", "स्टेटस")
IS = kw("hai", "है", "hain", "हैं", "raha", "rahi", "रहा", "रही", "hua", "हुआ", "is", "are")
IMPERATIVE = kw("karo", "kar", "kijiye", "kardo", "करो", "कर", "कीजिए", "do", "दो", "dijiye", "दीजिए", "please",
                "jalao", "chalao", "bujhao", "जलाओ", "चलाओ", "बुझाओ", "turn", "switch", "dena", "देना")
ANNOUNCE = kw("bolo", "bol", "boliye", "kaho", "kahiye", "announce", "बोलो", "बोल", "बोलिए", "कहो", "कहिए", "एनाउंस")
THAT = kw("ki", "kii", "कि", "की", "that")
WHAT = kw("kya", "what", "क्या", "kahan", "kaha", "where", "कहाँ", "कहां", "kaun", "who", "कौन")


@dataclass
class Intent:
    name: str
    slots: dict = field(default_factory=dict)


def _find_device(toks, devices):
    text = " " + " ".join(toks) + " "
    hits = []
    for key, d in devices.items():
        for n in d.get("names", [key]):
            n2 = " ".join(tokens(n))
            if f" {n2} " in text:
                hits.append(key); break
    return hits


def _strip(toks, used, extra, raw=None):
    """drop used / filler tokens; return the original spelling when `raw` is given"""
    src = raw if raw is not None and len(raw) == len(toks) else toks
    return [src[i] for i, t in enumerate(toks) if i not in used and t not in extra]


REM_FILLER = kw("mujhe", "muje", "mjhe", "ki", "ke", "baad", "bad", "me", "mein", "main", "yaad", "dilana", "dila",
                "dilaana", "dilado", "remind", "reminder", "to", "that", "in", "please", "zara", "jara", "मुझे",
                "की", "कि", "के", "बाद", "में", "याद", "दिलाना", "दिला", "दिलाओ", "दिलाइए", "रिमाइंडर", "प्लीज़",
                "ka", "का", "lagao", "laga", "set", "do", "दो", "dena", "देना", "after", "par", "पर", "about",
                "baje", "बजे", "at")


def parse(text, devices=None, now=None, state=None):
    devices = devices or {}
    now = now or dt.datetime.now()
    state = state or {}
    toks = tokens(text)
    raw = raw_tokens(text)
    if not toks:
        return None
    joined = " ".join(toks)

    # ---- announcement to other speakers: "sab jagah bolo ki khana tayyar hai" / "announce dinner is ready"
    if has(toks, ANNOUNCE) and (has(toks, THAT) or toks[0] == "announce"):
        i = next((i for i, t in enumerate(toks) if t in THAT), 0 if toks[0] == "announce" else None)
        msg = " ".join(raw[i + 1:]) if i is not None else ""
        if msg:
            return Intent("announce", {"text": msg})

    # ---- reminders: "10 minute baad yaad dilana ki doodh lena hai" / "remind me at 7 pm to call mom"
    if has(toks, REMIND) and (has(toks, DILANA) or "remind" in toks):
        d, used = duration(toks)
        when, cused = (None, set()) if d else clock_time(toks, now)
        msg = " ".join(_strip(toks, used | cused, REM_FILLER | kw("shaam", "subah", "raat", "kal", "dopahar",
                                                                   "शाम", "सुबह", "रात", "कल", "दोपहर"), raw))
        if d: when = now + dt.timedelta(seconds=d)
        return Intent("reminder_set", {"when": when, "text": msg})

    # ---- memory: "yaad rakhna ki ...", "mera naam X hai", "mera naam kya hai", "sab bhool jao"
    if has(toks, REMIND) and has(toks, REMEMBER):
        fact = " ".join(_strip(toks, set(), kw("yaad", "rakhna", "rakho", "rakhiye", "rakhlo", "ki", "ke", "please",
                                                "याद", "रखना", "रखो", "रखिए", "की", "कि", "remember", "that"), raw))
        return Intent("remember", {"fact": fact})
    if has(toks, FORGET):
        return Intent("forget", {"all": has(toks, ALL)})
    if has(toks, NAME) and any(t in ("mera", "my", "मेरा", "mere") for t in toks):
        if has(toks, WHAT):
            return Intent("name_query")
        i = next(i for i, t in enumerate(toks) if t in NAME)
        rest = [raw[j] for j in range(i + 1, len(toks)) if toks[j] not in kw("hai", "है", "is", "h")]
        if rest:
            return Intent("name_set", {"name": " ".join(rest[:3]).title()})

    # ---- timers
    if has(toks, TIMER):
        if has(toks, CANCEL) and not duration(toks)[0]:
            return Intent("timer_cancel")
        if has(toks, QUERY):
            return Intent("timer_query")
        d, used = duration(toks)
        label = " ".join(_strip(toks, used, TIMER | kw("ka", "ke", "ki", "for", "set", "laga", "lagao", "lagado", "a",
                                                        "का", "के", "लगाओ", "लगा", "दो", "do", "start", "karo", "करो",
                                                        "minute", "minat", "second", "ghanta")))
        return Intent("timer_set", {"seconds": d, "label": label})

    # ---- alarms
    if has(toks, ALARM):
        if has(toks, CANCEL) and not clock_time(toks, now)[0]:
            return Intent("alarm_cancel")
        if has(toks, QUERY) or "list" in toks:
            return Intent("alarm_list")
        when, _ = clock_time(toks, now)
        if when is None:
            d, _ = duration(toks)
            if d: when = now + dt.timedelta(seconds=d)
        daily = has(toks, kw("roz", "rozana", "daily", "everyday", "har", "रोज़", "रोज", "रोज़ाना", "हर"))
        return Intent("alarm_set", {"when": when, "daily": daily})

    # ---- devices (light / fan / ... from config)
    dev = _find_device(toks, devices)
    # "light on hai kya?" / "kya pankha chal raha hai" / "light ka status" -> question, not command
    if dev and (has(toks, STATUS) or (has(toks, WHAT) and has(toks, IS) and not has(toks, IMPERATIVE))):
        return Intent("device_query", {"devices": dev})
    if dev or (has(toks, ALL) and has(toks, OFF) and not has(toks, MUSIC)):
        if has(toks, ON) and not has(toks, OFF):
            return Intent("device", {"devices": dev, "state": "on"})
        if has(toks, OFF):
            return Intent("device", {"devices": dev or list(devices), "state": "off"})
        if dev:
            return Intent("device", {"devices": dev, "state": "toggle"})

    # ---- volume
    if has(toks, VOLUME):
        n = next((number(t) for t in toks if number(t) is not None), None)
        if n is not None and n > 10:
            return Intent("volume", {"level": int(min(100, n))})
        if has(toks, UP): return Intent("volume", {"change": +15})
        if has(toks, DOWN): return Intent("volume", {"change": -15})
        if n is not None: return Intent("volume", {"level": int(n * 10)})   # "volume 5" -> 50

    # ---- music
    if has(toks, MUSIC) or (state.get("music") and (has(toks, NEXT) or has(toks, STOP) or has(toks, OFF))):
        if has(toks, NEXT): return Intent("music_next")
        if has(toks, STOP) or has(toks, OFF): return Intent("music_stop")
        q = " ".join(_strip(toks, set(), MUSIC | PLAY | kw("koi", "ek", "mera", "mere", "mujhe", "please", "ka", "ki", "ke",
                                                          "wala", "vala", "do", "karo", "a", "some", "the", "कोई", "एक",
                                                          "का", "की", "के", "वाला", "दो", "sunna", "hai", "suniye"), raw))
        return Intent("music_play", {"query": q})
    if toks[0] == "play" and len(toks) > 1:
        return Intent("music_play", {"query": " ".join(toks[1:])})

    # ---- stop (alarm ringing, music, talking)
    if has(toks, STOP) and len(toks) <= 4:
        return Intent("stop")

    # ---- weather
    if has(toks, WEATHER):
        day = 1 if has(toks, kw("kal", "tomorrow", "कल")) else 0
        city = None
        for i, t in enumerate(toks):
            if t in ("in", "mein", "me", "में", "ka", "का", "ki", "की") and i > 0 and toks[i - 1] not in WEATHER | kw("aaj", "kal"):
                city = toks[i - 1] if t != "in" else (toks[i + 1] if i + 1 < len(toks) else None)
                break
        return Intent("weather", {"day": day, "city": city})

    # ---- time / date
    if has(toks, TIME) and (has(toks, WHAT) or has(toks, QUERY) or "abhi" in toks or "अभी" in toks or
                            joined in ("time", "time batao", "टाइम")):
        return Intent("time")
    if has(toks, DATE) and (has(toks, WHAT) or has(toks, kw("aaj", "today", "आज"))):
        return Intent("date")

    if any(c in joined for c in CAN) or (has(toks, HELP) and len(toks) <= 4):
        return Intent("help")
    if has(toks, THANKS) and len(toks) <= 4:
        return Intent("thanks")
    if has(toks, HELLO) and len(toks) <= 3:
        return Intent("hello")

    # ---- recall: "meri chabi kahan hai" -> searched in remembered facts
    if has(toks, WHAT) and state.get("facts"):
        return Intent("recall", {"query": joined})
    return None


# ---------------- which speaker? ("kitchen wale speaker par gaana chalao") ----------------
ROOM_MARK = kw("wale", "wala", "wali", "vale", "vala", "par", "pe", "mein", "me", "में", "पर", "पे", "वाले", "वाला",
               "वाली", "ke", "के", "ka", "का", "in", "on", "speaker", "स्पीकर", "room", "kamre", "कमरे")
ALL_ROOMS = ["sab speakers", "sabhi speakers", "sab speaker", "har speaker", "har kamre", "sab kamron", "sabhi kamron",
             "sab jagah", "har jagah", "har room", "all speakers", "every room", "everywhere", "सब जगह", "हर जगह",
             "सभी स्पीकर", "सब स्पीकर", "हर कमरे", "सभी कमरों", "सब कमरों"]


def extract_target(text, speakers):
    """speakers: {key: [names]}. -> (None | key | "*", text without the room words)
    A room word only counts as a speaker when a marker follows it (wale / par / mein / speaker ...),
    so "kitchen ki light" stays a light command."""
    toks, raw = tokens(text), raw_tokens(text)
    if len(raw) != len(toks): raw = toks
    joined = " " + " ".join(toks) + " "
    for ph in ALL_ROOMS:
        p = " " + " ".join(tokens(ph)) + " "
        if p in joined:
            k = len(p.split())
            i = next(i for i in range(len(toks)) if toks[i:i + k] == p.split())
            j = i + k
            while j < len(toks) and toks[j] in ROOM_MARK: j += 1
            return "*", " ".join(raw[:i] + raw[j:])
    for key, names in speakers.items():
        for n in names:
            nt = tokens(n)
            if not nt: continue
            for i in range(len(toks) - len(nt) + 1):
                j = i + len(nt)
                if toks[i:j] == nt and j < len(toks) and toks[j] in ROOM_MARK:
                    while j < len(toks) and toks[j] in ROOM_MARK: j += 1
                    return key, " ".join(raw[:i] + raw[j:])
    return None, text
