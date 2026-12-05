import { GlassInput } from "@zakisheriff/liquid-glass";
import { FieldNote } from "../../../shared/career/CareerFields";
import { BASIC_GROUPS, basicPath, type FieldPath } from "../model";
import type { ProfileController } from "../useProfileEditor";

export function ProfileBasics({ values, errors, controller }: {
  values: Record<string, string>; errors: Record<FieldPath, string>; controller: ProfileController;
}) {
  return BASIC_GROUPS.map(({ title, className, fields }) => (
    <fieldset className="profile-fieldset" key={title}>
      <legend>{title}</legend>
      <div className={["profile-basic-grid", className].filter(Boolean).join(" ")}>
        {fields.map(({ id, key, label, type, autoComplete }) => {
          const error = errors[basicPath(key)];
          return (
            <div key={id} className="profile-basic-field">
              <GlassInput id={id} label={label} aria-label={label} data-profile-basic={key}
                type={type === "url" ? "text" : type} inputMode={type === "url" ? "url" : undefined} autoComplete={autoComplete}
                className={error ? "has-field-error" : undefined} value={values[key] ?? ""}
                {...(error ? { "aria-invalid": true, "aria-describedby": `${id}-error` } : {})}
                onChange={(event) => controller.editBasic(key, event.currentTarget.value)} onBlur={controller.commit} />
              <FieldNote id={`${id}-error`} message={error} />
            </div>
          );
        })}
      </div>
    </fieldset>
  ));
}
