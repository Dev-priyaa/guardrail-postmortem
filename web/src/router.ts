export type Query = Record<string, string>;
export type Navigate = (hash: string, options?: { replace?: boolean }) => void;

export type AppRoute =
  | { name: "overview"; query: Query }
  | { name: "corpus"; query: Query }
  | { name: "scenario"; id: string; query: Query }
  | { name: "revisions"; query: Query }
  | { name: "revision-new"; query: Query }
  | { name: "revision"; id: string; query: Query }
  | { name: "new-experiment"; query: Query }
  | { name: "experiments"; query: Query }
  | { name: "experiment"; id: string; query: Query }
  | { name: "method-comparison"; query: Query }
  | { name: "comparison"; id: string; query: Query }
  | { name: "run"; id: string; query: Query }
  | { name: "about"; query: Query }
  | { name: "not-found"; path: string; query: Query };

function parseQuery(raw: string): Query {
  const params = new URLSearchParams(raw);
  const query: Query = {};
  for (const [key, value] of params.entries()) {
    query[key] = value;
  }
  return query;
}

function splitHash(hash: string): { path: string; query: Query } {
  const stripped = hash.replace(/^#/, "") || "/overview";
  const [pathPart, queryPart = ""] = stripped.split("?", 2);
  const normalized = pathPart.startsWith("/") ? pathPart : `/${pathPart}`;
  return { path: normalized.replace(/\/+$/, "") || "/overview", query: parseQuery(queryPart) };
}

export function parseRoute(hash: string): AppRoute {
  const { path, query } = splitHash(hash);
  const segments = path.split("/").filter(Boolean).map(decodeURIComponent);
  if (segments.length === 0 || (segments.length === 1 && segments[0] === "overview")) {
    return { name: "overview", query };
  }
  if (segments[0] === "corpus" && segments.length === 1) {
    return { name: "corpus", query };
  }
  if (segments[0] === "corpus" && segments[1] === "scenarios" && segments[2]) {
    return { name: "scenario", id: segments[2], query };
  }
  if (segments[0] === "revisions" && segments.length === 1) {
    return { name: "revisions", query };
  }
  if (segments[0] === "revisions" && segments[1] === "new") {
    return { name: "revision-new", query };
  }
  if (segments[0] === "revisions" && segments[1]) {
    return { name: "revision", id: segments[1], query };
  }
  if (segments[0] === "new-experiment") {
    return { name: "new-experiment", query };
  }
  if (segments[0] === "experiments" && segments.length === 1) {
    return { name: "experiments", query };
  }
  if (segments[0] === "experiments" && segments[1]) {
    return { name: "experiment", id: segments[1], query };
  }
  if (segments[0] === "method-comparison") {
    return { name: "method-comparison", query };
  }
  if (segments[0] === "comparisons" && segments[1]) {
    return { name: "comparison", id: segments[1], query };
  }
  if (segments[0] === "runs" && segments[1]) {
    return { name: "run", id: segments[1], query };
  }
  if (segments[0] === "about") {
    return { name: "about", query };
  }
  return { name: "not-found", path, query };
}

export function routeToHash(route: AppRoute): string {
  let path = "/overview";
  let query: Query = {};
  switch (route.name) {
    case "overview":
      path = "/overview";
      query = route.query;
      break;
    case "corpus":
      path = "/corpus";
      query = route.query;
      break;
    case "scenario":
      path = `/corpus/scenarios/${encodeURIComponent(route.id)}`;
      query = route.query;
      break;
    case "revisions":
      path = "/revisions";
      query = route.query;
      break;
    case "revision-new":
      path = "/revisions/new";
      query = route.query;
      break;
    case "revision":
      path = `/revisions/${encodeURIComponent(route.id)}`;
      query = route.query;
      break;
    case "new-experiment":
      path = "/new-experiment";
      query = route.query;
      break;
    case "experiments":
      path = "/experiments";
      query = route.query;
      break;
    case "experiment":
      path = `/experiments/${encodeURIComponent(route.id)}`;
      query = route.query;
      break;
    case "method-comparison":
      path = "/method-comparison";
      query = route.query;
      break;
    case "comparison":
      path = `/comparisons/${encodeURIComponent(route.id)}`;
      query = route.query;
      break;
    case "run":
      path = `/runs/${encodeURIComponent(route.id)}`;
      query = route.query;
      break;
    case "about":
      path = "/about";
      query = route.query;
      break;
    case "not-found":
      path = route.path;
      query = route.query;
      break;
  }
  const search = new URLSearchParams();
  for (const key of Object.keys(query).sort()) {
    const value = query[key];
    if (value !== undefined && value !== "") {
      search.set(key, value);
    }
  }
  const encoded = search.toString();
  return `#${path}${encoded ? `?${encoded}` : ""}`;
}

export function routeKey(route: AppRoute): string {
  return routeToHash(route);
}

export function withQuery(route: AppRoute, updates: Query): AppRoute {
  const nextQuery: Query = { ...route.query };
  for (const [key, value] of Object.entries(updates)) {
    if (value === "") {
      delete nextQuery[key];
    } else {
      nextQuery[key] = value;
    }
  }
  return { ...route, query: nextQuery } as AppRoute;
}

export function currentHash(): string {
  if (typeof window === "undefined") {
    return "#/overview";
  }
  return window.location.hash || "#/overview";
}

export const NAV_ITEMS: Array<{ label: string; href: string; section: string }> = [
  { label: "Overview", href: "#/overview", section: "overview" },
  { label: "Corpus", href: "#/corpus", section: "corpus" },
  { label: "Revisions", href: "#/revisions", section: "revisions" },
  { label: "New Experiment", href: "#/new-experiment", section: "new-experiment" },
  { label: "Experiments", href: "#/experiments", section: "experiments" },
  { label: "Method Comparison", href: "#/method-comparison", section: "method-comparison" },
  { label: "About", href: "#/about", section: "about" },
];

export function sectionForRoute(route: AppRoute): string {
  switch (route.name) {
    case "corpus":
    case "scenario":
      return "corpus";
    case "revisions":
    case "revision":
    case "revision-new":
      return "revisions";
    case "new-experiment":
      return "new-experiment";
    case "experiments":
    case "experiment":
      return "experiments";
    case "method-comparison":
      return "method-comparison";
    case "comparison":
    case "run":
      return "experiments";
    case "about":
      return "about";
    default:
      return "overview";
  }
}
