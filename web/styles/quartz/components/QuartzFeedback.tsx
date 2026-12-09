import * as React from "react";

export type QuartzBadgeTone =
  | "neutral"
  | "info"
  | "success"
  | "warning"
  | "danger";

export type QuartzBadgeStatus =
  | "draft"
  | "in-progress"
  | "in-review"
  | "approved"
  | "rejected";

export interface QuartzBadgeProps extends React.HTMLAttributes<HTMLSpanElement> {
  tone?: QuartzBadgeTone;
  status?: QuartzBadgeStatus;
  solid?: boolean;
  outline?: boolean;
  dot?: boolean;
}

export function QuartzBadge({
  tone,
  status,
  solid = false,
  outline = false,
  dot = true,
  className = "",
  children,
  ...props
}: QuartzBadgeProps) {
  const resolvedStatus: QuartzBadgeStatus =
    status ??
    (tone === "info"
      ? "in-progress"
      : tone === "warning"
      ? "in-review"
      : tone === "success"
      ? "approved"
      : tone === "danger"
      ? "rejected"
      : "draft");

  const classes = [
    "qz-badge",
    `qz-badge--${resolvedStatus}`,
    solid ? "qz-badge--solid" : "",
    outline ? "qz-badge--outline" : "",
    dot ? "qz-badge--dot" : "",
    className,
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <span className={classes} {...props}>
      {children}
    </span>
  );
}

export type QuartzAlertTone =
  | "neutral"
  | "info"
  | "success"
  | "warning"
  | "danger"
  | "ok"
  | "warn"
  | "err";

export interface QuartzAlertProps extends React.HTMLAttributes<HTMLDivElement> {
  tone?: QuartzAlertTone;
  title: string;
  action?: React.ReactNode;
}

export function QuartzAlert({
  tone = "info",
  title,
  action,
  className = "",
  children,
  ...props
}: QuartzAlertProps) {
  const normalizedTone =
    tone === "neutral"
      ? "info"
      : tone === "success"
      ? "ok"
      : tone === "warning"
      ? "warn"
      : tone === "danger"
      ? "err"
      : tone;

  const classes = ["qz-alert", `qz-alert--${normalizedTone}`, className]
    .filter(Boolean)
    .join(" ");

  const glyph =
    normalizedTone === "ok"
      ? "✓"
      : normalizedTone === "warn"
      ? "!"
      : normalizedTone === "err"
      ? "×"
      : "i";

  return (
    <div role="status" className={classes} {...props}>
      <span className="qz-alert-icon" aria-hidden="true">
        {glyph}
      </span>
      <div className="qz-alert-body">
        <span className="qz-alert-title">{title}</span>
        {children ? <div className="qz-alert-text">{children}</div> : null}
      </div>
      {action ? <div>{action}</div> : null}
    </div>
  );
}

export type QuartzCardVariant = "default" | "raised" | "dashed";

export interface QuartzCardProps
  extends Omit<React.HTMLAttributes<HTMLDivElement>, "title"> {
  title?: React.ReactNode;
  variant?: QuartzCardVariant;
  interactive?: boolean;
  selected?: boolean;
}

export function QuartzCard({
  title,
  variant = "default",
  interactive = false,
  selected = false,
  className = "",
  children,
  ...props
}: QuartzCardProps) {
  const classes = [
    "qz-card",
    variant !== "default" ? `qz-card--${variant}` : "",
    interactive ? "qz-card--link" : "",
    selected ? "qz-card--selected" : "",
    className,
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <div className={classes} {...props}>
      {title ? <h3 className="qz-card-title">{title}</h3> : null}
      <div className="qz-card-body">{children}</div>
    </div>
  );
}
