# profile

The single candidate profile used by every AI feature.

- Sections: basics, education, work experience, projects, skills,
  certifications, languages, awards.
- Resume import accepts PDF (up to 8 MB, 20 pages) and LaTeX (up to 1 MB).
  Files are validated and text is extracted safely (`security.py`), then parsed
  into a draft (`parser.py`). The user edits the draft and confirms it.
- `domain/projections.py` turns the profile into resume text and skill sets for other features.
- `domain/merge.py` merges partial updates and lists field changes (used by the Assistant).

## Routes (`/api/v1/profile`)

| Route | Purpose |
|---|---|
| `GET /`, `PUT /` | Read and save the profile |
| `GET /context` | Profile as plain text for AI features |
| `POST /resumes` | Upload a resume and get an import draft |
| `PUT /imports/{id}` | Edit the draft |
| `POST /imports/{id}/confirm` | Apply the draft to the profile |
