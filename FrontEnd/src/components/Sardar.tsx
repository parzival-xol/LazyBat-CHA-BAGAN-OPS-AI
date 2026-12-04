import type { MascotState } from "../mocks/types";
import { cn } from "./ui";

export function Sardar({
  state = "idle",
  size = 120,
  decorative = false,
  className,
}: {
  state?: MascotState;
  size?: number;
  decorative?: boolean;
  className?: string;
}) {
  return (
    <svg
      className={cn("sardar", state, className)}
      viewBox="0 0 120 140"
      width={size}
      height={(size * 140) / 120}
      role={decorative ? undefined : "img"}
      aria-hidden={decorative || undefined}
      aria-label={decorative ? undefined : "Sardar, the tree-robot assistant"}
    >
      <ellipse cx="60" cy="130" rx="26" ry="5" fill="var(--mascot-shadow)" opacity=".25" />
      <g className="sway">
        <rect x="46" y="112" width="12" height="14" rx="6" fill="var(--mascot-trunk)" />
        <rect x="62" y="112" width="12" height="14" rx="6" fill="var(--mascot-trunk)" />
        <rect x="42" y="66" width="36" height="52" rx="12" fill="var(--mascot-trunk)" />
        <rect x="49" y="76" width="22" height="18" rx="6" fill="var(--canvas)" />
        <circle className="eye" cx="56" cy="85" r="2.6" fill="var(--ok)" />
        <circle className="eye" cx="64" cy="85" r="2.6" fill="var(--ok)" />
        <g className="wave">
          <path
            d="M78 92 Q92 90 100 78"
            stroke="var(--mascot-trunk)"
            strokeWidth="5"
            fill="none"
            strokeLinecap="round"
          />
          <ellipse
            cx="103"
            cy="75"
            rx="6"
            ry="3.5"
            fill="var(--mascot-leaf-light)"
            transform="rotate(-50 103 75)"
          />
        </g>
        <g className="canopy">
          <circle cx="60" cy="44" r="26" fill="var(--mascot-leaf-deep)" />
          <circle cx="40" cy="56" r="17" fill="var(--primary)" />
          <circle cx="80" cy="56" r="17" fill="var(--primary)" />
          <circle cx="56" cy="38" r="10" fill="var(--mascot-leaf-light)" opacity=".7" />
        </g>
        <line
          x1="60"
          y1="20"
          x2="60"
          y2="8"
          stroke="var(--mascot-trunk)"
          strokeWidth="3"
          strokeLinecap="round"
        />
        <ellipse
          cx="66"
          cy="7"
          rx="7"
          ry="3.5"
          fill="var(--gold)"
          transform="rotate(-25 66 7)"
        />
      </g>
    </svg>
  );
}
