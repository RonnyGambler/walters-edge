"""Ligas soportadas. Los ids de API-Football (campo `af`) y las claves de The Odds API (`odds`) son los publicados en sus docs; verifícalos si cambian."""
LEAGUES = {
    "epl": {"sport": "SOC", "name": "Premier League", "af": 39, "odds": "soccer_epl"},
    "la_liga": {"sport": "SOC", "name": "LaLiga", "af": 140, "odds": "soccer_spain_la_liga"},
    "laliga2": {"sport": "SOC", "name": "LaLiga Hypermotion", "af": 141, "odds": None, "hfa": 3.0, "min_books": 2},
    "serie_a": {"sport": "SOC", "name": "Serie A", "af": 135, "odds": "soccer_italy_serie_a"},
    "bundesliga": {"sport": "SOC", "name": "Bundesliga", "af": 78, "odds": "soccer_germany_bundesliga"},
    "ligue_1": {"sport": "SOC", "name": "Ligue 1", "af": 61, "odds": "soccer_france_ligue_one"},
    "champions_league": {"sport": "SOC", "name": "Champions League", "af": 2, "odds": "soccer_uefa_champs_league"},
    "mls": {"sport": "SOC", "name": "MLS", "af": 253, "odds": "soccer_usa_mls", "travel_w2e": 0.6, "altitude_m": 1500, "heat_c": 32},
    "nfl": {"sport": "NFL", "name": "NFL", "odds": "americanfootball_nfl"},
    "nba": {"sport": "NBA", "name": "NBA", "odds": "basketball_nba"},
    "mlb": {"sport": "MLB", "name": "MLB", "odds": "baseball_mlb"},
    "nhl": {"sport": "NHL", "name": "NHL", "odds": "icehockey_nhl"},
}
