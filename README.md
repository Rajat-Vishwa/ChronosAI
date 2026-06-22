# Chronos AI

Chronos AI is an evidence-backed professional memory system for software engineers. It connects to GitHub, lets a user select repositories, analyzes code history and project structure, then reconstructs achievements, timelines, skills, interview stories, and resume material with citations back to commits, files, PRs, or repository evidence.

The MVP is intentionally usable without live credentials: if GitHub OAuth or LLM keys are missing, it falls back to demo repositories and deterministic local summaries so the UI and analysis flow still work.

## Stack

- `apps/web`: Next.js, TypeScript, Tailwind, shadcn-style components, TanStack Query, React Flow, Framer Motion, lucide-react
- `apps/api`: FastAPI, SQLAlchemy, GitPython, PyGithub, OpenAI provider abstraction
- `infra`: Docker Compose for Postgres with pgvector-ready image and Redis

## Quick Start

```powershell
npm install
uv sync --extra dev --cache-dir .uv-cache
uv run chronos-dev
```

Or run the API and web app manually in separate terminals:

```powershell
uv run chronos-api
uv run chronos-web
```

Open `http://localhost:3000`.

## Optional Services

```powershell
docker compose -f infra/docker-compose.yml up -d
```

Then set:

```powershell
$env:CHRONOS_DATABASE_URL="postgresql+psycopg://chronos:chronos@localhost:5432/chronos"
$env:CHRONOS_REDIS_URL="redis://localhost:6379/0"
```

## GitHub Personal Access Token

For local analysis, a GitHub Personal Access Token is the simplest path. Paste it into the dashboard's `GitHub PAT` panel, or set it in your ignored local `.env` file:

```powershell
GITHUB_TOKEN=github_pat_your_token
```

Recommended fine-grained token access:

- Repository access: select only the repositories you want Chronos to scan.
- Repository permissions: `Contents: Read-only` and `Metadata: Read-only`.

Chronos stores the token only in the local ignored SQLite database so it can list and clone selected private repositories during analysis.

You can add more than one GitHub account by pasting another PAT. Chronos attaches each account to the same local user, syncs repositories from all connected accounts, and combines analyzed evidence into one career profile. Newly discovered repositories are marked `new`, changed repositories are marked `stale`, and the repository selector lets you include them in the next analysis run.

## Optional GitHub OAuth

Create a GitHub OAuth app with callback:

```text
http://localhost:8000/auth/github/callback
```

Set `GITHUB_CLIENT_ID` and `GITHUB_CLIENT_SECRET`. Public repositories use `public_repo`; private repositories are requested only when the user starts the login flow with private access enabled. OAuth is optional and not required for local PAT-based analysis.

## AI Agent Analysis

Chronos runs prompt-driven repository agents during analysis. The deterministic scanner first extracts git, diff, file-evolution, code-structure, dependency, package-script, test-config, CI/CD, Docker/compose, snippet, PR, and issue evidence. Then specialized agents read that evidence and return structured JSON that is merged back into projects, skills, timelines, outputs, and evidence traces.

Stored evidence also gets a local memory index (`memory_terms` plus a compact deterministic vector) so career chat and output generation can retrieve relevant evidence semantically even when the user's question uses different wording than the original commit or file evidence. This is dependency-free for local runs and can later be swapped for pgvector/OpenAI embeddings without changing the evidence rule.

Prompt files live in:

```text
apps/api/chronos/analysis/prompts/
```

Agent orchestration lives in:

```text
apps/api/chronos/analysis/agent_runner.py
apps/api/chronos/analysis/context.py
apps/api/chronos/analysis/github_metadata.py
```

Configured agents:

- Repository Agent
- Contribution Agent
- Feature Reconstruction Agent
- Architecture Agent
- DevOps Agent
- Testing Agent
- Timeline Agent
- Skill Extraction Agent
- Output Writer Agent
- Career Synthesis Agent
- Career Chat Agent
- Career Output Agent

Set `CHRONOS_GITHUB_METADATA_MAX_ITEMS` to control how many recent PRs and issues Chronos fetches from GitHub per selected repository. PR and issue bodies are stored only as evidence snippets, with source URLs pointing back to GitHub.

Chronos uses Azure OpenAI by default when these values are present in your ignored local `.env` file. The heavy model is used for deep repository, contribution, architecture, feature, and output-writing work:

```powershell
CHRONOS_LLM_PROVIDER=azure_openai
AZURE_OPENAI_API_KEY=your-azure-openai-key
AZURE_OPENAI_ENDPOINT=https://your-resource-name.cognitiveservices.azure.com/
AZURE_OPENAI_API_VERSION=2025-04-01-preview
AZURE_OPENAI_DEPLOYMENT=gpt-5.5
AZURE_OPENAI_MODEL=gpt-5.5
```

Use the Azure resource root URL for `AZURE_OPENAI_ENDPOINT`, not the full `/openai/responses?...` URL. `AZURE_OPENAI_DEPLOYMENT` is the Azure deployment name passed to the SDK as the model value.

Optionally configure an explicit light model for faster subagents such as DevOps, Testing, Timeline, and Skill Extraction:

```powershell
AZURE_OPENAI_LIGHT_API_KEY=your-light-model-key
AZURE_OPENAI_LIGHT_ENDPOINT=https://your-light-resource.openai.azure.com/
AZURE_OPENAI_LIGHT_API_VERSION=2025-01-01-preview
AZURE_OPENAI_LIGHT_DEPLOYMENT=gpt-4o
```

If the light model is absent, all agents use the heavy Azure deployment. If no Azure keys are present, Chronos uses deterministic mock agent outputs so local development still works.

If your Azure deployment is pinned to another preview version, set `AZURE_OPENAI_API_VERSION` to the version shown in Azure AI Foundry or the Azure OpenAI resource sample code.

## Privacy Model

Selected repositories are cloned into isolated folders under `CHRONOS_ANALYSIS_ROOT`, evidence is extracted, and raw clones are deleted after analysis unless `CHRONOS_KEEP_CLONES=true`.

Analysis jobs store per-repository progress in the local database. If the API or machine stops mid-run, starting Chronos again resumes queued/running jobs and skips repositories whose current fingerprint was already analyzed.

## Tests

```powershell
uv run pytest
npm run build
npm run test:e2e
```

The backend tests include a fixture repo with deliberately vague commit messages to verify Chronos infers experience from files, manifests, tests, and infrastructure evidence.

If `uv` rejects an MSYS Python interpreter on Windows, point it at a standard CPython executable:

```powershell
uv sync --python C:\Path\To\python.exe --extra dev --cache-dir .uv-cache
```
