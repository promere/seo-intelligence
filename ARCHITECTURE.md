# Architecture

The application is a local single-user Windows stack. Vite serves React and ECharts on loopback and proxies API calls to FastAPI on a second loopback port. The Windows supervisor starts independent processes for API, frontend, Search Console, analysis, and the crawler. Analysis runs local report, inspection and operations loops. Windows process locks and SQLite claims prevent competing workers. Background work commits checkpoints outside network requests.

SQLite uses WAL and per-connection foreign keys and busy timeouts. Alembic migrations are additive. Backups use SQLite's online API and are verified. Restore stages and checks a copy before replacing a stopped target. Complete crawl HTML is not retained. Crawl scope and limits, robots handling, DNS pinning, response caps and XML limits keep network retrieval bounded. The application has no application-level authentication.

Search Analytics and URL Inspection have independent accounting. Google reporting and quota dates use Pacific time. Maintenance follows the Windows time zone or the configured IANA override. Search observations and crawled evidence are separate. Browser activity operates on the local database.

The demo profile uses a separate database, ports and supervisor lock. It seeds example.com data offline using deterministic observations and disables external workers and external-action endpoints.
