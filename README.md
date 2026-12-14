<p align="center">
  <img src="https://raw.githubusercontent.com/SuperhumanUnlocked/Project-Gepetto/main/assets/brand/Os_Brand_Logo_Master.png" alt="Os — the Organism" width="120">
</p>

# Os-DevInfra — The Evolutionary Infrastructure

**Engineering the foundations of controlled evolution**

Os-DevInfra is an integral part of Os — the Organism. It provides supporting infrastructure for development, verification, qualification and controlled integration.

Its purpose is to support the continued evolution of Os by providing reliable, reproducible and evidence-based engineering processes.

Maintained in a separate repository for operational efficiency and independent development, Os-DevInfra remains part of the organism's architecture and supports the responsibilities of E³ and EC.

[Official website](https://superhumanunlocked.com/) · [Engineering & Quality](https://github.com/SuperhumanUnlocked/Project-Gepetto/blob/main/docs/03_Engineering_and_Quality.md) · [Technical reference](#technical-reference)

## Project Gepetto — Repository Guide

Project Gepetto explores the reciprocal evolution of human and artificial intelligence through the development of Os — the Organism.

The project is organized across four complementary repositories.

| Repository | Focus | Responsibility | Access |
|---|---|---|---|
| [Project-Gepetto](https://github.com/SuperhumanUnlocked/Project-Gepetto) | **The Research** | Vision, research challenges, target architecture and engineering principles. | Public |
| [Os](https://github.com/SuperhumanUnlocked/Os) | **The Organism** | Core implementation, cognitive architecture, governed execution, self-observation and evolutionary capabilities under development. | Public |
| [Os-DevInfra](https://github.com/SuperhumanUnlocked/Os-DevInfra) | **The Evolutionary Infrastructure** | An integral part of Os, providing the engineering, verification and qualification foundations for its controlled evolution. Maintained in a separate repository for operational efficiency and independent development. | Public |
| Os-PM | **The Project Management** | Strategic planning, architectural governance, development coordination, concepts, campaigns and work orders. | Private |

**One research vision. One evolving organism. Four complementary repositories.**

[Official Website](https://superhumanunlocked.com/) · [Support & Cooperation](https://superhumanunlocked.com/support)


## Engineering & evolution

AI-assisted software development can accelerate implementation while increasing the burden of verification. As Os grows in complexity, its ability to evolve depends not only on generating changes, but on assessing their consequences and establishing whether they are fit for integration.

| Area | Implemented foundations |
|---|---|
| Change-impact analysis | Catalog-based selection using changed surfaces, dependencies, declared triggers and consumer relationships; broader qualification when narrower scope cannot be justified. |
| Semantic Test Families | Group related evidence obligations by protected behavior, with required proof roles and candidate-derived membership for dynamic cohorts. |
| Evidence-based qualification | T1/T2 development planning and candidate-bound T3 integration qualification, with provider-specific execution batches and receipts. T0 is a wrapper-level check label, not a planner gate. |
| Independent development lanes | Controller-supported assignment, synchronization, parking, retirement, integration and recovery of product worktrees. |
| Reproducible execution | Verified, immutable DevInfra exports; plans and receipts bound to source, catalog and execution context. |
| Execution boundaries | Separate dependency worlds, privilege-specific batches and state-drift checks. |

These mechanisms support controlled evolution today. Autonomous self-improvement and self-regulating verification remain research objectives.

## Research & Engineering Challenges

The next challenge is not simply running more tests, but improving the relationship between verification cost and defect protection. We investigate how to assess test necessity, select sufficient evidence for a change, and reduce redundant execution without weakening the evidence required for integration.

[Explore the research challenges](https://github.com/SuperhumanUnlocked/Project-Gepetto/blob/main/docs/01_Research_and_Engineering_Challenges.md) · [Operational & Development Architecture](https://github.com/SuperhumanUnlocked/Project-Gepetto/blob/main/docs/04_Operational_and_Development_Architecture.md)

## Licensing & support

The first-party software of Os-DevInfra is made available under [PolyForm Noncommercial 1.0.0](LICENSE), within the scope defined by the applicable [NOTICE](NOTICE). Separately licensed and third-party materials retain their respective terms.

Independent noncommercial use, study and development are welcome. Commercial licensing is available by individual agreement. See [Licensing & Project Identity](https://github.com/SuperhumanUnlocked/Project-Gepetto/blob/main/LICENSING.md) for the project's documentation and brand policy.

Help sustain independent research through [support, hardware sponsorship and research cooperation](https://superhumanunlocked.com/support).

Copyright © 2025–2026 Mirko Kubin — SuperhumanUnlocked / Project Gepetto.

---

## Technical Reference

### Repository structure

| Path | Responsibility |
|---|---|
| `os_devinfra/` | Development and qualification engine, export and identity mechanisms. |
| `tools/` | Development lane and execution tooling. |
| `tests/` | DevInfra self-verification. |
| `docs/quality/` | Quality-engine contracts and repository-world boundaries. |

### Technical documentation

| Topic | Canonical reference |
|---|---|
| Repository operation, revision activation and immutable exports | [FACT_SHEET.md](FACT_SHEET.md) |
| Quality engine, planning, execution and attestations | [docs/quality/FACT_SHEET.md](docs/quality/FACT_SHEET.md) |
| Test Family catalog policy | rendered on demand: `python -m os_devinfra.quality.catalog_map --product-root <product> --product-python <python>` |
| Repository and dependency worlds | [docs/quality/REPOSITORY_WORLDS.md](docs/quality/REPOSITORY_WORLDS.md) |
| Lane controller, integration and recovery | [tools/dev-lanes.FACT_SHEET.md](tools/dev-lanes.FACT_SHEET.md) |
| Test-justification reporting (observation only) | [os_devinfra/test_justification/FACT_SHEET.md](os_devinfra/test_justification/FACT_SHEET.md) |

### Getting started

Os-DevInfra is published as an active engineering component of Os, not a turnkey standalone CI platform. A supported first-time installation of Os on a fresh machine is not yet available.

Use the root FACT_SHEET for the DevInfra environment and self-verification requirements. Product qualification and lane operations use the verified activated or run-bound DevInfra export through the product entry points, not the mutable DevInfra checkout. Follow the technical references above for the selected revision.
