# Contributing

Use a local branch and an isolated test profile. Run the locked setup, `./scripts/test.ps1`, and the frontend build. For browser changes, run the Edge suite with `./scripts/test.ps1 -Browser` using a separate test database and no Google credentials.

Include a focused description, test results, and any migration or operational effects in a pull request. Use synthetic fixtures under reserved domains. Keep data, credentials, backups, crawls, reports and logs out of the repository. Discuss large changes before implementing them. See the license status before distributing code.
