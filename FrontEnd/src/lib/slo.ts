import type { SliReport } from "../mocks/types";

export interface SloMetrics {
  target: number;
  observedSli: number;
  errorBudgetRemaining: number;
  budgetConsumed: number;
  burnRate: number;
}

const clamp = (value: number, min: number, max: number) =>
  Math.min(Math.max(value, min), max);

/**
 * Derive the three headline numbers from the raw sample windows. Raising the
 * target tightens the budget and increases burn; the measured SLI is unaffected.
 */
export function computeSlo(
  report: SliReport,
  target = report.target
): SloMetrics {
  const allowedFailureRate = Math.max((100 - target) / 100, 0.000001);
  const shortFailureRate =
    report.shortWindow.failures / Math.max(report.shortWindow.requests, 1);
  const longFailureRate =
    report.longWindow.failures / Math.max(report.longWindow.requests, 1);
  const budgetUsed = longFailureRate / allowedFailureRate;

  return {
    target,
    observedSli: (1 - shortFailureRate) * 100,
    errorBudgetRemaining: clamp((1 - budgetUsed) * 100, 0, 100),
    budgetConsumed: budgetUsed * 100,
    burnRate: shortFailureRate / allowedFailureRate,
  };
}
