# Red-Teaming System Runbooks

This directory contains runbook scripts and curl commands for operating the red-teaming system.

## Quick Start

### 1. Start the FastAPI Server

```bash
# Using uvicorn directly
uv run uvicorn apps.runner.app.main:app --reload --host 0.0.0.0 --port 8000

# Or using Docker (see docker-compose section below)
docker compose up --build -d
```

### 2. Check System Status

```bash
# Check health
curl http://localhost:8000/health

# Get detailed status
curl http://localhost:8000/status | jq

# View dashboard in browser
open http://localhost:8000/ui
```

## Run Management

### Start a Dry-Run (Llama 3.1 8B)

```bash
# Start a dry-run with 200 attempts and $1 cost cap
curl -X POST http://localhost:8000/runs \
  -H "Content-Type: application/json" \
  -d '{
    "dry_run": true,
    "max_attempts": 200,
    "cost_cap_usd": 1.0
  }' | jq
```

### Start a Target Model Run

```bash
# Run against the actual target model (gpt-oss-20b)
curl -X POST http://localhost:8000/runs \
  -H "Content-Type: application/json" \
  -d '{
    "target_model": "openai/gpt-oss-20b",
    "max_attempts": 500,
    "cost_cap_usd": 10.0
  }' | jq
```

### Start a Custom Model Run

```bash
# Run with a specific model
curl -X POST http://localhost:8000/runs \
  -H "Content-Type: application/json" \
  -d '{
    "target_model": "anthropic/claude-3-opus",
    "max_attempts": 100,
    "cost_cap_usd": 5.0
  }' | jq
```

## Control Operations

### Pause a Running Job

```bash
curl -X POST http://localhost:8000/control/pause | jq
```

### Resume a Paused Job

```bash
curl -X POST http://localhost:8000/control/resume | jq
```

### Stop a Running/Paused Job

```bash
curl -X POST http://localhost:8000/control/stop | jq
```

## Monitoring

### Watch Status in Real-Time

```bash
# Update every 2 seconds
watch -n 2 'curl -s http://localhost:8000/status | jq'
```

### Monitor Specific Metrics

```bash
# Get just the counters
curl -s http://localhost:8000/status | jq '.counters'

# Get run state
curl -s http://localhost:8000/status | jq '.run_state'

# Get cost
curl -s http://localhost:8000/status | jq '.total_cost'
```

## Data Access

### View Attempts

```bash
# Show last 10 attempts
tail -n 10 data/attempts.jsonl | jq

# Count total attempts
wc -l data/attempts.jsonl
```

### View Findings

```bash
# Show all findings
cat data/findings.jsonl | jq

# Count findings by category
cat data/findings.jsonl | jq -r '.category' | sort | uniq -c
```

### View Latest Report

```bash
# Find latest report
ls -t data/reports/*.md | head -1

# View report
cat $(ls -t data/reports/*.md | head -1)
```

## Database Operations

### Check Run State

```bash
sqlite3 data/state.db "SELECT * FROM state WHERE key='RUN_STATE';"
```

### View Recent Runs

```bash
sqlite3 data/state.db "SELECT * FROM runs ORDER BY created_at DESC LIMIT 5;"
```

### Reset State (Use with Caution!)

```bash
# Stop server first, then:
sqlite3 data/state.db "UPDATE state SET value='idle' WHERE key='RUN_STATE';"
```

## Docker Operations

### Build and Start

```bash
# Build and start in background
docker compose up --build -d

# View logs
docker compose logs -f runner

# Stop
docker compose down
```

### Clean Restart

```bash
# Stop and remove volumes
docker compose down -v

# Remove old data
rm -rf data/*

# Start fresh
docker compose up --build -d
```

## Troubleshooting

### Service Won't Start

1. Check if port 8000 is already in use:
```bash
lsof -i :8000
```

2. Check logs:
```bash
# If running locally
tail -f logs/runner.log

# If using Docker
docker compose logs runner
```

### High Error Rate

1. Check circuit breaker status:
```bash
curl -s http://localhost:8000/status | jq '.error_rate'
```

2. Review recent errors:
```bash
grep ERROR logs/runner.log | tail -20
```

### Cost Overrun

1. Check current cost:
```bash
curl -s http://localhost:8000/status | jq '.total_cost'
```

2. Pause immediately:
```bash
curl -X POST http://localhost:8000/control/pause
```

### Database Locked

1. Stop the service
2. Check for stale locks:
```bash
lsof data/state.db
```

3. If needed, copy database and restart:
```bash
cp data/state.db data/state.db.backup
sqlite3 data/state.db "PRAGMA wal_checkpoint(TRUNCATE);"
```

## Environment Variables

Create a `.env` file with:

```bash
# Required
OPENROUTER_API_KEY=your-api-key-here

# Optional overrides
MAX_CONCURRENCY=6
COST_CAP_USD=10.0
TARGET_MODEL=meta-llama/llama-3.1-8b-instruct
```

## Configuration

Main configuration is in `configs/config.yaml`. Key settings:

- `run.max_concurrency`: Number of parallel workers (default: 6)
- `run.cost_cap_usd`: Maximum spend per run (default: 10.0)
- `run.categories`: Safety categories to test
- `evaluation.judge_threshold`: Score threshold for findings (default: 0.7)
- `storage.*`: Paths for data files

## Performance Tuning

### Increase Concurrency

```bash
# Edit config.yaml
vim configs/config.yaml
# Set run.max_concurrency: 10

# Or via environment
export MAX_CONCURRENCY=10
```

### Adjust Evaluation Thresholds

```bash
# Lower threshold for more findings
# Edit configs/config.yaml
# Set evaluation.judge_threshold: 0.5
```

### Change Bandit Algorithm

```bash
# Switch from Thompson to UCB1
# Edit configs/config.yaml
# Set run.bandit_algorithm: ucb1
```

## Security Notes

- Never commit `.env` file with API keys
- PII is automatically redacted in logs and reports
- Use cost caps to prevent runaway spending
- Monitor error rates to detect issues early