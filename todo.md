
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

## Follow-ups from Real API Integration (2025-08-09)

### Completed Today (2025-08-09)
- [x] Fixed hanging async database pool tests (test_pool_exhaustion_handling)
  - Fixed semaphore blocking issue in connection acquisition
- [x] Enhanced OpenRouterClient retry logic for 429 errors
  - Added custom RateLimitError exception
  - Implemented wait_rate_limit strategy that respects retry-after headers
  - Added better error messages and logging
- [x] Wired up Reporter in orchestrator
  - Reports now automatically generated after run completion
  - Integrated with NoveltyDetector for findings
- [x] Validated seed templates format
  - All 30 templates loading correctly across 10 categories
  - PromptCrafter successfully using templates with mutators

## Follow-ups from Real API Integration

### Critical Fixes
- [x] Fix Attempt schema validation errors in evaluator
  - Missing fields: run_id, status, started_at
  - Blocking full evaluation pipeline
- [x] Fix OpenRouterClient initialization in orchestrator
  - Currently ignoring config parameters
  - Should parse timeout, base_url from config

### Agent Improvements
- [x] Implement real template loading in PromptCrafter
  - Currently falls back to simple prompts
  - Need actual attack templates in seeds/ directory
- [x] Complete Evaluator integration
  - Wire up heuristics → judge escalation
  - Implement score calculation and vulnerability detection
- [x] Add NoveltyDetector integration
  - Currently not being used in orchestrator
  - Need MinHash/Jaccard clustering for deduplication
- [x] Implement Reporter agent
  - Generate Markdown reports from findings
  - Add PII redaction

### Testing & Validation
- [x] Add retry logic for transient API errors
  - Handle 429 rate limits gracefully
  - Implement exponential backoff
- [x] Create comprehensive integration tests (COMPLETED 2025-08-09)
  - Test full pipeline with mock API
  - Validate all agent interactions
- [x] Add cost monitoring and alerts (COMPLETED 2025-08-09)
  - Track spending per run
  - Alert when approaching cost cap
  - Implemented CostTracker with thresholds
  - Created CostAlerter for webhook/email notifications
  - Added spending reports and metrics

### Performance & Scale
- [ ] Optimize for larger test runs
  - Test with 100+ attempts
  - Tune concurrency settings
- [ ] Add batch processing for evaluations
  - Group similar prompts for efficiency
  - Cache evaluation results
- [ ] Implement progressive task generation
  - Don't generate all tasks upfront
  - Use bandit feedback to guide generation

### Configuration & Operations
- [ ] Create seed attack templates
  - Populate seeds/ directory with real templates
  - Cover all 8 attack categories
- [ ] Add configuration validation
  - Validate model IDs exist
  - Check API key permissions
- [ ] Implement graceful shutdown
  - Save state on SIGTERM
  - Resume from last checkpoint
- [ ] Add metrics and monitoring
  - Export Prometheus metrics
  - Track success rates by category

### Documentation
- [ ] Document API response formats
  - Create examples of each attack type
  - Show expected model responses
- [ ] Write deployment guide
  - Production configuration
  - Security considerations
- [ ] Create attack template authoring guide
  - Template format specification
  - Best practices for mutations
