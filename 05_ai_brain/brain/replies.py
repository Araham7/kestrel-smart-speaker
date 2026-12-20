"""Every sentence the brain speaks, in two scripts.

Roman Hinglish suits espeak / an English Piper voice; Devanagari suits the Hindi Piper
voices (hi_IN-pratham etc.). `script="auto"` answers in the script the user's words came
in: Whisper writes Hindi speech in Devanagari, so a Hindi question gets a Hindi voice.
"""
T = {
    "ok":              ("Theek hai.", "ठीक है।"),
    "didnt_get":       ("Maaf kijiye, ye mujhe samajh nahi aaya.", "माफ़ कीजिए, ये मुझे समझ नहीं आया।"),
    "device_on":       ("Theek hai, {name} on kar diya.", "ठीक है, {name} चालू कर दिया।"),
    "device_off":      ("Theek hai, {name} band kar diya.", "ठीक है, {name} बंद कर दिया।"),
    "all_off":         ("Sab kuch band kar diya.", "सब कुछ बंद कर दिया।"),
    "device_fail":     ("{name} tak message nahi pahuncha, MQTT check kijiye.", "{name} तक संदेश नहीं पहुँचा, MQTT जाँचिए।"),
    "device_already_on":  ("{name} pehle se on hai.", "{name} पहले से चालू है।"),
    "device_already_off": ("{name} pehle se band hai.", "{name} पहले से बंद है।"),
    "device_unconfirmed": ("{name} ko command bhej di, lekin usne jawab nahi diya.", "{name} को कमांड भेज दी, लेकिन उसने जवाब नहीं दिया।"),
    "device_is_on":    ("{name} abhi on hai.", "{name} अभी चालू है।"),
    "device_is_off":   ("{name} abhi band hai.", "{name} अभी बंद है।"),
    "device_last":     ("Maine pichhli baar {name} {state} kiya tha, device se confirm nahi hai.", "मैंने पिछली बार {name} {state} किया था, डिवाइस से पुष्टि नहीं है।"),
    "device_unknown":  ("{name} ka status mujhe pata nahi.", "{name} की स्थिति मुझे पता नहीं।"),
    "announce_done":   ("{where} bol diya.", "{where} बोल दिया।"),
    "announce_text":   ("Announcement: {text}.", "सूचना: {text}।"),
    "announce_none":   ("Koi aur speaker connected nahi hai.", "कोई और स्पीकर जुड़ा नहीं है।"),
    "room_prefix":     ("{room} mein: ", "{room} में: "),
    "all_rooms":       ("Sab speakers par", "सब स्पीकरों पर"),
    "no_device":       ("Mujhe ye device nahi mila.", "मुझे ये डिवाइस नहीं मिला।"),
    "timer_set":       ("{dur} ka timer laga diya.", "{dur} का टाइमर लगा दिया।"),
    "timer_need_dur":  ("Kitne der ka timer lagaun?", "कितनी देर का टाइमर लगाऊँ?"),
    "timer_left":      ("Timer mein {dur} baaki hai.", "टाइमर में {dur} बाकी है।"),
    "timer_none":      ("Koi timer nahi chal raha.", "कोई टाइमर नहीं चल रहा।"),
    "timer_cancel":    ("{n} timer cancel kar diye.", "{n} टाइमर रद्द कर दिए।"),
    "timer_done":      ("Timer khatam ho gaya. {label}", "टाइमर खत्म हो गया। {label}"),
    "alarm_set":       ("{when} ka alarm laga diya.", "{when} का अलार्म लगा दिया।"),
    "alarm_daily":     ("Roz {when} ka alarm laga diya.", "रोज़ {when} का अलार्म लगा दिया।"),
    "alarm_need_time": ("Kitne baje ka alarm lagaun?", "कितने बजे का अलार्म लगाऊँ?"),
    "alarm_none":      ("Koi alarm nahi laga hai.", "कोई अलार्म नहीं लगा है।"),
    "alarm_list":      ("Alarm: {items}.", "अलार्म: {items}।"),
    "alarm_cancel":    ("{n} alarm hata diye.", "{n} अलार्म हटा दिए।"),
    "alarm_ring":      ("Alarm! {when} ho gaye hain.", "अलार्म! {when} हो गए हैं।"),
    "rem_set":         ("Theek hai, {when} yaad dila dunga: {text}.", "ठीक है, {when} याद दिला दूँगा: {text}।"),
    "rem_need":        ("Kab yaad dilaun?", "कब याद दिलाऊँ?"),
    "rem_fire":        ("Yaad dilana tha: {text}.", "याद दिलाना था: {text}।"),
    "time":            ("Abhi {t} hue hain.", "अभी {t} हुए हैं।"),
    "date":            ("Aaj {d} hai.", "आज {d} है।"),
    "weather_now":     ("{city} mein abhi {temp} degree hai, {desc}. Aaj {lo} se {hi} degree, baarish ki sambhavna {rain} percent.",
                        "{city} में अभी {temp} डिग्री है, {desc}। आज {lo} से {hi} डिग्री, बारिश की संभावना {rain} प्रतिशत।"),
    "weather_day":     ("{city} mein {day} {lo} se {hi} degree, {desc}, baarish ki sambhavna {rain} percent.",
                        "{city} में {day} {lo} से {hi} डिग्री, {desc}, बारिश की संभावना {rain} प्रतिशत।"),
    "weather_fail":    ("Mausam ki jaankari abhi nahi mil payi.", "मौसम की जानकारी अभी नहीं मिल पाई।"),
    "music_play":      ("Chala raha hoon: {title}.", "चला रहा हूँ: {title}।"),
    "music_none":      ("Music folder mein koi gaana nahi mila.", "म्यूज़िक फ़ोल्डर में कोई गाना नहीं मिला।"),
    "music_notfound":  ("{q} nahi mila, koi aur gaana chala raha hoon: {title}.", "{q} नहीं मिला, कोई और गाना चला रहा हूँ: {title}।"),
    "music_stop":      ("", ""),
    "music_next":      ("Agla gaana: {title}.", "अगला गाना: {title}।"),
    "volume":          ("Awaaz {v} kar di.", "आवाज़ {v} कर दी।"),
    "remembered":      ("Theek hai, yaad rakhunga.", "ठीक है, याद रखूँगा।"),
    "name_saved":      ("Namaste {name}, yaad rakhunga.", "नमस्ते {name}, याद रखूँगा।"),
    "name_is":         ("Aapka naam {name} hai.", "आपका नाम {name} है।"),
    "name_unknown":    ("Aapne abhi tak apna naam nahi bataya.", "आपने अभी तक अपना नाम नहीं बताया।"),
    "recall":          ("Aapne bataya tha: {fact}.", "आपने बताया था: {fact}।"),
    "recall_none":     ("Is baare mein mujhe kuch yaad nahi.", "इस बारे में मुझे कुछ याद नहीं।"),
    "forgot":          ("Theek hai, sab bhool gaya.", "ठीक है, सब भूल गया।"),
    "hello":           ("Namaste{name}! Bataiye kya karun?", "नमस्ते{name}! बताइए क्या करूँ?"),
    "thanks":          ("Koi baat nahi.", "कोई बात नहीं।"),
    "help":            ("Main light aur fan chala sakta hoon, timer, alarm aur reminder laga sakta hoon, mausam aur time bata sakta hoon, gaane chala sakta hoon, aur baatein yaad rakh sakta hoon.",
                        "मैं लाइट और पंखा चला सकता हूँ, टाइमर, अलार्म और रिमाइंडर लगा सकता हूँ, मौसम और समय बता सकता हूँ, गाने चला सकता हूँ, और बातें याद रख सकता हूँ।"),
    "llm_fail":        ("Abhi mera dimaag (LLM) connect nahi ho raha.", "अभी मेरा दिमाग़ (LLM) कनेक्ट नहीं हो रहा।"),
}

WEEKDAYS = (["somvar", "mangalvar", "budhvar", "guruvar", "shukravar", "shanivar", "ravivar"],
            ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"])
MONTHS = (["January", "February", "March", "April", "May", "June", "July", "August", "September",
           "October", "November", "December"],
          ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर",
           "नवंबर", "दिसंबर"])


def is_dev(text: str) -> bool:
    return any("\u0900" <= c <= "\u097f" for c in text or "")


def say(key, dev=False, **kw):
    return T[key][1 if dev else 0].format(**kw).strip()
