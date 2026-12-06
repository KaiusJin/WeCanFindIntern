import { GlassInput, GlassSwitch } from "@zakisheriff/liquid-glass";
import { useState } from "react";
import { FilterSheet, MultiFilter } from "../../../shared/posting";
import { facetLabel, withSelected, type FacetKey, type Facets, type JobFilters } from "../model";
import { HourlyPay } from "./HourlyPay";

type Props = {
  filters: JobFilters;
  facets: Facets | null;
  payErrors: { min?: string; max?: string };
  group: number;
  onGroupChange: (group: number) => void;
  onFacet: (key: FacetKey, values: string[]) => void;
  onLocation: (value: string) => void;
  onSalary: (hasSalary: boolean) => void;
  onPay: (min: string, max: string) => void;
  onReset: () => void;
  onShowResults: () => void;
  resultsLabel: string;
};

export function PublicFilters(props: Props) {
  const { filters, facets } = props;
  const [openPicker, setOpenPicker] = useState<FacetKey | null>(null);

  function facet(key: FacetKey, label: string, placeholder: string, options: Facets[keyof Facets], inline = false) {
    let list = Array.isArray(options) ? options : [];
    if (key === "region" && filters.facets.country.length > 0) {
      const allowed = new Set(filters.facets.country.map((item) => item.toUpperCase()));
      list = list.filter((option) => {
        const countryPart = option.value.split(",")[1]?.trim().toUpperCase();
        return !countryPart || allowed.has(countryPart);
      });
    }
    const locationFacet = key === "country" || key === "region";
    return (
      <MultiFilter id={key} label={label} placeholder={placeholder} inline={inline}
        options={locationFacet ? withSelected(list, filters.facets[key]) : list}
        selected={filters.facets[key]} getLabel={(value) => facetLabel(key, value)}
        onChange={(values) => props.onFacet(key, values)}
        open={openPicker === key} onOpenChange={(open) => setOpenPicker(open ? key : null)} />
    );
  }

  return (
    <FilterSheet id="job-filters-sheet" tab="tab-jobs" label="Public job filters" triggerId="open-job-filters"
      closeId="close-job-filters" resetId="clear-filters" showId="show-filter-results" resultsLabelId="facet-results-label"
      group={props.group} onGroupChange={props.onGroupChange} onClosePickers={() => setOpenPicker(null)}
      onReset={props.onReset} onShowResults={props.onShowResults} resultsLabel={props.resultsLabel}
      groups={[
        {
          label: "Role", icon: "briefcase", content: <>
            {facet("work-mode", "Work mode", "All work modes", facets?.work_modes, true)}
            {facet("recruiting-term", "Recruiting term", "All recruiting seasons", facets?.recruiting_terms)}
            {facet("category", "Job category", "All categories", facets?.job_categories)}
            {facet("skill", "Skill", "All skills", facets?.skills)}
          </>,
        },
        {
          label: "Location", icon: "pin", content: <>
            <div className="facet-wide">
              <GlassInput id="location" label="Location keywords" type="search" placeholder="City or region" aria-label="Location keywords"
                autoComplete="off" value={filters.location} tint="var(--accent)" onChange={(event) => props.onLocation(event.currentTarget.value)}
                onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); props.onShowResults(); } }} />
            </div>
            {facet("country", "Country", "All countries", facets?.countries)}
            {facet("region", "State or province", "All regions", facets?.regions)}
            {facet("city", "City", "All cities", facets?.cities)}
          </>,
        },
        {
          label: "Pay", icon: "sliders", content: <>
            <div className="facet-switch-row">
              <label htmlFor="has-salary">Only show jobs with salary</label>
              <GlassSwitch id="has-salary" aria-label="Only show jobs with salary" checked={filters.hasSalary} tint="var(--accent)" onChange={props.onSalary} />
            </div>
            <HourlyPay min={filters.hourlyMin} max={filters.hourlyMax} errors={props.payErrors} onChange={props.onPay} />
          </>,
        },
      ]} />
  );
}
