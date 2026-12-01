# Search Console setup

In Google Cloud, enable the Search Console API and create a service account. Grant that service account read access to a Search Console property you control. Download its JSON key and store it outside the project with Windows permissions limited to the account running the app. Keep the key out of Git, logs, backups shared with others and frontend environment variables. Stop the application before setting the key path. Configure it with:

```powershell
./scripts/setup-dev.ps1 -CredentialPath 'C:/Private/search-console-key.json'
./scripts/start.ps1
./scripts/status.ps1 -CheckGoogle
```

In **Settings**, add the exact property shown in Search Console, for example `sc-domain:example.com` or `https://example.com/`. These URLs illustrate the format only. Enable the desired daily and inspection schedules. Search Analytics and URL Inspection use distinct quotas. Jobs may defer to the next Pacific day. The offline demo does not require a Google account.
