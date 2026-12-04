import { Button } from "./ui";
import { Sardar } from "./Sardar";

type DataStateKind = "loading" | "empty" | "error";

const mascotState = {
  loading: "working",
  empty: "idle",
  error: "droop",
} as const;

export function DataState({
  kind,
  title,
  description,
  onRetry,
}: {
  kind: DataStateKind;
  title: string;
  description: string;
  onRetry?: () => void;
}) {
  return (
    <div
      className="flex flex-col items-center justify-center px-4 py-16 text-center"
      role={kind === "error" ? "alert" : "status"}
      aria-live="polite"
    >
      <Sardar state={mascotState[kind]} size={128} decorative />
      <p className="mt-4 text-base font-medium">{title}</p>
      <p className="mt-1 max-w-md text-sm leading-6 text-muted">{description}</p>
      {onRetry && (
        <Button variant="secondary" className="mt-4" onClick={onRetry}>
          {kind === "error" ? "Retry" : "Check again"}
        </Button>
      )}
    </div>
  );
}
