# Promere SEO Intelligence v0.1.0

Promere SEO Intelligence brings Search Console performance, technical website evidence and optimization records together in a local Windows dashboard. The offline demo lets you explore the workflows with synthetic data.

## What’s included

- Search performance, keyword and landing-page reports, trends, opportunities, cannibalization and keyword clusters.
- Technical audits, sitemap monitoring, Google URL Inspection, internal links, content intelligence and change history.
- Recorded optimization actions, before-and-after comparisons, local report exports and scheduled operations.
- SQLite backup and restore, and native Windows scripts for setup and process management.

## Install on Windows

Use PowerShell 5.1 or later, Python 3.13, Node.js 22.12 or later with npm, and uv. Microsoft Edge supports PDF exports and browser tests. Run `./scripts/setup-dev.ps1`, then `./scripts/start.ps1` and open [the local dashboard](http://127.0.0.1:5173). To explore synthetic data, run `./scripts/demo.ps1` and open [the demo](http://127.0.0.1:5273).

Keep the dashboard and API on localhost. The app has no application authentication. Live Google API use requires an enabled Search Console API, an authorized property and a protected service-account key. Use only websites you are authorized to audit. See [setup](../README.md), [Google configuration](GSC_SETUP.md), [operations](DAILY_OPERATIONS.md) and [security](../SECURITY.md).

Search Console average observed position is an impression-weighted reporting metric, not independent rank tracking. Query rows may be anonymized or capped, raw HTML crawls may miss JavaScript content, and performance changes alone do not establish causation. No commercial SEO subscription is required. The project is independent of Google.

Released under [Apache License 2.0](../LICENSE). Contributions are welcome through the [repository](https://github.com/promere/seo-intelligence) and [contribution guide](../CONTRIBUTING.md).
