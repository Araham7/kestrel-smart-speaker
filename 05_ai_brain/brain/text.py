"""Text normalisation + Hindi/English number and time words.

ASR (Whisper) gives Hinglish in two scripts: "light on karo" or "लाइट ऑन करो", digits
as "5" or "पांच" or "५". Everything downstream works on tokens from `tokens()`:
lower-case, punctuation removed, Devanagari digits -> 0-9, Roman words with repeated
vowels squeezed ("jalaao" -> "jalao", "paanch" -> "panch") so spelling variants match.
"""
import re
import unicodedata

_DEV_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


def squeeze(w: str) -> str:
    if w.isascii():
        w = re.sub(r"([aeiou])\1+", r"\1", w)        # aa->a, ee->e, oo->o
        w = re.sub(r"(.)\1{2,}", r"\1\1", w)
    return w


def normalize(text: str, squeeze_words=True) -> str:
    t = text.translate(_DEV_DIGITS).lower()
    t = t.replace("।", " ").replace("?", " ").replace("!", " ").replace(",", " ")
    # keep letters, combining marks (Devanagari matras ि ी ं ्), digits, ':' and '.'
    t = "".join(c if unicodedata.category(c)[0] in "LMN" or c in ":." else " " for c in t)
    t = re.sub(r"(?<!\d)[.:](?!\d)", " ", t)           # keep 7:30 and 1.5, drop other dots
    return " ".join(squeeze(w) if squeeze_words else w for w in t.split())


def tokens(text: str):
    return normalize(text).split()


def raw_tokens(text: str):
    """same split as tokens() but spelling kept ("doodh", not "dodh") - for messages"""
    return normalize(text, squeeze_words=False).split()


def kw(*words):
    """keyword set, normalised the same way as the input"""
    return {squeeze(w.lower()) for w in words}


def has(toks, words) -> bool:
    s = set(toks)
    return any(w in s for w in words) or any(" " in w and w in " ".join(toks) for w in words)


# ---------------- numbers ----------------
_HI_ROMAN = ("ek do tin char panch chhah saat aath nau das gyarah barah terah chaudah pandrah "
             "solah satrah atharah unnis bis ikkis bais teis chaubis pachchis chhabbis sattais "
             "atthais untis tis iktis battis taintis chauntis paintis chhattis saintis adtis "
             "untalis chalis iktalis bayalis taintalis chavalis paintalis chhiyalis saintalis "
             "adtalis unchas pachas ikyavan bavan tirpan chauvan pachpan chhappan sattavan "
             "atthavan unsath sath").split()
_HI_DEV = ("एक दो तीन चार पांच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह "
           "उन्नीस बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस इकतीस "
           "बत्तीस तैंतीस चौंतीस पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस चालीस इकतालीस बयालीस "
           "तैंतालीस चवालीस पैंतालीस छियालीस सैंतालीस अड़तालीस उनचास पचास इक्यावन बावन तिरपन "
           "चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ साठ").split()
_EN = ("one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
       "fifteen sixteen seventeen eighteen nineteen twenty").split()

NUM = {}
for i, w in enumerate(_HI_ROMAN, 1): NUM[squeeze(w)] = i
for i, w in enumerate(_HI_DEV, 1): NUM[w] = i
for i, w in enumerate(_EN, 1): NUM[w] = i
NUM.update({"thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "pach": 5, "chhe": 6, "che": 6,
            "chah": 6, "teen": 3, "pan": 5, "pench": 5, "पाँच": 5, "छः": 6, "छे": 6, "बाइस": 22,
            "zero": 0, "sau": 100, "सौ": 100, "hundred": 100, "a": 1, "an": 1})
FRACTIONS = {"dedh": 1.5, "डेढ़": 1.5, "dhai": 2.5, "ढाई": 2.5, "adha": 0.5, "aadha": 0.5,
             "आधा": 0.5, "आधे": 0.5, "adhe": 0.5, "half": 0.5}
for k in list(FRACTIONS): FRACTIONS[squeeze(k)] = FRACTIONS[k]


def number(tok: str):
    """'5', '2.5', 'panch', 'पांच', 'dedh' -> float, else None"""
    if re.fullmatch(r"\d+(\.\d+)?", tok):
        return float(tok)
    if tok in FRACTIONS:
        return FRACTIONS[tok]
    if tok in NUM and tok not in ("a", "an"):
        return float(NUM[tok])
    return None
