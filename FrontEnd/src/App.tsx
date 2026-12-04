import { useCallback, useEffect, useState, type ReactNode } from "react";
import { AlertTriangle, WifiOff } from "lucide-react";
import {
  Navigate,
  NavLink,
  Route,
  Routes,
  useLocation,
  useNavigate,
} from "react-router-dom";
import { fetchHealth, fetchScenarios } from "./api";
import type { PlatformHealth, Scenario, ScenarioId } from "./mocks";
import { Sidebar } from "./components/Sidebar";
import { TopBar, type Role } from "./components/TopBar";
import { Button, cn } from "./components/ui";
import { DataState } from "./components/DataState";
import { IncidentList } from "./views/IncidentList";
import { IncidentDetail } from "./views/IncidentDetail";
import { HistoryView } from "./views/HistoryView";
import { HealthView } from "./views/HealthView";
import { Styleguide } from "./views/Styleguide";

const pages = [
  { to: "/incidents", label: "Incidents" },
  { to: "/history", label: "History" },
  { to: "/health", label: "Health" },
];

const SNAPSHOT_KEY = "cha-bagan:last-snapshot:v1";

interface Snapshot {
  scenarios: Scenario[];
  health: PlatformHealth;
  savedAt: string;
}

function readSnapshot(): Snapshot | null {
  try {
    const raw = window.localStorage.getItem(SNAPSHOT_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<Snapshot>;
    if (
      !Array.isArray(parsed.scenarios) ||
      !parsed.health ||
      typeof parsed.savedAt !== "string"
    ) {
      return null;
    }
    return parsed as Snapshot;
  } catch {
    return null;
  }
}

function saveSnapshot(snapshot: Snapshot) {
  try {
    window.localStorage.setItem(SNAPSHOT_KEY, JSON.stringify(snapshot));
  } catch {
    // A full or unavailable cache must not break the screen.
  }
}

export default function App() {
  const navigate = useNavigate();
  const location = useLocation();
  const [initialSnapshot] = useState<Snapshot | null>(readSnapshot);
  const [scenarios, setScenarios] = useState<Scenario[] | null>(
    initialSnapshot?.scenarios ?? null
  );
  const [health, setHealth] = useState<PlatformHealth | null>(
    initialSnapshot?.health ?? null
  );
  const [loading, setLoading] = useState(true);
  const [apiError, setApiError] = useState<string | null>(null);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(
    initialSnapshot ? new Date(initialSnapshot.savedAt) : null
  );
  const [scenarioId, setScenarioId] = useState<ScenarioId | null>(
    initialSnapshot?.scenarios[0]?.id ?? null
  );
  const [tab, setTab] = useState("observe");
  const [role, setRole] = useState<Role>("SRE");
  const [kill, setKill] = useState(false);
  const [closed, setClosed] = useState<Record<string, boolean>>({});
  const [requests, setRequests] = useState<Record<string, boolean>>({});
  const [rejections, setRejections] = useState<Record<string, boolean>>({});

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const [nextScenarios, nextHealth] = await Promise.all([
        fetchScenarios(),
        fetchHealth(),
      ]);
      const savedAt = new Date();
      setScenarios(nextScenarios);
      setHealth(nextHealth);
      setLastUpdated(savedAt);
      setApiError(null);
      saveSnapshot({
        scenarios: nextScenarios,
        health: nextHealth,
        savedAt: savedAt.toISOString(),
      });
    } catch {
      setApiError("The API is unreachable. Retry to reconnect.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  useEffect(() => {
    if (!scenarios?.length) return;
    if (!scenarioId || !scenarios.some((scenario) => scenario.id === scenarioId)) {
      setScenarioId(scenarios[0].id);
    }
  }, [scenarios, scenarioId]);

  const match = location.pathname.match(/^\/incidents\/([^/]+)$/);
  const detailId = match?.[1];
  const detailScenario = detailId
    ? scenarios?.find((scenario) => scenario.id === detailId)
    : undefined;

  useEffect(() => {
    if (detailScenario && detailScenario.id !== scenarioId) {
      setScenarioId(detailScenario.id);
    }
  }, [detailScenario, scenarioId]);

  const hasSnapshot = Boolean(scenarios && health);
  const readOnly = Boolean(apiError && hasSnapshot);
  const selectedScenario =
    detailScenario ??
    scenarios?.find((scenario) => scenario.id === scenarioId) ??
    scenarios?.[0];

  const openScenario = (id: ScenarioId) => {
    setScenarioId(id);
    setTab("observe");
    navigate(`/incidents/${id}`);
  };

  const lastUpdatedLabel = lastUpdated
    ? lastUpdated.toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit",
      })
    : "the last successful load";

  let content: ReactNode;
  if (!hasSnapshot) {
    content = loading || !apiError ? (
      <DataState
        kind="loading"
        title="Sardar is reading the garden"
        description="Fetching the latest scenarios and platform health."
      />
    ) : (
      <DataState
        kind="error"
        title="Sardar cannot reach the API"
        description={apiError}
        onRetry={() => void loadData()}
      />
    );
  } else if (scenarios && scenarios.length === 0) {
    content = (
      <DataState
        kind="empty"
        title="The garden is quiet"
        description="The API returned no incidents. Sardar is watching; new incidents will appear here."
        onRetry={() => void loadData()}
      />
    );
  } else {
    content = (
      <Routes>
        <Route path="/" element={<Navigate to="/incidents" replace />} />
        <Route
          path="/incidents"
          element={
            <IncidentList
              scenarios={scenarios ?? []}
              closed={closed}
              onOpen={openScenario}
            />
          }
        />
        <Route
          path="/incidents/:scenarioId"
          element={
            detailScenario ? (
              <IncidentDetail
                key={detailScenario.id}
                scenario={detailScenario}
                tab={tab}
                onTab={setTab}
                closed={Boolean(closed[detailScenario.id])}
                kill={kill}
                role={role}
                readOnly={readOnly}
                requested={Boolean(requests[detailScenario.id])}
                rejected={Boolean(rejections[detailScenario.id])}
                onBack={() => navigate("/incidents")}
                onClose={() =>
                  setClosed((prev) => ({ ...prev, [detailScenario.id]: true }))
                }
                onRequestApproval={() =>
                  setRequests((prev) => ({ ...prev, [detailScenario.id]: true }))
                }
                onReject={() =>
                  setRejections((prev) => ({
                    ...prev,
                    [detailScenario.id]: true,
                  }))
                }
              />
            ) : (
              <Navigate to="/incidents" replace />
            )
          }
        />
        <Route
          path="/history"
          element={
            selectedScenario ? (
              <HistoryView scenario={selectedScenario} />
            ) : (
              <Navigate to="/incidents" replace />
            )
          }
        />
        <Route
          path="/health"
          element={<HealthView health={health!} kill={kill} />}
        />
        <Route
          path="/styleguide"
          element={<Styleguide scenario={selectedScenario} />}
        />
        <Route path="*" element={<Navigate to="/incidents" replace />} />
      </Routes>
    );
  }

  return (
    <div className="min-h-screen">
      <Sidebar />

      <div className="flex min-h-screen flex-col lg:pl-60">
        <TopBar
          scenarios={scenarios ?? []}
          scenarioId={selectedScenario?.id ?? null}
          onScenario={openScenario}
          role={role}
          onRole={setRole}
          kill={kill}
          onKill={() => setKill((value) => !value)}
          readOnly={readOnly}
        />

        <nav
          className="flex gap-1 border-b border-line px-4 py-2 lg:hidden"
          aria-label="Main"
        >
          {pages.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              className={({ isActive }) =>
                cn(
                  "rounded-control px-3 py-2 text-xs",
                  isActive
                    ? "bg-surface font-medium text-ink"
                    : "text-muted hover:text-ink"
                )
              }
            >
              {item.label}
            </NavLink>
          ))}
        </nav>

        {readOnly && (
          <div
            className="flex flex-wrap items-center gap-2 border-b border-warn/40 bg-warn/10 px-4 py-2 text-xs leading-5 text-ink md:px-6"
            role="status"
            aria-live="polite"
          >
            <WifiOff size={14} className="shrink-0 text-warn" aria-hidden="true" />
            <span>
              <span className="font-semibold">Read-only.</span> The API is
              unreachable. Showing the last data from {lastUpdatedLabel}.
            </span>
            <Button
              variant="secondary"
              className="ml-auto"
              onClick={() => void loadData()}
            >
              Retry
            </Button>
          </div>
        )}

        {kill && (
          <div className="flex items-center gap-2 border-b border-critical/40 bg-critical/10 px-6 py-2 text-xs text-critical">
            <AlertTriangle size={14} aria-hidden="true" />
            Kill switch engaged. Sardar is halted; no action will run until the
            owner resumes.
          </div>
        )}

        <main className="mx-auto w-full max-w-[1280px] flex-1 px-6 py-6">
          {content}
        </main>
      </div>
    </div>
  );
}
