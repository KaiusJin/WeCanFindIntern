# Module Documentation

Module guides follow the runtime ownership boundaries in `src/wecanfindintern/`
and `desktop/renderer/`. Each guide records the current components, primary flow,
implementation rules, normal and failure outcomes, operator actions, and
verification surface for that module.

## Data acquisition and contracts

- [Job Ingestion](https://github.com/KaiusJin/Intern-Ingestion-Pipeline/blob/master/docs/job-ingestion.md) (intern-ingestion-pipeline)
- [Domain and Data Normalization](domain-normalization.md)
- [Database and Data API](database-and-data-api.md)
- [WaterlooWorks](waterlooworks.md)

## Candidate and application workflow

- [Profile and Resume Import](profile.md)
- [ATS-Style Resume Diagnostics](ats-review.md)
- [LLM-Assisted Career Tools](llm-assisted-tools.md)
- [Application Tracker](tracker.md)
- [AI Assistant and Memory](ai-agent.md)

## Delivery and operation

- [Frontend](frontend.md)
- [Operations and Verification](operations.md)
- [Desktop Application](../DESKTOP.md)
- [Reliability and Recovery](../RELIABILITY_AND_RECOVERY.md)

Use the [system-wide technical document](../TECHNICAL_DOCUMENTATION.md) for
cross-module sequences and the [documentation index](../README.md) for contract
references.
