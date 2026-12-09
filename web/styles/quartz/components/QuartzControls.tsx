"use client";

import * as React from "react";
import { Switch, SwitchThumb } from "@ui-sdk/react/switch";
import { Checkbox, CheckboxIndicator } from "@ui-sdk/react/checkbox";

export interface QuartzSwitchProps
  extends React.ComponentPropsWithoutRef<typeof Switch> {
  label?: React.ReactNode;
}

/**
 * Quartz-styled toggle switch backed by `@ui-sdk/react/switch`.
 */
export function QuartzSwitch({
  label,
  className = "",
  ...props
}: QuartzSwitchProps) {
  return (
    <div className="qz-switch-label">
      <Switch
        className={["qz-switch", className].filter(Boolean).join(" ")}
        aria-label={typeof label === "string" ? label : undefined}
        {...props}
      >
        <SwitchThumb className="qz-switch-thumb" />
      </Switch>
      {label ? <span>{label}</span> : null}
    </div>
  );
}

export interface QuartzCheckboxProps
  extends React.ComponentPropsWithoutRef<typeof Checkbox> {
  label?: React.ReactNode;
}

/**
 * Quartz-styled checkbox backed by `@ui-sdk/react/checkbox`.
 */
export function QuartzCheckbox({
  label,
  className = "",
  ...props
}: QuartzCheckboxProps) {
  return (
    <div className="qz-check-label">
      <Checkbox
        className={["qz-check", className].filter(Boolean).join(" ")}
        aria-label={typeof label === "string" ? label : undefined}
        {...props}
      >
        <CheckboxIndicator className="qz-check-indicator">✓</CheckboxIndicator>
      </Checkbox>
      {label ? <span>{label}</span> : null}
    </div>
  );
}
