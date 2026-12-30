# AutoPMO — delivery planning and risk API for cloud migrations

[![CI](https://github.com/NatwarUpadhyay/AutoPMO/actions/workflows/ci.yml/badge.svg)](https://github.com/NatwarUpadhyay/AutoPMO/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Go](https://img.shields.io/badge/Go-1.23-00ADD8?logo=go&logoColor=white)](cli/pmo)
[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)

AutoPMO is a small service that turns a cloud migration brief into a work
breakdown structure, a risk score, and a PMBOK-style risk register. The rules
are deterministic: no LLM key is needed, and the same input always gives the
same output.

It is an MVP. This README says exactly what runs today.

```bash
git clone https://github.com/NatwarUpadhyay/AutoPMO.git
cd AutoPMO
pip install -r requirements.txt
python -m uvicorn api.main:app --port 8000
```

Then open <http://127.0.0.1:8000/docs> for the interactive API docs.

## What works today

| Area | State |
| --- | --- |
| Project API (FastAPI) | Works: create, list, summary, get, patch, delete, plan and risk exports |
| WBS generator | Works: 4 phases, 11 tasks, effort scaled by timeline with team size recorded in the plan |
| Risk score | Works: weighted score from complexity, experience, schedule, budget, compliance |
| Risk register | Works: 5 risks with probability, impact, score, severity, mitigation |
| Storage | In-memory by default; Redis when `REDIS_URL` is set; falls back to memory if Redis is down |
| Go CLI (`pmo`) | Works: `create`, `list`, `plan`, `risk`, `predict`, `report`, `health` |
| Containers | `Dockerfile` and `docker-compose.yml` (API + Redis) |
| Deployment | OpenShift manifests (`deploy/openshift/`) and Bicep for Azure Container Apps (`infra/bicep/`) |
| Tests | `pytest` (25 API and engine tests); `go test` for the CLI |
| LangChain agents | Experimental prompts in `agents/` (need `requirements-ml.txt`), not wired to the API |

Not built yet: a web UI, Postgres persistence, authentication, real ML models.
Those are on the roadmap below.

## API in 60 seconds

Create a project and get its plan and risk:

```bash
curl -s -X POST http://127.0.0.1:8000/api/v1/projects \
  -H "Content-Type: application/json" \
  -d '{"name":"ERP move","target_env":"azure","timeline_weeks":10,"team_size":4,"complexity":"high","team_experience_years":2,"budget":60000}'
```

Endpoints:

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | Status, version, storage backend |
| POST | `/api/v1/projects` | Create a project with plan and risk |
| GET | `/api/v1/projects` | List projects |
| GET | `/api/v1/projects/summary` | Count projects by risk band and environment, total effort, average risk |
| GET | `/api/v1/projects/{id}` | Get one project |
| PATCH | `/api/v1/projects/{id}` | Update fields and recompute plan and risk |
| DELETE | `/api/v1/projects/{id}` | Delete a project |
| POST | `/api/v1/projects/{id}/plan` | Recompute the WBS |
| POST | `/api/v1/projects/{id}/risk` | Get risk assessment and register |
| GET | `/api/v1/projects/{id}/plan/export?format=markdown|csv` | Export the plan as Markdown or CSV |
| GET | `/api/v1/projects/{id}/risk/export` | Export the risk register as Markdown |
| POST | `/api/v1/agents/execute` | Run the `planning` or `risk` agent rule set |
| GET | `/api/v1/models/predict?model=risk_predictor` | Score risk without a project |

## How the risk score works

Each factor is mapped to a number from 0 (safe) to 1 (risky):

| Factor | Weight | Rule |
| --- | --- | --- |
| Complexity | 30% | low 0.2, medium 0.5, high 0.8 |
| Team experience | 25% | `1 - years / 10` |
| Schedule | 20% | `1 - weeks / 24` |
| Budget | 15% | `1 - budget / 100000`; no budget = 0.5 |
| Compliance | 10% | regulated 0.8, other 0.2 |

Score bands: below 0.30 low, below 0.50 medium, below 0.70 high, otherwise
critical. The exact code is in [`api/engine.py`](api/engine.py).

## Go CLI

```bash
cd cli/pmo
go build -o pmo .
./pmo create "Data platform move" --env azure --weeks 16 --team 6
./pmo list
./pmo report <project-id>          # Markdown report for a status update
./pmo predict --complexity high --experience 2 --weeks 8
```

`pmo` reads the API URL from `--api` or `AUTOPMO_API` (default
`http://127.0.0.1:8000`). Add `--json` for machine-readable output.

## Run with Docker Compose

```bash
docker compose up --build
```

This starts the API and Redis. Check `GET /health`; `storage` should say
`redis`.

## Deploy

**Azure Container Apps** (Container App + Azure Cache for Redis + Log Analytics):

```bash
az group create -n rg-autopmo -l westeurope
az deployment group create -g rg-autopmo -f infra/bicep/main.bicep \
  -p containerImage=ghcr.io/<you>/autopmo:latest
```

**OpenShift** (Deployment, Service, Route, Redis, NetworkPolicy, restricted
pod security):

```bash
oc apply -k deploy/openshift
```

The image must be pushed to a registry the cluster can pull from.

## Test

```bash
pip install -r requirements.txt
pytest -q
cd cli/pmo && go test ./...
```

## Repository map

```
api/            FastAPI app, deterministic engine, Redis-backed store
agents/         Experimental LangChain agents (optional)
cli/pmo/        Go command-line client
deploy/openshift/  OpenShift manifests (kustomize)
infra/bicep/    Azure Container Apps + Redis template
tests/          pytest suite
docs/           Design docs: architecture, API reference, PM guide, security
```

The docs in `docs/` describe the full target design (multi-agent
orchestration, OpenShift AI, SSO, Vault, ML models). Treat them as design
notes, not as a description of the current MVP.

## Architecture

```mermaid
flowchart LR
  CLI[pmo CLI / curl] --> API[FastAPI: api/main.py]
  API --> ENG[engine.py: WBS + risk rules]
  API --> STORE{store.py}
  STORE -->|REDIS_URL set| REDIS[(Redis)]
  STORE -->|no REDIS_URL or Redis down| MEM[In-memory]
  API -. optional .-> AG[agents/: LangChain prompts]
```

## Roadmap

- [x] Deterministic WBS and risk engine
- [x] Redis storage with memory fallback
- [x] Go CLI, Docker, CI, OpenShift and Bicep deploy files
- [ ] Postgres persistence and Alembic migrations
- [ ] Simple web dashboard
- [ ] Optional LLM summary of the plan and risks
- [ ] Auth (OIDC) and audit log
- [ ] Real trained risk model to compare with the rules

## License

Apache License 2.0. See [LICENSE](LICENSE). Security notes:
[docs/SECURITY.md](docs/SECURITY.md). Contributing:
[docs/CONTRIBUTING.md](docs/CONTRIBUTING.md).
