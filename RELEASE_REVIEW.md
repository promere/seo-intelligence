# v0.1.0 release review

Promere SEO Intelligence is a source-only Windows release under [Apache License 2.0](LICENSE). The copyright holder is recorded in [NOTICE](NOTICE). The two dashboard screenshots contain synthetic observations for example.com.

## Verification

- A clean Windows install in a path containing spaces created an empty SQLite database, applied all migrations through 017_operations, and passed Alembic schema drift checks. The local frontend, API, workers and duplicate-start protection were exercised. An online backup restored successfully in WAL mode and passed SQLite integrity checks.
- The Windows timezone fix set Istanbul explicitly in the scheduling tests. The tests had inherited the runner’s UTC timezone even though tzdata was installed. The application now shares the IANA Pacific zone across Google quota and reporting paths, with regression coverage for both daylight saving transitions.
- Local verification passed 105 backend tests, 2 frontend unit tests, 7 Edge browser tests, the production build and Gitleaks. [The timezone-fix GitHub Actions run](https://github.com/promere/seo-intelligence/actions/runs/46625041263) passed migrations, tests, browser checks, dependency audits and secret scanning.
- The source tree excludes credentials, environmental secrets, private datasets, databases and sidecars, reports, backups, logs, installed dependencies and generated bundles. The app binds to loopback and defaults to disabled external notifications and destructive retention.
- [Third-party notices](THIRD_PARTY_NOTICES.md) cover the source-only model and redistribution obligations. The demonstration and release tests use synthetic observations and mocked Google requests. Live API access depends on the operator’s property permissions and quotas.

## Pending dependency updates

Dependabot PRs #1–#3 propose major GitHub Actions updates. PRs #4–#8 propose SQLAlchemy, pytest, HTTPX, pydantic-settings and Alembic upgrades. The reviewed version-update PRs are deferred. The current pinned versions passed the release checks and the application dependency audits did not flag an advisory requiring any of these updates. No dependency PR was merged.

## Publication checklist

- [x] Select Apache License 2.0 and record the verified copyright holder.
- [x] Prepare [release notes](docs/RELEASE_NOTES_v0.1.0.md) and public documentation.
- [ ] Resolve historical personal commit metadata before changing repository visibility.
- [ ] Obtain explicit publication approval before creating a tag, changing visibility or publishing release notes on GitHub.
