# cover_letter

Grounded cover letters.

- `POST /api/v1/cover-letter/generate/stream` — a writer drafts the letter from the
  profile and job; a reviewer checks it for unsupported claims and issues. The
  writer retries until the reviewer approves or attempts run out. Progress
  streams over SSE.
- `POST /api/v1/cover-letter/export` — DOCX or PDF file.
