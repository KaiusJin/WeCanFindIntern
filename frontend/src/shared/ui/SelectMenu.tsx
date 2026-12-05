import { GlassButton, GlassMenu } from "@zakisheriff/liquid-glass";
import { useRef, type ReactNode } from "react";
import { focusGlassMenuTrigger } from "./glass-menu-keyboard";
import { Icon } from "./Icon";

export type Choice = { value: string; label: string };

type Props = {
  label: string;
  choices: Choice[];
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
  /** Leading content inside the trigger, such as a status dot. */
  leading?: ReactNode;
  className?: string;
  lockedClassName?: string;
  width?: number;
  align?: "start" | "end";
  hideChoice?: (choice: Choice) => boolean;
};

/** Liquid Glass pull-down for choosing one value. */
export function SelectMenu({
  label, choices, value, onChange, disabled = false, leading, className, lockedClassName,
  width = 176, align = "start", hideChoice,
}: Props) {
  const host = useRef<HTMLSpanElement>(null);
  const selected = choices.find((option) => option.value === value)?.label || value || label;
  function choose(next: string) {
    if (next !== value) onChange(next);
    focusGlassMenuTrigger(host.current);
  }
  return (
    <span ref={host} className="select-menu-host" style={{ display: "contents" }}>
      {disabled
        ? <GlassButton className={lockedClassName} size="sm" disabled aria-label={`${label}, ${selected}`}>{selected}</GlassButton>
        : <GlassMenu className={className} size="sm" width={width} align={align} aria-label={`${label}: ${selected}`}
          icon={<>{leading}<span>{selected}</span><Icon name="chevron-down" /></>}
          items={choices.filter((option) => !hideChoice?.(option)).map((option) => ({
            label: option.label,
            checked: option.value === value,
            onSelect: () => choose(option.value),
          }))} />}
    </span>
  );
}
