"""Placeholder "brain" until Layer 5 (05_ai_brain) exists.
Takes the ASR text, returns (reply_text, intent_dict). A few rule-based intents so the
whole loop can be tested end to end; Layer 5 replaces this with real NLU / an LLM."""
import datetime
import re

# (intent, words that name the thing, words that name the action). A rule matches when one
# word of each list appears as a whole word. Plain word lists instead of regex \b, because
# \b breaks inside Devanagari (vowel signs like ी ा are not "word" characters for regex).
RULES = [
    ("light_on",  ["light", "lite", "batti", "बत्ती", "लाइट"], ["on", "jala", "jalao", "chalu", "जला", "जलाओ", "चालू", "ऑन"]),
    ("light_off", ["light", "lite", "batti", "बत्ती", "लाइट"], ["off", "band", "bujha", "बंद", "बुझा", "ऑफ"]),
    ("fan_on",    ["fan", "pankha", "पंखा"], ["on", "chala", "chalao", "chalu", "चला", "चलाओ", "चालू", "ऑन"]),
    ("fan_off",   ["fan", "pankha", "पंखा"], ["off", "band", "बंद", "ऑफ"]),
    ("time",      ["time", "samay", "baje", "टाइम", "समय", "बजे"], None),
    ("hello",     ["hello", "hi", "namaste", "नमस्ते", "हेलो"], None),
    ("stop",      ["stop", "ruko", "chup", "रुको", "चुप", "बस"], None),
]

REPLIES = {
    "light_on":  ("Theek hai, light on kar di.", "en"),
    "light_off": ("Theek hai, light band kar di.", "en"),
    "fan_on":    ("Pankha chala diya.", "en"),
    "fan_off":   ("Pankha band kar diya.", "en"),
    "hello":     ("Namaste! Main sun raha hoon.", "en"),
    "stop":      ("", "en"),
}


def _words(text):
    return set(re.sub(r"[^\w\u0900-\u097f]+", " ", text.lower()).split())


def reply(text: str):
    t = text.lower()
    w = _words(text)
    for intent, things, actions in RULES:
        if w & set(things) and (actions is None or w & set(actions)):
            if intent == "time":
                now = datetime.datetime.now()
                return f"Abhi {now.hour} baj kar {now.minute} minute hue hain.", {"intent": "time"}
            r, _ = REPLIES[intent]
            return r, {"intent": intent}
    if not t.strip():
        return "Maaf kijiye, main samjha nahi.", {"intent": "none"}
    return f"Aapne kaha: {text}", {"intent": "unknown"}
