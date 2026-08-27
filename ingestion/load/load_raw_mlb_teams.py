from datetime import date

import pandas as pd

from mlbapi import Client

from ingestion.ducklake import get_connection

mlb = Client()


def main(season: int | None) -> None:
    if season is None:
        season = date.today().year
    teams = mlb.teams(season=season, league_ids=[103, 104])

    rows = []
    for t in teams.teams:
        league = t.league
        division = t.division
        venue = t.venue
        rows.append(
            {
                'id': t.id,
                'name': t.name,
                'abbreviation': t.abbreviation,
                'team_code': t.team_code,
                'league_id': league.id,
                'league_name': league.name,
                'division_id': division.id,
                'venue_id': venue.id,
            }
        )
    teams_df = pd.DataFrame(rows)

    with get_connection() as conn:
        conn.register('teams', teams_df)
        conn.sql('DELETE FROM lake.raw.mlb_teams')
        conn.sql(
            """
            INSERT INTO lake.raw.mlb_teams BY NAME
            SELECT *
            FROM teams
            """
        )

        result = conn.sql('SELECT COUNT(*) FROM lake.raw.mlb_teams').fetchone()
        if result is None:
            raise RuntimeError('COUNT(*) returned no rows')
        print(f'Loaded {result[0]} rows into lake.raw.mlb_teams')


if __name__ == '__main__':
    main()
