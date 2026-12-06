import { GlassButton, GlassInput } from "@zakisheriff/liquid-glass";
import { Icon } from "../ui/Icon";

type Props = {
  waterlooWorks?: boolean;
  query: string;
  onQueryChange: (value: string) => void;
  location?: string;
  onLocationChange?: (value: string) => void;
  semantic?: boolean;
  onSemanticChange?: (enabled: boolean) => void;
  onSubmit: () => void;
  filterLabel: string;
};

/** Keyword/semantic search, an optional location, and the button that opens the filter sheet. */
export function PostingSearch({
  waterlooWorks = false, query, onQueryChange, location = "", onLocationChange,
  semantic = false, onSemanticChange, onSubmit, filterLabel,
}: Props) {
  const prefix = waterlooWorks ? "ww-" : "";
  const sheetId = `${prefix}job-filters-sheet`;
  const placeholder = semantic
    ? "Describe role or skills in natural language"
    : waterlooWorks ? "Title, organization, or Job ID" : "Role, skill, company, or JD";
  return (
    <form id={waterlooWorks ? "ww-job-search-form" : "search-form"} className="posting-search" role="search"
      aria-label={waterlooWorks ? "Search WaterlooWorks" : "Search public jobs"}
      onSubmit={(event) => { event.preventDefault(); onSubmit(); }}>
      <div id={waterlooWorks ? "ww-search-controls" : "posting-search-controls"} className="posting-search-controls">
        <div className="posting-query">
          <GlassInput id={waterlooWorks ? "ww-job-query" : "query"} name="query" type="search"
            placeholder={placeholder}
            aria-label={waterlooWorks ? "Keywords or job ID" : "Keywords, skills, company, or JD"} autoComplete="off"
            value={query} onChange={(event) => onQueryChange(event.currentTarget.value)} icon={<span aria-hidden="true" />} tint="var(--focus)" />
          <button type="submit" className="posting-query-submit" aria-label={waterlooWorks ? "Search WaterlooWorks" : "Search public jobs"} title="Search">
            <Icon name="search" />
          </button>
        </div>
        {onLocationChange && (
          <GlassInput id="ww-job-location" className="posting-location" name="location" type="search" autoComplete="off" aria-label="Location"
            placeholder="City or region" icon={<Icon name="pin" />} value={location} tint="var(--focus)"
            onChange={(event) => onLocationChange(event.currentTarget.value)} />
        )}
        {onSemanticChange && (
          <GlassButton id={`${prefix}semantic-search-toggle`} className={`posting-semantic-button${semantic ? " active" : ""}`}
            icon={<Icon name="sparkles" />} type="button" aria-pressed={semantic}
            title={semantic ? "Semantic AI search enabled (click to switch back to keyword search)" : "Enable Semantic AI search"}
            onClick={() => onSemanticChange(!semantic)}>
            <span>AI</span>
          </GlassButton>
        )}
        <GlassButton id={`${prefix}open-job-filters`} popoverTarget={sheetId} className="posting-filter-button" icon={<Icon name="sliders" />}
          type="button" aria-haspopup="dialog" aria-controls={sheetId} aria-expanded="false">
          <span id={waterlooWorks ? "ww-filter-trigger-label" : "posting-filter-label"}>{filterLabel}</span>
        </GlassButton>
      </div>
    </form>
  );
}
