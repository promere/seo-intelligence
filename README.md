# Promere SEO Intelligence

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)

Promere SEO Intelligence is a local, single-user Windows application for reviewing website search performance and technical SEO. It brings Search Console metrics, independent site crawling and dated crawl evidence into a single investigation workflow.

| Area | Included |
| --- | --- |
| Search intelligence | Search Console charts, keyword and landing-page reports, trends, opportunities, cannibalization and topic clusters |
| Website intelligence | Bounded technical crawl, sitemap monitoring, internal links, Google URL Inspection, and page-change history |
| Content and optimization | Local content similarity and query alignment, editable briefs, investigation reviews and before-and-after evaluation |
| Reporting and operations | Portfolio summaries, local report exports, scheduled tasks, in-app alerts, backup and recovery |

## Quick start on Windows

Install PowerShell 5.1 or later, [Python 3.13](https://www.python.org/downloads/windows/), [Node.js](https://nodejs.org/en/download) 22.12 or later with npm, and [uv](https://docs.astral.sh/uv/getting-started/installation/). Microsoft Edge is used for PDF export and native browser verification. No commercial API subscription is required.

From an extracted or cloned project folder:

```powershell
./scripts/setup-dev.ps1
./scripts/start.ps1
```

Open [the dashboard](http://127.0.0.1:5173). New installations start with an empty SQLite database and no configured credentials. The single start script supervises separate web, API, synchronization, analysis and crawler processes. Use `./scripts/status.ps1` to inspect them and `./scripts/stop.ps1` to shut them down. If a port is in use, set `API_PORT` and `FRONTEND_PORT` in the local `.env`.

## Offline demonstration

Run `./scripts/demo.ps1` after setup and open [the synthetic dashboard](http://127.0.0.1:5273). Select **Example Workshop · SYNTHETIC DEMO**. It contains generated performance, competition between fictional pages, topics, crawl evidence, indexing examples, optimization actions and reports. The demo uses its own SQLite database and does not start the Google synchronization or crawler workers. Use `./scripts/demo.ps1 -Action Stop` to close it.

![Synthetic search performance dashboard](docs/screenshots/demo-overview.png)

![Synthetic indexing evidence](docs/screenshots/demo-indexing.png)

## Google Search Console

Use a Google service account with read access to a property you manage. Keep its JSON key outside the project. Configure the absolute path using the setup script, then start the app and add the exact Search Console property in **Settings**. Live API use requires enabling the Google Search Console API and granting the service account access to the property. The project is independent of Google. See the [Search Console setup guide](docs/GSC_SETUP.md).

## Architecture and security

FastAPI and Vite bind to loopback, and each local worker uses a persistent SQLite queue. SQLite runs in WAL mode. The crawler validates public DNS answers and redirect destinations, pins connections, respects robots.txt by default, and bounds request and response sizes. State-changing browser requests require loopback origin checks and a custom header. [Architecture](ARCHITECTURE.md)

**The application has no application-level authentication. Keep it on localhost.** Do not expose it through a public listener, reverse proxy, port forward, tunnel, or shared network. Search data is stored locally in `data/seo_intelligence.db` by default. Protect the SQLite database, exports, credential files, and backups as private data. Delivery to external notification services and destructive retention default to disabled. [Security policy](SECURITY.md)

## Analytical limitations

Search Console average observed position is Google's impression-weighted reporting metric. It is not independent rank tracking. Query exports can omit anonymized or capped observations. URL Inspection is Google's recorded index evidence. Crawls observe raw HTML and may miss content rendered by JavaScript. Site Audit, content similarity and optimization comparisons describe observed evidence and heuristics. Before-and-after results do not establish causation. Feature coverage excludes competitor rankings, market search volumes and backlink data.

## Operations and troubleshooting

See [daily operations](docs/DAILY_OPERATIONS.md) for jobs, backup and restore. For a startup failure, check for occupied loopback ports, confirm dependencies were installed by setup, and run the status script. Review logs locally and remove identifiers and credentials before sharing an excerpt. Google quota deferrals are expected and the worker resumes from saved checkpoints.

## Project and contributions

The roadmap prioritizes operational feedback, safer installs, reproducibility, and narrowly scoped improvements. There is no commitment to a hosted service or further feature phases. Read [CONTRIBUTING.md](CONTRIBUTING.md) and the [code of conduct](CODE_OF_CONDUCT.md). Distributed under [Apache License 2.0](LICENSE). See the [copyright notice](NOTICE), [third-party notices](THIRD_PARTY_NOTICES.md) and [v0.1.0 release notes](docs/RELEASE_NOTES_v0.1.0.md).

Developed by [Promere Consulting](https://www.promereconsulting.com). [Public contact](mailto:opensource@promereconsulting.com) · [Source repository](https://github.com/promere/seo-intelligence)
