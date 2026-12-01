# WattWise — Home Energy & EV Arbitrage Multi-Agent System

**WattWise** is a synthetic, production-styled multi-agent system built with the **Google Agent Development Kit (ADK)** that helps homeowners optimize rooftop solar, home battery storage, EV charging, and smart thermostat schedules against utility Time-of-Use (TOU) rates and grid Flex Alerts.

> **Note:** All homes, telemetry streams, tariffs, and forecasts in this repository are strictly synthetic fixtures for demonstration and evaluation.

---

## Architecture Overview

```text
                    +------------------------------------------+
                    |         wattwise_coordinator             |
                    |          (gemini-2.5-flash)              |
                    |  Constitution + PolicyPlugin + OTEL      |
                    +------+--------------+--------------+-----+
                           |              |              |
           +---------------+      +-------+------+       +---------------+
           v                      v              v                       v
  telemetry_and_tariff     arbitrage_planner   device_control      Async Memory
    (gemini-2.5-flash)      (gemini-2.5-pro)  (gemini-2.5-flash)   Consolidation
   - Home Telemetry         - Arbitrage Sim   - EV Schedule        (SQLite + PII
   - TOU Tariffs            - USD & CO2 Math  - Battery Export*     Redaction)
   - Solar/Flex Forecast    - HITL Detection  - Thermostat*
                                               (* = HITL Gated)
```

## AgentOps Capabilities Implemented

| Pillar | Implementation in WattWise |
| :--- | :--- |
| **1. Tool & Interface Design** | Specific tool names (`fetch_home_energy_telemetry`, `execute_battery_grid_export`, etc.), full Google-style docstrings, strict Pydantic v2 input/output schemas ([schemas.py](wattwise/tools/schemas.py)), and guided `ToolErrorResponse` recovery instructions. |
| **2. Context & Memory** | Constitutional prompts ([constitutions.py](wattwise/prompts/constitutions.py)), ADK `EventsCompactionConfig` + token-budget sliding window ([store.py](wattwise/memory/store.py)), persistent `DatabaseSessionService` (SQLite/PostgreSQL), and non-blocking `asyncio.create_task` memory consolidation in `after_agent_callback`. |
| **3. Orchestration & Logic** | Coordinator + 3 specialist ADK agents ([agent.py](wattwise/agent.py)), strategic model routing (`gemini-2.5-flash` vs `gemini-2.5-pro`), `WattWisePolicyPlugin` guardrails & self-eval ([policy_plugin.py](wattwise/plugins/policy_plugin.py)), and explicit Human-in-the-Loop (HITL) `request_confirmation` gates on high-stakes exports and comfort overrides. |
| **4. Observability & Tracing** | Structured JSON logging ([logging.py](wattwise/observability/logging.py)), explicit **Intent vs. Outcome** audit events before/after every tool call, OpenTelemetry distributed spans ([tracing.py](wattwise/observability/tracing.py)), and active PII redaction (regex + optional Google Cloud DLP in [pii_redactor.py](wattwise/observability/pii_redactor.py)). |
| **5. Infrastructure & CI/CD** | Golden evaluation dataset ([golden_dataset.evalset.json](evals/golden_dataset.evalset.json)) + regression suite ([test_golden_suite.py](evals/test_golden_suite.py)), Terraform IaC ([terraform/](terraform/)), GitHub Actions CI ([ci.yml](.github/workflows/ci.yml)), and Google Cloud Secret Manager loader ([secrets.py](wattwise/config/secrets.py)). |

---

## Quickstart (Local Development)

### 1. Install dependencies
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### 2. Configure environment
```bash
cp .env.example .env
# Edit .env and set GOOGLE_API_KEY (never commit .env)
```

### 3. Run with ADK CLI
```bash
# Interactive web UI
adk web .

# Terminal chat
adk run wattwise

# Run ADK evaluation against golden dataset
adk eval wattwise evals/golden_dataset.evalset.json
```

### 4. Run Unit Tests & Regression Evals
```bash
pytest -v tests evals
ruff check wattwise tests evals
```

---

## Cloud Deployment (Terraform + Cloud Run)

Provision Artifact Registry, least-privilege Service Account, Secret Manager secret, and Cloud Run via Terraform (compatible with `agent-starter-pack` workflows):

```bash
# Build and push container image
gcloud builds submit --tag us-central1-docker.pkg.dev/<PROJECT_ID>/wattwise-agents/wattwise:latest

# Provision infrastructure
cd terraform
terraform init
terraform plan \
  -var="project_id=<PROJECT_ID>" \
  -var="container_image=us-central1-docker.pkg.dev/<PROJECT_ID>/wattwise-agents/wattwise:latest"
terraform apply
```

Store your Gemini API key securely in Secret Manager (never hardcoded):
```bash
printf '%s' "$GOOGLE_API_KEY" | gcloud secrets versions add wattwise-gemini-api-key --data-file=-
```
