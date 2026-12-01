"""Multi-airport cities. Used to spot airport changes (BGY -> MXP) and to compare by city.

Only cities that matter for low-cost travel from Romania; extend as needed.
"""

from __future__ import annotations

CITY_AIRPORTS: dict[str, tuple[str, ...]] = {
    "BUH": ("OTP", "BBU"),
    "MIL": ("MXP", "LIN", "BGY"),
    "LON": ("LHR", "LGW", "STN", "LTN", "LCY", "SEN"),
    "PAR": ("CDG", "ORY", "BVA"),
    "ROM": ("FCO", "CIA"),
    "BRU": ("BRU", "CRL"),
    "IST": ("IST", "SAW"),
    "STO": ("ARN", "BMA", "NYO", "VST"),
    "OSL": ("OSL", "TRF", "RYG"),
    "VCE": ("VCE", "TSF"),
    "FRA": ("FRA", "HHN"),
    "DUS": ("DUS", "NRN"),
    "BCN": ("BCN", "GRO", "REU"),
    "MOW": ("SVO", "DME", "VKO"),
    "NYC": ("JFK", "EWR", "LGA"),
    "TYO": ("NRT", "HND"),
    "BJS": ("PEK", "PKX"),
    "SHA": ("PVG", "SHA"),
}

_AIRPORT_CITY = {apt: city for city, apts in CITY_AIRPORTS.items() for apt in apts}


def city_of(code: str) -> str:
    """City code for an airport; a city code or unknown airport maps to itself."""
    code = code.upper()
    return _AIRPORT_CITY.get(code, code)


def same_city(a: str, b: str) -> bool:
    return city_of(a) == city_of(b)
