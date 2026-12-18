# Project Specifications

This directory is the source of truth for **requirements-driven development** in the DnD Campaign Creator project.

## Workflow

1. **Specify first:** Before implementing a new feature or fixing a bug, add or update the relevant spec in `specs/<feature>/requirements.md` using the [template](_template/requirements.md).
2. **Assign requirement IDs:** Every requirement has a stable ID (`REQ-<AREA>-<NNN>`) and explicit, testable acceptance criteria.
3. **Trace to tests:** Link each requirement to automated tests (`test/unit/` or `test/integration/`) and update its status when verified.
4. **Keep specs current:** When behavior changes intentionally, update the spec in the same change as the code.

## Status Legend

- **Implemented**: Matches the requirement in the current codebase.
- **Partial**: Partially implemented or missing edge-case coverage/tests.
- **Broken**: Implemented with known defects preventing acceptance criteria from passing.
- **Planned**: Not yet implemented.

## System Architecture

- [System Architecture](architecture.md) — High-level system context, module map, data flows, authentication & storage layout, `cave` deployment topology, and known architectural trade-offs.

## Feature Specs

| Area | Prefix | Spec | Summary |
| :--- | :--- | :--- | :--- |
| Campaign Generation | `REQ-GEN` | [campaign-generation/requirements.md](campaign-generation/requirements.md) | Web input form, Flask generation API, Gemini structured JSON output, Runware image generation, session persistence |
| Campaign Rendering & Export | `REQ-RND` | [campaign-rendering-and-export/requirements.md](campaign-rendering-and-export/requirements.md) | Jinja2 campaign layout, TOC, stat blocks, sections, and standalone HTML download |
| Player Character Sheets | `REQ-PCS` | [player-character-sheets/requirements.md](player-character-sheets/requirements.md) | 5e pre-generated player character schema, HTML sheet rendering, and standalone sheet generator |
| Campaign Editing | `REQ-EDT` | [campaign-editing/requirements.md](campaign-editing/requirements.md) | Interactive section-level modal editing via AI regeneration |
| Infrastructure & Testing | `REQ-INF` | [infrastructure-and-testing/requirements.md](infrastructure-and-testing/requirements.md) | Secrets & debug modes, error handling, container/cloud deployment, unit/integration testing, CI |
