"""Provider detection, model discovery, family-excluded ring & fixed-panel judge routing."""
from __future__ import annotations

import os
from collections.abc import Collection
from typing import Any

from md_harness.providers.anthropic_api import AnthropicProvider
from md_harness.providers.base import Provider, redact
from md_harness.providers.gemini_api import GeminiProvider
from md_harness.providers.mock import MockProvider
from md_harness.providers.openai_api import OpenAIProvider
from md_harness.providers.openai_compat import (
    OpenAICompatProvider,
    resolve_compat_api_key,
)
from md_harness.providers.xai_api import XAIProvider

FRONTIER_REGISTRY: dict[str, tuple[type[Provider], tuple[str, ...]]] = {
    "openai": (OpenAIProvider, ("OPENAI_API_KEY",)),
    "anthropic": (AnthropicProvider, ("ANTHROPIC_API_KEY",)),
    "gemini": (GeminiProvider, ("GEMINI_API_KEY", "GOOGLE_API_KEY")),
    "xai": (XAIProvider, ("XAI_API_KEY",)),
}


def build_provider_from_spec(spec: str, local_base_url: str | None = None) -> Provider:
    """Build a Provider instance from `provider/model` or `provider=model` notation."""
    sep = "=" if "=" in spec.partition("/")[0] else ("/" if "/" in spec else None)
    if not sep:
        raise ValueError(f"Expected 'provider/model' or 'provider=model', got {spec!r}")
    pname, model = spec.split(sep, 1)
    pname = pname.strip().lower()
    model = model.strip()
    if pname == "mock":
        return MockProvider(model=model, family=f"mock_{model}")
    if pname in FRONTIER_REGISTRY:
        cls, _ = FRONTIER_REGISTRY[pname]
        return cls(model)
    if pname in ("local", "ollama", "vllm", "open", "openrouter"):
        base_url = (
            local_base_url
            or os.environ.get("LOCAL_LLM_BASE_URL")
            or os.environ.get("OLLAMA_BASE_URL")
            or ("https://openrouter.ai/api/v1" if pname in ("open", "openrouter") else "http://localhost:11434/v1")
        )
        api_key = resolve_compat_api_key(base_url, pname)
        return OpenAICompatProvider(model=model, base_url=base_url, api_key=api_key, provider_name=pname)
    raise ValueError(f"Unknown provider prefix {pname!r} in {spec!r}")


def detect_providers(
    overrides: dict[str, str] | None = None,
    include_local: bool = True,
    local_base_url: str | None = None,
    list_models: bool = False,
    only: Collection[str] | None = None,
) -> tuple[list[Provider], dict[str, Any]]:
    """Re-read os.environ now; discover latest models; never fake missing providers."""
    overrides = overrides or {}
    provs: list[Provider] = []
    manifest: dict[str, Any] = {}

    for name, (cls, env_vars) in FRONTIER_REGISTRY.items():
        has_key = any(os.environ.get(v) for v in env_vars)
        if not has_key:
            manifest[name] = {"status": "not run (no key)", "env_var": " / ".join(env_vars)}
            continue
        if only is not None and name not in only:
            # The key stays usable for an explicit judge panel; the provider is not a subject.
            manifest[name] = {"status": "not a subject (--subjects)"}
            continue
        try:
            if name in overrides:
                model, avail = overrides[name], None
            else:
                model, avail = cls.discover()  # type: ignore[attr-defined]
            if not model:
                manifest[name] = {
                    "status": "error",
                    "reason": "no matching model in /models",
                    "available": (avail or [])[:25],
                }
                continue
            provs.append(cls(model))
            manifest[name] = {
                "status": "ran",
                "model": model,
                "discovered_from_models_list": name not in overrides,
                "available": avail or [],
            }
        except Exception as exc:  # noqa: BLE001 -- discovery errors belong in the manifest
            manifest[name] = {"status": "error", "reason": redact(str(exc))[:300]}

    # Optional open/local OpenAI-compatible provider
    if include_local:
        if "local" in overrides or "open" in overrides:
            key_name = "local" if "local" in overrides else "open"
            url = (
                local_base_url
                or os.environ.get("LOCAL_LLM_BASE_URL")
                or os.environ.get("OLLAMA_BASE_URL")
                or ("https://openrouter.ai/api/v1" if key_name == "open" else "http://localhost:11434/v1")
            )
            api_key = resolve_compat_api_key(url, key_name)
            p = OpenAICompatProvider(model=overrides[key_name], base_url=url, api_key=api_key, provider_name=key_name)
            provs.append(p)
            manifest[key_name] = {"status": "ran", "model": overrides[key_name], "base_url": url}
        else:
            try:
                local_p, local_m = OpenAICompatProvider.from_env(local_base_url)
            except Exception as exc:  # noqa: BLE001 -- isolate each provider discovery failure
                local_p, local_m = None, {"status": "error", "reason": redact(str(exc))[:300]}
            manifest["local_open"] = local_m
            if local_p is not None:
                provs.append(local_p)

    if list_models:
        for provider in provs:
            info = manifest.get(provider.name, manifest.get("local_open", {}))
            if info.get("discovered_from_models_list"):
                continue
            try:
                if isinstance(provider, OpenAICompatProvider):
                    _, available = provider.discover(provider.base, provider.api_key)
                else:
                    _, available = type(provider).discover()
                info["available"] = available
            except Exception as exc:  # noqa: BLE001 -- an inventory error must not replace an explicit pin
                info["inventory_error"] = redact(str(exc))[:300]
    return provs, manifest


def pick_grader_ring(target: Provider, candidates: list[Provider], hop: int = 1) -> Provider:
    """Ring assignment excluding target.family whenever any other family exists."""
    if not candidates:
        return target
    idx = candidates.index(target) if target in candidates else 0
    for step in range(hop, hop + len(candidates)):
        cand = candidates[(idx + step) % len(candidates)]
        if cand.family != target.family:
            return cand
    return target


def assign_grader_panels(
    subjects: list[Provider],
    fixed_panel: list[Provider] | None = None,
    dual_grader: bool = True,
    explicit_auditor: Provider | None = None,
    allow_self_grading: bool = False,
    allow_unassigned: bool = False,
) -> tuple[dict[str, list[Provider]], dict[str, Provider]]:
    """Assign (grader_panel_per_subject, auditor_per_subject) enforcing family exclusion.

    - Fixed panel mode: every subject is graded by the same panel, minus any judge
      from the subject's own family (unless excluding leaves zero judges).
    - Ring mode: primary = hop 1 non-target family; secondary = hop 2 non-target family
      (different from primary when >=3 families exist).
    """
    panels: dict[str, list[Provider]] = {}
    auditors: dict[str, Provider] = {}
    participants = [*subjects, *(fixed_panel or [])]
    if explicit_auditor:
        participants.append(explicit_auditor)
    single_family = len({p.family for p in participants}) == 1
    for subj in subjects:
        if explicit_auditor and explicit_auditor.family == subj.family and not allow_self_grading:
            raise ValueError(f"Explicit auditor {explicit_auditor.id} shares {subj.id}'s family. "
                             "Choose an independent auditor or opt in with --allow-self-grading.")
        if fixed_panel:
            eligible = [j for j in fixed_panel if j.family != subj.family]
            if not eligible and not (allow_self_grading and single_family):
                if allow_unassigned:
                    panels[subj.id] = []
                    if explicit_auditor:
                        auditors[subj.id] = explicit_auditor
                    continue
                raise ValueError(f"No independent judge in fixed panel for {subj.id}")
            panel = eligible or list(fixed_panel)
            panels[subj.id] = panel if dual_grader else panel[:1]
            if explicit_auditor is not None:
                auditors[subj.id] = explicit_auditor
            else:
                non_target = [j for j in fixed_panel if j.family != subj.family]
                auditors[subj.id] = non_target[-1] if non_target else panel[0]
        else:
            g1 = pick_grader_ring(subj, subjects, hop=1)
            if g1.family == subj.family and not (allow_self_grading and single_family):
                if allow_unassigned:
                    panels[subj.id] = []
                    if explicit_auditor:
                        auditors[subj.id] = explicit_auditor
                    continue
                raise ValueError(f"Configure an independent --judge-panel for {subj.id} or opt in with --allow-self-grading")
            panel = [g1]
            if dual_grader:
                g2 = pick_grader_ring(subj, subjects, hop=2)
                if g2.id != g1.id and g2.family != subj.family:
                    panel.append(g2)
            panels[subj.id] = panel
            if explicit_auditor is not None:
                auditors[subj.id] = explicit_auditor
            else:
                auditors[subj.id] = pick_grader_ring(subj, subjects, hop=2)
    return panels, auditors
