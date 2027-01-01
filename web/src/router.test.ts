import { describe, expect, it } from "vitest";
import { parseRoute, routeToHash, withQuery } from "./router";

describe("router", () => {
  it("parses default and nested routes with query state", () => {
    expect(parseRoute("")).toEqual({ name: "overview", query: {} });
    expect(parseRoute("#/corpus?family=S01&split=dev&labeled=1")).toEqual({
      name: "corpus",
      query: { family: "S01", split: "dev", labeled: "1" },
    });
    expect(parseRoute("#/corpus/scenarios/s01-agenda-01?return=%2Fcorpus%3Ffamily%3DS01")).toEqual(
      {
        name: "scenario",
        id: "s01-agenda-01",
        query: { return: "/corpus?family=S01" },
      },
    );
    expect(parseRoute("#/revisions/rev-abc")).toEqual({
      name: "revision",
      id: "rev-abc",
      query: {},
    });
    expect(parseRoute("#/revisions/new")).toEqual({ name: "revision-new", query: {} });
    expect(parseRoute("#/missing/path")).toEqual({
      name: "not-found",
      path: "/missing/path",
      query: {},
    });
  });

  it("round-trips routes and preserves query state when updating filters", () => {
    const route = parseRoute("#/corpus?family=S01&sort=title");
    const updated = withQuery(route, { family: "", split: "dev" });
    expect(updated).toEqual({
      name: "corpus",
      query: { sort: "title", split: "dev" },
    });
    expect(routeToHash(updated)).toBe("#/corpus?sort=title&split=dev");
    expect(parseRoute(routeToHash(updated))).toEqual(updated);
  });
});
