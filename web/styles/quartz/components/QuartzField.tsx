"use client";

import * as React from "react";
import {
  Field,
  FieldDescription,
  FieldError,
  FieldLabel,
} from "@ui-sdk/react/field";
import { Input, InputClear, InputGroup } from "@ui-sdk/react/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@ui-sdk/react/select";

export interface QuartzFieldProps
  extends Omit<React.ComponentPropsWithoutRef<typeof Field>, "children"> {
  label?: React.ReactNode;
  hint?: React.ReactNode;
  error?: React.ReactNode;
  children?: React.ReactNode;
}

export function QuartzField({
  label,
  hint,
  error,
  className = "",
  children,
  ...props
}: QuartzFieldProps) {
  return (
    <Field
      className={["qz-field", className].filter(Boolean).join(" ")}
      invalid={error ? true : props.invalid}
      {...props}
    >
      {label ? <FieldLabel className="qz-label">{label}</FieldLabel> : null}
      {children}
      {hint ? <FieldDescription className="qz-hint">{hint}</FieldDescription> : null}
      {error ? <FieldError className="qz-error" match>{error}</FieldError> : null}
    </Field>
  );
}

export interface QuartzInputProps
  extends React.ComponentPropsWithoutRef<typeof Input> {
  clearable?: boolean;
}

export function QuartzInput({
  clearable = false,
  className = "",
  ...props
}: QuartzInputProps) {
  return (
    <InputGroup className="qz-input-group">
      <Input
        className={["qz-input", className].filter(Boolean).join(" ")}
        {...props}
      />
      {clearable ? (
        <InputClear className="qz-clear" aria-label="Clear input">
          ×
        </InputClear>
      ) : null}
    </InputGroup>
  );
}

export interface QuartzSelectOption {
  value: string;
  label: string;
}

export interface QuartzSelectProps {
  options: QuartzSelectOption[];
  placeholder?: string;
  accent?: boolean;
  defaultValue?: string;
  value?: string;
  onValueChange?: (value: string) => void;
  disabled?: boolean;
  name?: string;
}

export function QuartzSelect({
  options,
  placeholder = "Select option",
  accent = false,
  defaultValue,
  value,
  onValueChange,
  disabled,
  name,
}: QuartzSelectProps) {
  return (
    <div className="qz-select-root">
      <Select
        placeholder={placeholder}
        defaultValue={defaultValue}
        value={value}
        onValueChange={onValueChange as ((v: unknown) => void) | undefined}
        disabled={disabled}
        name={name}
      >
        <SelectTrigger
          className={[
            "qz-select-trigger",
            accent ? "qz-select-trigger--accent" : "",
          ]
            .filter(Boolean)
            .join(" ")}
        >
          <SelectValue />
          <span aria-hidden="true">▾</span>
        </SelectTrigger>
        <SelectContent className="qz-select-content">
          {options.map((opt) => (
            <SelectItem
              key={opt.value}
              value={opt.value}
              className="qz-select-item"
            >
              {opt.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}
