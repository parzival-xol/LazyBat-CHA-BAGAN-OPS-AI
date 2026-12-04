"""Serve synthetic post-rollback metrics for the local Prometheus stack."""
import argparse
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def render(report, error_rate):
    execution = next((e for e in report.get("audit_trail", [])
                      if e["event"] == "simulated_rollback_executed"), None)
    if not execution:
        raise ValueError("Execute the report in simulation before starting telemetry.")
    elapsed = max(0, (datetime.now(timezone.utc) -
                      datetime.fromisoformat(execution["recorded_at"])).total_seconds())
    total = int(elapsed*100)
    labels = dict(report_id=str(report["report_id"]), service="payments-api", source="gateway-edge")
    requests = dict(labels, is_canary="false", mesh_rejected="false", attempt_number="1")
    def metric(name, attributes, value):
        label_text = ",".join(k+"="+json.dumps(v) for k,v in attributes.items())
        return name+"{"+label_text+"} "+str(value)
    lines = ["# TYPE http_requests_total counter", metric("http_requests_total", requests, total),
             "# TYPE http_requests_errors_total counter",
             metric("http_requests_errors_total", requests, int(total*error_rate)),
             "# TYPE incident_simulated_configuration gauge"]
    for field, value in report["simulation"]["configuration"].items():
        lines.append(metric("incident_simulated_configuration", dict(labels, field=field), int(value)))
    return "\n".join(lines)+"\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="scenario-f.sqlite3")
    parser.add_argument("--report-id", required=True, type=int)
    parser.add_argument("--port", default=9108, type=int)
    parser.add_argument("--error-rate", default=0.0006, type=float)
    args = parser.parse_args()
    if not 0 <= args.error_rate <= 1:
        parser.error("--error-rate must be between zero and one")
    def read_metrics():
        # Read-only connection avoids creating a database on a misspelled path.
        from pathlib import Path
        uri = Path(args.db).resolve().as_uri()+"?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            row = db.execute("SELECT body FROM reports WHERE rowid=?", (args.report_id,)).fetchone()
        if row is None:
            raise ValueError("Report not found.")
        return render(json.loads(row[0]), args.error_rate)
    read_metrics()
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/metrics":
                self.send_error(404)
                return
            try:
                body = read_metrics().encode()
            except (ValueError, OSError, sqlite3.Error):
                self.send_error(503, "Simulation telemetry unavailable")
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4")
            self.end_headers()
            self.wfile.write(body)
    print(f"Synthetic simulation telemetry on port {args.port}. Press Ctrl+C to stop.", flush=True)
    with ThreadingHTTPServer(("0.0.0.0", args.port), Handler) as server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
