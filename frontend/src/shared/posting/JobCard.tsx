import { memo, type ReactNode } from "react";
import { cardFields, type Posting } from "./model";

export const JobCard = memo(function JobCard({ posting, selected, paneId, bookmark, onOpen }: {
  posting: Posting; selected: boolean; paneId: string; bookmark: ReactNode; onOpen: (id: string) => void;
}) {
  const fields = cardFields(posting);
  const waterloo = posting.kind === "waterlooworks";
  return (
    <article className={`job-card posting-row${selected ? " selected" : ""}`} data-id={fields.id}
      onClick={(event) => { if (!(event.target as HTMLElement).closest("button:not(.job-title-button), a")) onOpen(fields.id); }}>
      <div className="posting-role">
        <h3><button className="job-title-button" type="button" aria-expanded={selected} aria-controls={paneId}>{posting.job.title}</button></h3>
        <p>{fields.company || "Company not specified"}</p>
        {waterloo && <span className="posting-board">{fields.board ? `Board: ${fields.board}` : "Board not specified"}</span>}
      </div>
      <div className="posting-place">
        <span>{fields.location || "Location not specified"}</span>
        {fields.locationNote && <span>{fields.locationNote}</span>}
        {waterloo && <span>Job ID {fields.id}</span>}
      </div>
      <div className="posting-pay">
        {fields.salary && <span>{fields.salary}</span>}
        {waterloo
          ? <span className="posting-deadline">{fields.deadline ? `Due ${fields.deadline}` : "Deadline not specified"}</span>
          : fields.date && <time>{fields.date}</time>}
      </div>
      {bookmark}
    </article>
  );
});
