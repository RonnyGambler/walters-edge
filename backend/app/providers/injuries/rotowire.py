"""RotoWire — lesiones. Base https://api.rotowire.com, clave por query (?key=).

VERIFICADO en la documentación pública (rotowire.readme.io): GET /Basketball/get-nba-injuries.php devuelve
{"League", "Date", "Updates":[{"Injury":{"Status","Type","Location","Detail"}, "Player":{"FirstName","LastName",
"Position","InjuryStatus","NBAInjuryStatus"}, "Team":{"Name","Code"}}]}. Códigos de InjuryStatus: OUT, GTD, Q, D, IR...
NO VERIFICADO: los nombres de archivo de NFL y MLB no aparecen en la documentación pública; se configuran con
ROTOWIRE_NFL_INJURIES_PATH / ROTOWIRE_MLB_INJURIES_PATH (ruta tomada de tu contrato) y se asume el mismo esquema.
`value` (puntos por jugador) y el valor del suplente salen de data/player_values.json, que mantienes tú.
"""
from __future__ import annotations

from ...config import settings
from ...ingest.base import HttpClient, SourceError
from ...ingest.injuries import _load
from ..base import BaseProvider

STATUS = {"OUT": "out", "IR": "out", "IR-R": "out", "PUP": "out", "SUSP": "out", "DOUBTFUL": "doubtful", "D": "doubtful",
          "QUESTIONABLE": "questionable", "Q": "questionable", "GTD": "questionable", "DAY_TO_DAY": "questionable",
          "PROBABLE": "probable"}


class RotoWire(BaseProvider):
    name = "rotowire"
    category = "injuries"
    sports = ("NBA", "NFL", "MLB")
    env_key = "rotowire_key"

    def __init__(self):
        self.http = HttpClient("https://api.rotowire.com", min_interval=0.5)

    def _path(self, sport: str) -> str:
        p = {"NBA": "Basketball/get-nba-injuries.php", "NFL": settings.rotowire_nfl_injuries_path,
             "MLB": settings.rotowire_mlb_injuries_path}.get(sport, "")
        if not p:
            raise SourceError(f"RotoWire {sport}: ruta no configurada (ROTOWIRE_{sport}_INJURIES_PATH)")
        return p

    def fetch(self, sport: str = "NBA", **_):
        return self.http.get(self._path(sport), {"key": settings.rotowire_key})

    def normalize(self, raw, sport: str = "NBA", **_):
        values = _load("player_values.json", {}).get(sport, {})
        out = []
        for u in raw.get("Updates", []):
            pl, tm = u.get("Player") or {}, u.get("Team") or {}
            code = (pl.get("NBAInjuryStatus") or pl.get("InjuryStatus") or (u.get("Injury") or {}).get("Status") or "").upper()
            if code in ("ACT", "NA", "") or code not in STATUS:
                continue
            name = f"{pl.get('FirstName', '')} {pl.get('LastName', '')}".strip()
            pos = pl.get("Position")
            out.append({"sport": sport, "team": tm.get("Name"), "player": name, "position": pos, "status": STATUS[code],
                        "is_qb": (pos or "").upper() == "QB", "value": float(values.get(name, 0.0)), "backup_value": None})
        return [r for r in out if r["team"] and r["player"]]

    def health_check(self) -> bool:
        self.http.get(self._path("NBA"), {"key": settings.rotowire_key, "hours": 1})
        return True
