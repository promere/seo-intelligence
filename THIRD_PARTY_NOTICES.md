# Third-party notices

Promere SEO Intelligence is licensed under Apache License 2.0. Dependencies are fetched from their registries during setup. The source archive excludes the virtual environment, npm dependency tree and compiled bundles. Each dependency remains under its own license. Consult the dependency lockfiles and the license texts supplied by the registries before redistributing dependencies or compiled assets.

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

The review covered installed Python distribution metadata and all npm lockfile package entries. Declared licenses include MIT, Apache-2.0, BSD variants, ISC, 0BSD, Blue Oak 1.0.0, PSF-2.0 and MPL-2.0. Python metadata includes alternative license expressions. If packaging compiled or vendored dependencies later, preserve applicable notices and review the MPL-covered files and source availability obligations. The tracked visual assets are project-generated synthetic screenshots. The UI uses system fonts and includes no bundled font or icon packages.

## Source acknowledgments

The UI primitives follow shadcn/ui conventions. The upstream [shadcn/ui MIT notice](docs/licenses/shadcn-ui-MIT.txt) is included for those adaptations. Alembic-generated migration scaffolding derives from the MIT-licensed Alembic templates. Its [upstream notice](docs/licenses/alembic-MIT.txt) is included with the source.

## Future compiled or binary distributions

If a future distribution includes MPL-covered executable code or assets, give recipients a notice identifying the exact covered components and a way to obtain their corresponding Source Code Form, including distributed modifications, in a timely manner at no more than the cost of distribution. Keep the covered source under MPL 2.0, preserve its notices, and make sure executable terms leave recipients’ MPL source rights intact. Retain other applicable dependency copyright, license and NOTICE materials, including those required for bundled JavaScript. See [MPL 2.0, sections 3.1–3.4](https://www.mozilla.org/en-US/MPL/2.0/) and [Mozilla’s distribution FAQ](https://www.mozilla.org/en-US/MPL/2.0/FAQ/).
