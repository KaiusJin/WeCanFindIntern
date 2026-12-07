# WeCanFindIntern

> Discover better opportunities, understand your fit, and move every application
> forward from one private career workspace.

[Explore the product](https://wcfi.kaiusjin.com/)

WeCanFindIntern brings internship, co-op, new-grad, and early-career job searching
into one focused workflow. It combines public job discovery, WaterlooWorks,
candidate context, application preparation, interview practice, and progress
tracking without turning a job search into a collection of disconnected tabs.

## A complete job-search workflow

```mermaid
flowchart LR
    D[Discover] --> C[Compare]
    C --> P[Prepare]
    P --> A[Apply]
    A --> I[Interview]
    I --> T[Track and improve]
```

- **Discover** roles from Indeed, LinkedIn, and five WaterlooWorks boards.
- **Compare** normalized locations, work modes, role types, schedules, skills,
  requirements, compensation, and recruiting terms.
- **Prepare** a reusable candidate profile, run transparent resume diagnostics,
  and create grounded application material.
- **Apply** with the original source link and keep every opportunity in a single
  application pipeline.
- **Interview** with role-specific questions, recorded or typed answers,
  structured feedback, and progress history.
- **Improve** through evidence-based recommendations and an assistant that can
  search, analyze, compare, and act on the workspace.

## Built around your evidence

The Profile is shared across recommendations, job analysis, ATS diagnostics,
cover letters, interview practice, and the AI Assistant. Deterministic scoring
shows the signals behind a result, while generated analysis separates confirmed
evidence, gaps, risks, and unknowns.

## Job data that is ready to compare

The collection pipeline turns source-specific records into one consistent job
library. It preserves source identity while normalizing the fields that matter
for decisions: location, work mode, opportunity type, schedule, category,
skills, requirements, salary, and recruiting term. Cross-source duplicates are
merged without losing the original application links.

## WaterlooWorks, kept local

WaterlooWorks runs through a dedicated Chrome profile so Waterloo SSO and MFA
stay in the browser. Job postings and submitted-application status live in a
separate local store, while still participating in search, recommendations,
bookmarks, job analysis, and the Application Tracker.

## AI that works inside clear boundaries

The AI Assistant can search jobs, analyze complete job descriptions, compare up
to five roles, recommend opportunities, prepare Profile changes, and work with
the Tracker. Routine Tracker additions and stage changes happen directly;
permanent Tracker removal and Profile replacement show an exact preview and wait
for approval. Longer flows such as building the Knowledge Wiki, analyzing gaps,
or refining recommendations pause to ask questions and resume where they left
off, even after the app restarts. Gemini, OpenAI, DeepSeek, GLM, Qwen, local
Ollama, and the local Codex and Claude Code CLIs share one provider boundary.

## Learns who you are and what you want

The Knowledge Wiki keeps reviewed facts about your experience and skills as
readable pages; nothing enters it without your approval. Gap analysis compares
those skills with real postings for a target role and turns the gaps into a
weekly growth plan with daily tasks and check-ins. Recommendations learn from
what you view, save, apply to, and say you want more or less of, and you can
see, pin, or ban anything they learned.

## Product areas

| Area | Experience |
|---|---|
| Public Jobs | Multi-source search, rich filters, total results, infinite scrolling, map distribution, job details, and bookmarks |
| WaterlooWorks | Dedicated sign-in, five-board sync, local search, submitted-application sync, and Tracker handoff |
| Applications | Public, WaterlooWorks, and custom opportunities with stages, source snapshots, timelines, bulk actions, and CSV export |
| Profile | Structured candidate data, secure PDF/LaTeX resume import, editable review drafts, and reusable career context |
| Resume ATS Score | Deterministic parsing-readiness diagnostics with category evidence and optional grounded commentary |
| Job Match | Deterministic resume-to-job matching with requirements, gaps, eligibility evidence, and transparent scoring |
| Cover Letter | Writer/Reviewer generation loop with grounding checks and DOCX/PDF export |
| Interview Coach | Streaming question generation, local transcription, structured answer analysis, history, and trends |
| AI Assistant | Job search, deep analysis, comparisons, recommendations, controlled actions, resumable workflows, and conversation memory |
| Knowledge Wiki | Reviewed facts, editable pages with history, a skill graph, and Profile sync |
| Growth | Gap analysis for a job or role, weekly growth plans, daily tasks, and weekly check-ins |
| Preferences | Explicit career preferences plus learned insights you can pin, ban, or reset |

## Local-first delivery

The desktop application packages the web experience and FastAPI sidecar with
embedded dual-SQLite storage (`user.sqlite3` + `catalog.sqlite3`) for macOS and
Windows. Services bind to loopback, provider keys use operating-system secure
storage, backups are managed locally, and the tray syncs versioned public jobs
collected by GitHub Actions. The browser/development runtime uses the same UI,
API contracts, and local SQLite databases.

## Documentation

Each part of the code has a `README.md` next to it:

- [Backend overview](src/wecanfindintern/README.md) — packages, boundaries, and how to run
- [Frontend](frontend/README.md)
- [Desktop app](desktop/README.md)
- [Scripts](scripts/README.md)
- [Tests](tests/README.md)

## Responsible use

Job collection and imported data are governed by source terms, privacy
requirements, and applicable law. Use appropriate access, rate limits, data
handling, and retention policies.

## License

WeCanFindIntern is licensed under the [GNU Affero General Public License,
version 3 or later](LICENSE). Vendored and bundled third-party components retain
their own license terms. Job, resume, and Profile data are not automatically
licensed by the AGPL.
