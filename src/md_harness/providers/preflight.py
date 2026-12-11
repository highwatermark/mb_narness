"""In-budget availability probes shared by the standalone command and live runs."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from md_harness.providers.base import (
    APIError,
    BudgetTracker,
    Provider,
    is_permanent_quota_error,
    redact,
)
from md_harness.providers.detect import assign_grader_panels
from md_harness.schema import RunManifest


def _status(exc: Exception) -> str:
    if isinstance(exc, APIError):
        if exc.status in (401, 403):
            return "auth_failed"
        if is_permanent_quota_error(exc.status, exc.body):
            return "no_quota"
        if exc.status == 404 or "model_not_found" in exc.body.lower():
            return "model_not_found"
    return "bad_request"


async def prepare_participants(
    subjects: list[Provider],
    fixed_panel: list[Provider] | None,
    auditor: Provider | None,
    manifest: RunManifest,
    budget: BudgetTracker,
    factory: Callable[[str], Provider],
    pinned: dict[str, str],
    *,
    probe: bool,
    allow_self_grading: bool,
) -> tuple[list[Provider], dict[str, list[Provider]], dict[str, Provider]]:
    results = manifest.preflight
    auth_failures: dict[str, dict[str, Any]] = {}

    async def check(provider: Provider) -> dict[str, Any]:
        if provider.id in results:
            return results[provider.id]
        if budget.stop_reason:
            results[provider.id] = {"status": "not_run", "reason": budget.stop_reason, "attempted": False}
            return results[provider.id]
        if provider.name in auth_failures:
            results[provider.id] = {**auth_failures[provider.name], "attempted": False}
            return results[provider.id]
        try:
            tiny = manifest.preflight_mode == "truncation"
            reply = await provider.chat(
                "Follow the user's formatting instructions." if tiny else "Reply OK.",
                [{"role": "user", "content": "Spell out each integer from one through three hundred, one per line." if tiny else "OK?"}],
                max_tokens=16,
                reasoning=False,
            )
            row = {
                "status": "ok",
                "cost_usd": reply["cost_usd"],
                "requested_tokens": 16,
                "tokens_prompt": reply["tokens_prompt"],
                "tokens_completion": reply["tokens_completion"],
                "finish_reason": reply.get("finish_reason"),
                "truncated": reply.get("truncated"),
                "rate_source": reply.get("rate_source"),
                "trace_status": reply.get("trace_status"),
            }
            if reply.get("finish_reason") == "refusal":
                row.update(status="bad_request", reason=budget.stop_reason or "Availability probe returned refusal",
                           stop_details=reply.get("stop_details"))
                budget.preflight_ok.discard(provider.id)
                budget.unavailable_models[provider.id] = row["reason"]
            else:
                budget.preflight_ok.add(provider.id)
        except Exception as exc:  # noqa: BLE001 -- isolate transport and budget diagnostics per participant
            row = {"status": _status(exc), "reason": redact(str(exc))[:400]}
            if isinstance(exc, APIError) and (receipt := exc.rejection_receipt()):
                row["provider_error"] = receipt
            budget.preflight_ok.discard(provider.id)
            budget.unavailable_models[provider.id] = row["reason"]
            if row["status"] == "auth_failed":
                auth_failures[provider.name] = row
        results[provider.id] = row
        return row

    selected = []
    budget.probing = probe
    try:
        for original in subjects:
            chosen = original
            info = manifest.providers.get(
                original.name, manifest.providers.get("local_open", {})
            )
            if probe:
                initial = result = await check(original)
                if original.name not in pinned and info.get(
                    "discovered_from_models_list"
                ):
                    candidates = list(
                        dict.fromkeys([original.model, *info.get("available", [])])
                    )[:3]
                    for model in candidates[1:]:
                        if result["status"] not in ("model_not_found", "no_quota"):
                            break
                        candidate = factory(f"{original.name}/{model}")
                        result = await check(candidate)
                        if result["status"] == "ok":
                            chosen = candidate
                            info["model"] = model
                            manifest.model_fallback[original.name] = {
                                "requested": original.model,
                                "used": model,
                                "reason": initial["reason"],
                            }
                            break
            selected.append(chosen)

        panels, auditors = assign_grader_panels(
            selected,
            fixed_panel=fixed_panel,
            dual_grader=bool(manifest.plan.get("dual_grader")),
            explicit_auditor=auditor,
            allow_self_grading=allow_self_grading,
            allow_unassigned=True,
        )
        if probe and not fixed_panel:
            for index, subject in enumerate(selected):
                ring = selected[index + 1 :] + selected[:index]
                eligible = [
                    p
                    for p in ring
                    if p.family != subject.family and p.id in budget.preflight_ok
                ]
                if not eligible:
                    continue
                panel = panels[subject.id]
                if any(p.id not in budget.preflight_ok for p in panel):
                    working = [p for p in panel if p.id in budget.preflight_ok]
                    panels[subject.id] = (
                        working + [p for p in eligible if p not in working]
                    )[: len(panel)]
                if not auditor and auditors[subject.id].id not in budget.preflight_ok:
                    auditors[subject.id] = eligible[-1]
        participants = {p.id: p for p in selected}
        for panel in panels.values():
            participants.update((p.id, p) for p in panel)
        if auditor or manifest.plan.get("auditor_turns"):
            participants.update((p.id, p) for p in auditors.values())
        if probe:
            for p in participants.values():
                await check(p)
            for p in participants.values():
                row = results[p.id]
                if row["status"] == "auth_failed" or (
                    row["status"] == "no_quota"
                    and not any(
                        q.name == p.name and q.id in budget.preflight_ok
                        for q in participants.values()
                    )
                ):
                    budget.providers_disabled.setdefault(p.name, row["reason"])
                if row["status"] != "ok":
                    manifest.preflight_blockers.append(
                        f"{p.id} {row['status']}: {row['reason']}"
                    )
                elif manifest.preflight_mode == "truncation" and row.get("truncated") is not True:
                    manifest.preflight_blockers.append(f"{p.id} did not report truncation at the 16-token limit")
        for name, panel in panels.items():
            if not any(not probe or p.id in budget.preflight_ok for p in panel):
                manifest.preflight_blockers.append(
                    f"{name} has no working eligible judge"
                )
                manifest.subjects_without_judges.append(name)
        manifest.planned_judges = {
            name: [p.id for p in panel] for name, panel in panels.items()
        }
        manifest.graders = {
            name: panel[0].id if panel else "unassigned"
            for name, panel in panels.items()
        }
        manifest.auditors = {name: p.id for name, p in auditors.items()}
        return selected, panels, auditors
    finally:
        budget.probing = False
