import pandas as pd

from datetime import date

from ingestion.ducklake import get_connection

from mlbapi import Client

mlb = Client()


def main(season: int | None = None) -> None:
    if season is None:
        season = date.today().year

    # mlb_roster does not have a league wide roster so will have to loop with teams
    mlb_teams = mlb.teams(season=season, league_ids=[103, 104])

    rows = []
    for t in mlb_teams.teams:
        r = mlb.roster(
            t.id,
            roster_type='fullSeason',
            season=season,
        )
        for p in r.roster:
            rows.append(
                {
                    'season': season,
                    'team_id': r.team_id,
                    'roster_type': r.roster_type,
                    'player_id': p.person.id,
                    'full_name': p.person.full_name,
                    'jersey_number': p.jersey_number,
                    'position': p.position.abbreviation if p.position else None,
                    'status_code': p.status.code if p.status else None,
                    'status': p.status.description if p.status else None,
                }
            )

    rosters = pd.DataFrame(rows)

    with get_connection() as conn:
        conn.register('rosters', rosters)
        conn.sql(f'DELETE FROM lake.raw.mlb_rosters WHERE season = {season}')
        conn.sql("""
            INSERT INTO lake.raw.mlb_rosters BY NAME
            SELECT *
            FROM rosters
        """)

        result = conn.sql(
            f'SELECT COUNT(*) FROM lake.raw.mlb_rosters WHERE season = {season}'
        ).fetchone()
        if result is None:
            raise RuntimeError('COUNT(*) Returned no rows')
        print(f'Loaded {result[0]} rows into lake.raw.mlb_rosters')


if __name__ == '__main__':
    main()
