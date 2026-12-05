import { GlassInput } from "@zakisheriff/liquid-glass";
import { useId, useState } from "react";
import { FieldNote } from "../../../shared/career/CareerFields";
import { FilterSheet, MultiFilter, type FacetOption } from "../../../shared/posting";
import { SelectMenu } from "../../../shared/ui/SelectMenu";
import {
  CATEGORIES, OPPORTUNITY_TYPES, WORK_MODES, opportunityLabel, workModeFilterLabel,
  type TextFilter, type WaterlooFilters as Filters,
} from "../model";

type ListKey = "boards" | "workModes" | "opportunityTypes";

type Props = {
  filters: Filters;
  boardOptions: FacetOption[];
  boardLabel: (value: string) => string;
  dateError?: string;
  group: number;
  onGroupChange: (group: number) => void;
  onList: (key: ListKey, values: string[]) => void;
  onText: (key: TextFilter, value: string) => void;
  onCategory: (value: string) => void;
  onReset: () => void;
  onShowResults: () => void;
  resultsLabel: string;
};

const FIELD_IDS: Record<TextFilter, string> = {
  company: "ww-filter-company", skill: "ww-filter-skill", country: "ww-filter-country",
  region: "ww-filter-region", city: "ww-filter-city", postedAfter: "ww-filter-posted-after",
};

export function WaterlooFilters(props: Props) {
  const { filters } = props;
  const [openPicker, setOpenPicker] = useState<ListKey | null>(null);
  const dateNote = useId();

  function list(key: ListKey, id: string, label: string, placeholder: string, options: FacetOption[], getLabel: (value: string) => string, inline = false) {
    return (
      <MultiFilter id={id} label={label} placeholder={placeholder} inline={inline} options={options} selected={filters[key]}
        getLabel={getLabel} onChange={(values) => props.onList(key, values)}
        open={openPicker === key} onOpenChange={(open) => setOpenPicker(open ? key : null)} />
    );
  }

  function field(key: TextFilter, label: string, placeholder: string, type = "text") {
    const error = key === "postedAfter" ? props.dateError : undefined;
    return (
      <div>
        <GlassInput id={FIELD_IDS[key]} label={label} type={type} placeholder={placeholder} aria-label={label} autoComplete="off"
          value={filters[key]} tint="var(--accent)" onChange={(event) => props.onText(key, event.currentTarget.value)}
          {...(error ? { "aria-invalid": true, "aria-describedby": dateNote } : {})} />
        {key === "postedAfter" && <FieldNote id={dateNote} message={error} />}
      </div>
    );
  }

  return (
    <FilterSheet id="ww-job-filters-sheet" tab="tab-waterlooworks" label="WaterlooWorks job filters" triggerId="ww-open-job-filters"
      closeId="ww-close-job-filters" resetId="ww-clear-filters" showId="ww-show-filter-results" resultsLabelId="ww-facet-results-label"
      group={props.group} onGroupChange={props.onGroupChange} onClosePickers={() => setOpenPicker(null)}
      onReset={props.onReset} onShowResults={props.onShowResults} resultsLabel={props.resultsLabel}
      groups={[
        {
          label: "Role", icon: "briefcase", content: <>
            {list("workModes", "ww-work-mode-filter", "Work mode", "All work modes", WORK_MODES, workModeFilterLabel, true)}
            {list("opportunityTypes", "ww-opportunity-type-filter", "Opportunity type", "All opportunity types", OPPORTUNITY_TYPES, opportunityLabel)}
            <div className="facet-category">
              <span className="facet-label">Job category</span>
              <SelectMenu label="Job category" choices={CATEGORIES} value={filters.category} onChange={props.onCategory} width={248} />
            </div>
            {field("company", "Company", "Company name")}
            {field("skill", "Skill", "e.g. Python")}
          </>,
        },
        {
          label: "Location", icon: "pin", content: <>
            {field("country", "Country", "e.g. Canada")}
            {field("region", "State or province", "e.g. Ontario")}
            {field("city", "City", "e.g. Waterloo")}
          </>,
        },
        {
          label: "Source", icon: "campus", content: <>
            {list("boards", "ww-board-source-filter", "Board source", "All board sources", props.boardOptions, props.boardLabel)}
            {field("postedAfter", "Posted after", "", "date")}
          </>,
        },
      ]} />
  );
}
