import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import App from "./App";

describe("App", () => {
  it("renders the offline lab shell without fabricated metrics", () => {
    const html = renderToStaticMarkup(<App />);
    expect(html).toContain("Guardrail Postmortem");
    expect(html).toContain("Local and offline");
    expect(html).toContain("Synthetic laboratory. No real agent or tool access.");
    expect(html).not.toContain("%");
  });
});
