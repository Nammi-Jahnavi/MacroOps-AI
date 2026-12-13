# MacroOps AI Frontend

The frontend is a React 19.3.1 and TypeScript 6.0.3 single-page application built
with Vite 8.4.0. It presents operations, SLA, exception, delivery, AI assistant,
learning, safety, customer-practice, and wellbeing workspaces.

The frontend does not implement individual-user authentication.
Database-changing backend routes require a shared `WRITE_API_TOKEN`.

## Prerequisites

- Node.js 20.19+ or 22.12+
- npm
- Backend running at `http://localhost:8000`

The package lock is checked in at `frontend/package-lock.json`.

## Install dependencies

From `D:\MacroOps-AI\frontend`:

```powershell
npm ci
```

## Development startup

Start the backend first, then:

```powershell
cd D:\MacroOps-AI\frontend
npm run dev
```

Vite normally serves the UI at `http://localhost:5173`. API requests target
`http://localhost:8000`.

## Available scripts

| Command | Script behavior |
|---|---|
| `npm run dev` | Start Vite development server |
| `npm run test` | Run Vitest once |
| `npm run lint` | Run ESLint |
| `npm run build` | Run `tsc -b` and then Vite production build |
| `npm run preview` | Preview the generated production build |

## Frontend structure

- `src/App.tsx`: navigation and overview/RAG/SLA/exception pages
- `src/Operations.tsx`: operations-management overview
- `src/DeliveryManagement.tsx`: delivery-management overview
- `src/Copilot.tsx`: AI Operations Copilot priority view
- `src/FrontlineAssistant.tsx`: scoped Frontline Assistant
- `src/PartnerDevelopment.tsx`: Learning, Safety, Customer Practice, and Wellbeing
- `src/slaRisk.ts`: SLA-risk types and frontend helpers
- `src/voice/`: browser speech-recognition and speech-synthesis adapters
- `src/*.test.tsx` and `src/*.test.ts`: Vitest/Testing Library coverage

## Implemented modules

- Operations dashboard and operations overview
- Delivery management with rider summaries and pagination
- Rule-based SLA monitoring
- Experimental risk-prediction display
- Exception listing, creation, and status updates
- Learning Hub resource browsing
- Safety scenario choices
- Customer interaction drafts and self-checks
- Wellbeing resource browsing

### AI module distinctions

**MacroOps AI Assistant / RAG** sends questions to `/api/rag/ask`. The backend
uses fixed SQL/operational retrieval tools and Gemini synthesis. It is not a
vector-store or embedding-search implementation.

**AI Operations Copilot** loads dashboard, SLA, and exception APIs and builds
frontend priority lists. It is not a Gemini chat endpoint and has no backend
conversation route.

**Frontline AI Assistant** sends a question plus optional order/exception
references to `/api/frontline/ask`. It returns structured operational guidance
for the supplied context. It does not execute assignments or real-world actions.

## Browser-local data

Learning bookmarks, completion acknowledgements, safety choices/reflections,
customer drafts, template selections, and self-check state use browser
`localStorage`. They are not server records or verified training/compliance
records. Do not enter real customer details.

## Voice behavior

The Frontline Assistant uses browser Web Speech APIs for optional recognition
and synthesis. Availability and permissions depend on the browser and device.
No server-side transcription service is implemented.

## API write protection

Database-changing API calls require `WRITE_API_TOKEN` in the backend environment.
The Exceptions page accepts the bearer token for the current page session and
does not persist it in `localStorage`.

```text
Authorization: Bearer <WRITE_API_TOKEN>
```

Do not put a real token in source code, screenshots, or documentation.

## SLA prediction caveats

SLA status and experimental risk predictions are displayed separately.
The risk model is trained exclusively on synthetic data and is not calibrated
for production use. Missing or unusable evidence is displayed as unavailable,
not low risk.

## Testing

```powershell
npm run test
npm run lint
npm run build
```

Tests use Vitest, jsdom, and mocked API responses. They do not by themselves
verify a live PostgreSQL database, Gemini provider, database migration, or
end-to-end deployment.

Frontend build configuration is in `vite.config.ts`. The production build is
written to `dist/`.
