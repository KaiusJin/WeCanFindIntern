import { FieldNote } from "../../../shared/career/CareerFields";

type Props = {
  min: string; max: string; errors: { min?: string; max?: string };
  onChange: (min: string, max: string) => void;
};

const SLIDER_MAX = 100;
const clamp = (value: number) => Math.min(SLIDER_MAX, Math.max(0, value));

/** Minimum and maximum hourly pay, typed or set with a two-thumb slider. */
export function HourlyPay({ min, max, errors, onChange }: Props) {
  const low = Number(min);
  const high = Number(max);
  const lowSlider = min.trim() !== "" && Number.isFinite(low) && low >= 0 ? clamp(low) : 0;
  const highSlider = max.trim() !== "" && Number.isFinite(high) && high >= 0 ? clamp(Math.max(high, lowSlider)) : SLIDER_MAX;
  const bounds = [
    ["min", "Minimum", min, errors.min, "0"],
    ["max", "Maximum", max, errors.max, "No limit"],
  ] as const;
  return (
    <fieldset className="salary-filter-group">
      <legend className="field-label">Hourly pay range</legend>
      <div className="salary-range-inputs">
        {bounds.map(([bound, label, value, error, placeholder]) => (
          <div className="salary-bound" key={bound}>
            <label className="salary-bound-label" htmlFor={`hourly-${bound}`}>{label}</label>
            <div className={error ? "salary-input-box has-field-error" : "salary-input-box"} data-field-control="">
              <span className="prefix">$</span>
              <input id={`hourly-${bound}`} type="number" min="0" step="any" placeholder={placeholder} aria-label={`${label} hourly rate`}
                value={value} {...(error ? { "aria-invalid": true, "aria-describedby": `hourly-${bound}-error` } : {})}
                onChange={(event) => bound === "min" ? onChange(event.currentTarget.value, max) : onChange(min, event.currentTarget.value)} />
              <span className="suffix">/hr</span>
            </div>
            <FieldNote id={`hourly-${bound}-error`} message={error} />
          </div>
        ))}
      </div>
      <div className="dual-slider-wrapper">
        <div className="slider-track-container">
          <div className="slider-track-base" />
          <div id="slider-track-fill" className="slider-track-fill" style={{ left: `${lowSlider}%`, width: `${Math.max(0, highSlider - lowSlider)}%` }} />
          <input id="hourly-slider-min" className="dual-range-slider min-slider" type="range" min="0" max={SLIDER_MAX} step="1" value={lowSlider}
            aria-label="Minimum hourly pay" onChange={(event) => {
              const next = Math.min(Number(event.currentTarget.value), highSlider);
              onChange(next > 0 ? String(next) : "", max);
            }} />
          <input id="hourly-slider-max" className="dual-range-slider max-slider" type="range" min="0" max={SLIDER_MAX} step="1" value={highSlider}
            aria-label="Maximum hourly pay" onChange={(event) => {
              const next = Math.max(Number(event.currentTarget.value), lowSlider);
              onChange(min, next < SLIDER_MAX ? String(next) : "");
            }} />
        </div>
        <div className="slider-ticks" aria-hidden="true">
          {["$0", "$25", "$50", "$75", "$100+"].map((price) => <span key={price}>{price}</span>)}
        </div>
      </div>
    </fieldset>
  );
}
