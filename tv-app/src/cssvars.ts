// CSS custom properties arrived in Chromium 49; 2017 TVs (Tizen 3.0) run 47 and
// drop every declaration that uses var(), which leaves the app without colors.
// On those the stylesheets are rewritten with the theme's values. Variables are
// read from `:root` and `:root[data-theme=...]` only, so declare them there.

const ROOT_BLOCK = /:root(?:\[data-theme=["']?([\w-]+)["']?\])?\s*\{([^{}]*)\}/g;
const DECLARATION = /(--[\w-]+)\s*:\s*([^;]+)/g;
const REFERENCE = /var\(\s*(--[\w-]+)\s*\)/g;

/** The value of every root variable under `theme` (its own win over the default). */
function themeValues(css: string, theme: string): Record<string, string> {
  const base: Record<string, string> = {};
  const own: Record<string, string> = {};
  let block: RegExpExecArray | null;
  ROOT_BLOCK.lastIndex = 0;
  while ((block = ROOT_BLOCK.exec(css))) {
    const [, name, body] = block;
    if (name && name !== theme) continue;
    const target = name ? own : base;
    let declaration: RegExpExecArray | null;
    DECLARATION.lastIndex = 0;
    while ((declaration = DECLARATION.exec(body ?? ""))) {
      target[declaration[1]!] = declaration[2]!.trim();
    }
  }
  return { ...base, ...own };
}

export function resolveCssVariables(css: string, values: Record<string, string>): string {
  return css.replace(REFERENCE, (reference, name: string) => values[name] ?? reference);
}

export function supportsCssVariables(): boolean {
  return Boolean(window.CSS?.supports?.("color", "var(--probe)"));
}

/** Rewrite the page's styles for `theme`; a no-op where the browser needs no help. */
export function applyCssVariableFallback(
  doc: Document,
  theme: string,
  supported: boolean = supportsCssVariables(),
): void {
  if (supported) return;
  // A NodeList has no forEach before Chromium 51.
  const styles = Array.prototype.slice.call(doc.querySelectorAll("style")) as HTMLStyleElement[];
  const values = themeValues(styles.map((style) => style.textContent ?? "").join("\n"), theme);
  for (const style of styles) {
    style.textContent = resolveCssVariables(style.textContent ?? "", values);
  }
}
