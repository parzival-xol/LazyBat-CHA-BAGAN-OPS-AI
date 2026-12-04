import type { PlatformHealth, Scenario } from "./mocks/types";

/**
 * API contract:
 *   GET /scenarios.json -> Scenario[]
 *   GET /health.json    -> PlatformHealth
 *
 * Set VITE_API_BASE_URL to point at another host; the default is the local
 * /api fixture served from public/.
 */
const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? "/api").replace(/\/+$/, "");

async function getJson<T>(path: string): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: { Accept: "application/json" },
  });

  if (!response.ok) {
    throw new Error(`API request failed with ${response.status}`);
  }

  return (await response.json()) as T;
}

export function fetchScenarios(): Promise<Scenario[]> {
  return getJson<Scenario[]>("/scenarios.json");
}

export function fetchHealth(): Promise<PlatformHealth> {
  return getJson<PlatformHealth>("/health.json");
}
