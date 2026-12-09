"use client";

import * as React from "react";
import { Button } from "@ui-sdk/react/button";

export type QuartzButtonVariant =
  | "default"
  | "primary"
  | "secondary"
  | "ghost"
  | "destructive"
  | "danger";
export type QuartzButtonSize = "sm" | "md" | "lg";

export interface QuartzButtonProps
  extends React.ComponentPropsWithoutRef<typeof Button> {
  variant?: QuartzButtonVariant;
  size?: QuartzButtonSize;
  iconOnly?: boolean;
  round?: boolean;
}

/**
 * Quartz-styled action button backed by `@ui-sdk/react/button`.
 */
export function QuartzButton({
  variant = "default",
  size = "md",
  iconOnly = false,
  round = false,
  className = "",
  ...props
}: QuartzButtonProps) {
  const normalizedVariant =
    variant === "destructive"
      ? "danger"
      : variant === "secondary"
      ? "default"
      : variant;

  const classes = [
    "qz-btn",
    normalizedVariant !== "default" ? `qz-btn--${normalizedVariant}` : "",
    size !== "md" ? `qz-btn--${size}` : "",
    iconOnly ? "qz-btn--icon" : "",
    round ? "qz-btn--round" : "",
    className,
  ]
    .filter(Boolean)
    .join(" ");

  return <Button className={classes} {...props} />;
}
