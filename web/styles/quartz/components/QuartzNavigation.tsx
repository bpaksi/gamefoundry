"use client";

import * as React from "react";
import { Tabs, TabsList, TabsPanel, TabsTab } from "@ui-sdk/react/tabs";
import {
  Dialog,
  DialogBackdrop,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from "@ui-sdk/react/dialog";
import {
  Drawer,
  DrawerBackdrop,
  DrawerClose,
  DrawerContent,
  DrawerDescription,
  DrawerTitle,
  DrawerTrigger,
} from "@ui-sdk/react/drawer";

export interface QuartzTabItem {
  value: string;
  label: string;
  count?: number;
  content: React.ReactNode;
}

export interface QuartzTabsProps
  extends Omit<React.ComponentPropsWithoutRef<typeof Tabs>, "children"> {
  items: QuartzTabItem[];
  ariaLabel?: string;
}

export function QuartzTabs({
  items,
  ariaLabel = "Sections",
  className = "",
  ...props
}: QuartzTabsProps) {
  return (
    <Tabs
      className={className}
      defaultValue={props.defaultValue ?? items[0]?.value}
      {...props}
    >
      <TabsList className="qz-tablist" aria-label={ariaLabel}>
        {items.map((item) => (
          <TabsTab key={item.value} value={item.value} className="qz-tab">
            <span>{item.label}</span>
            {item.count !== undefined ? (
              <span className="qz-tab-count">{item.count}</span>
            ) : null}
          </TabsTab>
        ))}
      </TabsList>
      {items.map((item) => (
        <TabsPanel key={item.value} value={item.value} className="qz-tabpanel">
          {item.content}
        </TabsPanel>
      ))}
    </Tabs>
  );
}

export interface QuartzDialogProps {
  trigger: React.ReactNode;
  title: string;
  description?: string;
  children: React.ReactNode;
  actions?: React.ReactNode;
}

export function QuartzDialog({
  trigger,
  title,
  description,
  children,
  actions,
}: QuartzDialogProps) {
  return (
    <Dialog>
      <DialogTrigger className="qz-btn">{trigger}</DialogTrigger>
      <DialogBackdrop className="qz-backdrop" />
      <DialogContent className="qz-dialog">
        <DialogTitle className="qz-dialog-title">{title}</DialogTitle>
        {description ? (
          <DialogDescription className="qz-dialog-sub">
            {description}
          </DialogDescription>
        ) : null}
        <div>{children}</div>
        <div className="qz-dialog-actions">
          <DialogClose className="qz-btn qz-btn--ghost">Cancel</DialogClose>
          {actions ?? (
            <DialogClose className="qz-btn qz-btn--primary">Done</DialogClose>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

export interface QuartzDrawerProps {
  trigger?: React.ReactNode;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  title: string;
  description?: string;
  children: React.ReactNode;
}

export function QuartzDrawer({
  trigger,
  open,
  onOpenChange,
  title,
  description,
  children,
}: QuartzDrawerProps) {
  return (
    <Drawer open={open} onOpenChange={onOpenChange}>
      {trigger ? <DrawerTrigger className="qz-btn">{trigger}</DrawerTrigger> : null}
      <DrawerBackdrop className="qz-backdrop" />
      <DrawerContent className="qz-drawer">
        <div className="qz-drawer-head">
          <DrawerTitle className="qz-dialog-title" style={{ margin: 0 }}>
            {title}
          </DrawerTitle>
          <DrawerClose className="qz-btn qz-btn--sm qz-btn--ghost" aria-label="Close">
            ×
          </DrawerClose>
        </div>
        <div className="qz-drawer-body">
          {description ? (
            <DrawerDescription className="qz-dialog-sub">
              {description}
            </DrawerDescription>
          ) : null}
          {children}
        </div>
      </DrawerContent>
    </Drawer>
  );
}
