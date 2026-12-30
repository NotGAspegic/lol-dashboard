# Dashboard API audit

The local API was checked against the configured PostgreSQL database and Redis.
All GET routes were exercised. Tests replace Riot calls and task dispatch for
write requests. The draft model was also run directly against a repeatable-read
snapshot. These checks cover representative inputs, not load or model calibration.

## Route coverage

Paths below use the `/api/v1` prefix except for the root and metrics routes.

| Route | Checks and changes |
| --- | --- |
| Root and both health routes | Checked responses, DB and Redis readiness. |
| GET `/admin/overview`, root `/metrics` | Read-only, bearer token required. Missing configuration returns 404, bad credentials return 401. Responses are private and uncached by browsers. Database totals cache in Redis for 45 seconds. |
| GET `/leaderboard` | Latest Solo/Duo snapshot per player, 25-player limit before history joins, 120-second cache. |
| GET `/summoners/suggest` | Literal wildcard escaping, bounded input and result length. Contains search still scans player names. |
| GET `/summoners/{puuid}` and `/summoners/by-riot-id/{region}/{slug}` | Verified both routes resolve the same profile. Slugs use normalized indexed values. Use PUUID links for names that would lose characters. |
| POST `/summoners/search` and `/summoners/{puuid}/onboard` | Validate platform and aliases. Search reuses a single tracked profile lookup. Broker calls run off the event loop. |
| POST `/summoners/{puuid}/refresh` | Atomic Redis five-minute reservation. Tested accepted and throttled responses. |
| GET `/tasks/{task_id}/status` | Celery polling runs off the event loop. Failed jobs don't return exception objects. |
| GET `/predict/tilt/{puuid}`, GET `/ml/status` | Verified the recent-game path and model status. Local model loading emits library version warnings. |
| POST `/predict/draft` | Positive unique champion IDs, no overlap, symmetric confidence bands. The filtered query used 3,427 rows vs 79,820 with equal prediction on one draft. |
| GET `/matches/{game_id}` | Includes known player identities in the roster query, avoiding ten further profile requests. Patch comes from the game version. Objective totals are estimates from participant challenges. |
| GET `/matches/{game_id}/gold-diff` and `/matches/{game_id}/timeline` | Shared per-match snapshots, latest frame per slot and minute. Blue minus red. Verified final gold for 2,000 players in 200 matches. |
| GET `/matches/{game_id}/review` | Role pairs at 10, 15 and 20 minutes, gold swings, grades, awards and stored event summaries. Cached for ten minutes. Never calls Riot. |
| POST `/matches/{game_id}/events` | On-demand event import for older games. Checks platform, match ID, roster and explicit Riot slots. One attempt per minute per game plus the shared Riot limiter. Repeated reads reuse the saved log. |
| GET `/champions` and `/champions/{champion_id}` | Tested all ranks and a Challenger jungle filter. Aggregate and detail caches are separate per rank and role, with a five-minute TTL. |

### GET routes under `/summoners/{puuid}/`

Profile 2.0 uses `profile-history` to return the player's tracked Solo/Duo games and up to ten repeat teammates and opponents per side. Results use the profile owner's perspective. The browser filters the entire tracked set and groups start times in the viewer's time zone. The response is cached for five minutes and invalidated by imports. This route makes no Riot requests. Personal records and achievements exclude games shorter than five minutes.

The ranked summary returns up to 365 saved daily snapshots per queue. LP changes use 100 LP per division through Diamond and a shared LP scale above Diamond. A single saved day has no inferred change. Run `node --test tests/profile-history.test.mjs` from the frontend folder to check profile calculations.

Farsight Coach uses `GET /api/v1/summoners/{puuid}/coach` for up to 20 recent tracked Solo/Duo games lasting at least ten minutes. It uses stored rows, excludes malformed rosters and caches the result in the profile invalidation index. No new Riot requests or database columns are required. The server matches players by role before comparing gold, farm, vision, team kill participation and neutral objective takedowns. It skips ambiguous pairs and incomplete samples. A qualifying lead requires all ten slots at one minute, a margin of at least 3,000 team gold, and at least two minutes remaining.

The client filters that window by role, requires five measured games per recommendation and compares the latest five 15-minute gold gaps with the previous five when possible. The lowest adjusted goal completion rate determines the default drill. These are descriptive heuristics. A manually tracked goal is stored per browser and player, expires when the tracked window moves past its start, and uses the first three qualifying game starts after selection. Run `node --test tests/coach.test.mjs` in the frontend and `python -m pytest -q tests/test_coach.py` in the backend with the isolated test database described below.

| Suffix | Checks and changes |
| --- | --- |
| `ranked-summary` | Bounded live lookup, stored fallback, shorter retry cache on upstream failure. Recent KDA uses total takedowns divided by total deaths with a denominator floor of one. |
| `ingestion-status` | One aggregate for count and latest game. Redis tracks active player tasks via expiring worker signals. Pending match jobs are separate. The timestamp is game start. |
| `matches` | Bounded pagination, deterministic ordering, only CS/min extracted from challenges. |
| `champion-stats`, `stats-overview` | Single-game champions included. Checked KDA, ten most recent results, current wins and losses without a 20-game streak cap. |
| `matchups` | Team position preferred over individual position. Opposite teams only, at least three games. |
| `kda-trend`, `performance-scatter` | Checked chronological KDA windows, damage shares and refresh invalidation. Trend requests are capped at 100. |
| `gold-curves` | Filter by player after assigning roster slots. Checked unfiltered and champion-specific series. Each game contributes at most once per minute. |
| `vision-impact` | Stable game ID tie break for quartiles. Small samples and tied scores limit interpretation. |
| `damage-efficiency` | Team gold aggregation limited to the player's games. |
| `playstyle` | Objective score now uses player objective takedowns. Radar scales are heuristic. |
| `mastery` | Riot mastery uses the shared limiter. Successful responses cache for an hour. Unavailability is distinct from zero points. |
| `live-game` | Platform Spectator v5. Coalesces checks and caches for 15 seconds. A 404 (`idle`) means no public game was returned. A newer cached public roster can confirm the exact player. The visible profile retries the first miss after 16 seconds, then checks every minute. Private games hide the roster and no observer credentials reach the client. |
| `insights` | Comparisons use tracked Solo/Duo players in the same tier and role, excluding the subject. Phases use the change in gold lead per minute against the same-role opponent over up to 20 games. |

## Storage and interpretation

Migration `b127cc8df601` adds a nullable compressed event log. Both import paths extract events from the timeline already fetched. Older games stay unchanged until an event import or refresh. No bulk backfill is required.

The review grades games of at least ten minutes in Solo/Duo. Role and latest known tier define comparison groups with at least 30 observed performances. All-rank role groups cover unknown or sparse tiers. Baselines refresh hourly. These scores are descriptive, not official Riot grades or rank at match time. See `api/review.py` for weights and thresholds.

Turning points are up to three nonadjacent changes of at least 500 gold between consecutive minute snapshots. The last snapshot can include the partial final minute. A lead reversal indicates a sign change. Fights are estimates based on at least two nearby kills within 12 seconds of one another, a 35-second maximum window and at least two participants on each side.

Run `alembic upgrade head` before restarting the API and worker on another environment.
New matches retain the platform-qualified Riot ID, slot and final item inventory.
Numeric links remain valid. A separate local key handles two platforms with the
same numeric suffix. Older rows use roster order. On re-fetch they acquire an ID
only when the timestamp and roster match. The history dispatcher also checks
player membership for unambiguous legacy suffixes.

## Champion analytics

`GET /champions` and `GET /champions/{champion_id}` accept role, tier, region and
major.minor patch filters for Solo/Duo games lasting five minutes or more.
Regions use platform-qualified IDs first and unanimous known roster regions for
legacy games. Rank uses the most common latest tracked Solo/Duo tier. Region
and rank filters exclude unknowns or ties in the relevant field. Unfiltered
results include these games. Pick rate divides matches featuring a champion in
the selected role by matches in the cohort.

The tier list caches per-patch totals for five minutes. Grades require ten
games and use (wins + 20) / (games + 40). S+, S, A, B and C start at 56, 54,
51, 49 and 46 percent. D covers lower scores. Trend deltas require ten games
on each of the two latest tracked patches through the selected patch.
The client shows a 95% Wilson interval for the observed win rate.

The optional opponent parameter limits the report to an unambiguous lane pair.
Synergies count each allied champion once per game. Rune paths and final items
have separate coverage. Core pairs count two distinct items once per inventory,
require three games and use a 2,000 gold minimum for each item in the current
catalog. Purchase paths use the first three retained purchases
in timeline order and exclude the trinket. New compact logs also capture normal
skill points by participant slot. Missing timeline evidence stays empty.
The optional Load one timeline action calls the existing match event import
with its normal roster, storage and quota checks, refreshing reports for all
ten champions. Viewing filters and reports makes no Riot game API calls.

Run `python -m pytest -q tests/` from the backend environment. Set
`TEST_POSTGRES_URL` to an isolated local database migrated to head to include
the platform collision, replay, roster and duplicate-minute integration test.
