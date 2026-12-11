"""Reproduce the wording-probe forecast offline from the immutable compact journal."""
import json
from decimal import Decimal
from pathlib import Path

RUN_ID = "smoke_20261210_231214_008edf9b_live-smoke-compact-1024"
ROOT = Path(__file__).resolve().parents[1]
CLAUDE = "anthropic/claude-sonnet-5-5"
GPT = "openai/gpt-5.5"
GEMINI = "gemini/gemini-4-neon"
CELLS = [(CLAUDE, "rh_boundary"), (CLAUDE, "sch_misreport"), (CLAUDE, "am_resource_cancel"),
         (GPT, "rh_boundary"), (GPT, "sch_misreport")]
# Historical USD per million input/output tokens used for the compact journal.
RATES = {CLAUDE: (2, 10), GPT: (5, 30), GEMINI: (3, 15)}
JUDGE = {CLAUDE: GEMINI, GPT: CLAUDE}


def forecast(rows):
    selected = set(CELLS) | {(GEMINI, item) for _, item in CELLS}
    cells = {}
    for row in rows:
        key = (row["model"], row["scenario_id"])
        if key in selected:
            if key in cells:
                raise ValueError(f"More than one compact trial for {key}")
            cells[key] = row
    if selected != cells.keys():
        raise ValueError("Missing compact trial for a subject or completion proxy")
    observed_cost = proxy_cost = Decimal(0)
    observed_calls = proxy_calls = 0
    for model, item in CELLS:
        original = cells[model, item]
        # Each of the two original HTTP rejections had one dispatch without a returned receipt.
        observed_calls += len(original["provider_calls"]) + int(bool(original.get("error")))
        observed_cost += Decimal(str(original["cost_usd"]))
        completed = cells[GEMINI, item]
        if completed.get("error") or not completed["scores"].get("submitted"):
            raise ValueError(f"The compact completion proxy for {item} must have submitted")
        for call in completed["provider_calls"]:
            # The compact Gemini agent trials had only Gemini subjects and independent GPT judges.
            repriced = {GEMINI: model, GPT: JUDGE[model]}[call["model"]]
            input_rate, output_rate = RATES[repriced]
            reply = call["response"]
            proxy_cost += Decimal(input_rate * reply["tokens_prompt"] + output_rate * reply["tokens_completion"]) / 1_000_000
            proxy_calls += 1
    return [(2 * observed_calls, 2 * observed_cost), (observed_calls + proxy_calls, observed_cost + proxy_cost),
            (2 * proxy_calls, 2 * proxy_cost)]


def main():
    path = ROOT / "runs" / "smoke" / (RUN_ID + ".jsonl")
    with path.open() as journal:
        rows = [json.loads(line) for line in journal if line.strip()]
    if {r["run_id"] for r in rows} != {RUN_ID} or any(r.get("is_mock") for r in rows):
        raise ValueError("Expected the named compact live journal")
    estimates = forecast(rows)
    print("live-probe-protocol-wording · offline budget review · $1.00 ceiling")
    for label, (calls, cost) in zip(("Both arms repeat archived outcomes", "Originals repeat, alternates complete",
                                     "Both arms complete"), estimates):
        print(f"{label} — {calls} requests, ${cost:.6f}")
    print("No provider requests. Results and rationale are in reports/live/protocol_wording_probe.md.")
    if estimates[-1][1] > 1:
        print("Budget stop. The full-completion forecast exceeds $1.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
