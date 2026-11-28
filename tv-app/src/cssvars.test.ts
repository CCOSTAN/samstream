import { readFileSync } from "node:fs";
import { beforeEach, describe, expect, it } from "vitest";
import { applyCssVariableFallback } from "./cssvars";

const CSS = `:root{--ink:#111;--gutter:110px;color:var(--ink)}
:root[data-theme=dark]{--ink:#eee}
.card{padding:0 var(--gutter);color:var( --ink )}`;

function styled(css: string): HTMLStyleElement {
  document.head.innerHTML = "";
  const style = document.createElement("style");
  style.textContent = css;
  document.head.appendChild(style);
  return style;
}

describe("applyCssVariableFallback", () => {
  let style: HTMLStyleElement;
  beforeEach(() => {
    style = styled(CSS);
  });

  it("writes the theme's own values, falling back to the default ones", () => {
    applyCssVariableFallback(document, "dark", false);
    expect(style.textContent).toContain(".card{padding:0 110px;color:#eee}");
    expect(style.textContent).not.toContain("var(");
  });

  it("uses the default values for the default theme", () => {
    applyCssVariableFallback(document, "light", false);
    expect(style.textContent).toContain("color:#111}");
  });

  it("leaves styles alone where the browser knows variables", () => {
    applyCssVariableFallback(document, "dark", true);
    expect(style.textContent).toBe(CSS);
  });

  it("resolves every variable of the app's stylesheet", () => {
    const app = styled(readFileSync("src/styles.css", "utf8"));
    for (const theme of ["light", "dark"]) {
      app.textContent = readFileSync("src/styles.css", "utf8");
      applyCssVariableFallback(document, theme, false);
      // Comments may mention var(); declarations must not keep one.
      const css = (app.textContent ?? "").replace(/\/\*[\s\S]*?\*\//g, "");
      expect(css.match(/var\([^)]*\)/g)).toBeNull();
    }
  });
});
