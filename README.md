<div align="center">
  <img src="frontend/public/favicon/favicon.svg" alt="" width="68">
  <h1>Farsight</h1>
  <p>League of Legends analytics for players who want to know where a match turned.</p>
  <p><a href="#run-it-locally">Quick start</a> · <a href="#everyday-commands">Commands</a> · <a href="backend/API_AUDIT.md">API guide</a></p>
</div>

![Farsight homepage with the Riot ID search and region selector](docs/images/home.jpg)

Search a Riot ID to see recent form, rank history, champion mastery and live matchups. Open a match to follow the gold lead minute by minute. Farsight Coach uses recent ranked games to suggest what to practice next.

| Tracked players | Saved matches | Champions played | Regions |
| ---: | ---: | ---: | ---: |
| 1,393 | 11,025 | 173 | 15 |

Snapshot from December 30, 2026. These totals describe the tracked database. A fresh installation starts empty.

| Match review | Champion analytics |
| --- | --- |
| [![Match timeline and lane matchup](docs/images/match.jpg)](docs/images/match.jpg) | [![Champion rankings and filters](docs/images/champions.jpg)](docs/images/champions.jpg) |
| Find gold swings and compare lane opponents. | Filter by role, rank, region and patch. Explore counters, builds and runes. |

## Run it locally

Use Linux or WSL with systemd enabled. Install Git, Python 3.11+, Redis, Node.js 20.9+, npm and curl. Have a PostgreSQL connection string and a [Riot API key](https://developer.riotgames.com/) ready.

**1. Install the project once**

```bash
git clone https://github.com/NotGAspegic/lol-dashboard.git
cd lol-dashboard
python3 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements.txt -r backend/requirements-dev.txt
(cd frontend && npm ci)
cp -n backend/.env.example backend/.env
```

**2. Edit `backend/.env`**

Use your own PostgreSQL URL and Riot key. Keep this file private.

```dotenv
DATABASE_URL=postgresql://USER:PASSWORD@HOST/DATABASE?sslmode=require
RIOT_API_KEY=YOUR_RIOT_KEY
REDIS_URL=redis://127.0.0.1:6379/0
FRONTEND_ORIGIN=http://localhost:3000
```

**3. Set up the database and start Farsight**

```bash
(cd backend && .venv/bin/alembic upgrade head)
./scripts/local-backend.sh start
(cd frontend && npm run dev)
```

Open [localhost:3000](http://localhost:3000), choose a region and search for `Name#Tag`. The first import can take a moment. Press Ctrl+C to stop the frontend. The backend runs separately.

## Everyday commands

Run these from the project root.

| Task | Command |
| --- | --- |
| Start the backend and scheduled updates | `./scripts/local-backend.sh start` |
| Start the frontend | `(cd frontend && npm run dev)` |
| Restart after changing the Riot key | `./scripts/local-backend.sh restart` |
| Check services | `./scripts/local-backend.sh status` |
| Stop the backend and collector | `./scripts/local-backend.sh stop` |
| Check API health | `curl http://localhost:8000/health` |

If WSL finds the Windows copy of npm, use `(cd frontend && node node_modules/next/dist/bin/next dev)` to start an already installed frontend. For a fresh install use Node.js and npm installed inside Linux.

### Private operations dashboard

Open [localhost:3000/admin](http://localhost:3000/admin) to check database size, import activity, worker queues and Riot usage. Run `./scripts/admin-token.sh show` in a private terminal to get your local token. Use `./scripts/admin-token.sh rotate` to replace it.

### Collect more players

The backend refreshes tracked players automatically. By default, up to four players are scheduled per minute once their last refresh is six hours old. Start discovery separately to add new players.

```bash
./scripts/collector.sh start        # NA, EUW and KR by default
./scripts/collector.sh status
./scripts/collector.sh pause
./scripts/collector.sh resume
./scripts/collector.sh stop
```

The default 900 MB cutoff pauses new match imports and preserves saved profiles and games. Interactive requests get priority within the shared Riot limits of 20 requests per second and 100 per two minutes. See the [collector guide](backend/README.md#background-ranked-collection-in-kali-wsl) for settings.

<details>
<summary><strong>Testing and deployment</strong></summary>

```bash
backend/.venv/bin/ruff check .
(cd backend && .venv/bin/python -m pytest -q tests/)
(cd frontend && npm test && npm run build)
```

Database integration tests require a separate, migrated PostgreSQL database in `TEST_POSTGRES_URL`. See the [API guide](backend/API_AUDIT.md) and [browser test instructions](frontend/README.md).

The frontend uses Next.js and React. The backend runs FastAPI, PostgreSQL, Redis and Celery. For Vercel, set `FARSIGHT_API_ORIGIN` to the trusted HTTPS backend origin before building. Use the origin without `/api/v1`. Set `ENVIRONMENT=production` and `FRONTEND_ORIGIN` on the API server. To enable private reports, set a random `FARSIGHT_ADMIN_TOKEN` of at least 32 ASCII characters on the API server only.

The backend needs a running host. See [backend setup](backend/README.md) for Docker and worker details.

</details>

---

Farsight is an independent project. Riot Games does not endorse or sponsor it. League of Legends and its associated assets belong to Riot Games.
