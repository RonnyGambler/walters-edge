"""Synthetic SQL preflight regressions for fixture identity and settlement evidence.

These tests use only an in-memory SQLite schema. They do not connect to a
configured WolfEdge database, execute migrations against real data, or call
sports providers. PostgreSQL-specific query plans remain a separate CI gate.
"""
import sqlalchemy as sa


def _db():
    engine = sa.create_engine("sqlite+pysqlite:///:memory:")
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE matches ("
            "id INTEGER PRIMARY KEY, sport TEXT NOT NULL, league TEXT NOT NULL, "
            "ext_id TEXT NOT NULL, fixture_id INTEGER, home_id INTEGER NOT NULL, "
            "away_id INTEGER NOT NULL, home_score INTEGER, away_score INTEGER)"
        )
        conn.exec_driver_sql(
            "CREATE TABLE team_stats ("
            "id INTEGER PRIMARY KEY, team_id INTEGER NOT NULL, "
            "fixture_id INTEGER NOT NULL, source TEXT NOT NULL)"
        )
        conn.exec_driver_sql(
            "CREATE TABLE fixture_stats_sync ("
            "id INTEGER PRIMARY KEY, provider TEXT NOT NULL, fixture_id INTEGER NOT NULL, "
            "match_id INTEGER NOT NULL, league TEXT NOT NULL)"
        )
        conn.exec_driver_sql(
            "CREATE TABLE nba_team_game_observations ("
            "id INTEGER PRIMARY KEY, provider TEXT NOT NULL, provider_game_id TEXT NOT NULL, "
            "provider_team_id TEXT NOT NULL, opponent_provider_team_id TEXT NOT NULL, "
            "observed_at TEXT NOT NULL)"
        )
        conn.exec_driver_sql(
            "CREATE TABLE shadow_predictions ("
            "id INTEGER PRIMARY KEY, match_id INTEGER NOT NULL, result TEXT, settled_at TEXT)"
        )
    return engine


def test_team_stat_preflight_requires_soccer_api_football_namespace():
    engine = _db()
    query = sa.text(
        """
        SELECT ts.id, COUNT(m.id) AS candidate_matches
        FROM team_stats ts
        LEFT JOIN matches m
          ON m.sport = 'SOC'
         AND m.ext_id = ('af-' || CAST(ts.fixture_id AS VARCHAR))
         AND m.fixture_id = ts.fixture_id
         AND (m.home_id = ts.team_id OR m.away_id = ts.team_id)
        WHERE ts.source = 'api_football'
        GROUP BY ts.id
        HAVING COUNT(m.id) <> 1
        ORDER BY ts.id
        """
    )
    with engine.begin() as conn:
        conn.execute(sa.text(
            "INSERT INTO matches VALUES "
            "(1,'SOC','EPL','af-77',77,10,20,NULL,NULL), "
            "(2,'NBA','NBA','af-77',77,10,20,NULL,NULL)"
        ))
        conn.execute(sa.text(
            "INSERT INTO team_stats VALUES "
            "(1,10,77,'api_football'), "
            "(2,10,78,'api_football'), "
            "(3,10,77,'unknown_source')"
        ))
        rows = conn.execute(query).all()
    assert rows == [(2, 0)]
    engine.dispose()


def test_fixture_stats_preflight_detects_null_safe_fixture_and_league_mismatch():
    engine = _db()
    query = sa.text(
        """
        SELECT fs.id
        FROM fixture_stats_sync fs
        LEFT JOIN matches m ON m.id = fs.match_id
        WHERE m.id IS NULL
           OR fs.fixture_id IS DISTINCT FROM m.fixture_id
           OR fs.league IS DISTINCT FROM m.league
           OR (fs.provider = 'api_football' AND (
                  m.sport IS DISTINCT FROM 'SOC'
                  OR m.ext_id IS DISTINCT FROM ('af-' || CAST(fs.fixture_id AS VARCHAR))
              ))
        ORDER BY fs.id
        """
    )
    with engine.begin() as conn:
        conn.execute(sa.text(
            "INSERT INTO matches VALUES "
            "(1,'SOC','EPL','af-88',NULL,10,20,NULL,NULL), "
            "(2,'SOC','EPL','af-89',89,10,20,NULL,NULL), "
            "(3,'NBA','NBA','89',89,10,20,NULL,NULL)"
        ))
        conn.execute(sa.text(
            "INSERT INTO fixture_stats_sync VALUES "
            "(1,'api_football',88,1,'EPL'), "
            "(2,'api_football',89,2,'EPL'), "
            "(3,'other_provider',89,3,'NBA')"
        ))
        rows = conn.execute(query).scalars().all()
    assert rows == [1, 3]
    engine.dispose()


def test_nba_preflight_requires_reciprocal_pair_not_just_two_rows():
    engine = _db()
    query = sa.text(
        """
        SELECT a.id
        FROM nba_team_game_observations a
        LEFT JOIN nba_team_game_observations b
          ON b.provider = a.provider
         AND b.provider_game_id = a.provider_game_id
         AND b.observed_at = a.observed_at
         AND b.provider_team_id = a.opponent_provider_team_id
        WHERE b.id IS NULL
           OR b.opponent_provider_team_id IS DISTINCT FROM a.provider_team_id
        ORDER BY a.id
        """
    )
    with engine.begin() as conn:
        conn.execute(sa.text(
            "INSERT INTO nba_team_game_observations VALUES "
            "(1,'p','g-good','A','B','t1'), "
            "(2,'p','g-good','B','A','t1'), "
            "(3,'p','g-bad','C','D','t1'), "
            "(4,'p','g-bad','D','X','t1')"
        ))
        rows = conn.execute(query).scalars().all()
    assert rows == [3, 4]
    engine.dispose()


def test_settlement_preflight_flags_later_match_score_change_without_rewriting_shadow():
    engine = _db()
    with engine.begin() as conn:
        conn.execute(sa.text(
            "INSERT INTO matches VALUES (1,'SOC','EPL','af-99',99,10,20,2,1)"
        ))
        conn.execute(
            sa.text(
                "INSERT INTO shadow_predictions (id, match_id, result, settled_at) "
                "VALUES (1, 1, :result, :settled_at)"
            ),
            {
                "result": '{"outcome":"home_win","home_score":2,"away_score":1}',
                "settled_at": "2026-12-30T12:00:00Z",
            },
        )
        # A later provider correction changes only the current Match projection.
        conn.execute(sa.text(
            "UPDATE matches SET home_score=1, away_score=2 WHERE id=1"
        ))
        row = conn.execute(sa.text(
            "SELECT sp.result, m.home_score, m.away_score "
            "FROM shadow_predictions sp JOIN matches m ON m.id=sp.match_id "
            "WHERE sp.id=1"
        )).one()
    assert '"home_score":2' in row.result
    assert (row.home_score, row.away_score) == (1, 2)
    engine.dispose()

def test_nba_preflight_flags_snapshots_with_one_or_three_observations():
    engine = _db()
    query = sa.text(
        """
        SELECT provider, provider_game_id, observed_at, COUNT(*) AS row_count
        FROM nba_team_game_observations
        GROUP BY provider, provider_game_id, observed_at
        HAVING COUNT(*) <> 2
        ORDER BY provider_game_id
        """
    )
    with engine.begin() as conn:
        conn.execute(sa.text(
            "INSERT INTO nba_team_game_observations VALUES "
            "(1,'p','g-one','A','B','t1'), "
            "(2,'p','g-three','C','D','t1'), "
            "(3,'p','g-three','D','C','t1'), "
            "(4,'p','g-three','E','C','t1')"
        ))
        rows = conn.execute(query).all()
    assert rows == [("p", "g-one", "t1", 1), ("p", "g-three", "t1", 3)]
    engine.dispose()


def test_nba_preflight_flags_duplicate_team_observation_even_with_two_rows():
    engine = _db()
    query = sa.text(
        """
        SELECT provider, provider_game_id, observed_at, provider_team_id, COUNT(*) AS row_count
        FROM nba_team_game_observations
        GROUP BY provider, provider_game_id, observed_at, provider_team_id
        HAVING COUNT(*) <> 1
        ORDER BY provider_game_id, provider_team_id
        """
    )
    with engine.begin() as conn:
        conn.execute(sa.text(
            "INSERT INTO nba_team_game_observations VALUES "
            "(1,'p','g-duplicate','A','B','t1'), "
            "(2,'p','g-duplicate','A','B','t1')"
        ))
        rows = conn.execute(query).all()
    assert rows == [("p", "g-duplicate", "t1", "A", 2)]
    engine.dispose()

