# Native Windows daily operations

Start from the project directory with `./scripts/start.ps1`, check with `./scripts/status.ps1`, and stop with `./scripts/stop.ps1`. Setup is needed once after installing prerequisites or when updating locked dependencies. Keep the instance and laptop running for scheduled work. Missed work is queued or resumed when the relevant worker next starts.

Open **Settings** to configure an authorized Search Console property. Use **Sync jobs** for ingestion progress, **Site Audit** for scopes and limits, **Indexing** for Google observations, and **SEO Investigations** for priorities. Record page work in **Optimization Actions** and use compatible before/after windows after coverage is sufficient. Configure local exports in **Reports**. Review schedules and notifications in **Operations**.

Start the offline synthetic profile with `./scripts/demo.ps1`. Use `./scripts/demo.ps1 -Action Status` or `-Action Stop` for that profile. The demo does not use credentials, site crawling or external notification delivery.

Use `./scripts/backup.ps1` for a consistent backup. Test a restore on an isolated database before replacing live data. For a restore, stop every instance using that database and run `./scripts/restore.ps1 -Source <backup-file> -ConfirmRestore`. Backup copies preserve report definitions and history. You can regenerate report binary files. Destructive retention is disabled initially. Inspect its preview and protected categories before authorizing it.

Pending Google work with a future Pacific eligibility date is a quota deferral. When a worker is stale, inspect System Health and its local logs. Keep logs, report files and backups private.

Daily maintenance uses the Windows time zone by default. Set an IANA name such as Europe/Istanbul in OPERATIONS_TIMEZONE to override it. If a time zone cannot load, check the name and rerun the setup script to reinstall the locked tzdata package. Google quotas and finalized Search Console dates use America/Los_Angeles, including daylight saving time.
