"""Country and city matching shared by discovery and sponsor evidence."""

import re
from typing import Any, Dict, Optional

from .normalization import _location_key, _location_value_text


_LOCATION_COUNTRY_ALIASES = {
    "UK": ("united kingdom", "united kingdom of great britain and northern ireland", "great britain", "britain", "uk", "gb", "gbr"),
    "NL": ("netherlands", "the netherlands", "holland", "nld"),
    "DE": ("germany", "deutschland", "deu"),
    "CA": ("canada", "can"),
    "IE": ("ireland", "republic of ireland", "eire", "irl"),
    "AU": ("australia", "aus"),
    "SG": ("singapore", "sgp"),
    "AE": ("united arab emirates", "uae", "emirates"),
    "US": ("united states", "united states of america", "usa", "us", "u s"),
    "CY": ("cyprus",),
    "FR": ("france",),
    "ES": ("spain", "espana"),
    "IT": ("italy", "italia"),
    "JP": ("japan",),
    "TH": ("thailand",),
    "IN": ("india",),
    "NZ": ("new zealand",),
    "CH": ("switzerland", "schweiz", "suisse"),
    "SE": ("sweden",),
    "NO": ("norway",),
    "DK": ("denmark",),
    "FI": ("finland",),
    "BE": ("belgium",),
    "LU": ("luxembourg",),
    "PL": ("poland",),
    "AT": ("austria",),
    "PT": ("portugal",),
    "CZ": ("czechia", "czech republic"),
    "BR": ("brazil",),
    "MX": ("mexico",),
    "ZA": ("south africa",),
    "HK": ("hong kong",),
    "KR": ("south korea", "republic of korea"),
    "TW": ("taiwan",),
    "CN": ("china",),
    "BG": ("bulgaria",),
    "CO": ("colombia",),
    "EE": ("estonia",),
    "HU": ("hungary",),
    "IL": ("israel",),
    "KW": ("kuwait",),
    "LV": ("latvia",),
    "LT": ("lithuania",),
    "MU": ("mauritius",),
    "SA": ("saudi arabia",),
    "RS": ("serbia",),
    "SI": ("slovenia",),
    "CR": ("costa rica",),
    "PH": ("philippines",),
}
_LOCATION_REGION_ALIASES = {
    "UK": ("england", "scotland", "wales", "northern ireland"),
    "AU": ("new south wales", "western australia", "south australia", "tasmania", "queensland", "northern territory",
           "australian capital territory", "darwin nt", "hobart tas", "gold coast qld"),
    "CA": ("newfoundland and labrador", "newfoundland & labrador", "ca-nl", "st john's nl", "st johns nl",
           "new brunswick", "nova scotia", "prince edward island", "british columbia", "nouveau-brunswick",
           "nouvelle-écosse", "île-du-prince-édouard", "colombie-britannique", "ca-nb", "ca-ns", "ca-pe", "ca-bc",
           "ontario", "alberta", "manitoba", "saskatchewan", "nunavut", "northwest territories", "yukon",
           "québec", "ca-qc", "charlottetown pe", "summerside pe", "corner brook nl", "gander nl",
           "mount pearl nl", "happy valley goose bay nl", "labrador city nl"),
}
_QUALIFIED_REGION_CODES = {
    "CA": frozenset("AB BC MB NB NL NS NT NU ON PE PEI QC SK YT".split()),
    "US": frozenset("AK AL AR AZ CA CO CT DC FL GA HI IA ID IL IN KS KY LA MA MD ME MI MN MO MS MT NC ND NE NH NJ NM NV NY OH OK OR PA RI SC SD TN TX UT VA VT WI WV WY".split()),
    "AU": frozenset("ACT NSW QLD SA TAS VIC".split()),
}
_LOCATION_CITY_ALIASES = {
    "UK": ("london", "manchester", "birmingham", "cambridge", "bristol", "leeds", "edinburgh", "glasgow", "cardiff", "oxford", "belfast", "newcastle", "liverpool", "nottingham", "sheffield", "brighton", "reading", "swansea", "coventry", "exeter"),
    "NL": ("amsterdam", "rotterdam", "utrecht", "eindhoven", "the hague", "den haag", "delft", "groningen"),
    "DE": ("berlin", "munich", "munchen", "hamburg", "frankfurt", "cologne", "koln", "stuttgart", "leipzig", "dresden", "dusseldorf", "bonn"),
    "CA": ("toronto", "vancouver", "montreal", "ottawa", "calgary", "waterloo", "edmonton"),
    "IE": ("dublin", "cork", "galway", "limerick"),
    "AU": ("sydney", "melbourne", "brisbane", "perth", "adelaide", "canberra"),
    "SG": ("singapore",),
    "AE": ("dubai", "abu dhabi", "sharjah"),
    "US": (
        "new york", "new york city", "nyc", "san francisco", "sf", "sunnyvale",
        "menlo park", "palo alto", "los angeles", "miami", "fayetteville",
        "chicago", "chi", "washington dc", "washington d c", "district of columbia", "denver",
        "westlake tx", "lake mary fl", "arlington va", "austin", "detroit",
        "seattle", "sea", "boston", "atlanta", "baltimore", "dallas", "houston",
        "minneapolis", "pittsburgh", "conshohocken",
    ),
    "ES": ("barcelona", "madrid", "valencia", "malaga"),
    "FR": ("paris",),
    "IT": ("milan", "milano", "rome", "roma", "campobasso"),
    "IN": ("gurugram", "bengaluru", "mumbai"),
    "CN": ("shanghai",),
    "JP": ("tokyo",),
    "TH": ("bangkok",),
    "MY": ("kuala lumpur",),
    "IL": ("tel aviv", "tel aviv yafo"),
    "LT": ("vilnius",),
    "LV": ("riga",),
    "BG": ("sofia",),
    "RS": ("belgrade",),
    "HU": ("budapest",),
    "KW": ("kuwait city",),
    "SI": ("ljubljana",),
    "EE": ("tallinn",),
    "SA": ("riyadh",),
    "MU": ("ebene",),
    "CR": ("san jose",),
    "CH": ("zurich", "geneva", "lausanne", "basel"),
    "AT": ("vienna", "wien", "salzburg", "graz"),
    "SE": ("stockholm", "gothenburg", "goteborg", "malmo"),
    "PL": ("warsaw", "warszawa", "krakow", "wroclaw", "gdansk"),
    "ZA": ("cape town", "johannesburg", "pretoria", "durban"),
    "KR": ("seoul",),
}


def _contains_location_alias(location_key: str, alias: str) -> bool:
    alias_key = _location_key(alias)
    return bool(alias_key and f" {alias_key} " in f" {location_key} ")


def classify_location_country(location: Any, country_code: str, visa_rules: Optional[Dict[str, Any]] = None) -> str:
    """Return MATCH/NO_MATCH only from explicit country or known-city evidence."""
    text = _location_value_text(location)
    if not text:
        return "UNKNOWN"
    locations = re.split(r"\s*;\s*", text)
    if len(locations) > 1:
        statuses = {classify_location_country(item, country_code, visa_rules) for item in locations}
        if "MATCH" in statuses:
            return "MATCH"
        return "UNKNOWN" if "UNKNOWN" in statuses else "NO_MATCH"
    location_key = _location_key(text)
    target = (country_code or "").upper()

    # Two-letter ISO codes collide with ordinary location text (e.g. "in London"
    # contains the India code IN). Only recognize codes explicitly listed above.
    country_aliases = {code: set(aliases) for code, aliases in _LOCATION_COUNTRY_ALIASES.items()}
    jurisdictions = (visa_rules or {}).get("jurisdictions", {})
    if isinstance(jurisdictions, dict):
        for code, jurisdiction in jurisdictions.items():
            name = jurisdiction.get("country") if isinstance(jurisdiction, dict) else None
            if name:
                country_aliases.setdefault(str(code).upper(), set()).add(str(name))
    for code, aliases in country_aliases.items():
        country_aliases[code] = {_location_key(alias) for alias in aliases if alias}

    explicit_countries = {
        code
        for code, aliases in country_aliases.items()
        if any(_contains_location_alias(location_key, alias) for alias in aliases)
    }
    if target in explicit_countries:
        return "MATCH"
    if explicit_countries:
        return "NO_MATCH"

    region_countries = {
        code for code, regions in _LOCATION_REGION_ALIASES.items()
        if any(_contains_location_alias(location_key, region)
               for region in regions
               if region != "wales" or not _contains_location_alias(location_key, "new south wales"))
    }
    if region_countries:
        return "MATCH" if target in region_countries else "NO_MATCH"
    # Require a separate uppercase qualifier following a city or locality.
    # Standalone codes such as ON and words like "or" carry no location evidence.
    qualifiers = set(re.findall(r"[,(]\s*([A-Z]{2,3})(?=\s*(?:[,)]|$))", text))
    city_with_country_code = {
        code for code in qualifiers
        if any(_contains_location_alias(location_key, city) for city in _LOCATION_CITY_ALIASES.get(code, ()))
    }
    if city_with_country_code:
        return "MATCH" if target in city_with_country_code else "NO_MATCH"
    region_countries = {code for code, regions in _QUALIFIED_REGION_CODES.items() if regions.intersection(qualifiers)}
    if len(region_countries) == 1:
        return "MATCH" if target in region_countries else "NO_MATCH"
    if any(_contains_location_alias(location_key, _location_key(city)) for city in _LOCATION_CITY_ALIASES.get(target, ())):
        return "MATCH"
    if any(
        code != target
        and any(_contains_location_alias(location_key, _location_key(city)) for city in cities)
        for code, cities in _LOCATION_CITY_ALIASES.items()
    ):
        return "NO_MATCH"
    return "UNKNOWN"
