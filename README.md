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
```
