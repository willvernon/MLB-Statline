from datetime import date

import pandas as pd
from mlbapi import Client

from ingestion.ducklake import get_connection

mlb = Client()


def main(season: int | None = None) -> None:
    if season is None:
        season = date.today().year

    draft = mlb.draft(season)

    rows = []
    for rnd in draft.drafts.rounds:
        for p in rnd.picks:
            person = p.person or {}
            team = p.team or {}
            school = p.school or {}
            home = p.home or {}
            rows.append(
                {
                    'year': p.year,
                    'pick_round': p.pick_round,
                    'pick_number': p.pick_number,
                    'round_pick_number': p.round_pick_number,
                    'rank': p.rank,
                    'player_id': person.get('id'),
                    'full_name': person.get('fullName'),
                    'team_id': team.get('id'),
                    'team_name': team.get('name'),
                    'school_name': school.get('name'),
                    'school_class': school.get('schoolClass'),
                    'home_city': home.get('city'),
                    'home_state': home.get('state'),
                    'home_country': home.get('country'),
                    'pick_value': p.pick_value,
                    'signing_bonus': p.signing_bonus,
                    'is_drafted': p.is_drafted,
                    'is_pass': p.is_pass,
                }
            )
    draft_picks = pd.DataFrame(rows)

    with get_connection() as conn:
        conn.register('draft_picks', draft_picks)
        conn.sql(f'DELETE FROM lake.raw.mlb_draft_picks WHERE season = {season}')
        conn.sql(
            """
            INSERT INTO lake.raw.mlb_draft_picks BY NAME
            SELECT *
            FROM draft_picks
            """
        )

        result = conn.sql(
            f'SELECT COUNT(*) FROM lake.raw.mlb_draft_picks WHERE season = {season}'
        ).fetchone()
        if result is None:
            raise RuntimeError('COUNT(*) returned no rows')
        print(f'Loaded {result[0]} rows into lake.raw.mlb_draft_picks')


if __name__ == '__main__':
    main()
