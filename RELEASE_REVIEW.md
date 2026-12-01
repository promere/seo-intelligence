# Release review

Candidate version **v0.1.0-rc1**. Recommended first public release **v0.1.0**, after license selection and publication approval. The application reports version 0.1.0.

Suggested repository description

> Local-first Windows SEO intelligence for Google Search Console, technical audits, indexing, content and reporting.

Suggested GitHub topics

seo, google-search-console, site-audit, sqlite, fastapi, react, windows, local-first, search-analytics

## Source layout

- backend contains the FastAPI application, with SQLite migrations, locked Python dependencies and tests.
- frontend contains the React and TypeScript application, locked npm dependencies and browser tests.
- scripts contains native PowerShell entry points and the Windows supervisor.
- docs contains setup and operations guides and two independently captured screenshots with synthetic data.
- .github contains issue and pull request templates, CI and dependency update configuration.
- Top-level documentation covers setup, architecture, contributions, security and license status.

## Exclusions and security review

The release source excludes existing Git history, credentials and keys, secret environment files, working SQLite databases and sidecars, backups, Search Console observations, real-site audit records, reports, operational logs, installed dependencies, generated bundles and machine-specific configuration. The demonstration dataset is generated at first run with the reserved example.com domain and has separate storage, ports and a supervisor lock.

The release review inspected loopback bindings, credential paths and browser process environment, write-origin and custom-header checks, crawler scope, pacing, DNS pinning and redirect validation, XML limits and DTD rejection, path-aware file handling, escaped HTML output, spreadsheet formula protection, SQLite verified backup and staged restoration, and opt-in destructive retention. Optional webhook delivery uses pinned public HTTPS. External notifications and destructive retention default to disabled. Localhost is the application access boundary.

Python dependency review prompted updates to FastAPI, Starlette, pytest and pytest-asyncio in the release candidate. The final dependency audit reported zero known vulnerabilities for both the checked Python dependencies and npm lockfile. The third-party license inventory is in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). No conflict was identified for a source-only package that fetches dependencies during setup. Final compatibility depends on the owner-selected project license and any planned binary distribution.

## Verification and limitations

Local release checks use empty or synthetic databases, mocked Google calls, Windows and Edge. They cover startup, SQLite WAL and migrations, worker operation, the backup and restore workflow, backend and frontend tests, browser regressions, the frontend production build and demo navigation. Synthetic charts and recorded data illustrate the analysis workflow. The demo disables Google sync and inspection, outbound crawling, external delivery and destructive operations.

The candidate uses no private credentials or website access for release verification. Live Google property permissions and quotas depend on each installation. The prepared GitHub Actions workflows still need to run on GitHub after publication is authorized. See the README for analytical limits.

## Before publication

- [ ] Select a project license and replace the pending LICENSE notice.
- [ ] Confirm attribution and distribution obligations for the selected license.
- [ ] Review the local source archive, synthetic screenshots and security policy.
- [ ] Approve repository creation, the initial push and visibility explicitly.
- [ ] Run hosted CI, review its dependency and secret scans, and enable private vulnerability reporting if available.
- [ ] Publish the v0.1.0 tag and release notes once checks pass.

### Local results

- Clean installation from the staged source succeeded in a separate Windows directory containing spaces. Setup created an empty SQLite database without a Google key. Both health checks and the Vite proxy responded, and a second start detected the running supervisor.
- All migrations applied through 017_operations. Alembic reported no schema drift. A backup taken with the application running restored to a stopped instance and passed SQLite integrity checks in WAL mode.
- 94 backend tests, 2 frontend unit tests and 7 Edge browser tests passed. The frontend production build passed.
- The offline demo rendered real application charts and screens using generated records. Its local worker completed trend, cannibalization, content and reporting jobs. Outbound operation requests were blocked. The screenshots were visually checked.
- Gitleaks 8.30.1 found no leaks. Manual checks also reviewed fixture domains, package registry hosts, known private identifiers, environment defaults, screenshot content and excluded paths.
