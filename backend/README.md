# Backend Setup Guide

This guide covers local backend setup, Docker Compose services, and the CLI ingestion workflow.

## Prerequisites

- Docker + Docker Compose
- Python 3.11+
- A valid Riot API key (development key)

## 1) Configure Environment Variables

### Backend env file

From the repository root:

```bash
cp backend/.env.example backend/.env
```

Edit `backend/.env` and set at least:

- `RIOT_API_KEY`: your Riot developer key
- `DATABASE_URL`: local DB connection used by scripts (default points to `localhost`)
- `REDIS_URL`: local Redis connection (default is fine)
- `FRONTEND_ORIGIN`: frontend URL for CORS

Example:

```env
RIOT_API_KEY=RGAPI-your-key-goes-here
DATABASE_URL=postgresql+asyncpg://loluser:lolpassword@localhost:5432/loldb
REDIS_URL=redis://redis:6379/0
FRONTEND_ORIGIN=http://localhost:3000
```

### Docker Compose env file

Create `infra/.env` so Postgres boots with explicit credentials:

```env
POSTGRES_DB=loldb
POSTGRES_USER=loluser
POSTGRES_PASSWORD=lolpassword
```

Without these, Compose starts with warnings and blank defaults.

## 2) Start Infrastructure (Docker Compose)

From the repository root:

```bash
cd infra
docker compose up -d
docker compose ps
```

Expected services:

- `lol_postgres`
- `lol_redis`
- `lol_adminer`
- `lol_api`

## 3) Install Backend Dependencies (for CLI usage)

From the repository root:

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 4) Run Database Migrations (Recommended)

From `backend`:

```bash
alembic upgrade head
```

## 5) Run the CLI Ingestion Script

From `backend`:

```bash
python ingest.py --summoner "Name#TAG" --region na1 --count 50 --queue 420
```

### CLI arguments

- `--summoner` (required): Riot ID in `Name#TAG` format
- `--region` (default `na1`): platform/routing region (examples: `na1`, `euw1`, `americas`)
- `--count` (default `50`): number of match IDs to request (`1-100`)
- `--queue` (default `420`): queue filter for match history

### Examples

```bash
python ingest.py --summoner "Belmont#CHALL" --region euw1 --count 20
python ingest.py --summoner "G2 Caps#1323" --region euw1 --count 20
python ingest.py --summoner "BehindYou#Hers" --region euw1 --count 50
```

## 6) Quick Data Check

After ingestion:

```bash
PGPASSWORD=lolpassword psql -h localhost -U loluser -d loldb -c "SELECT COUNT(*) AS match_participant_rows FROM match_participants;"
```

## Troubleshooting

- `401 Unknown apikey`: your Riot key is expired or invalid. Update `backend/.env`.
- `POSTGRES_DB/USER/PASSWORD variable is not set`: add `infra/.env` as shown above.
- `404 Not Found` for a summoner on one region: try the correct platform region (for example, `euw1` vs `na1`).



## Commands
```bash
cd /home/glyph/projects/lol-dashboard/infra
docker compose down

docker compose up -d

```


## Services

| Service  | URL                   | Description              |
|----------|-----------------------|--------------------------|
| API      | http://localhost:8000 | FastAPI + Swagger docs   |
| Flower   | http://localhost:5555 | Celery queue monitor     |
| Adminer  | http://localhost:8080 | Database browser         |

## Setup

```bash
# Start all services
cd infra && docker compose up -d

# Run migrations (required on first boot or after down -v)
docker compose exec api alembic upgrade head
docker compose exec postgres psql -U loluser -d loldb \
  -c "SELECT create_hypertable('match_timeline_frames', 'frame_timestamp', if_not_exists => TRUE);"

# Ingest a summoner manually
cd backend && python ingest.py --summoner "Name#TAG" --region euw1 --count 50
```

## Beat Schedule

| Task                            | Schedule     |
|---------------------------------|--------------|
| refresh_all_tracked_summoners   | Every minute, up to 4 eligible players |
| retry_failed_ingestions         | 3am UTC daily|
| heartbeat ping                  | Every 5 min  |
| retrain_models_weekly           | Sunday, 2am UTC |

Use one Beat process. The interactive worker consumes `priority_ingestion,refresh` under the name `click@%h`. The background worker consumes `ingestion`. All processes must share the same Redis database and Riot key. The WSL launcher configures these queues.

With `AUTO_REFRESH_ENABLED=true`, each player becomes eligible after `AUTO_REFRESH_HOURS` (default 6). Each tick schedules up to `AUTO_REFRESH_BATCH` (default 4). This is an eligibility interval. A backlog or an upstream quota can extend a full rotation. Redis leases prevent a second scheduler from immediately redispatching the same player. When idle or at the cutoff the scheduler waits 15 minutes between database checks. A Riot authorization failure defers new batches for ten minutes. Configure these values in `backend/.env` and restart the workers and API.

Each successful profile refresh saves current ranks. Automatic match checks query up to 20 recent Solo/Duo IDs with a two-hour overlap from the latest saved game, or five IDs if the player has no saved games. The worker skips saved match IDs. Set `AUTO_REFRESH_ENABLED=false` to stop scheduling new batches. Existing queued work may finish. Pausing updates preserves every tracked player.

## Manual Refresh

```bash
curl -X POST http://localhost:8000/api/v1/summoners/sSgLCSbC5TSfM-4fDmQgWU8jaykJVuCQ72ySEHpVVm7Dxwq2lqlSatU0_b30_dtpGiHS5aRNIZJmXw/refresh
```

## Manual Refresh

```bash
curl "http://localhost:8000/api/v1/summoners/sSgLCSbC5TSfM-4fDmQgWU8jaykJVuCQ72ySEHpVVm7Dxwq2lqlSatU0_b30_dtpGiHS5aRNIZJmXw/damage-efficiency" | python3 -m json.tool | head -40


curl "http://localhost:8000/api/v1/summoners/sSgLCSbC5TSfM-4fDmQgWU8jaykJVuCQ72ySEHpVVm7Dxwq2lqlSatU0_b30_dtpGiHS5aRNIZJmXw/matchups" | python3 -m json.tool | head -40

curl "http://localhost:8000/api/v1/summoners/sSgLCSbC5TSfM-4fDmQgWU8jaykJVuCQ72ySEHpVVm7Dxwq2lqlSatU0_b30_dtpGiHS5aRNIZJmXw/playstyle" | python3 -m json.tool | head -40

# Match detail — verify all 10 participants returned grouped by team
curl "http://localhost:8000/api/v1/matches/7834518187" | python3 -m json.tool

# Gold diff — verify gold oscillates and peaks for winning team
curl "http://localhost:8000/api/v1/matches/7834518187/gold-diff" | python3 -m json.tool

#This returns 1 match in an array. Extract the gameId from the first element.

curl "http://localhost:8000/api/v1/summoners/sSgLCSbC5TSfM-4fDmQgWU8jaykJVuCQ72ySEHpVVm7Dxwq2lqlSatU0_b30_dtpGiHS5aRNIZJmXw/matches?limit=1&offset=0" | python3 -m json.tool

#Tilt Detection

curl "http://localhost:8000/api/v1/predict/tilt/sSgLCSbC5TSfM-4fDmQgWU8jaykJVuCQ72ySEHpVVm7Dxwq2lqlSatU0_b30_dtpGiHS5aRNIZJmXw" | python3 -m json.tool
```





## Background ranked collection in Kali WSL

From the repository root, use the local backend and a valid Riot key in `backend/.env`.

```bash
./scripts/local-backend.sh start
./scripts/collector.sh start
./scripts/collector.sh status
./scripts/collector.sh logs    # Ctrl+C exits the log viewer
./scripts/collector.sh pause
./scripts/collector.sh resume
./scripts/collector.sh stop
```

Each round samples one new Solo/Duo player per platform (NA, EUW, KR),
rotates Iron through Diamond and requests five recent games each. The collector
waits for worker results and continues immediately. Use `--minutes 15` for
a break between rounds. Local Riot clients share a Redis rolling limit of
20 requests per second and 100 per 120 seconds across all regions. Background
calls wait when total usage reaches 16 or 85 respectively, leaving capacity for
live games and interactive profile requests.
A Riot 429 pauses requests across workers for the Retry-After period. The collector skips
known profiles and existing games. An empty ladder sample skips that platform.
Stop before changing settings. For example, to run just two rounds:

```bash
./scripts/collector.sh start --regions na,euw --tiers gold,diamond --games 3 --minutes 30 --max-mb 500 --rounds 2
```

The default `IMPORT_LIMIT_MB=900` means 900,000,000 bytes. The collector checks
PostgreSQL size before each player. Use `--max-mb` to stop an individual run
earlier. Background scheduling, queued match imports and the command-line
ingestion pipeline also check the shared cutoff. Concurrent transactions and
other writes can still increase usage. This measures the current PostgreSQL
database, separate from Neon project billing and compute. The scheduler stores
seven days of hourly size samples in Redis. Existing profiles, matches and
history remain available at the cutoff. Reimports skip unchanged participant
and timeline snapshots. No bulk cleanup is required.

Collector pause and stop leave queued work and Beat schedules intact. To suspend
both, use `./scripts/local-backend.sh stop`. See the [private operations
dashboard](../README.md#private-operations-dashboard) for monitoring.

Run `alembic upgrade head` from the backend environment to apply the compact
timeline index and enable earlier PostgreSQL compression on new participant rows.
The migrations preserve all timeline minutes, challenges and perks.

The user service runs while WSL is running. Start it again after WSL shutdown.
If Riot denies access, update the key in `backend/.env`, restart the local backend
and start the collector again. Session counts reset on start.

