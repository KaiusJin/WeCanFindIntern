// A facet with checkboxes: inline chips, or a picker that opens a list.
import { GlassButton } from "@zakisheriff/liquid-glass";
import { Icon } from "../ui/Icon";

export type FacetOption = { value: string; count?: number };

type Props = {
  id: string;
  label: string;
  placeholder: string;
  inline?: boolean;
  options: FacetOption[];
  selected: string[];
  onChange: (selected: string[]) => void;
  getLabel?: (value: string) => string;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
};

export function MultiFilter({ id, label, placeholder, inline = false, options, selected, onChange, getLabel = (value) => value, open = false, onOpenChange }: Props) {
  const chosen = new Set(selected);
  const summary = selected.length === 0 ? placeholder : selected.length === 1 ? getLabel(selected[0]) : `${selected.length} selected`;
  const classes = [inline ? "multi-filter facet-chips" : "multi-filter facet-picker", selected.length ? "has-selection" : "", open && !inline ? "open" : ""];
  return (
    <div id={id} className={classes.filter(Boolean).join(" ")} role="group" aria-labelledby={`${id}-label`} data-placeholder={placeholder}>
      <div className="facet-label-row">
        <span className="facet-label" id={`${id}-label`}>{label}</span>
        <button className="multi-filter-clear" type="button" hidden={!selected.length} aria-label={`Clear ${label.toLowerCase()} filter`}
          onClick={() => onChange([])}>Clear</button>
      </div>
      {!inline && (
        <GlassButton id={`${id}-trigger`} className="multi-filter-trigger" type="button" size="sm" aria-expanded={open}
          aria-controls={`${id}-options`} aria-labelledby={`${id}-label ${id}-value`} onClick={() => onOpenChange?.(!open)}>
          <span id={`${id}-value`} className="multi-filter-summary">{summary}</span>
          <Icon name="chevron-down" />
        </GlassButton>
      )}
      {(inline || open) && (
        <div id={`${id}-options`} className={inline ? "facet-options" : "multi-filter-menu"}>
          <div className="multi-filter-options">
            {options.length ? options.map((option, index) => {
              const display = getLabel(option.value);
              return (
                <label key={option.value} className="multi-filter-option" htmlFor={`${id}-option-${index}`}>
                  <input id={`${id}-option-${index}`} type="checkbox" value={option.value} checked={chosen.has(option.value)}
                    onChange={(event) => onChange(event.currentTarget.checked ? [...selected, option.value] : selected.filter((value) => value !== option.value))} />
                  <span>{display}</span>
                  <small>{option.count == null ? "" : Number(option.count).toLocaleString()}</small>
                </label>
              );
            }) : <p className="multi-filter-empty">No options available</p>}
          </div>
        </div>
      )}
    </div>
  );
}
