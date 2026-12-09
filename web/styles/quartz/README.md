# Quartz Design Style (Drop-in `@ui-sdk/react` Components)

Built on `@ui-sdk/react` + `@ui-sdk/core` primitives with Light & Dark modes.

## Drop-in Setup

1. Ensure `@ui-sdk/react` and `@ui-sdk/core` are installed in your React 19+ / Next.js project.
2. Copy the `styles/quartz` folder into your project.
3. Import the stylesheets once in your global CSS or app entry:
   ```css
   @import "./styles/quartz/tokens.css";
   @import "./styles/quartz/components.css";
   ```
4. Wrap your app or section with `data-style="quartz"` and `data-mode="dark"` or `data-mode="light"`.
