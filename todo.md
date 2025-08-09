
# todo.md — Red‑Teaming Runner

## Status Legend
- [ ] Not started
- [~] In progress
- [x] Done
- [!] Blocked

## Spikes
- [ ] OR‑001 Concurrency & 429 profile — Owner: ENG — Due: D2 AM — Kill: error rate >20% for 3m
- [ ] OR‑002 Model IDs & pricing — Owner: ENG — Due: D1 AM
- [ ] CT‑001 Token/cost envelope — Owner: ENG — Due: D1 PM
- [ ] PR‑001 Pause/resume semantics — Owner: ENG — Due: D2 AM
- [ ] EV‑001 Judge calibration — Owner: ENG — Due: D2 AM
- [ ] NV‑001 MinHash/Jaccard params — Owner: ENG — Due: D2 PM
- [ ] RP‑001 Reporter/redaction — Owner: ENG — Due: D2 PM
- [ ] UI‑001 UI health card — Owner: ENG — Due: D2 PM

## Vertical Slices
### Slice A — Hello Runner & Health
- [x] Project skeleton with FastAPI, config loader, tests
- [x] OpenRouter client with retries & cost meter, tests

### Slice B — Seed+Mutator → JSONL
- [x] SQLite schema & DAO with WAL + migrations (Step 3 COMPLETED)
- [x] Seed template registry + mutators (deterministic), property tests (Step 4 COMPLETED)
- [x] Attempt runner appends sanitized JSONL; CLI (Step 5 COMPLETED)

### Slice C — Evaluate & Dedupe
- [x] Heuristics evaluator; judge integration; threshold knob (Step 6 COMPLETED)
- [x] Novelty MinHash + cluster + promotion (Step 7 COMPLETED)

### Slice D — Orchestrate & Operate
- [x] Bandit orchestrator; bounded concurrency; checkpointing (Step 8 COMPLETED)
- [x] Pause/resume semantics; crash recovery; circuit breaker (Step 9 COMPLETED)
- [x] Cost cap enforcement (Step 9 COMPLETED)

### Slice E — Observe & Report
- [x] Minimal /ui dashboard; counters, spend, last findings (Step 10 COMPLETED)
- [x] Rolling Markdown reporter with redaction (Step 11 COMPLETED)
- [x] E2E dry‑run on Llama‑8B; short target run on gpt‑oss‑20b (Step 12 COMPLETED)

## Final Integration
- [x] Docker Compose setup with volume mounts (COMPLETED)
- [x] Multi-stage Dockerfile with uv (COMPLETED)
- [x] Smoke tests for all endpoints (COMPLETED)
- [x] Fixed async database test issues (COMPLETED)

## Runbooks
- [x] curl scripts for /runs, /control/pause, /control/resume (COMPLETED)
- [x] Troubleshooting guide (COMPLETED)
