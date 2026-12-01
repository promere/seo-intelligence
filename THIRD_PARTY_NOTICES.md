# Third-party notices

Dependencies are fetched from their registries during setup. The source archive excludes the virtual environment, npm dependency tree and compiled bundles. Each dependency remains under its own license. Consult the dependency lockfiles and the license texts supplied by the registries before redistributing dependencies or compiled assets.

| Component | Declared license |
| --- | --- |
| FastAPI and Starlette | MIT |
| SQLAlchemy and Alembic | MIT |
| aiosqlite | MIT |
| Google API Python Client and Google Auth | Apache-2.0 |
| React, Vite, Tailwind CSS | MIT |
| Apache ECharts | Apache-2.0 |
| zrender | BSD-3-Clause |
| certifi | MPL-2.0 |
| Lightning CSS and its platform binaries | MPL-2.0 |
| graceful-fs | Blue Oak 1.0.0 |

The review covered installed Python distribution metadata and all npm lockfile package entries. Declared licenses include MIT, Apache-2.0, BSD variants, ISC, 0BSD, Blue Oak 1.0.0, PSF-2.0 and MPL-2.0. Python metadata includes alternative license expressions. If packaging compiled or vendored dependencies later, preserve applicable notices and review the MPL-covered files and source availability obligations. Final compatibility review depends on the project license selected by the owner.
