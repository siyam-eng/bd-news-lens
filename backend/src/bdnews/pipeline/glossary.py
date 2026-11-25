"""Curated Bangladesh bilingual entity glossary for --no-llm cross-lingual clustering."""

from __future__ import annotations

import re

_BANGLA_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
_NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)?\b")

# Maps canonical concept keys to lowercase English and Bangla aliases.
BILINGUAL_ENTITIES: dict[str, tuple[str, ...]] = {
    "bangladesh_bank": ("bangladesh bank", "central bank", "বাংলাদেশ ব্যাংক", "কেন্দ্রীয় ব্যাংক"),
    "election_commission": ("election commission", "নির্বাচন কমিশন", "ইসি"),
    "nbr": ("nbr", "national board of revenue", "এনবিআর", "জাতীয় রাজস্ব বোর্ড"),
    "bsec": ("bsec", "বিএসইসি"),
    "acc": ("anti-corruption commission", "দুদক", "দুর্নীতি দমন কমিশন"),
    "imf": ("imf", "international monetary fund", "আইএমএফ", "আন্তর্জাতিক মুদ্রা তহবিল"),
    "world_bank": ("world bank", "বিশ্বব্যাংক"),
    "adb": ("asian development bank", "adb", "এডিবি"),
    "un": ("united nations", "জাতিসংঘ"),
    "rohingya": ("rohingya", "রোহিঙ্গা"),
    "myanmar": ("myanmar", "মিয়ানমার"),
    "india": ("india", "indian", "ভারত", "ভারতীয়"),
    "pakistan": ("pakistan", "পাকিস্তান"),
    "china": ("china", "chinese", "চীন", "চীনা"),
    "usa": ("united states", "u.s.", "washington", "যুক্তরাষ্ট্র", "আমেরিকা"),
    "uk": ("united kingdom", "britain", "london", "যুক্তরাজ্য", "ব্রিটেন"),
    "dhaka": ("dhaka", "ঢাকা"),
    "chattogram": ("chattogram", "chittagong", "চট্টগ্রাম"),
    "sylhet": ("sylhet", "সিলেট"),
    "rajshahi": ("rajshahi", "রাজশাহী"),
    "khulna": ("khulna", "খুলনা"),
    "barishal": ("barishal", "barisal", "বরিশাল"),
    "rangpur": ("rangpur", "রংপুর"),
    "mymensingh": ("mymensingh", "ময়মনসিংহ"),
    "coxs_bazar": ("cox's bazar", "coxs bazar", "কক্সবাজার"),
    "padma_bridge": ("padma bridge", "পদ্মা সেতু"),
    "metro_rail": ("metro rail", "metrorail", "মেট্রোরেল"),
    "elevated_expressway": ("elevated expressway", "এলিভেটেড এক্সপ্রেসওয়ে"),
    "rooppur": ("rooppur", "রূপপুর"),
    "matarbari": ("matarbari", "মাতারবাড়ী"),
    "teesta": ("teesta", "তিস্তা"),
    "padma_river": ("padma", "পদ্মা"),
    "jamuna": ("jamuna", "যমুনা"),
    "biman": ("biman bangladesh", "বিমান বাংলাদেশ"),
    "airport": ("hazrat shahjalal", "airport", "বিমানবন্দর"),
    "chattogram_port": ("chattogram port", "chittagong port", "চট্টগ্রাম বন্দর"),
    "mongla_port": ("mongla", "মোংলা"),
    "payra_port": ("payra", "পায়রা"),
    "inflation": ("inflation", "মূল্যস্ফীতি", "মুদ্রাস্ফীতি"),
    "policy_rate": ("policy rate", "repo rate", "নীতি সুদহার", "রেপো সুদহার"),
    "remittance": ("remittance", "রেমিট্যান্স", "প্রবাসী আয়"),
    "forex_reserve": ("forex reserve", "foreign exchange reserve", "রিজার্ভ", "বৈদেশিক মুদ্রার"),
    "gdp": ("gdp", "জিডিপি"),
    "budget": ("budget", "বাজেট"),
    "rmg": ("garment", "rmg", "apparel", "তৈরি পোশাক", "গার্মেন্টস"),
    "export": ("export", "রপ্তানি"),
    "import": ("import", "আমদানি"),
    "dollar": ("dollar", "usd", "ডলার"),
    "taka": ("taka", "bdt", "টাকা"),
    "stock_market": ("dse", "dhaka stock exchange", "শেয়ারবাজার", "পুঁজিবাজার"),
    "parliament": ("parliament", "সংসদ", "জাতীয় সংসদ"),
    "cabinet": ("cabinet", "উপদেষ্টা পরিষদ", "মন্ত্রিসভা"),
    "supreme_court": ("supreme court", "আপিল বিভাগ", "সুপ্রিম কোর্ট"),
    "high_court": ("high court", "হাইকোর্ট"),
    "police": ("police", "dmp", "পুলিশ", "ডিএমপি"),
    "rab": ("rab", "র‍্যাব", "র‌্যাব"),
    "bgb": ("bgb", "বিজিবি"),
    "army": ("bangladesh army", "সেনাবাহিনী"),
    "bnp": ("bnp", "বিএনপি"),
    "awami_league": ("awami league", "আওয়ামী লীগ"),
    "jamaat": ("jamaat", "জামায়াত"),
    "student_protest": ("student", "students", "শিক্ষার্থী", "ছাত্র"),
    "protest": ("protest", "demonstration", "বিক্ষোভ", "আন্দোলন"),
    "strike": ("strike", "hartal", "ধর্মঘট", "হরতাল", "অবরোধ"),
    "dengue": ("dengue", "ডেঙ্গু"),
    "flood": ("flood", "flooding", "বন্যা"),
    "cyclone": ("cyclone", "ঘূর্ণিঝড়"),
    "fire": ("fire", "blaze", "অগ্নিকাণ্ড", "আগুন"),
    "railway": ("railway", "train", "রেলওয়ে", "ট্রেন"),
    "electricity": ("electricity", "power grid", "load-shedding", "বিদ্যুৎ", "লোডশেডিং"),
    "gas": ("gas supply", "lpg", "lng", "গ্যাস", "এলপিজি"),
    "fuel": ("fuel", "octane", "diesel", "জ্বালানি", "ডিজেল", "অকটেন"),
    "rice": ("rice price", "চাল"),
    "onion": ("onion", "পেঁয়াজ"),
    "sugar": ("sugar", "চিনি"),
    "education": ("university", "du", "buet", "বিশ্ববিদ্যালয়", "ঢাবি", "বুয়েট"),
    "exam": ("ssc", "hsc", "bcs", "এসএসসি", "এইচএসসি", "বিসিএস"),
    "cricket": ("cricket", "bcb", "tigers", "ক্রিকেট", "বিসিবি"),
    "football": ("football", "bff", "ফুটবল", "বাফুফে"),
    "corruption": ("corruption", "bribe", "laundering", "দুর্নীতি", "ঘুষ", "অর্থ পাচার"),
    "arrest": ("arrest", "arrested", "detained", "গ্রেপ্তার", "আটক"),
    "murder": ("murder", "killed", "হত্যা", "নিহত"),
    "border": ("border", "সীমান্ত"),
    "visa": ("visa", "passport", "ভিসা", "পাসপোর্ট"),
    "tea": ("tea", "চা"),
    "agriculture": ("agriculture", "farmer", "কৃষি", "কৃষক"),
    "telecom": ("btrc", "telecom", "internet", "বিটিআরসি", "ইন্টারনেট"),
    "environment": ("air quality", "aqi", "pollution", "বায়ুদূষণ", "দূষণ"),
    "pay_commission": ("pay scale", "salary", "বেতন", "মজুরি"),
    "tax": ("vat", "income tax", "ভ্যাট", "আয়কর", "শুল্ক"),
    "climate": ("climate change", "cop", "জলবায়ু"),
}

_SHORT_ASCII_TOKENS = {
    "un", "uk", "du", "imf", "adb", "nbr", "acc", "gdp", "rmg", "dse",
    "dmp", "rab", "bgb", "bnp", "bcb", "bff", "ssc", "hsc", "bcs", "vat",
    "lpg", "lng", "aqi", "cop", "usd", "bdt",
}


def extract_canonical_tokens(text: str) -> set[str]:
    """Extract canonical entity IDs and normalized numbers from Bangla/English text."""
    if not text:
        return set()

    translated = text.translate(_BANGLA_DIGITS).lower()
    tokens: set[str] = set()

    for concept, aliases in BILINGUAL_ENTITIES.items():
        for alias in aliases:
            if alias in _SHORT_ASCII_TOKENS:
                if re.search(rf"\b{re.escape(alias)}\b", translated):
                    tokens.add(f"ent:{concept}")
                    break
            elif alias in translated:
                tokens.add(f"ent:{concept}")
                break

    for match in _NUMBER_RE.findall(translated):
        # Skip common single digits unless decimal; keep numbers >= 10 or decimals.
        if "." in match or len(match) >= 2:
            tokens.add(f"num:{match}")

    return tokens
