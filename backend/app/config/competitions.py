import re

_B = dict(type="cup", neutral_venue=False, neutral_rounds=("final",), max_units=1.0, knockout=True, is_playoff=False)
COMPETITIONS = {
    "fa_cup": dict(_B, name="FA Cup", country="England", neutral_rounds=("final", "semi")),
    "efl_cup": dict(_B, name="EFL Cup", country="England", aliases=("Carabao Cup", "League Cup")),
    "community_shield": dict(_B, name="Community Shield", country="England", neutral_venue=True, super=True, aliases=("FA Community Shield",)),
    "copa_del_rey": dict(_B, name="Copa del Rey", country="Spain"),
    "supercopa_espana": dict(_B, name="Supercopa de España", country="Spain", neutral_venue=True, super=True, aliases=("Super Cup",)),
    "uefa_super_cup": dict(_B, name="UEFA Super Cup", country="World", neutral_venue=True, super=True),
    "us_open_cup": dict(_B, name="US Open Cup", country="USA", neutral_rounds=()),
    "leagues_cup": dict(_B, name="Leagues Cup", country="World", neutral_rounds=()),
    "mls_cup_playoffs": dict(_B, name="MLS Cup Playoffs", country="USA", type="playoff", api_type=None, neutral_rounds=(), is_playoff=True),
}
NO_OWN_CUP = {"laliga2": "copa_del_rey"}
_LATE, _EARLY = re.compile(r"(quarter|semi|final|cuartos|octavos)", re.I), re.compile(r"(preliminar|qualif|group|1st|2nd|3rd|4th|5th|first|second|third|fourth|round of (64|32|16)|1/(64|32|16)|round [1-4]\b|primera|segunda|tercera)", re.I)


def get(k):
    return dict(COMPETITIONS[k], key=k) if k in COMPETITIONS else None


def is_cup(k):
    return bool(k) and k in COMPETITIONS


def max_units(k):
    return COMPETITIONS[k]["max_units"] if k in COMPETITIONS else None


def rotation_risk(k, rd=None):
    c = COMPETITIONS.get(k)
    if not c or c.get("super"):
        return False
    return True if not rd else not (_LATE.search(rd) and not _EARLY.search(rd))


def neutral_venue(k, rd=None):
    c = COMPETITIONS.get(k)
    if not c:
        return False
    if c["neutral_venue"]:
        return True
    r = rd or ""
    return bool(r and "final" in c["neutral_rounds"] and re.search("final", r, re.I) and not re.search("semi|quarter|cuartos", r, re.I)) or bool(r and "semi" in c["neutral_rounds"] and re.search("semi", r, re.I))


def allowed_market(k, mk, knockout_tie=True):
    return k not in COMPETITIONS or mk in ("to_qualify", "1x2_90", "draw", "totals", "btts")


def resolve_ids(client, cache_get=None, cache_set=None):
    from ..engine.competition_resolver import resolve_all
    return resolve_all(lambda p, q: client._get(p, q), cache_get, cache_set)
