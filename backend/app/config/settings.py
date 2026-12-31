from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://walters:walters@postgres:5432/walters"
    redis_url: str = ""          # vacío = sin Redis (caché en PostgreSQL). Opcional.

    # Cuotas (The Odds API)
    odds_api_key: str = ""
    odds_regions: str = "us,eu"
    # Fútbol: estadísticas, xG, H2H, lesiones (API-Football / api-sports.io)
    api_football_key: str = Field("", validation_alias=AliasChoices("API_FOOTBALL_KEY", "APIFOOTBALL_KEY"))
    # NFL / NBA / MLB: resultados históricos (API-Sports; puede ser la misma clave que la anterior)
    api_sports_key: str = ""
    # Noticias
    newsapi_key: str = ""
    calibration_required: bool = True   # sin Platt activo (calibration.json) no se apuesta
    news_weight: float = 0.5            # 0 desactiva el ajuste por noticias
    # Scraper de noticias (apagado por defecto)
    scrape_enabled: bool = False
    scrape_targets: str = "{}"          # JSON: {"Nombre equipo": ["https://..."]}
    scrape_proxy_url: str = ""          # solo para enrutar por país; NO se usa para evadir bloqueos
    scrape_user_agent: str = "WaltersEngineBot/1.0 (+contacto@ejemplo.com)"

    # --- Proveedores v2 (todas opcionales) ---
    odds_api_io_key: str = ""
    openfoot_key: str = ""
    rotowire_key: str = ""
    rotowire_nfl_injuries_path: str = ""   # p. ej. "Football/<archivo>.php" — la doc pública no lista NFL/MLB: verifícalo en tu contrato
    rotowire_mlb_injuries_path: str = ""
    sportsdata_key: str = ""
    openweather_key: str = ""
    sportradar_key: str = ""               # placeholder fase 2 (sin adaptador)
    # Límites de frecuencia por proveedor (peticiones por segundo)
    odds_api_rps: float = 1.0
    odds_api_io_rps: float = 1.0
    api_football_rps: float = 1.0
    api_football_daily_request_budget: int = 85  # deja margen frente al límite gratuito de 100/día
    openfoot_rps: float = 1.0
    rotowire_rps: float = 1.0
    sportsdata_rps: float = 1.0
    open_meteo_rps: float = 3.0
    openweather_rps: float = 1.0
    newsapi_rps: float = 2.0
    # TTL de caché de respaldo (segundos)
    ttl_odds: int = 12 * 3600  # dos ventanas de actualización al día para seis ligas dentro del plan gratuito
    ttl_injuries: int = 1800
    ttl_weather: int = 3600
    ttl_news: int = 3 * 3600
    ttl_stats: int = 6 * 3600
    # Presupuesto diario de créditos de The Odds API (plan gratis = 500/mes ≈ 16/día; 0 = sin tope, para planes de pago)
    odds_daily_credit_budget: int = 16
    odds_monthly_credit_budget: int = 450  # plan gratuito: 500 créditos/mes; reserva 50 para margen
    top5_hours: int = 36
    top5_interval_hours: int = 2
    soccer_shadow_interval_hours: int = Field(default=2, gt=0)  # SOC shadow collection cadence, independent of UI Top 5
    odds_shadow_persistence_enabled: bool = False  # append-only bookmaker ledger; opt-in only, no consumer wiring

    # --- Autenticación (v6.1) ---
    jwt_secret: str = "CAMBIA-ESTO-por-un-secreto-largo-y-aleatorio"   # openssl rand -hex 32
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "wolfedge"
    jwt_audience: str = "wolfedge-web"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 7
    admin_email: str = ""
    admin_password: str = ""
    login_rate_limit: str = "5/15 minutes"
    trusted_proxy_ips: str = ""  # comma-separated CIDRs allowed to supply CF-Connecting-IP
    # --- Salud / monitorización ---
    cron_secret: str = ""                   # Bearer para /api/cron/* (cron-job.org). Vacío = endpoints cron desactivados
    health_check_token: str = ""            # opcional: si se define, /health?token=... añade detalle de proveedores
    self_ping_url: str = "http://localhost:8000/health"
    heartbeat_stale_minutes: int = 10
    top5_stale_hours: int = 26
    odds_stale_minutes: int = 60
    # --- NHL ---
    nhl_api_base_url: str = "https://api-web.nhle.com/v1"

    window_hours: int = 72              # ventana de partidos próximos
    max_stat_calls_per_run: int = 40    # tope de llamadas a /fixtures/statistics por ciclo (cuota)
    min_delta: float = 1.0
    cors_origins: str = "https://ronnygambler.github.io,http://localhost:5173"


settings = Settings()
