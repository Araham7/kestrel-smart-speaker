"""Weather from Open-Meteo (free, no API key): geocoding + forecast, cached 10 min."""
import asyncio
import json
import time
import urllib.parse
import urllib.request

CODES = {  # WMO weather code -> (roman, devanagari)
    0: ("aasmaan saaf hai", "आसमान साफ़ है"), 1: ("zyadatar saaf", "ज़्यादातर साफ़"),
    2: ("halke baadal", "हल्के बादल"), 3: ("baadal chhaye hain", "बादल छाए हैं"),
    45: ("kohra hai", "कोहरा है"), 48: ("kohra hai", "कोहरा है"),
    51: ("halki boondabaandi", "हल्की बूँदाबाँदी"), 53: ("boondabaandi", "बूँदाबाँदी"), 55: ("tez boondabaandi", "तेज़ बूँदाबाँदी"),
    61: ("halki baarish", "हल्की बारिश"), 63: ("baarish", "बारिश"), 65: ("tez baarish", "तेज़ बारिश"),
    71: ("halki barf", "हल्की बर्फ़"), 73: ("barfbaari", "बर्फ़बारी"), 75: ("tez barfbaari", "तेज़ बर्फ़बारी"),
    80: ("bauchhaar", "बौछार"), 81: ("tez bauchhaar", "तेज़ बौछार"), 82: ("bahut tez baarish", "बहुत तेज़ बारिश"),
    95: ("aandhi toofan", "आँधी तूफ़ान"), 96: ("toofan aur ole", "तूफ़ान और ओले"), 99: ("toofan aur ole", "तूफ़ान और ओले"),
}


def _get(url, timeout=6):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "smart-speaker"}), timeout=timeout) as r:
        return json.loads(r.read().decode())


class Weather:
    def __init__(self, default_city="Durgapur", fetch=_get):
        self.city, self.fetch = default_city, fetch
        self._geo, self._cache = {}, {}

    def _lookup(self, city):
        if city not in self._geo:
            q = urllib.parse.urlencode({"name": city, "count": 1, "language": "en"})
            res = self.fetch(f"https://geocoding-api.open-meteo.com/v1/search?{q}").get("results") or []
            if not res: raise LookupError(city)
            self._geo[city] = (res[0]["latitude"], res[0]["longitude"], res[0]["name"])
        return self._geo[city]

    def _forecast(self, city):
        lat, lon, name = self._lookup(city)
        c = self._cache.get(name)
        if c and time.time() - c[0] < 600: return name, c[1]
        q = urllib.parse.urlencode({"latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": 3,
                                    "current": "temperature_2m,weather_code",
                                    "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code"})
        data = self.fetch(f"https://api.open-meteo.com/v1/forecast?{q}")
        self._cache[name] = (time.time(), data)
        return name, data

    def report(self, city=None, day=0):
        """-> dict(city, temp, desc(code), lo, hi, rain) for day 0 (today) or 1 (tomorrow)"""
        name, d = self._forecast(city or self.city)
        dl = d["daily"]
        out = {"city": name, "lo": round(dl["temperature_2m_min"][day]), "hi": round(dl["temperature_2m_max"][day]),
               "rain": int(dl["precipitation_probability_max"][day] or 0), "code": dl["weather_code"][day]}
        if day == 0 and "current" in d:
            out["temp"] = round(d["current"]["temperature_2m"]); out["code"] = d["current"]["weather_code"]
        return out

    async def areport(self, city=None, day=0):
        return await asyncio.get_running_loop().run_in_executor(None, self.report, city, day)


def describe(code, dev=False):
    return CODES.get(int(code), ("mausam saamanya", "मौसम सामान्य"))[1 if dev else 0]
