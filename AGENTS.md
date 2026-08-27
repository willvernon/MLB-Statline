# AGENTS.md

Internal operating notes for work in this repo. Read this before changing project structure or
pipeline conventions. Human-facing narrative and setup live in `README.md` — keep this file
operational and concise. Prefer README over this file if status ever diverges; flag the drift.

This is the MLB sibling of NFL Statline (`~/Developer/Github/portfolio/Statline`). Same lake
pattern, same layers, same star. Different source and keys. Do not invent a baseball-native
warehouse. Copy the NFL shape and swap the sport.

## Purpose

Statline is a portfolio project for Engineering roles. It demonstrates a production-style
pipeline end to end: ingestion, storage, transformation, and orchestration.

Domain is sports statistics. NFL Statline already exists. MLB is the next source in the same
pattern — that is the “future-proof” story, not extra tools.

Real problem: public sports data is fragmented. This consolidates official MLB box scores into a
clean, queryable model.

Every architectural decision should be one Vernon can explain and defend in a technical interview.
Depth of understanding > speed of delivery. Scope and tooling should read as what a competent
engineer would actually do — including when *not* to reach for heavyweight tools.

## Stack

Same as NFL Statline, local only. No Databricks.

| Piece | Choice |
| --- | --- |
| Extract | Python (`mlbapi` typed client → `statsapi.mlb.com`) |
| Load | Python → DuckLake (`lake.raw`) |
| Storage | DuckLake (SQL catalog + Parquet, fully local) |
| Transform | dbt + `dbt-duckdb` (`statline_dbt/` — not created yet) |
| Orchestration | Dagster local (planned; not in repo yet) |
| Env | uv + `pyproject.toml` / `uv.lock` |

```
mlbapi → Python load → lake.raw (bronze)
                     → dbt stg_* (silver)
                     → dbt dim_* / fact_* (gold)
                     → notebooks / sports app (non-live)
```

## Pipeline and layer ownership

Star schema (`dim_*`, `fact_*`) lives in **dbt marts**, not Python ingest.

| Layer | Schema / objects | Owner | Allowed | Not allowed |
| --- | --- | --- | --- | --- |
| **Bronze** | `lake.raw.mlb_*` | Python loaders | Extract; flatten nested boxscore to one row per player-game / team-game; land source-shaped tables; delete-and-reload or season-scoped reload; type coercion | Joins across sources; schedule enrichment (`game_date`, opponent from a second call); renames to star-schema names (`pa`, `team_abbr`); loading `dim_*`/`fact_*` |
| **Silver** | `lake.main_staging.stg_*` | dbt views | Clean, rename, key filters | — |
| **Gold** | `lake.main_marts.dim_*` / `fact_*` | dbt tables | Joins, renames, star schema, tests, marts | — |

dbt prefixes custom schemas with the target schema (`main`), so objects appear as `main_staging` /
`main_marts` rather than bare `staging` / `marts`.

**Why flatten is allowed in bronze:** `nflreadpy` already returns player-game tables. `mlbapi`
returns nested `BoxScore` objects. Flattening to `mlb_player_stats` / `mlb_team_stats` is extract,
not modeling. Keep API field names (`plate_appearances`, `innings_pitched`, `base_on_balls`).
Short names (`pa`, `ip`, `bb`) belong in dbt.

**Raw naming (target):** sport-prefixed source mirrors — `mlb_teams`, `mlb_players`,
`mlb_schedules`, `mlb_player_stats`, `mlb_team_stats`, `mlb_rosters` — not `dim_*`/`fact_*` in raw.

**Layer violations to flag:**

- Schedule join in Python to attach dates or opponent → dbt
- `plate_appearances AS pa` (or other star renames) at ingest → dbt staging
- Loading directly into `lake.raw.fact_*` / `dim_*` → dbt marts

### Layer checklist (before reviewing or suggesting ingest code)

- [ ] Landing source-shaped tables in `lake.raw` (e.g. `mlb_player_stats`, not `fact_player_game`)
- [ ] No joins across sources
- [ ] No column renames to star-schema names unless already source-native
- [ ] No key enrichment from a second endpoint

If any box fails → flag as dbt work.

## Mart data model (settled)

Gold schema design is settled. Mirror NFL.

**Facts**

- `fact_player_game` — one row per player per game (wide box score)
- `fact_team_game` — one row per team per game

**Dims**

- `dim_player` — NK MLB person id (`player_id` on facts maps here)
- `dim_team` — NK `team_id` (keep abbreviation as an attribute)
- `dim_game` — NK `game_pk`

Locked decisions (don't relitigate without good reason):

- `team_id` is the natural key for teams (MLB integer). `CHC` etc. are attributes, not the NK.
- `player_id` in fact tables maps to MLB person id in `dim_player`
- No `week`. Grain is `season` + `game_pk` + `game_type` (`R` regular, `P` postseason). `game_date`
  lives on `dim_game`
- Batting and pitching columns live on the **same** wide `fact_player_game` row. Batters have null
  pitching cols; pitchers have null (or cheap) batting cols. Do not split into `fact_batter_game` /
  `fact_pitcher_game`
- FK discipline: facts → dims; dims never reference dims or each other; facts never reference facts
- Wide, denormalized fact tables are correct in marts — don't suggest normalizing them
- v1 stats are official box score only. Do not add Statcast, wOBA, FIP, WAR, or pitch-level
- Rosters and draft picks live in silver only for now

**Box-score columns (source names → learn these, rename in dbt):**

- Batting: `plate_appearances`, `at_bats`, `hits`, `doubles`, `triples`, `home_runs`, `runs`,
  `rbi`, `base_on_balls`, `strike_outs`, `hit_by_pitch`, `stolen_bases`, `caught_stealing`
- Pitching: `innings_pitched`, `outs`, `hits`, `runs`, `earned_runs`, `base_on_balls`,
  `strike_outs`, `home_runs`, `wins`, `losses`, `saves`
- AVG / OBP / SLG / ERA / WHIP are derived in gold or the app, not ingested as source of truth

## Source client (`mlbapi`)

Typed unofficial client for `statsapi.mlb.com`. Already in `pyproject.toml`.

| Raw table | Call |
| --- | --- |
| `mlb_teams` | `client.teams(season=YYYY, league_ids=[103, 104])` — AL+NL only. Bare `teams()` returns ~1000 clubs |
| `mlb_players` | `client.people([...])` / `client.person(id)` / `client.people_search("Name")` |
| `mlb_schedules` | `client.schedule(start_date=..., end_date=...)` — dates are `MM/DD/YYYY`; both ends required; `sport_id` defaults to 1 |
| `mlb_player_stats` / `mlb_team_stats` | `client.boxscore(game_pk)` then flatten |
| `mlb_rosters` | `client.roster(team_id, roster_type="active"\|"40Man", season=YYYY)` |
| draft (silver only) | `client.draft(year)` — year is positional |

Cubs `team_id` is `112`. `client.get_team_id("Chicago Cubs")` also returns 112.

**Boxscore flatten rules:**

- `box.teams.home` / `.away` each have `.players`, `.team_stats`, `.pitchers`
- `Batting` / `Pitching` models are empty shells (`extra="allow"`). Fields live on the object after
  a real call. Use `obj.model_dump()` — an empty dump `{}` means “did not bat / did not pitch”
- Do **not** write `if player.stats.pitching:` — empty `Pitching()` is truthy and will
  `AttributeError` on batters
- `innings_pitched` is a string (`'3.0'`, `'0.1'`). Coerce later in dbt, not at ingest unless you
  also keep the raw string

Exploration lives in `explore.ipynb`. Notebook is not the pipeline. Kernel: **MLB Statline (uv)**
(`mlb-statline`), which points at this repo’s `.venv`. Do not use the leftover `statline` kernel
(dead path to `~/Developer/Github/Statline`).

Register / refresh kernel:

```
uv run python -m ipykernel install --user --name=mlb-statline --display-name="MLB Statline (uv)"
```

## How automated help should work

Vernon writes the deliverable code. Default role for automated assistance: **review, advise, correct — don't produce.**

**Review order (always):**

1. Right layer and phase? (ingest vs dbt staging vs marts)
2. Design and FK discipline?
3. Correctness and idempotency?
4. Code style and polish?

Before suggesting polish, flag if the work belongs in another layer.

**When Vernon asks how to do something:**

- Explain from first principles
- Pseudocode or skeleton only
- Full implementation only if Vernon explicitly says **"write it"**

**When mid-task:** a short question about what they think comes next beats handing the answer.

**Tradeoffs:** name them briefly; Vernon decides.

**Exception:** one-time scaffolding (README, this file, initial config skeletons) is fair game when
asked directly — setup artifacts, not the portfolio deliverable being demonstrated.

## Response format

Dense by default. Enough to act, not a tutorial — expand only if asked.

1. **Lead with verdict** — one line answering the core question
2. **Details** — bullets or a short table; no preamble, no restating the question
3. **Tradeoffs** — only when a real decision exists

Correct imprecise terminology. Push back on design that wouldn't survive a real code review.

## Ingestion script conventions

Target pattern for Python loaders (`ingestion/load/load_raw_mlb_*.py` — not created yet):

- Connection: `get_connection()` from `ingestion/ducklake.py` (copy NFL Statline’s helper)
- Idempotency: `DELETE` + `INSERT` for small dims; `DELETE WHERE season = ?` for facts
- Inserts: prefer explicit columns or `INSERT ... BY NAME` — never fragile positional-only maps
- Run from repo root: `uv run python ingestion/load/<script>.py`
- Season-scoped loaders should take an explicit `season` argument. Do not silently default to
  “current year” without saying so
- Bronze loop: `teams` once → `schedule` for the season (Final games only) → `boxscore(game_pk)`
  per game → `roster` per team. `people` feeds `mlb_players` / `dim_player`, not the fact

## Environment & dependencies

- **uv only.** Never `pip install` globally, never touch system Python.
  - Install/sync: `uv sync --group dev` (ipykernel is in the `dev` group)
  - Run: `uv run python <path>.py` / `uv run dbt ...`
  - Add dep: `uv add <package>` (updates `pyproject.toml` + `uv.lock`)
- Python `>=3.13` — see `.python-version`
- Secrets in `.env` (from `.env.example`). Never hardcode credentials, never read/print `.env`,
  never suggest committing it
- Lake paths are **relative to repo root**. Always run ingest and dbt from the repo root
- This venv’s `python` may resolve through miniconda’s 3.13. That is fine. Do not “fix” it onto
  another interpreter

## Storage layer (DuckLake)

- DuckLake = SQL catalog (schemas, snapshots, txn log) **plus** Parquet data files. Two locations:
  - `ATTACH 'ducklake:...'` → catalog database
  - `DATA_PATH` → Parquet files
  Don't conflate them
- This is **DuckLake**, not Delta Lake — flag wrong storage-layer language
- Copy NFL Statline’s `ingestion/ducklake.py` pattern rather than inventing a new catalog layout

## Git & commit conventions

- Feature branches + PRs for everything, even solo — `main` stays merge-only
- Conventional Commits (`feat:`, `fix:`, `chore:`, `docs:`, …) with meaningful scopes
- Never add `Co-authored-by` (Cursor, bots, or anyone). Commits are Vernon only. If a
  trailer gets injected, strip it before push.
- Never commit: `.env`, `lake/`, `*.duckdb`, `*.duckdb.wal`, dbt `target/`, `dbt_packages/`,
  `__pycache__/`, `.venv/`
- Don't write or edit `devlog/` or `todo.md` unless asked

## Status (keep aligned with README)

| Phase | State |
| --- | --- |
| uv project + `mlbapi` + notebook kernel | Done |
| Explore / flatten one boxscore | In progress (`explore.ipynb`) |
| DuckLake setup | Next |
| Bronze ingest (`mlb_*` raw) | Not started |
| dbt silver (`stg_*`) | Not started |
| dbt gold (star marts) | Not started |
| Dagster (local assets) | Later — after bronze+dbt actually run |
| Statcast / live feeds | Out of v1 |

Sibling: NFL Statline is Done through gold + local Dagster. MLB should look like that when finished,
not start by rebuilding orchestration.

## What not to do

- Don't write implementation code, dbt models, or DAGs unless explicitly asked (**"write it"**)
- Don't write or edit `devlog/` entries
- Don't install anything outside `uv`, don't push to `main`, don't touch `.env`
- Don't co-author commits. No `Co-authored-by` trailers, ever.
- Don't silently "fix" inconsistencies — surface them so Vernon can decide
- Don't teach sabermetrics or add advanced stats to unblock the pipeline
- Don't use the dead `statline` Jupyter kernel

## Flag if you notice drift

- README status vs reality (bronze/silver/gold, Dagster)
- `.gitignore` missing essential entries, or ignoring `AGENTS.md` / `uv.lock` that should be tracked
- Storage called Delta Lake instead of DuckLake
- Python ingest doing dbt's job (joins, star renames, `dim_*`/`fact_*` loads)
- NFL-hardcoded copy-paste (`gsis_id`, `week`, `nfl_*` names) left in MLB loaders
- Empty `Pitching()`/`Batting()` treated as truthy
- `client.teams()` without `league_ids=[103, 104]`
- dbt run from wrong cwd or lake paths that break portable attach
