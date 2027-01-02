from __future__ import annotations

import datetime as dt
from typing import Optional

from sqlalchemy import JSON, Boolean, CheckConstraint, DateTime, Float, ForeignKey, ForeignKeyConstraint, Index, Integer, Numeric, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def now():
    return dt.datetime.now(dt.timezone.utc)


class Team(Base):
    __tablename__ = "teams"
    __table_args__ = (
        UniqueConstraint("sport", "name"),
        Index("uq_teams_sport_api_id", "sport", "api_id", unique=True),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    sport: Mapped[str] = mapped_column(String(4), index=True)
    name: Mapped[str] = mapped_column(String(80))
    short: Mapped[str] = mapped_column(String(80))
    api_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)   # id en API-Football
    city: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    lat: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    lon: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    tz: Mapped[Optional[float]] = mapped_column(Float, nullable=True)                    # huso (horas respecto a UTC)
    roof: Mapped[str] = mapped_column(String(1), default="")                            # D cerrado, R retráctil


class Match(Base):
    __tablename__ = "matches"
    __table_args__ = (UniqueConstraint("league", "ext_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    sport: Mapped[str] = mapped_column(String(4), index=True)
    league: Mapped[str] = mapped_column(String(24), index=True)
    ext_id: Mapped[str] = mapped_column(String(64))
    home_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), index=True)
    away_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), index=True)
    kickoff: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), index=True)
    status: Mapped[str] = mapped_column(String(12), default="scheduled")                # scheduled | live | final
    home_score: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    away_score: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    neutral: Mapped[bool] = mapped_column(Boolean, default=False)
    fixture_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)           # id API-Football


class OddsSnap(Base):
    """Última cuota conocida por partido y mercado (spread, h2h, totals, btts)."""
    __tablename__ = "odds"
    __table_args__ = (UniqueConstraint("match_id", "market"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), index=True)
    market: Mapped[str] = mapped_column(String(12))
    line: Mapped[Optional[float]] = mapped_column(Float, nullable=True)                  # spread: línea del local
    price_home: Mapped[Optional[float]] = mapped_column(Float, nullable=True)            # decimal (over en totals, yes en btts)
    price_away: Mapped[Optional[float]] = mapped_column(Float, nullable=True)            # decimal (under / no)
    price_draw: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    best_home: Mapped[Optional[float]] = mapped_column(Float, nullable=True)             # mejor línea para el local
    best_away: Mapped[Optional[float]] = mapped_column(Float, nullable=True)             # mejor línea (perspectiva local) para el visitante
    n_books: Mapped[int] = mapped_column(Integer, default=0)
    fetched_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=now)


class TeamStat(Base):
    """Partidos pasados con estadísticas (xG, córners, tarjetas). Para fútbol; el resto usa Match."""
    __tablename__ = "team_stats"
    __table_args__ = (UniqueConstraint("team_id", "fixture_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), index=True)
    fixture_id: Mapped[int] = mapped_column(Integer)
    date: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), index=True)
    venue: Mapped[str] = mapped_column(String(1))                                        # H | A
    opponent: Mapped[str] = mapped_column(String(80))
    gf: Mapped[int] = mapped_column(Integer)
    ga: Mapped[int] = mapped_column(Integer)
    xg_for: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    xg_against: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    corners: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    cards: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    source: Mapped[str] = mapped_column(String(24), default="api_football")
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=now)


class FixtureStatsSync(Base):
    """Per-fixture retry and coverage state for API-Football detailed statistics."""
    __tablename__ = "fixture_stats_sync"
    __table_args__ = (UniqueConstraint("provider", "fixture_id", name="uq_fixture_stats_provider_fixture"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(40), default="api_football")
    fixture_id: Mapped[int] = mapped_column(Integer, index=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), index=True)
    league: Mapped[str] = mapped_column(String(24), index=True)
    season: Mapped[str] = mapped_column(String(16), default="")
    status: Mapped[str] = mapped_column(String(24), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    provider_omitted: Mapped[bool] = mapped_column(Boolean, default=False)
    last_attempt_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    next_retry_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_success_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=now)


class InjuryRec(Base):
    __tablename__ = "injuries"
    id: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), index=True)
    player: Mapped[str] = mapped_column(String(80))
    position: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    status: Mapped[str] = mapped_column(String(14))
    is_qb: Mapped[bool] = mapped_column(Boolean, default=False)
    value: Mapped[float] = mapped_column(Float, default=0.0)
    backup_value: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    source: Mapped[str] = mapped_column(String(24), default="")
    fetched_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=now)


class WeatherSnap(Base):
    __tablename__ = "weather"
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), primary_key=True)
    temp_f: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    wind_mph: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    precip_mm: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    fetched_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=now)


class RatingRec(Base):
    __tablename__ = "ratings"
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), primary_key=True)
    sport: Mapped[str] = mapped_column(String(4))
    rating: Mapped[float] = mapped_column(Float)          # en puntos/carreras/goles (la fórmula usa esto)
    index: Mapped[float] = mapped_column(Float)           # escala -10..+10 (solo presentación)
    as_of: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=now)


class NewsItem(Base):
    __tablename__ = "news"
    id: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    url: Mapped[Optional[str]] = mapped_column(String(400), nullable=True)
    source: Mapped[str] = mapped_column(String(40))
    fetched_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=now)


class Prediction(Base):
    __tablename__ = "predictions"
    __table_args__ = (UniqueConstraint("match_id", "market"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), index=True)
    market: Mapped[str] = mapped_column(String(12))
    side: Mapped[str] = mapped_column(String(8))                                         # home | away | over | under | yes | no | none
    delta: Mapped[float] = mapped_column(Float, default=0.0)
    units: Mapped[float] = mapped_column(Float, default=0.0)                              # 0.5u … 3u (Float: antes Integer truncaba 0.5)
    edge_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    prob_model: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    prob_market: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    tip: Mapped[str] = mapped_column(String(120), default="")
    reasoning: Mapped[str] = mapped_column(String(600), default="")
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=now)


class ModelPrediction(Base):
    """Registro de cada predicción para validar/recalibrar: una fila por (partido, mercado), actualizada hasta el inicio del partido."""
    __tablename__ = "model_predictions"
    __table_args__ = (
        UniqueConstraint("match_id", "market"),
        CheckConstraint("stake >= 0 AND stake <= 3", name="ck_model_predictions_stake_bounds"),
        CheckConstraint("side IN ('home', 'away', 'none', 'over', 'under', 'yes', 'no')", name="ck_model_predictions_side"),
        CheckConstraint("p_raw IS NULL OR (p_raw >= 0 AND p_raw <= 1)", name="ck_model_predictions_p_raw"),
        CheckConstraint("p_cal IS NULL OR (p_cal >= 0 AND p_cal <= 1)", name="ck_model_predictions_p_cal"),
        CheckConstraint("p_implied_novig IS NULL OR (p_implied_novig >= 0 AND p_implied_novig <= 1)", name="ck_model_predictions_p_implied"),
        CheckConstraint("odds IS NULL OR (odds > 1 AND odds < 1e308)", name="ck_model_predictions_odds"),
        CheckConstraint("edge_pct IS NULL OR (edge_pct >= -100 AND edge_pct <= 100)", name="ck_model_predictions_edge"),
        CheckConstraint("result IS NULL OR result IN ('win', 'loss', 'push')", name="ck_model_predictions_result"),
        CheckConstraint(
            "stake = 0 OR (calibrated = TRUE AND side <> 'none' AND odds > 1 "
            "AND odds IS NOT NULL AND p_cal IS NOT NULL AND edge_pct IS NOT NULL "
            "AND edge_pct >= 5.5 AND edge_pct < 13 AND outlier = FALSE)",
            name="ck_model_predictions_staked_record",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), index=True)
    match_date: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), index=True)
    sport: Mapped[Optional[str]] = mapped_column(String(4), nullable=True)
    league: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    market: Mapped[str] = mapped_column(String(12))
    engine_version: Mapped[Optional[str]] = mapped_column(String(40), nullable=True, index=True)
    side: Mapped[str] = mapped_column(String(8))
    line: Mapped[Optional[float]] = mapped_column(Float, nullable=True)                 # línea del lado elegido (spread/totals)
    odds: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    p_raw: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    p_cal: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    calibrated: Mapped[bool] = mapped_column(Boolean, default=False)
    p_implied_novig: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    edge_pct: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    stake: Mapped[float] = mapped_column(Float, default=0.0)
    outlier: Mapped[bool] = mapped_column(Boolean, default=False)
    competition: Mapped[Optional[str]] = mapped_column(String(24), nullable=True)
    flags: Mapped[list] = mapped_column(JSON, default=list)
    result: Mapped[Optional[str]] = mapped_column(String(6), nullable=True)             # win | loss | push
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=now)


class Top5History(Base):
    """Cada versión generada del Top 5 (transparencia + validación de la fórmula)."""
    __tablename__ = "top5_history"
    id: Mapped[int] = mapped_column(primary_key=True)
    date: Mapped[str] = mapped_column(String(10), index=True)          # YYYY-MM-DD del día al que pertenece
    version: Mapped[int] = mapped_column(Integer, default=1)
    generated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    n_candidates: Mapped[int] = mapped_column(Integer, default=0)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)


class ComboHistory(Base):
    """Cada Combinada del Día generada (auditoría de la fórmula)."""
    __tablename__ = "combo_history"
    id: Mapped[int] = mapped_column(primary_key=True)
    date: Mapped[str] = mapped_column(String(10), index=True)
    generated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    n_legs: Mapped[int] = mapped_column(Integer, default=0)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)


class KvCache(Base):
    """Caché clave-valor en PostgreSQL (sustituye a Redis cuando REDIS_URL está vacío)."""
    __tablename__ = "kv_cache"
    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    value: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    expires_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True), nullable=True)



class ShadowPrediction(Base):
    """Immutable, stake-free candidate prediction for offline/shadow evaluation."""
    __tablename__ = "shadow_predictions"
    __table_args__ = (
        UniqueConstraint("match_id", "market", "engine_version", name="uq_shadow_match_market_engine"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), index=True)
    sport: Mapped[str] = mapped_column(String(4), index=True)
    league: Mapped[str] = mapped_column(String(24), index=True)
    market: Mapped[str] = mapped_column(String(24))
    engine_version: Mapped[str] = mapped_column(String(64), index=True)
    feature_cutoff: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True))
    predicted_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=now)
    prediction: Mapped[dict] = mapped_column(JSON)
    feature_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    source_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    market_snapshot: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    result: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    settled_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True), nullable=True)



class HistoricalCorrection(Base):
    """Audit trail for provider corrections to previously verified match results."""
    __tablename__ = "historical_corrections"
    id: Mapped[int] = mapped_column(primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id"), index=True)
    provider: Mapped[str] = mapped_column(String(40))
    provider_fixture_id: Mapped[str] = mapped_column(String(80))
    field_name: Mapped[str] = mapped_column(String(32))
    previous_value: Mapped[dict] = mapped_column(JSON)
    corrected_value: Mapped[dict] = mapped_column(JSON)
    observed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=now)


class HistoricalSyncState(Base):
    """Durable progress ledger for resumable provider/competition history syncs."""
    __tablename__ = "historical_sync_state"
    __table_args__ = (
        UniqueConstraint(
            "provider", "sport", "competition", "data_type", "season", "window_key",
            name="uq_historical_sync_scope",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(40))
    sport: Mapped[str] = mapped_column(String(8))
    competition: Mapped[str] = mapped_column(String(40))
    data_type: Mapped[str] = mapped_column(String(24))
    season: Mapped[str] = mapped_column(String(16), default="")
    window_key: Mapped[str] = mapped_column(String(24), default="", server_default="")
    status: Mapped[str] = mapped_column(String(16), default="never_started")
    cursor: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    window_start: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    window_end: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_attempt_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_success_at: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    records_fetched: Mapped[int] = mapped_column(Integer, default=0)
    records_inserted: Mapped[int] = mapped_column(Integer, default=0)
    records_updated: Mapped[int] = mapped_column(Integer, default=0)
    records_skipped: Mapped[int] = mapped_column(Integer, default=0)
    records_rejected: Mapped[int] = mapped_column(Integer, default=0)
    provider_record_ids: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    normalizer_version: Mapped[str] = mapped_column(String(40), default="v1")
    error: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=now)


class NBATeamGameObservation(Base):
    """Append-only, provider-stamped NBA team box-score observation."""
    __tablename__ = "nba_team_game_observations"
    __table_args__ = (
        UniqueConstraint(
            "provider", "provider_game_id", "provider_team_id", "observed_at",
            name="uq_nba_team_game_observation_version",
        ),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(40), index=True)
    provider_game_id: Mapped[str] = mapped_column(String(80), index=True)
    provider_team_id: Mapped[str] = mapped_column(String(80), index=True)
    opponent_provider_team_id: Mapped[str] = mapped_column(String(80))
    game_date: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), index=True)
    observed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), index=True)
    status: Mapped[str] = mapped_column(String(16))
    points: Mapped[int] = mapped_column(Integer)
    field_goals_attempted: Mapped[int] = mapped_column(Integer)
    free_throws_attempted: Mapped[int] = mapped_column(Integer)
    offensive_rebounds: Mapped[int] = mapped_column(Integer)
    turnovers: Mapped[int] = mapped_column(Integer)
    normalizer_version: Mapped[str] = mapped_column(String(40))


class InjuryReportFetch(Base):
    """Immutable provider-scope envelope for one injury extraction attempt."""
    __tablename__ = "injury_report_fetches"
    __table_args__ = (
        CheckConstraint(
            "coverage_status IN ('complete', 'partial', 'empty_unknown', 'not_covered', 'provider_error')",
            name="ck_injury_report_fetch_coverage",
        ),
        CheckConstraint(
            "result_count IS NULL OR result_count >= 0",
            name="ck_injury_report_fetch_result_count",
        ),
        CheckConstraint(
            "((coverage_status IN ('provider_error', 'not_covered') AND result_count IS NULL) "
            "OR (coverage_status = 'complete' AND result_count IS NOT NULL AND result_count >= 0) "
            "OR (coverage_status = 'partial' AND result_count IS NOT NULL AND result_count > 0) "
            "OR (coverage_status = 'empty_unknown' AND result_count IS NOT NULL AND result_count = 0))",
            name="ck_injury_report_fetch_coverage_count",
        ),
        CheckConstraint(
            "(coverage_status = 'provider_error' AND error_code IS NOT NULL) "
            "OR (coverage_status <> 'provider_error' AND error_code IS NULL)",
            name="ck_injury_report_fetch_error_code",
        ),
        CheckConstraint(
            "coverage_status <> 'complete' OR coverage_evidence_ref IS NOT NULL",
            name="ck_injury_report_fetch_complete_evidence",
        ),
        Index(
            "ix_injury_report_fetch_scope",
            "sport", "league", "query_date",
        ),
    )

    fetch_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    sport: Mapped[str] = mapped_column(String(4), nullable=False)
    league: Mapped[str] = mapped_column(String(24), nullable=False)
    provider_league_id: Mapped[str] = mapped_column(String(32), nullable=False)
    season: Mapped[int] = mapped_column(Integer, nullable=False)
    query_date: Mapped[str] = mapped_column(String(10), nullable=False)
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    observed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    coverage_status: Mapped[str] = mapped_column(String(24), nullable=False)
    coverage_evidence_ref: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    error_code: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    result_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    normalizer_version: Mapped[str] = mapped_column(String(40), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class InjuryReportObservation(Base):
    """Immutable player/team/fixture observation belonging to one fetch."""
    __tablename__ = "injury_report_observations"
    __table_args__ = (
        Index(
            "uq_injury_report_observation_fixture_known",
            "fetch_id", "provider_player_id", "provider_team_id", "provider_fixture_id",
            unique=True,
            postgresql_where=(text("provider_fixture_id IS NOT NULL")),
            sqlite_where=(text("provider_fixture_id IS NOT NULL")),
        ),
        Index(
            "uq_injury_report_observation_fixture_null",
            "fetch_id", "provider_player_id", "provider_team_id",
            unique=True,
            postgresql_where=(text("provider_fixture_id IS NULL")),
            sqlite_where=(text("provider_fixture_id IS NULL")),
        ),
        Index("ix_injury_report_observation_player", "provider_player_id"),
        CheckConstraint(
            "status_normalized IN ('out', 'questionable', 'doubtful', 'probable', 'unknown')",
            name="ck_injury_report_observation_status",
        ),
        Index("ix_injury_report_observation_team", "provider_team_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    fetch_id: Mapped[str] = mapped_column(
        ForeignKey("injury_report_fetches.fetch_id", ondelete="RESTRICT"),
        nullable=False,
    )
    provider_player_id: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_team_id: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_fixture_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    status_raw: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    reason_raw: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    status_normalized: Mapped[str] = mapped_column(String(24), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class OddsMarketSnapshot(Base):
    """Immutable bookmaker/market snapshot identity for the odds observation ledger."""
    __tablename__ = "odds_market_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "provider", "provider_event_id", "bookmaker_key", "market_key",
            "period", "observed_at", "raw_payload_hash", "normalizer_version",
            name="uq_odds_market_snapshot_identity",
        ),
        CheckConstraint("length(trim(provider)) > 0", name="ck_odds_snapshot_provider_nonempty"),
        CheckConstraint("length(trim(provider_event_id)) > 0", name="ck_odds_snapshot_event_nonempty"),
        CheckConstraint("length(trim(bookmaker_key)) > 0", name="ck_odds_snapshot_bookmaker_nonempty"),
        CheckConstraint("length(trim(market_key)) > 0", name="ck_odds_snapshot_market_nonempty"),
        CheckConstraint("length(raw_payload_hash) = 64", name="ck_odds_snapshot_hash_length"),
        Index("ix_odds_snapshot_event_market_time", "provider_event_id", "market_key", "observed_at"),
        Index("ix_odds_snapshot_book_market_time", "bookmaker_key", "market_key", "observed_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    provider_event_id: Mapped[str] = mapped_column(String(80), nullable=False)
    bookmaker_key: Mapped[str] = mapped_column(String(80), nullable=False)
    bookmaker_title: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    market_key: Mapped[str] = mapped_column(String(40), nullable=False)
    period: Mapped[str] = mapped_column(String(40), nullable=False)
    observed_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    raw_payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    normalizer_version: Mapped[str] = mapped_column(String(40), nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)


class PersistedOddsObservation(Base):
    """One immutable outcome/line/price observation belonging to a bookmaker snapshot."""
    __tablename__ = "odds_observations"
    __table_args__ = (
        UniqueConstraint(
            "snapshot_id", "observation_fingerprint",
            name="uq_odds_observation_fingerprint",
        ),
        UniqueConstraint(
            "snapshot_id", "outcome_key", "line_key",
            name="uq_odds_observation_outcome_line",
        ),
        CheckConstraint("odds_decimal > 1", name="ck_odds_observation_decimal_gt_one"),
        CheckConstraint("length(trim(outcome_key)) > 0", name="ck_odds_observation_outcome_nonempty"),
        CheckConstraint("length(trim(line_key)) > 0", name="ck_odds_observation_line_key_nonempty"),
        CheckConstraint("length(observation_fingerprint) = 64", name="ck_odds_observation_fingerprint_length"),
        Index("ix_odds_observations_snapshot", "snapshot_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("odds_market_snapshots.id", ondelete="RESTRICT"),
        nullable=False,
    )
    outcome_key: Mapped[str] = mapped_column(String(40), nullable=False)
    outcome_name: Mapped[str] = mapped_column(String(120), nullable=False)
    line: Mapped[Optional[float]] = mapped_column(Numeric(12, 4), nullable=True)
    # Explicit sentinel makes NULL-line uniqueness consistent across SQL dialects.
    line_key: Mapped[str] = mapped_column(String(80), nullable=False)
    odds_decimal: Mapped[float] = mapped_column(Numeric(12, 6), nullable=False)
    observation_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)


class ProviderIdentityClaimEvent(Base):
    """Append-only, bitemporal provider identity claim for teams and games."""
    __tablename__ = "provider_identity_claim_events"
    __table_args__ = (
        UniqueConstraint(
            "event_id", "sport", "entity_type", "provider", "external_id",
            name="uq_provider_identity_event_key",
        ),
        ForeignKeyConstraint(
            ["supersedes_event_id", "sport", "entity_type", "provider", "external_id"],
            ["provider_identity_claim_events.event_id",
             "provider_identity_claim_events.sport",
             "provider_identity_claim_events.entity_type",
             "provider_identity_claim_events.provider",
             "provider_identity_claim_events.external_id"],
            name="fk_provider_identity_supersedes_same_key",
            ondelete="RESTRICT",
        ),
        CheckConstraint("entity_type IN ('team', 'game')", name="ck_provider_identity_entity_type"),
        CheckConstraint(
            "status IN ('verified', 'unresolved', 'conflict', 'revoked')",
            name="ck_provider_identity_status",
        ),
        CheckConstraint(
            "length(trim(sport)) > 0 AND length(trim(provider)) > 0 "
            "AND length(trim(external_id)) > 0 AND length(trim(evidence_ref)) > 0 "
            "AND length(trim(source)) > 0",
            name="ck_provider_identity_required_text",
        ),
        CheckConstraint(
            "valid_to IS NULL OR valid_to > valid_from",
            name="ck_provider_identity_valid_interval",
        ),
        CheckConstraint(
            "(status = 'verified' AND entity_type = 'team' "
            "AND canonical_team_id IS NOT NULL AND canonical_match_id IS NULL) OR "
            "(status = 'verified' AND entity_type = 'game' "
            "AND canonical_team_id IS NULL AND canonical_match_id IS NOT NULL) OR "
            "(status IN ('unresolved', 'conflict', 'revoked') "
            "AND canonical_team_id IS NULL AND canonical_match_id IS NULL)",
            name="ck_provider_identity_typed_target",
        ),
        Index(
            "ix_provider_identity_exact_key_time",
            "sport", "entity_type", "provider", "external_id", "recorded_at",
        ),
    )

    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    sport: Mapped[str] = mapped_column(String(4), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(12), nullable=False)
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    external_id: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    valid_from: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    valid_to: Mapped[Optional[dt.datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    recorded_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    canonical_team_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("teams.id", ondelete="RESTRICT"), nullable=True,
    )
    canonical_match_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("matches.id", ondelete="RESTRICT"), nullable=True,
    )
    evidence_ref: Mapped[str] = mapped_column(String(200), nullable=False)
    source: Mapped[str] = mapped_column(String(80), nullable=False)
    reviewer: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    supersedes_event_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
