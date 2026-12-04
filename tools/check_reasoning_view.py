"""Check the served decision view against a persisted, real Ollama incident."""
import argparse
import json

from playwright.sync_api import expect, sync_playwright


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("incident", type=int)
    parser.add_argument("--url", default="http://127.0.0.1:5173")
    parser.add_argument("--channel", default="msedge")
    args = parser.parse_args()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=args.channel)
        page = browser.new_page(viewport={"width": 1366, "height": 768})
        url = args.url.rstrip("/")
        response = page.request.get(f"{url}/api/incidents/{args.incident}")
        assert response.ok, response.status
        report = response.json()
        run = report["reasoning"]
        assert report["scenario"] == "F" and run["adapter"] == "llm"
        assert run["status"] == "COMPLETE" and not run.get("fallback")
        comparison = run["comparison"]
        action = comparison["recommendation"]
        recommended = next(o for o in comparison["options"] if o["action"] == action)
        holds = run["input"]["approval_holds"]
        assert {"human_recency", "emergency_change"} <= {h["guard"] for h in holds}
        page.goto(url)
        expect(page.get_by_role("heading", name="Incidents", exact=True)).to_be_visible()
        page.goto(f"{url}/incidents/{args.incident}?tab=decide")
        panel = page.locator("section").filter(has=page.get_by_role("heading", name="Recovery decision", exact=True))
        expect(panel.get_by_role("heading", name=f"Recommended \u00b7 {action.replace('_',' ')}")).to_be_in_viewport()
        evidence = run["input"]["evidence"]
        for key, value in evidence.items():
            if key.startswith("change:"):
                expect(panel.get_by_text(value["field"].split(".")[-1], exact=True)).to_be_in_viewport()
                if value.get("is_emergency"):
                    expect(panel.get_by_text(value["message"], exact=False)).to_be_in_viewport()
        expect(panel.get_by_text("pending-queue overflows.", exact=False)).to_be_in_viewport()
        expect(panel.get_by_text("Restoring the previous queue limit", exact=False)).to_be_in_viewport()
        for hold in holds:
            expect(panel.get_by_text(hold["reason"], exact=True)).to_be_in_viewport()
        expect(panel.get_by_text("No remediation executed", exact=True)).to_be_in_viewport()
        assert report["executed"] is False
        if report["state"] == "ESCALATED":
            expect(panel.get_by_text("Escalated after timeout", exact=True)).to_be_in_viewport()
            expect(panel.get_by_text("Approval timed out", exact=False)).to_be_visible()
        elif report["state"] == "AWAITING_APPROVAL":
            expect(panel.get_by_text("Awaiting human approval", exact=True)).to_be_in_viewport()
        panel.get_by_text("Read the exact reasoning and cited evidence").click()
        expect(panel.get_by_text(recommended["rationale"], exact=True).first).to_be_visible()
        evidence_id = recommended["evidence_ids"][0]
        panel.get_by_text(evidence_id, exact=True).first.click()
        assert json.loads(panel.locator("pre:visible").first.inner_text()) == run["input"]["evidence"][evidence_id]
        print(json.dumps(dict(incident=args.incident, model=run["model"], recommendation=action,
                              state=report["state"], executed=report["executed"],
                              rationale=recommended["rationale"], holds=holds,
                              inspected_evidence=evidence_id), indent=2))
        browser.close()


if __name__ == "__main__":
    main()

