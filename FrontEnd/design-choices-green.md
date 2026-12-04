# Cha-Bagan Ops AI: UI design choices (green tea-garden theme)

Reference: https://sentry.io for structure (dark developer tool, issue list then detail page, clear status colors).
Theme: a Sylhet tea garden. Deep forest greens, soft leaf tones, and one friendly tree-robot mascot that replaces Sentry's robot illustration.
Goal: calm, easy on the eyes during a long incident, and cheap to build.

## Earlier project choices carried forward

The Toge AI admin work (`C:/WorkSpace/togi/botx-admin`, including the admin theme
plan and tiger-agent design master) supplies the operational patterns: one shared
shell and token system, compact navigation, reusable panels, semantic status
badges, separate accent fills and readable text, and short transitions that
respect reduced motion. Its commerce-specific screens and tiger palette are not
part of this incident tool. Its marketing performance claims are not evidence
for this product.

The Stayvia hotel work (`C:/WorkSpace/iobytes-HotelDemo-1/stayvia`, README and
`css/theme.css`) supplies the calm forest-green/natural-tone direction, generous
spacing, responsive controls and an unmistakable primary action. Apply that
clarity to review and approval. Hotel photography, booking heroes and editorial
display typography do not belong in dense telemetry or command forms. Retain
the current UI font and monospace evidence. The hotel's demo font is not copied.

These are design sources and decisions, not a claim that every pattern has
already been implemented or accessibility-certified in the connected dashboard.

### Entry page

The application should open directly to **Incidents**. Operators arrive to
investigate and act; a marketing landing page adds a step. Keep setup, system
health and architecture explanations in their appropriate views and repository
documentation. A separate public showcase can be added only if there is a real
audience for it; it is not part of this operational flow.

> All hex values are chosen by eye for this theme. Check contrast on your own screen and adjust if something looks too bright or too dim.

---

## 1. Concept link

The challenge story: in a tea garden the **sardar** runs the daily work and the **owner** makes the big decisions. The UI follows that.

- The mascot is **Sardar**, a small tree-robot. It stands for the AI agent: it works, waits, and asks.
- The human operator is the owner. Approve, Edit, Reject and the kill switch are always the owner's buttons.

---

## 2. What to keep from Sentry, what to change

| Keep | Change for this theme |
|---|---|
| Dark canvas, one accent color | Purple becomes leaf green |
| Incident list then detail with tabs | Same layout, unchanged |
| Colored severity badges, monospace evidence | Same, with softer status colors |
| One illustration with personality | Robot becomes the tree-robot mascot |
| Compact tables | Same |

Drop: gradients, photos, hero videos, light mode, custom icon sets.

---

## 3. Color tokens (dark forest theme)

| Token | Hex | Used for |
|---|---|---|
| `canvas` | `#0F1D17` | Page background (deep forest) |
| `surface` | `#162A21` | Cards, panels, tables |
| `raised` | `#1D3629` | Hovered rows, selected tab, inputs |
| `line` | `#2C4A39` | Borders and dividers |
| `ink` | `#E6F0E8` | Main text |
| `muted` | `#9DB5A5` | Labels, timestamps, secondary text |
| `primary` | `#5DB887` | Buttons, links, active tab (tea-leaf green) |
| `primary-hover` | `#7BCB9F` | Hover state |
| `on-primary` | `#0B1510` | Text on primary buttons (high contrast) |
| `gold` | `#E3C26B` | Rare highlight only (tea gold): mascot details, one key number |

Status colors. Each is always shown with a text label and an icon, because green is also the brand color:

| Meaning | Hex | Where |
|---|---|---|
| Critical | `#F0645F` | SEV-1, burn rate fired, blocked by a guard |
| Warning | `#F2B544` | SEV-2, held for approval, needs review |
| OK | `#8FE3B5` | Verified, recovered, allowed (shown with a check icon) |
| Info | `#6BB8D6` | SEV-3, simulated, informational |
| Unknown | `#9DB5A5` | UNATTRIBUTED, NEEDS_REVIEW |

Mascot-only colors: trunk `#7A5C45`, leaves `#3E9B6E`, `#5DB887`, `#86D3A5`, screen `#0F1D17`, eyes `#8FE3B5`.

---

## 4. Typography

- Interface: Rubik (Google Fonts), weights 400, 500, 600. Fallback `system-ui, sans-serif`.
- Code and evidence: `ui-monospace, "Roboto Mono", monospace` for commit hashes, YAML diffs, log lines, trace IDs.
- Scale: 12px (tables, labels), 14px (body), 16px (panel titles), 20px (page title).
- Sentence case everywhere. Lines under 80 characters.

---

## 5. Layout

Same as the Sentry-style plan: a fixed left sidebar, a top bar, and a content area with four tabs.

```
+----------+--------------------------------------------------------+
| Logo     | Scenario [A v]  Role [SRE v]   Autonomy L2    [Kill]   |
| Incidents+--------------------------------------------------------+
| History  | INC-0042  ledger-service pool collapsed       [SEV-1]  |
| Health   | [Observe] [Attribute] [Decide] [Verify]                |
|          +--------------------------------------------------------+
|  small   |   Panel content                                        |
|  swaying |                                                        |
|  trees   |                                                        |
+----------+--------------------------------------------------------+
```

- Text left-aligned, numbers right-aligned in tables. 8px spacing grid.
- Radius: 6px on controls, 10px on panels. Borders 1px `line`, no shadows.

---

## 6. Where trees and the mascot appear (and where they don't)

Moderate by design. Judges must read data, not watch trees.

| Place | What | Motion |
|---|---|---|
| Sidebar bottom | 2 or 3 small trees, different sizes | Slow sway, offset delays |
| Empty state ("No incidents yet. Pick a scenario to replay.") | Large Sardar mascot | Idle: sway, blink, wave one branch |
| Agent running (Observe, Attribute, Decide stages working) | Small Sardar next to the stage name | Working: faster wiggle |
| Blocked or failed (guard refused, model output rejected) | Small Sardar, drooped | Still, canopy lowered |
| Verified recovery | Sardar idle, a few leaves float up once | One short effect, then stop |
| Data panels, tables, charts | Nothing | No decoration |

Mascot states: `idle`, `working`, `droop`. Switch by adding a class to the SVG.

---

## 7. Mascot: Sardar, the tree-robot

A tree with a rounded robot body: leafy canopy, a small screen face with two eyes, a branch arm that waves, short root feet, and an antenna with a leaf.

### 7.1 SVG (paste into a React component or HTML)

```html
<svg class="sardar idle" viewBox="0 0 120 140" width="120" height="140"
     role="img" aria-label="Sardar, the tree-robot assistant">
  <ellipse cx="60" cy="130" rx="26" ry="5" fill="#000" opacity=".25"/>
  <g class="sway">
    <!-- feet -->
    <rect x="46" y="112" width="12" height="14" rx="6" fill="#7A5C45"/>
    <rect x="62" y="112" width="12" height="14" rx="6" fill="#7A5C45"/>
    <!-- body -->
    <rect x="42" y="66" width="36" height="52" rx="12" fill="#7A5C45"/>
    <!-- screen face -->
    <rect x="49" y="76" width="22" height="18" rx="6" fill="#0F1D17"/>
    <circle class="eye" cx="56" cy="85" r="2.6" fill="#8FE3B5"/>
    <circle class="eye" cx="64" cy="85" r="2.6" fill="#8FE3B5"/>
    <!-- waving branch arm -->
    <g class="wave">
      <path d="M78 92 Q92 90 100 78" stroke="#7A5C45" stroke-width="5"
            fill="none" stroke-linecap="round"/>
      <ellipse cx="103" cy="75" rx="6" ry="3.5" fill="#86D3A5"
               transform="rotate(-50 103 75)"/>
    </g>
    <!-- canopy -->
    <g class="canopy">
      <circle cx="60" cy="44" r="26" fill="#3E9B6E"/>
      <circle cx="40" cy="56" r="17" fill="#5DB887"/>
      <circle cx="80" cy="56" r="17" fill="#5DB887"/>
      <circle cx="56" cy="38" r="10" fill="#86D3A5" opacity=".7"/>
    </g>
    <!-- antenna with leaf -->
    <line x1="60" y1="20" x2="60" y2="8" stroke="#7A5C45" stroke-width="3"
          stroke-linecap="round"/>
    <ellipse cx="66" cy="7" rx="7" ry="3.5" fill="#E3C26B"
             transform="rotate(-25 66 7)"/>
  </g>
</svg>
```

### 7.2 CSS (`mascot.css`)

```css
.sardar .sway {
  transform-box: view-box;
  transform-origin: 60px 118px;
  animation: sway 4.5s ease-in-out infinite;
}
.sardar .eye {
  transform-box: fill-box;
  transform-origin: center;
  animation: blink 5s infinite;
}
.sardar .wave {
  transform-box: view-box;
  transform-origin: 78px 92px;
  animation: wave 3s ease-in-out infinite;
}

@keyframes sway  { 0%,100% { transform: rotate(-2deg); } 50% { transform: rotate(2deg); } }
@keyframes blink { 0%,92%,100% { transform: scaleY(1); } 95% { transform: scaleY(.1); } }
@keyframes wave  { 0%,100% { transform: rotate(0deg); } 50% { transform: rotate(-14deg); } }

/* agent is working: quicker, busier */
.sardar.working .sway { animation-duration: 1.8s; }
.sardar.working .wave { animation-duration: 0.9s; }

/* blocked or failed: stops swaying, canopy droops */
.sardar.droop .sway   { animation: none; transform: rotate(-4deg); }
.sardar.droop .wave   { animation: none; }
.sardar.droop .canopy { transform: translateY(4px); }
.sardar.droop .eye    { transform: scaleY(.5); }

@media (prefers-reduced-motion: reduce) {
  .sardar *, .tree * { animation: none !important; }
}
```

### 7.3 Small background tree (sidebar)

```html
<svg class="tree" viewBox="0 0 40 60" width="40" height="60" aria-hidden="true">
  <g class="tree-sway">
    <rect x="18" y="32" width="5" height="24" rx="2.5" fill="#7A5C45"/>
    <circle cx="20" cy="22" r="14" fill="#3E9B6E"/>
    <circle cx="12" cy="28" r="9"  fill="#5DB887"/>
    <circle cx="29" cy="28" r="9"  fill="#5DB887"/>
  </g>
</svg>
```

```css
.tree .tree-sway {
  transform-box: view-box;
  transform-origin: 20px 56px;
  animation: sway 5s ease-in-out infinite;
}
.tree:nth-child(2) .tree-sway { animation-delay: -1.5s; }
.tree:nth-child(3) .tree-sway { animation-delay: -3s; }
```

### 7.4 Floating leaves (empty state only, max 3)

```css
.leaf {
  position: absolute; width: 10px; height: 6px; border-radius: 6px 0;
  background: #86D3A5; opacity: .0;
  animation: drift 9s ease-in infinite;
}
.leaf:nth-child(2) { left: 30%; animation-delay: -3s; }
.leaf:nth-child(3) { left: 60%; animation-delay: -6s; }
@keyframes drift {
  0%   { transform: translate(0,-10px) rotate(0);     opacity: 0; }
  15%  { opacity: .7; }
  100% { transform: translate(24px,120px) rotate(160deg); opacity: 0; }
}
```

---

## 8. Panels (unchanged requirements, new look)

- **Observe:** three StatCards (SLI, error budget remaining, burn rate), exclusions table, four-tier burn ladder, editable SLO field.
- **Attribute:** cause card (object, field, old to new, commit), evidence links, ruled-out alternatives, state badge.
- **Decide:** plan table (ladder level, idempotency, reversible, blast radius) and the safety chain checklist. This is the most important screen to polish.
- **Verify:** indicator chart with the target line, "Cause removed" and "Symptom resolved" rows, a Close button that stays disabled until recovery is verified.
- **History:** timeline of audit events and agent steps. **Health:** worker, queue, two API instances, three alerts.

Chart colors: line in `primary`, target line in `gold`, failing area in `critical` at low opacity.

---

## 9. Components (nine only)

`Badge`, `Panel`, `StatCard`, `DataTable`, `CodeBlock`, `Button`, `Tabs`, `Timeline`, `LineChart` (Recharts), plus `Sardar` and `SidebarTrees` for the theme. Icons: Lucide only (leaf, check, shield, alert-triangle).

---

## 10. Words in the UI

- Say what happened and what to do: "Rollback blocked. A human changed this 22 minutes ago. Approval required."
- Keep the same verb through the flow: Approve gives "Approved" in the history.
- Errors name the cause: "Model output rejected: unknown evidence ID."
- Mascot speech, one short line at most, in empty and error states only: "Nothing burning. Pick a scenario to replay."

---

## 11. Accessibility floor

- Text contrast at least 4.5:1 (check `muted` on `surface`).
- Status always has text and an icon, never color alone (green is the brand color, so this matters).
- Visible focus ring: 2px `primary` outline.
- All animation stops under `prefers-reduced-motion`.
- Mascot and trees are decorative or labeled with `aria-label`; they never carry information alone.

---

## 12. Tailwind setup

```js
export default {
  content: ["./index.html", "./src/**/*.{js,jsx,ts,tsx}"],
  theme: {
    extend: {
      colors: {
        canvas: "#0F1D17", surface: "#162A21", raised: "#1D3629",
        line: "#2C4A39", ink: "#E6F0E8", muted: "#9DB5A5",
        primary: "#5DB887", "primary-hover": "#7BCB9F", "on-primary": "#0B1510",
        gold: "#E3C26B",
        critical: "#F0645F", warn: "#F2B544", ok: "#8FE3B5", info: "#6BB8D6",
      },
      fontFamily: {
        sans: ["Rubik", "system-ui", "sans-serif"],
        mono: ["ui-monospace", "Roboto Mono", "monospace"],
      },
      borderRadius: { panel: "10px", control: "6px" },
    },
  },
};
```

---

## 13. Build order and time budget

| Hours | Task |
|---|---|
| 0 to 1 | Agree on JSON shapes with the backend; set up Vite, Tailwind, tokens |
| 1 to 3 | Layout shell, sidebar, top bar, Badge, Panel, StatCard, DataTable |
| 3 to 6 | Observe and Attribute panels with mock data |
| 6 to 9 | Decide panel and safety chain checklist |
| 9 to 11 | Verify panel, incident list, History tab |
| 11 to 12 | Mascot, sidebar trees, empty state (paste the code above; about 1 hour) |
| 12 to 16 | Connect to the real API |
| 16 to 19 | Health tab, kill switch, error states, mascot states wired to agent status |
| 19 to 22 | README screenshots, demo rehearsal, bug fixes only |

Do the mascot after the Decide panel works. If time runs short, keep only the idle mascot in the empty state and the sidebar trees.

**Demo order:** scenario A (full chain), F (refuses to revert a human change), Q (injection ignored).
