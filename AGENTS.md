# AGENTS.md

## UI / Design System (Quartz + ui-sdk)

- Before using `ui-sdk`, follow the `ui-sdk` skill if installed, and read `web/node_modules/@ui-sdk/react/docs/llms.txt` (or `node_modules/@ui-sdk/react/docs/llms.txt` inside `web/`).
- The frontend (`web/`) uses Next.js 16, React 19, Tailwind CSS v4, and the Quartz design system (`@/styles/quartz`) backed by `@ui-sdk/react` and `@ui-sdk/core`.
- Keep the root container wrapped with `data-style="quartz"` and `data-mode="dark"` (or `"light"`), and prefer Quartz components (`QuartzButton`, `QuartzField`, `QuartzInput`, `QuartzSelect`, `QuartzSwitch`, `QuartzCheckbox`, `QuartzBadge`, `QuartzAlert`, `QuartzCard`, `QuartzTabs`, `QuartzDialog`, `QuartzDrawer`).
