# seed-hydrate

Production-grade ETL pipeline composed of two distinct applications that live in the same repository and share the same Docker Compose stack:

- `seed/`: crawls Mississippi Secretary of State business search results and stores raw business records in PostgreSQL.
- `hydrate/`: reads collected business records and writes enrichment output to a separate table without mutating the raw records.

## Services

- Shared PostgreSQL database
- Independent `seed` service
- Independent `hydrate` service
- Shared `.env` configuration
- Shared Docker Compose network

## Quick start

1. Copy `.env.example` to `.env`
2. Fill in `TARGET_URL`, `WARMUP_URL`, and `DB_PASSWORD`
3. Run one of:

```bash
docker compose up --build seed
docker compose up --build hydrate
docker compose up --build

# 1. Build both images (surface Dockerfile errors without starting anything)
docker compose build

# 2. Start just postgres first and confirm it comes up healthy
docker compose up postgres

# 3. In a second terminal, start seed alone and watch logs
docker compose up seed

# 4. Once seed writes some rows, start hydrate
docker compose up hydrate

docker compose exec postgres sh -c 'psql -U $POSTGRES_USER -d $POSTGRES_DB -c "SELECT status, COUNT(*) FROM businesses GROUP BY status ORDER BY count DESC;"'

cat data/progress.json | python3 -c "import json,sys; d=json.load(sys.stdin); print(f'done={len(d[\"done\"])} queue={len(d[\"queue\"])} total_records={d[\"total_records\"]}')"
```
