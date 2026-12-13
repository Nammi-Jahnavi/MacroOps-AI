# MacroOps AI

MacroOps AI is a fulfillment and last-mile operations intelligence MVP built with
React and FastAPI. It combines operational dashboards, SLA monitoring,
delivery and exception workflows, grounded AI assistants, partner learning,
safety practice, customer communication practice, and wellbeing resources.

All configured database access is intended for a local PostgreSQL database.
Synthetic CSV exports and the experimental SLA-risk model must not be presented
as live production data or validated production forecasts.

## Technology

| Area | Technology |
|---|---|
| Backend | FastAPI 0.165.2, Uvicorn 0.55.0 |
| Backend language | Python 3.11+; the current virtual environment uses Python 3.14.0 |
| Data validation | Pydantic 2.14.4, Pydantic Settings 2.16.4 |
| Database | PostgreSQL |
| ORM | SQLAlchemy 2.1.10 |
| PostgreSQL driver | psycopg 3.3.9 |
| Migration system | Alembic 1.20.1 |
| Frontend | React 19.3.1, React DOM 19.3.1 |
| Frontend language/build | TypeScript 6.0.3, Vite 8.4.0 |
| Testing | Vitest 5.1.2, Testing Library, jsdom |
| AI SDK | google-genai 3.7.0 |
| Configured Gemini model | `gemini-3.5-flash-lite` |
| Experimental ML | scikit-learn 1.10.0, joblib |

The Gemini model name is source configuration, not a claim of provider
availability. Live provider availability has not been established unless an
actual provider call has been successfully tested.

## Prerequisites

- Python 3.11 or later
- Node.js 20.19+ or 22.12+
- npm
- PostgreSQL
- A PostgreSQL database named `macroops_backend`
- A Gemini API key for AI features

Python 3.11+ is the minimum for `google-genai==3.7.0`.

## Local setup

All commands below are for Windows PowerShell.

### 1. Create and activate the backend virtual environment

From the project root:

```powershell
cd D:\MacroOps-AI
py -m venv backend\.venv

Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
cd backend
.\.venv\Scripts\Activate.ps1
```

### 2. Install backend dependencies

From `D:\MacroOps-AI\backend`:

```powershell
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

`google-genai==3.7.0` matches the SDK API used by the implementation:
`from google import genai`, `google.genai.types`, and the legacy
`client.models.generate_content()` call.

### 3. Configure environment variables

Create `backend/.env`:

```powershell
Copy-Item .env.example .env
```

| Variable | Requirement | Purpose |
|---|---|---|
| `DATABASE_URL` | Required | SQLAlchemy PostgreSQL URL; must target `macroops_backend` |
| `GEMINI_API_KEY` | Required | Gemini API credential used by AI features |
| `WRITE_API_TOKEN` | Optional | Shared write-protection bearer token; at least 32 characters, no surrounding whitespace |

Safe placeholders:

```dotenv
DATABASE_URL=postgresql+psycopg://USER:PASSWORD@localhost:5432/macroops_backend
GEMINI_API_KEY=replace_with_your_gemini_api_key
WRITE_API_TOKEN=
```

Never commit `.env` or expose real credentials.

### 4. Start the backend

From `D:\MacroOps-AI\backend`:

```powershell
python -m uvicorn app.main:app --reload
```

The backend normally runs at `http://localhost:8000`. API documentation is at
`http://localhost:8000/docs`.

Database migrations can be applied intentionally:

```powershell
python -m alembic upgrade head
```

Do not run migrations or data-import/seed scripts unless database changes are
explicitly intended.

### 5. Install and start the frontend

In a second terminal:

```powershell
cd D:\MacroOps-AI\frontend
npm ci
npm run dev
```

Vite normally serves the UI at `http://localhost:5173`. The frontend calls
`http://localhost:8000`.

## Module and implementation summary

| Module | Implementation status | Data and behavior |
|---|---|---|
| Operations Dashboard | Implemented read-only overview | PostgreSQL counts and rule-based SLA calculations |
| Operations Management | Implemented read-only monitoring | PostgreSQL orders, warehouses, tasks, inventory |
| Delivery Management | Implemented read-only monitoring | PostgreSQL partners and deliveries with pagination |
| Order SLA Monitoring | Implemented rule-based monitoring | Validated promise, delivery, and timestamp evidence |
| SLA Risk Prediction | Experimental | Bundled synthetic logistic-regression model |
| Exception Management | Implemented with protected writes | PostgreSQL exception records and shared write token |
| MacroOps AI Assistant / RAG | Implemented read-only AI flow | Fixed SQL retrieval tools plus Gemini synthesis |
| AI Operations Copilot | Implemented frontend priority view | Dashboard/SLA/exception API data; no chat or Gemini call |
| Frontline AI Assistant | Implemented scoped assistant | Order/exception database context plus Gemini |
| Learning Hub | Implemented resource browsing | PostgreSQL resources; browser-local bookmarks/completion |
| Safety Scenarios | Implemented resource/practice UI | PostgreSQL scenarios; browser-local choices/reflections |
| Customer Interaction Practice | Implemented practice UI | PostgreSQL scenarios; browser-local drafts/checks |
| Partner Wellbeing / Development | Partially implemented | Database resources; no complete frontend check-in UI |

### MacroOps AI Assistant versus Copilot versus Frontline

- **MacroOps AI Assistant / RAG** uses an intent/tool orchestrator, fixed
  read-only SQL retrieval tools, evidence facts, and Gemini synthesis.
- **AI Operations Copilot** is a frontend-generated priority view over
  dashboard, SLA, and exception APIs. It has no conversational chat or Gemini call.
- **Frontline AI Assistant** retrieves one scoped order/exception context,
  formats facts and missing information, and uses Gemini for structured guidance.
  It does not execute assignments or real-world actions.

## API reference

`Write token` means `Authorization: Bearer <WRITE_API_TOKEN>`.

| Method | Endpoint | Purpose | Authentication |
|---|---|---|---|
| GET | `/` | Basic backend status | None |
| GET | `/health` | Health check | None |
| GET | `/api/info` | Project metadata | None |
| GET | `/api/dashboard/overview` | Operational dashboard summary | None |
| GET | `/api/operations/overview` | Warehouse and fulfillment overview | None |
| GET | `/api/delivery-management/overview` | Partner and paginated delivery overview | None |
| GET | `/api/sla/orders` | Rule-based SLA classifications | None |
| GET | `/api/sla/risk-predictions` | Experimental synthetic risk predictions | None |
| POST | `/api/exceptions/` | Create exception | Write token |
| GET | `/api/exceptions/` | List exceptions | None |
| PATCH | `/api/exceptions/{exception_id}/status` | Update exception status | Write token |
| POST | `/api/rag/ask` | Ask the RAG operations assistant | None |
| POST | `/api/frontline/ask` | Ask the scoped Frontline Assistant | None |
| POST | `/api/learning-resources/` | Create learning resource | Write token |
| GET | `/api/learning-resources/` | List learning resources | None |
| GET | `/api/learning-resources/{resource_id}` | Retrieve learning resource | None |
| PATCH | `/api/learning-resources/{resource_id}` | Update learning resource | Write token |
| DELETE | `/api/learning-resources/{resource_id}` | Deactivate learning resource | Write token |
| POST | `/api/learning-progress/` | Start partner learning progress | Write token |
| GET | `/api/learning-progress/{partner_id}` | Retrieve partner learning progress | None |
| PATCH | `/api/learning-progress/{progress_id}` | Update learning progress | Write token |
| GET | `/api/learning-recommendations/{partner_id}` | Retrieve recommendations | None |
| POST | `/api/partner-learning-profiles/` | Create partner learning profile | Write token |
| GET | `/api/partner-learning-profiles/{partner_id}` | Retrieve partner learning profile | None |
| PATCH | `/api/partner-learning-profiles/{partner_id}` | Update partner learning profile | Write token |
| GET | `/api/safety-scenarios/` | List safety scenarios | None |
| GET | `/api/safety-scenarios/{scenario_id}` | Retrieve safety scenario | None |
| POST | `/api/safety-scenarios/{scenario_id}/attempts` | Submit safety response and Gemini feedback | Write token |
| GET | `/api/customer-interactions/` | List customer-practice scenarios | None |
| GET | `/api/customer-interactions/{scenario_id}` | Retrieve customer-practice scenario | None |
| POST | `/api/customer-interactions/{scenario_id}/attempts` | Submit customer response and Gemini feedback | Write token |
| GET | `/api/customer-interactions/partner/{partner_id}/attempts` | Retrieve partner attempts | None |
| GET | `/api/wellbeing/resources/` | List wellbeing resources | None |
| GET | `/api/wellbeing/resources/{resource_id}` | Retrieve wellbeing resource | None |

The write token is a shared local-operator gate, not individual authentication
or partner authorization. CORS does not replace authentication.

## SLA and experimental risk

`/api/sla/orders` uses validated timestamps and statuses for rule-based SLA
classification. `/api/sla/risk-predictions` loads `synthetic_sla_risk_v1`,
trained only on synthetic data.

The model predicts at pack completion using order age, promised lead time, item
count, total units, pick/pack durations, completion hour, and completion weekday.
It requires valid completed PICK/PACK tasks and order-item evidence. Missing
evidence is reported unavailable rather than low risk.

The fixed threshold is 0.5. Probabilities are not calibrated production
estimates and the model has not been validated on live operational outcomes.

## Browser-local data

Learning bookmarks, completion acknowledgements, safety choices/reflections,
customer drafts, template selections, and self-checks use browser
`localStorage`. They are not server records or verified training/compliance
records. Customer drafts must not contain real customer details.

## Screenshots

### Operations

![Operations Dashboard](<screenshots/Operations Dashboard 1.png>)
![Operations Management](<screenshots/Operations Management 1.png>)
![Delivery Management](<screenshots/delivery management 1.png>)
![Order SLA Monitoring](<screenshots/Order SLA Monitoring.png>)

### Exceptions and AI

![Exception Management](<screenshots/Exception Management 1 (1).png>)
![MacroOps AI Assistant](<screenshots/MacroOps AI Assistant english 1.png>)
![AI Operations Copilot](<screenshots/AI Operations Copilot 1.png>)
![Frontline AI Assistant](<screenshots/fronline assistant english.png>)

### Learning and wellbeing

![Learning Hub](<screenshots/Learning Hub.png>)
![Safety Scenarios](<screenshots/Safety Scenarios.png>)
![Customer Interaction Practice](<screenshots/Customer Interaction Practice.png>)
![Partner Wellbeing](<screenshots/well being.png>)

Additional screenshots document dashboard details, all three RAG languages,
Frontline Assistant in Hindi/Telugu, Copilot detail views, delivery management,
exception workflows, and operations management.

## Validation

### Backend unittest discovery

From `D:\MacroOps-AI\backend`:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test*.py"
```

### Frontend tests

From `D:\MacroOps-AI\frontend`:

```powershell
npm run test
npm run lint
npm run build
```

Frontend tests mock API responses and do not verify a live PostgreSQL database,
Gemini provider, database migration, or end-to-end deployment.

## Utilities

`backend/check_models.py` loads SQLAlchemy models and prints the registered
database tables. It does not inspect or call Gemini models.
