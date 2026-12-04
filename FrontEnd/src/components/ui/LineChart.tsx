import {
  CartesianGrid,
  Line,
  LineChart as RechartsLineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { tokens } from "../../theme";

/** Recharts wrapper: metric line in primary, target line in gold. */
export function LineChart({
  data,
  metric,
  unit,
  target,
  domain,
}: {
  data: { t: string; value: number }[];
  metric: string;
  unit: string;
  target: number;
  domain: [number, number];
}) {
  return (
    <div
      className="h-64 w-full"
      role="img"
      aria-label={`${metric} over time, target ${target}${unit}`}
    >
      <ResponsiveContainer width="100%" height="100%">
        <RechartsLineChart
          data={data}
          margin={{ top: 16, right: 20, bottom: 4, left: -12 }}
        >
          <CartesianGrid
            stroke={tokens.line}
            strokeDasharray="3 3"
            vertical={false}
          />
          <XAxis
            dataKey="t"
            tick={{ fill: tokens.muted, fontSize: 11 }}
            tickLine={false}
            axisLine={{ stroke: tokens.line }}
            minTickGap={24}
          />
          <YAxis
            domain={domain}
            tick={{ fill: tokens.muted, fontSize: 11 }}
            tickLine={false}
            axisLine={false}
            width={56}
            tickFormatter={(value: number) => `${value}${unit}`}
          />
          <Tooltip
            contentStyle={{
              background: tokens.raised,
              border: `1px solid ${tokens.line}`,
              borderRadius: "6px",
              fontSize: "12px",
            }}
            labelStyle={{ color: tokens.muted }}
            itemStyle={{ color: tokens.ink }}
            formatter={(value) => [`${value}${unit}`, metric]}
          />
          <ReferenceLine
            y={target}
            stroke={tokens.gold}
            strokeDasharray="4 4"
            label={{
              value: `Target ${target}${unit}`,
              position: "insideTopRight",
              fill: tokens.gold,
              fontSize: 11,
            }}
          />
          <Line
            type="monotone"
            dataKey="value"
            name={metric}
            stroke={tokens.primary}
            strokeWidth={2}
            dot={false}
            activeDot={{ r: 4, fill: tokens.primary, stroke: tokens.canvas }}
            isAnimationActive={false}
          />
        </RechartsLineChart>
      </ResponsiveContainer>
    </div>
  );
}
