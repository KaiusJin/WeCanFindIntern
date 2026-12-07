# interview

Mock interview practice.

- Questions are generated for a job and streamed over SSE. Each question has evaluation criteria.
- Answers can be typed or recorded. Recordings are transcribed on-device with
  faster-whisper (`INTERVIEW_STT_MODEL` picks the model size).
- Analysis returns a score, summary, STAR feedback, a verdict per criterion,
  section-by-section timeline notes, and advice.
- Sessions and answers are saved in `user.sqlite3`.

## Routes (`/api/v1/interview`)

| Route | Purpose |
|---|---|
| `POST /sessions/stream` | Create a session and stream questions |
| `GET /sessions`, `GET /sessions/{id}`, `DELETE /sessions/{id}` | History |
| `POST /analyze` | Analyze one answer (text or audio) |
| `GET /trend` | Score trend over time |
