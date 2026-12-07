import { GlassSegmented } from "@zakisheriff/liquid-glass";
import { useState } from "react";
import { Icon } from "../../../shared/ui/Icon";

const appearanceModes = ["system", "light", "dark"] as const;
const appearanceOptions = [
  { label: "System", icon: <Icon name="system" /> },
  { label: "Light", icon: <Icon name="sun" /> },
  { label: "Dark", icon: <Icon name="moon" /> },
];

/** Window appearance. public/appearance.js applies and persists the choice. */
export function AppearanceControl() {
  const [selected, setSelected] = useState(() =>
    Math.max(0, appearanceModes.findIndex((value) => value === document.documentElement.dataset.appearance)));
  return (
    <GlassSegmented className="appearance" size="sm" options={appearanceOptions} value={selected}
      aria-label="Window appearance"
      onChange={(index) => {
        setSelected(index);
        document.dispatchEvent(new CustomEvent("roleflux:appearance", { detail: appearanceModes[index] }));
      }} />
  );
}
