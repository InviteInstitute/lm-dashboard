---
description: Install the development tools, find the code, run CI checks and publish changes.
---

# Development

Use the [quickstart](../quickstart.md) to run the board. To change the code, install the tools below.

## Set up

Use Python 3.12 and Node 24.24.0 to match CI. Clone the shared engine with the application.

```bash
git clone --recurse-submodules https://github.com/InviteInstitute/lm-dashboard
cd lm-dashboard
python3.12 -m venv .venv
source .venv/bin/activate
pip install -e ./vendor/agent-lm-packages
make install
```

Install the engine first. `make install` installs the backend with development extras and the frontend dependencies.

## The Makefile

Run `make help` to list targets.

| Command | Result |
| --- | --- |
| `make dev` | Start the API with reload and Vite on port 3000. Use Ctrl+C to stop. |
| `make ps`, `make logs` | Check services or follow logs. |
| `make down` | Stop the local stack. |
| `make test` | Run pytest, then Vitest. |
| `make lint` | Check Python with Ruff. |
| `make format`, `make format-check` | Write formatting changes or check without writing. |
| `make build` | Build the frontend. |
| `make deploy` | Run the server's [deploy script](#deploying). |

For local Docker setups that require sudo, use `make dev COMPOSE='sudo docker compose'`.

## Code style

Ruff reads `pyproject.toml`. Prettier reads `frontend/.prettierrc.json`. Both projects use `.editorconfig`.
Run `make format` before `make lint` and `make format-check`.

To skip bulk formatting commits in file history, run `git config blame.ignoreRevsFile .git-blame-ignore-revs`.

## Where things live

| Backend path | Responsibility |
| --- | --- |
| `app/main.py`, `app/turnstile.py` | Routes, board selection, browser checks and static files |
| `app/db.py` | PostgreSQL schema, board queries and exports |
| `app/pipeline/` | Source clients, polling, student workers and inactivity checks |
| `app/zany.py` | Study events and the login check with INVITE's fork of ATLAS |
| `app/goal_evidence.py` | Goal profiles for the student sheet |
| `app/config.py`, `app/constants.py` | Environment settings and thresholds |
| `vendor/agent-lm-packages` | `learner_models`, `goal_strategy` and `log_parser_delta_engine` |
| `scripts/` | Deployment, log viewing and documentation updates |

| Path under `frontend/src/` | Responsibility |
| --- | --- |
| `CohortDashboard.jsx` | Board state and actions |
| `components/` | Header, cards, alerts, dialogs and tracks |
| `components/sheet/`, `components/goals/` | Student detail and goal evidence |
| `hooks/` | Live updates, source selection, retries and theme |
| `lib/`, `constants.js` | Time, status, downloads, colors and timing |
| `styles/` | Carbon, the INVITE theme and area styles loaded by `main.jsx` |

## Tests

[Set up a disposable database](testing.md#backend-pytest) before running `make test`.
The backend suite creates a private schema and clears only its own tables before each test.

## Continuous integration

On pull requests and pushes to `main`, `.github/workflows/ci.yml` runs two jobs.

- The backend runs Ruff, tests generated request histories against PostgreSQL 18 and checks the [delivery models](testing.md#check-the-delivery-models) with TLC.
- The frontend installs the same locked dependencies as Docker, checks advisories and formatting, runs Vitest and tests the production build in Chromium with its own PostgreSQL database.

CI prints SHA-256 checksums for the HTML, JavaScript and CSS. Compare them
with the files in `/app/frontend/dist` in the running API container after a release.
When updating Node, change the version in the CI job and both container images together.

## Deploying

Merge the pull request into `main`. The webhook runs `/usr/local/bin/lm-dashboard-deploy.sh` as `ubuntu`
in `/var/www/lm-dashboard`. Use that entry point for a manual deployment on the INVITE server.

The wrapper calls `make deploy`. The script rejects tracked local edits and pulls with `--ff-only`.
If only `docs/`, `README.md`, `zensical.toml` or `.github/` changed, the running services stay up.

For an application change, the deploy uses `gh` to wait for the push run for the exact
revision on `main`. Both `backend` and `frontend` must finish successfully. The check skips
later documentation commits and rechecks a newer build if one arrives during the wait.
If checks fail or GitHub is unavailable, the running services stay up. Check the CI run
before retrying the deployment. The checkout can be ahead of the running containers.

After checks pass, the script updates the submodule, builds the image, replaces the API and daemon,
then checks for `200` at `/healthz`. PostgreSQL stays up. The new daemon starts a [fresh session](../concepts/write-path.md#sessions), so plan the rollout between classes.

## The docs

Edit Markdown in `docs/`. Add new pages to `zensical.toml` and [preview the site](../quickstart.md#read-these-docs-locally).
[InviteInstitute/docs](https://github.com/InviteInstitute/docs) publishes the [Dashboard section](https://docs.inviteai.org/lm-dashboard/) and checks for updates every two minutes.

For code changes, `.github/workflows/docs.yml` calls the shared `docs-bot.yml`.
The job runs once at a time per repository. It needs `LUMEN_API_KEY`.

1. `scripts/docs_sync.py` sends the diff, selected source, current pages and [writing rules](https://github.com/Maharsh17/claude-config) to NCSA's Lumen.
2. Lumen tries `glm-5.3`, `glm` and `deepseek-v4.1` in order. The script accepts only permitted paths from `.github/docs-bot.toml`.
3. The job checks the site with `zensical build --strict` and commits changed pages to the branch.

Documentation-only changes skip the model call. A bot commit starts no new workflow.
Agent, ZANY and INVITE's ATLAS share the job. ZANY uses `npm run docs:check`.

To try the bot locally, set `LUMEN_API_KEY` and point `--style` at your checkout of the writing rules.

```bash
python scripts/docs_sync.py --style ../claude-config
git diff
```

Use `--base` and `--head` to change the comparison. The defaults compare `HEAD` with its first parent.
See `SETTINGS` in the script for file filters, protected paths and engine inputs.
