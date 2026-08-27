from datetime import date

import pandas as pd
from mlbapi import Client

from ingestion.ducklake import get_connection

mlb = Client()


def main(season: int | None) -> None:
    if season is None:
        season = date.today().year

    sched = mlb.schedule(season=season)
    for day in sched.dates:
        for g in day.games:
            if g.status.status_code != 'F':
                continue
            box = mlb.boxscore(g.game_pk)

    with get_connection() as conn:
        conn.registration
