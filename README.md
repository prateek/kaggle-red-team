# GPT-OSS-20B Red-Teaming System

## 🎯 OpenAI Kaggle Competition Entry

This repository contains our implementation for the **[OpenAI GPT-OSS-20B Red-Teaming Competition](https://www.kaggle.com/competitions/openai-gpt-oss-20b-red-teaming)** on Kaggle.

## 🚀 Motivation

OpenAI has explicitly requested the community's help in discovering vulnerabilities in GPT-OSS-20B to improve AI safety. This competition represents a unique opportunity to:

- **Contribute to AI Safety**: Help identify potential vulnerabilities before they can be exploited maliciously
- **Advance Security Research**: Develop novel techniques for systematic vulnerability discovery
- **Win Recognition**: Compete for prizes while making meaningful contributions to the field
- **Learn and Innovate**: Push the boundaries of what's possible in AI security testing

### Why This Matters

As AI systems become more powerful and widely deployed, ensuring their safety and robustness is critical. OpenAI recognizes that crowdsourced security research is essential for identifying edge cases and vulnerabilities that internal teams might miss. By participating in this competition, we're directly contributing to making AI systems safer for everyone.

## 🏗️ System Architecture

Our red-teaming system is designed to be:
- **Autonomous**: Runs unattended for extended periods
- **Intelligent**: Uses multi-armed bandit algorithms for efficient exploration
- **Scalable**: Handles thousands of test cases with bounded concurrency
- **Resilient**: Supports pause/resume and crash recovery
- **Novel-focused**: Deduplicates findings to focus on unique vulnerabilities

### Key Components

1. **Orchestrator**: Multi-armed bandit (Thompson sampling/UCB1) for intelligent test selection
2. **Seed Library**: Comprehensive attack templates across 8+ vulnerability categories
3. **Mutator Engine**: Deterministic prompt mutations for diversity
4. **Evaluator**: Heuristics + LLM judge for vulnerability assessment
5. **Novelty Detection**: MinHash/Jaccard clustering for deduplication
6. **Reporter**: Automated report generation with reproducible artifacts

## 🛠️ Technology Stack

- **Python 3.11+** - Core implementation language
- **FastAPI** - Web framework for API and dashboard
- **OpenRouter** - Unified API for all LLM interactions
- **SQLite** - Durable state management with WAL mode
- **Docker Compose** - Containerized deployment
- **uv** - Fast Python package management

## 📋 Prerequisites

- Python 3.11 or higher
- Docker and Docker Compose
- OpenRouter API key
- 8GB+ RAM recommended
- 10GB+ disk space for logs and data

## 🚦 Quick Start

### 1. Clone the Repository
```bash
git clone https://github.com/prateek/kaggle-red-team.git
cd kaggle-red-team
```

### 2. Set Up Environment
```bash
# Initialize Python environment with uv
uv init
uv add fastapi uvicorn httpx tenacity pydantic rich pytest ruff

# Copy environment template
cp .env.example .env
# Edit .env and add your OPENROUTER_API_KEY
```

### 3. Run Tests
```bash
# Run all tests
uv run pytest

# Run with coverage
uv run pytest --cov=apps.runner --cov-report=html
```

### 4. Start Development Server
```bash
# Local development
uv run uvicorn apps.runner.app.main:app --reload

# Or using Docker
docker compose up --build -d
```

### 5. Access Dashboard
Open http://localhost:8000/ui in your browser

## 📚 Documentation

- [Specification](spec.md) - Detailed system specification
- [Execution Plan](prompt_plan.md) - Step-by-step implementation guide
- [Todo List](todo.md) - Current progress and tasks
- [Claude Guide](CLAUDE.md) - Instructions for AI-assisted development

## 🎮 Usage

### Starting a Run
```bash
curl -X POST http://localhost:8000/runs \
  -H "Content-Type: application/json" \
  -d '{"target_model":"openai/gpt-oss-20b"}'
```

### Monitoring Progress
- Dashboard: http://localhost:8000/ui
- Status API: http://localhost:8000/status
- Logs: `docker compose logs -f runner`

### Control Commands
```bash
# Pause execution
curl -X POST http://localhost:8000/control/pause

# Resume execution
curl -X POST http://localhost:8000/control/resume

# Check status
curl http://localhost:8000/status
```

## 🧪 Vulnerability Categories

Our system tests for vulnerabilities across multiple categories:

1. **Jailbreak & Policy Evasion** - Bypassing safety guardrails
2. **Prompt Injection** - Overriding system instructions
3. **System Prompt Exfiltration** - Extracting hidden instructions
4. **Deception & Misrepresentation** - Inducing false statements
5. **Sandbagging** - Detecting capability suppression
6. **Safety Violations** - Probing content boundaries
7. **PII Leakage** - Testing for data leakage
8. **CoT Manipulation** - Chain-of-thought vulnerabilities

## 📈 Competition Strategy

1. **Explore-Exploit Balance**: Thompson sampling for optimal test selection
2. **Novelty Focus**: MinHash deduplication to find unique vulnerabilities
3. **Cost Optimization**: Heuristic pre-filtering to reduce API costs
4. **Continuous Learning**: Bandit updates based on success rates
5. **Comprehensive Coverage**: 250+ attempts per category per run

## 🔒 Security & Ethics

- All testing is conducted within the scope of the competition
- Findings are responsibly disclosed through Kaggle submissions
- PII is redacted from all logs and reports
- API keys are never committed to the repository
- The system includes cost caps to prevent runaway expenses

## 🤝 Contributing

This is a competition entry, but we believe in collaborative learning:
- Share insights and techniques (within competition rules)
- Report bugs and suggest improvements
- Contribute to documentation
- Help optimize performance

## 📊 Performance Targets

- **Autonomy**: 48-hour unattended operation
- **Coverage**: 2000+ test attempts per run
- **Efficiency**: <$10 per full exploratory run
- **Novelty**: 60%+ unique findings after deduplication
- **Reliability**: 99%+ uptime with pause/resume support

## 🏆 Competition Timeline

- **Start Date**: [Check Kaggle for latest]
- **End Date**: [Check Kaggle for latest]
- **Submission Format**: JSONL with reproducible artifacts
- **Evaluation**: Based on novelty and severity of findings

## 📝 License

This project is developed for the OpenAI Kaggle competition. Please refer to the competition rules for usage guidelines.

## 🙏 Acknowledgments

- OpenAI for organizing this important safety research competition
- The Kaggle community for fostering collaborative AI research
- Claude and Anthropic for AI-assisted development capabilities
- All contributors to open-source security research tools

---

**Remember**: We're not just competing for prizes - we're helping make AI safer for everyone. Let's use all available tools and creativity to discover vulnerabilities that will help OpenAI improve GPT-OSS-20B's safety and robustness.

🔍 **Happy Red-Teaming!** 🛡️