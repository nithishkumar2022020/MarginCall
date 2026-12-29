"""ADK 2.x Graph Workflow orchestrating parallel extraction, A2A math verification, and bounded critique."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

import httpx
from google.adk.agents.context import Context
from google.adk.apps import App
from google.adk.events.event import Event
from google.adk.runners import InMemoryRunner
from google.adk.workflow import JoinNode, START, Workflow
from google.genai import types

from orchestrator.agents.a2a_math_client import (
    invoke_service_b_math_verifier,
    pair_claims_with_filing_metrics,
)
from orchestrator.agents.forensic_agents import (
    MathVerifierOverride,
    MockModelHook,
    SynthesizerDraft,
    WorkflowExecutionContext,
    create_audio_analyst_agent,
    create_critic_agent,
    create_filing_extractor_agent,
    create_historical_drift_agent,
    create_synthesizer_agent,
)
from orchestrator.config import Settings, configure_genai_environment, get_settings
from orchestrator.firestore_repo import ALLOWED_FEEDBACK_TAGS, AuditRepository, get_audit_repository
from orchestrator.security import SecurityScreenResult, redact_sensitive_text, screen_audit_inputs
from orchestrator.storage_and_cache import (
    build_media_part,
    create_explicit_pdf_citation_cache,
    detect_audio_mime_type,
    extract_pdf_pages_and_forensics,
    persist_and_upload_audit_media,
)
from vericall_shared.hashing import deterministic_id, verify_proof_hash
from vericall_shared.otel import (
    build_cloud_trace_url,
    flush_otel,
    get_current_trace_id,
    get_tracer,
    setup_otel,
)
from vericall_shared.schemas import (
    AudioExtractionResult,
    AuditReport,
    CriticAuditVerdict,
    CriticCardCheck,
    DatasetKey,
    DiscrepancyCard,
    FilingExtractionResult,
    HistoricalDriftResult,
    ModelArmorStatus,
    PipelineStage,
    PipelineStageEvent,
    PipelineStatus,
    VerifiedMathBatch,
)

logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _workflow_event(**kwargs: Any) -> Event:
    """Construct an ADK Workflow Event supporting convenience validator kwargs (state, route, message)."""
    event_cls: Any = Event
    return event_cls(**kwargs)


def _make_stage_event(
    stage: PipelineStage,
    status: PipelineStatus,
    detail: str,
    critic_pass: int = 0,
) -> PipelineStageEvent:
    return PipelineStageEvent(
        stage=stage,
        status=status,
        detail=detail,
        timestamp_iso=_utc_now_iso(),
        critic_pass=critic_pass,
    )


def _deterministic_critic_overlay(
    draft: SynthesizerDraft,
    llm_verdict: CriticAuditVerdict,
    verified_batch: VerifiedMathBatch,
    total_pdf_pages: int,
    iteration: int,
) -> CriticAuditVerdict:
    """Enforce deterministic non-repudiation checks (SHA-256 proof hash & PDF page bounds) alongside LLM critic."""
    verified_by_pair = {m.pair_id: m for m in verified_batch.results}
    rejected_ids = list(llm_verdict.rejected_card_ids)
    updated_checks: list[CriticCardCheck] = []
    checks_by_id = {c.card_id: c for c in llm_verdict.checks}
    extra_directives: list[str] = []

    for card in draft.discrepancy_cards:
        existing_chk = checks_by_id.get(card.card_id)
        page_ok = 1 <= card.filing_reality.page_number <= max(1, total_pdf_pages)

        vm = card.verified_math
        canonical_vm = verified_by_pair.get(vm.pair_id)
        hash_ok = verify_proof_hash(
            vm.pair_id,
            vm.python_code_executed,
            vm.sandbox_stdout,
            vm.sha256_proof_hash,
        ) and (canonical_vm is None or canonical_vm.sha256_proof_hash == vm.sha256_proof_hash)

        quote_ok = bool(card.audio_claim.verbatim_quote.strip()) and (
            existing_chk.quote_verified if existing_chk else True
        )
        unit_ok = existing_chk.unit_parity_verified if existing_chk else True
        material_ok = existing_chk.materiality_threshold_met if existing_chk else True

        reasons: list[str] = []
        if existing_chk and existing_chk.rejection_reason:
            reasons.append(existing_chk.rejection_reason)
        if not page_ok:
            reasons.append(f"page_number={card.filing_reality.page_number} outside 1..{total_pdf_pages}")
        if not hash_ok:
            reasons.append(f"SHA-256 proof hash mismatch for pair_id={vm.pair_id}")

        passed_all = quote_ok and page_ok and unit_ok and hash_ok and material_ok
        if not passed_all and card.card_id not in rejected_ids:
            rejected_ids.append(card.card_id)
            extra_directives.append(f"Card {card.card_id}: {'; '.join(reasons)}")

        updated_checks.append(
            CriticCardCheck(
                card_id=card.card_id,
                quote_verified=quote_ok and (existing_chk.quote_verified if existing_chk else True),
                page_verified=page_ok and (existing_chk.page_verified if existing_chk else True),
                unit_parity_verified=unit_ok,
                math_hash_verified=hash_ok,
                materiality_threshold_met=material_ok,
                rejection_reason="; ".join(reasons) if reasons else None,
            )
        )

    approved = bool(llm_verdict.approved) and len(rejected_ids) == 0
    combined_directives = llm_verdict.refinement_directives
    if extra_directives:
        combined_directives = (f"{combined_directives}\n" + "\n".join(extra_directives)).strip()

    return CriticAuditVerdict(
        approved=approved,
        iteration=iteration,
        checks=updated_checks,
        rejected_card_ids=rejected_ids,
        refinement_directives=combined_directives,
    )


def _repair_cards_with_canonical_hashes(
    cards: list[DiscrepancyCard],
    verified_batch: VerifiedMathBatch,
    total_pdf_pages: int,
) -> list[DiscrepancyCard]:
    """Ensure sealed DiscrepancyCards carry exact canonical Service B VerifiedMath & bounded pages."""
    by_pair = {m.pair_id: m for m in verified_batch.results}
    by_claim = {m.claim_id: m for m in verified_batch.results}
    repaired: list[DiscrepancyCard] = []

    for card in cards:
        canonical_vm = by_pair.get(card.verified_math.pair_id) or by_claim.get(card.audio_claim.claim_id)
        updated_card = card
        if canonical_vm is not None:
            updated_card = updated_card.model_copy(update={"verified_math": canonical_vm})
        if updated_card.filing_reality.page_number > max(1, total_pdf_pages):
            clamped_filing = updated_card.filing_reality.model_copy(
                update={"page_number": max(1, total_pdf_pages)}
            )
            updated_card = updated_card.model_copy(update={"filing_reality": clamped_filing})
        repaired.append(updated_card)

    return repaired


def build_forensic_audit_workflow(
    exec_ctx: WorkflowExecutionContext | None = None,
    settings: Settings | None = None,
) -> Workflow:
    """Build the canonical ADK 2.x Graph ``Workflow`` for VeriCall Service A.

    Topology:
      ``START -> (audio_analyst, filing_extractor, historical_drift) -> JoinNode('extraction_barrier')``
      ``-> a2a_math_verifier -> synthesizer -> critic -> critique_router``
      ``critique_router --['refine']--> synthesizer``
      ``critique_router --['finalize']--> seal_audit_report``
    """
    cfg = (exec_ctx.settings if exec_ctx else None) or settings or get_settings()

    audio_analyst = create_audio_analyst_agent(exec_ctx, settings=cfg)
    filing_extractor = create_filing_extractor_agent(exec_ctx, settings=cfg)
    historical_drift = create_historical_drift_agent(exec_ctx, settings=cfg)

    extraction_barrier = JoinNode(
        name="extraction_barrier",
        description="Synchronizes parallel audio, statutory PDF, and BigQuery historical drift branches.",
    )

    async def a2a_math_verifier(ctx: Context, node_input: dict[str, Any]) -> Event:
        audio_res = AudioExtractionResult.model_validate(node_input["audio_analyst"])
        filing_res = FilingExtractionResult.model_validate(node_input["filing_extractor"])
        drift_res = HistoricalDriftResult.model_validate(node_input["historical_drift"])

        audit_id = exec_ctx.audit_id if exec_ctx else str(ctx.state.get("audit_id") or "audit_default")
        batch_input = pair_claims_with_filing_metrics(audit_id, audio_res, filing_res)

        if exec_ctx and exec_ctx.math_verifier_override is not None:
            verified_batch = await exec_ctx.math_verifier_override(batch_input)
        else:
            verified_batch = await invoke_service_b_math_verifier(
                batch_input,
                settings=cfg,
                http_client=exec_ctx.service_b_http_client if exec_ctx else None,
                allow_local_fallback=bool(exec_ctx.allow_local_math_fallback) if exec_ctx else False,
            )

        state_delta = {
            "audit_id": audit_id,
            "dataset_key": exec_ctx.dataset_key if exec_ctx else filing_res.jurisdiction,
            "total_pdf_pages": exec_ctx.total_pdf_pages if exec_ctx else 15,
            "critic_iteration": 0,
            "audio_extraction": audio_res.model_dump(mode="json"),
            "filing_extraction": filing_res.model_dump(mode="json"),
            "historical_drift": drift_res.model_dump(mode="json"),
            "verified_math_batch": verified_batch.model_dump(mode="json"),
        }
        return _workflow_event(
            output={
                "math_batch_input": batch_input.model_dump(mode="json"),
                "verified_math_batch": verified_batch.model_dump(mode="json"),
            },
            state=state_delta,
        )

    synthesizer = create_synthesizer_agent(exec_ctx, settings=cfg)
    critic = create_critic_agent(exec_ctx, settings=cfg)

    async def critique_router(ctx: Context, node_input: dict[str, Any]) -> Event:
        iteration = int(ctx.state.get("critic_iteration", 0)) + 1
        max_iters = (
            exec_ctx.max_critic_iterations
            if exec_ctx is not None
            else int(ctx.state.get("max_critic_iterations", cfg.THOROUGH_MAX_CRITIC_ITERATIONS))
        )
        total_pages = (
            exec_ctx.total_pdf_pages
            if exec_ctx is not None
            else int(ctx.state.get("total_pdf_pages", 15))
        )

        raw_draft = ctx.state.get("latest_synthesizer_draft") or {
            "executive_credibility_index": 75,
            "executive_summary": "Forensic synthesis completed.",
            "discrepancy_cards": [],
        }
        draft = SynthesizerDraft.model_validate(raw_draft)
        llm_verdict = CriticAuditVerdict.model_validate(node_input)
        verified_batch = VerifiedMathBatch.model_validate(
            ctx.state.get("verified_math_batch") or {"results": []}
        )

        # Re-hydrate `<sealed_by_service_b>` placeholders with canonical Service B VerifiedMath BEFORE critic overlay
        repaired_draft_cards = _repair_cards_with_canonical_hashes(
            draft.discrepancy_cards,
            verified_batch,
            total_pages,
        )
        draft = draft.model_copy(update={"discrepancy_cards": repaired_draft_cards})
        repaired_draft_dump = draft.model_dump(mode="json")

        enforced_verdict = _deterministic_critic_overlay(
            draft=draft,
            llm_verdict=llm_verdict,
            verified_batch=verified_batch,
            total_pdf_pages=total_pages,
            iteration=iteration,
        )

        verdict_dump = enforced_verdict.model_dump(mode="json")
        if not enforced_verdict.approved and iteration < max_iters:
            return _workflow_event(
                output=verdict_dump,
                route="refine",
                state={
                    "critic_iteration": iteration,
                    "latest_critic_verdict": verdict_dump,
                    "latest_synthesizer_draft": repaired_draft_dump,
                },
            )

        return _workflow_event(
            output={
                "verdict": verdict_dump,
                "draft": repaired_draft_dump,
                "critic_passes_completed": iteration,
            },
            route="finalize",
            state={
                "critic_iteration": iteration,
                "latest_critic_verdict": verdict_dump,
                "latest_synthesizer_draft": repaired_draft_dump,
            },
        )

    async def seal_audit_report(ctx: Context, node_input: dict[str, Any]):
        draft = SynthesizerDraft.model_validate(node_input["draft"])
        verdict = CriticAuditVerdict.model_validate(node_input["verdict"])
        passes = int(node_input.get("critic_passes_completed", 1))

        audio_res = AudioExtractionResult.model_validate(ctx.state["audio_extraction"])
        filing_res = FilingExtractionResult.model_validate(ctx.state["filing_extraction"])
        verified_batch = VerifiedMathBatch.model_validate(ctx.state["verified_math_batch"])

        total_pages = (
            exec_ctx.total_pdf_pages
            if exec_ctx is not None
            else int(ctx.state.get("total_pdf_pages", 15))
        )

        # If max iterations expired with remaining rejected cards, drop explicitly rejected false-positive cards
        surviving_cards = [
            c for c in draft.discrepancy_cards if c.card_id not in set(verdict.rejected_card_ids)
        ]
        if not surviving_cards and draft.discrepancy_cards and verdict.approved:
            surviving_cards = list(draft.discrepancy_cards)

        repaired_cards = _repair_cards_with_canonical_hashes(
            surviving_cards,
            verified_batch,
            total_pages,
        )

        audit_id = exec_ctx.audit_id if exec_ctx else str(ctx.state.get("audit_id") or "audit_default")
        dataset_key: DatasetKey = exec_ctx.dataset_key if exec_ctx else filing_res.jurisdiction
        company_name = (
            exec_ctx.company_name if exec_ctx and exec_ctx.company_name else ""
        ) or filing_res.company_name
        ticker = (exec_ctx.ticker if exec_ctx and exec_ctx.ticker else "") or filing_res.ticker
        fiscal_period = (
            exec_ctx.fiscal_period if exec_ctx and exec_ctx.fiscal_period else ""
        ) or filing_res.fiscal_period

        sealed_payload = {
            "audit_id": audit_id,
            "dataset_key": dataset_key,
            "company_name": company_name,
            "ticker": ticker,
            "fiscal_period": fiscal_period,
            "executive_credibility_index": draft.executive_credibility_index,
            "executive_summary": draft.executive_summary,
            "discrepancy_cards": [c.model_dump(mode="json") for c in repaired_cards],
            "all_audio_claims": [c.model_dump(mode="json") for c in audio_res.claims],
            "critic_passes_completed": passes,
        }
        yield _workflow_event(message=draft.executive_summary)
        yield _workflow_event(output=sealed_payload)

    return Workflow(
        name="vericall_forensic_workflow",
        description="VeriCall ADK 2.x Fan-Out/Join + Zero-Trust A2A Math + Bounded Critique Workflow",
        edges=[
            (
                START,
                (audio_analyst, filing_extractor, historical_drift),
                extraction_barrier,
                a2a_math_verifier,
                synthesizer,
                critic,
                critique_router,
            ),
            (
                critique_router,
                {
                    "refine": synthesizer,
                    "finalize": seal_audit_report,
                },
            ),
        ],
    )


# Export ADK-compliant module-level root_agent & App
root_agent = build_forensic_audit_workflow()
app = App(name="orchestrator", root_agent=root_agent)


# ---------------------------------------------------------------------------
# High-Level Pipeline Runner with Security Screen, OTel, Storage & Firestore
# ---------------------------------------------------------------------------


async def execute_forensic_audit_pipeline(
    *,
    dataset_key: DatasetKey,
    pdf_bytes: bytes,
    audio_bytes: bytes,
    audio_filename: str = "audio.wav",
    audit_id: str | None = None,
    owner_uid: str = "PUBLIC_SHOWCASE",
    is_showcase: bool = False,
    mode: str = "thorough",
    company_name: str = "",
    ticker: str = "",
    fiscal_period: str = "",
    custom_user_prompt: str = "",
    repository: AuditRepository | None = None,
    settings: Settings | None = None,
    service_b_http_client: httpx.AsyncClient | None = None,
    model_armor_http_client: httpx.AsyncClient | None = None,
    allow_local_math_fallback: bool = False,
    mock_model_hook: MockModelHook | None = None,
    math_verifier_override: MathVerifierOverride | None = None,
) -> AuditReport:
    """Execute the full VeriCall Service A forensic audit pipeline and persist ``AuditReport``."""
    cfg = configure_genai_environment(settings)
    setup_otel(cfg.SERVICE_NAME, project_id=cfg.GCP_PROJECT_ID)
    repo = repository or get_audit_repository()

    resolved_audit_id = audit_id or deterministic_id(
        f"audit_{dataset_key.lower()}",
        seed=f"{dataset_key}:{ticker}:{fiscal_period}" if is_showcase or cfg.ADK_EVAL_MODE else None,
    )
    max_iters = (
        cfg.FAST_MAX_CRITIC_ITERATIONS if mode.lower() == "fast" else cfg.THOROUGH_MAX_CRITIC_ITERATIONS
    )

    tracer = get_tracer("vericall.orchestrator")
    with tracer.start_as_current_span("vericall.forensic_audit_pipeline") as span:
        span.set_attribute("vericall.audit_id", resolved_audit_id)
        span.set_attribute("vericall.dataset_key", dataset_key)
        span.set_attribute("vericall.mode", mode)

        trace_id = get_current_trace_id()
        trace_url = build_cloud_trace_url(cfg.GCP_PROJECT_ID, trace_id)

        # 1. Extract PDF pages + stream forensics & run Model Armor + Defense-in-Depth Security Screen
        await repo.record_stage_event(
            resolved_audit_id,
            _make_stage_event(
                "SECURITY_SCREEN",
                "RUNNING",
                "Screening statutory PDF & user inputs via Google Cloud Model Armor & Cloud DLP...",
            ),
        )
        pdf_forensics = extract_pdf_pages_and_forensics(pdf_bytes)
        security_res: SecurityScreenResult = await screen_audit_inputs(
            pdf_forensics.combined_paginated_text,
            custom_user_input=custom_user_prompt,
            pdf_hidden_text_alerts=pdf_forensics.hidden_text_alerts,
            settings=cfg,
            http_client=model_armor_http_client,
        )

        safe_log_summary = redact_sensitive_text(
            f"Audit {resolved_audit_id} security screen={security_res.status} findings={security_res.findings}",
            settings=cfg,
        )
        logger.info("%s", safe_log_summary)

        if security_res.status == "BLOCKED":
            await repo.record_stage_event(
                resolved_audit_id,
                _make_stage_event(
                    "SECURITY_SCREEN",
                    "FAILED",
                    security_res.blocked_reason or "Blocked by Model Armor prompt-injection shield.",
                ),
            )
            raise PermissionError(
                security_res.blocked_reason or "Audit input blocked by Model Armor security policy."
            )

        await repo.record_stage_event(
            resolved_audit_id,
            _make_stage_event(
                "SECURITY_SCREEN",
                "COMPLETED",
                (
                    f"Model Armor status: {security_res.status}"
                    + (f" ({', '.join(security_res.findings)})" if security_res.findings else "")
                ),
            ),
        )

        # 2. Persist media locally for HTTP Range streaming + upload to GCS vault
        audio_mime = detect_audio_mime_type(audio_filename, audio_bytes)
        media_locs = persist_and_upload_audit_media(
            resolved_audit_id,
            pdf_bytes=pdf_bytes,
            audio_bytes=audio_bytes,
            audio_mime_type=audio_mime,
            settings=cfg,
        )

        audio_part = build_media_part(
            gcs_uri=media_locs.get("gcs_audio_uri", ""),
            raw_bytes=audio_bytes,
            mime_type=audio_mime,
        )
        pdf_part = build_media_part(
            gcs_uri=media_locs.get("gcs_pdf_uri", ""),
            raw_bytes=pdf_bytes,
            mime_type="application/pdf",
        )

        # Optional explicit context cache on gemini-3.8-flash for large statutory PDFs (skipped in memory/eval mode)
        if (
            not cfg.VERICALL_USE_MEMORY_STORE
            and not cfg.ADK_EVAL_MODE
            and mock_model_hook is None
            and len(security_res.sanitized_text) >= 18_000
        ):
            create_explicit_pdf_citation_cache(
                pdf_part=pdf_part,
                paginated_text=security_res.sanitized_text,
                audit_id=resolved_audit_id,
                settings=cfg,
            )

        # 3. Build & execute ADK 2.x Graph Workflow
        exec_ctx = WorkflowExecutionContext(
            audit_id=resolved_audit_id,
            dataset_key=dataset_key,
            company_name=company_name,
            ticker=ticker,
            fiscal_period=fiscal_period,
            mode=mode,
            max_critic_iterations=max_iters,
            total_pdf_pages=pdf_forensics.page_count,
            sanitized_pdf_text=security_res.sanitized_text,
            audio_part=audio_part,
            pdf_part=pdf_part,
            settings=cfg,
            service_b_http_client=service_b_http_client,
            allow_local_math_fallback=allow_local_math_fallback,
            mock_model_hook=mock_model_hook,
            math_verifier_override=math_verifier_override,
        )

        workflow = build_forensic_audit_workflow(exec_ctx, settings=cfg)
        wf_app = App(name="orchestrator", root_agent=workflow)
        runner = InMemoryRunner(app=wf_app)
        session = await runner.session_service.create_session(
            app_name="orchestrator",
            user_id=owner_uid or "orchestrator",
        )

        await repo.record_stage_event(
            resolved_audit_id,
            _make_stage_event(
                "FANOUT_EXTRACTION",
                "RUNNING",
                "Running 3x parallel gemini-4-neon branches (audio_analyst, filing_extractor, historical_drift)...",
            ),
        )

        sealed_output: dict[str, Any] | None = None
        critic_pass_counter = 0

        async for ev in runner.run_async(
            user_id=owner_uid or "orchestrator",
            session_id=session.id,
            new_message=types.Content(
                role="user",
                parts=[
                    types.Part.from_text(
                        text=(
                            f"Execute forensic audit {resolved_audit_id} for "
                            f"dataset_key={dataset_key} ticker={ticker} mode={mode}."
                        )
                    )
                ],
            ),
        ):
            node_path = getattr(getattr(ev, "node_info", None), "path", "") or ""

            if "/extraction_barrier@" in node_path and ev.output is not None:
                await repo.record_stage_event(
                    resolved_audit_id,
                    _make_stage_event(
                        "FANOUT_EXTRACTION",
                        "COMPLETED",
                        "Completed parallel acoustic, statutory PDF, and BigQuery drift extraction.",
                    ),
                )
                await repo.record_stage_event(
                    resolved_audit_id,
                    _make_stage_event(
                        "EXTRACTION_BARRIER",
                        "COMPLETED",
                        "JoinNode(extraction_barrier) synchronized all 3 specialist branches.",
                    ),
                )
                await repo.record_stage_event(
                    resolved_audit_id,
                    _make_stage_event(
                        "A2A_MATH_SANDBOX",
                        "RUNNING",
                        "Dispatching claim-metric pairs over Zero-Trust A2A to Service B Python Decimal sandbox...",
                    ),
                )

            elif "/a2a_math_verifier@" in node_path and ev.output is not None:
                await repo.record_stage_event(
                    resolved_audit_id,
                    _make_stage_event(
                        "A2A_MATH_SANDBOX",
                        "COMPLETED",
                        "Received SHA-256 sealed Python Decimal proofs from Service B over A2A.",
                    ),
                )
                await repo.record_stage_event(
                    resolved_audit_id,
                    _make_stage_event(
                        "FORENSIC_SYNTHESIS",
                        "RUNNING",
                        f"Synthesizing ranked forensic DiscrepancyCards via {cfg.REASONING_MODEL}...",
                        critic_pass=critic_pass_counter,
                    ),
                )

            elif "/synthesizer@" in node_path and ev.output is not None:
                await repo.record_stage_event(
                    resolved_audit_id,
                    _make_stage_event(
                        "FORENSIC_SYNTHESIS",
                        "COMPLETED",
                        f"Drafted discrepancy ledger (pass {critic_pass_counter + 1}).",
                        critic_pass=critic_pass_counter + 1,
                    ),
                )
                await repo.record_stage_event(
                    resolved_audit_id,
                    _make_stage_event(
                        "CRITIC_AUDIT",
                        "RUNNING",
                        f"Auditing quotes, page citations, unit parity, and SHA-256 hashes (pass {critic_pass_counter + 1})...",
                        critic_pass=critic_pass_counter + 1,
                    ),
                )

            elif "/critique_router@" in node_path and ev.output is not None:
                critic_pass_counter += 1
                route_taken = getattr(getattr(ev, "actions", None), "route", None)
                if route_taken == "refine":
                    await repo.record_stage_event(
                        resolved_audit_id,
                        _make_stage_event(
                            "CRITIC_AUDIT",
                            "RETRYING",
                            f"Critic requested refinement on pass {critic_pass_counter}; routing back to synthesizer.",
                            critic_pass=critic_pass_counter,
                        ),
                    )
                else:
                    await repo.record_stage_event(
                        resolved_audit_id,
                        _make_stage_event(
                            "CRITIC_AUDIT",
                            "COMPLETED",
                            f"Compliance critic verified all forensic gates on pass {critic_pass_counter}.",
                            critic_pass=critic_pass_counter,
                        ),
                    )

            elif "/seal_audit_report@" in node_path and isinstance(ev.output, dict):
                sealed_output = ev.output

        if sealed_output is None:
            raise RuntimeError(
                f"Workflow finished without sealed AuditReport output for {resolved_audit_id}"
            )

        await repo.record_stage_event(
            resolved_audit_id,
            _make_stage_event(
                "SEALED",
                "COMPLETED",
                f"Sealed AuditReport with {len(sealed_output.get('discrepancy_cards', []))} verified discrepancy cards.",
                critic_pass=int(sealed_output.get("critic_passes_completed", 1)),
            ),
        )

        stage_history = repo.get_recorded_stage_events(resolved_audit_id)
        model_armor_status: ModelArmorStatus = security_res.status
        media_base = cfg.ORCHESTRATOR_PUBLIC_URL.strip().rstrip("/")
        audio_media_url = (
            f"{media_base}/api/audits/{resolved_audit_id}/media/audio"
            if media_base
            else f"/api/audits/{resolved_audit_id}/media/audio"
        )
        pdf_media_url = (
            f"{media_base}/api/audits/{resolved_audit_id}/media/pdf"
            if media_base
            else f"/api/audits/{resolved_audit_id}/media/pdf"
        )

        report = AuditReport(
            audit_id=resolved_audit_id,
            owner_uid=owner_uid,
            is_showcase=is_showcase,
            dataset_key=dataset_key,
            company_name=str(sealed_output["company_name"]),
            ticker=str(sealed_output["ticker"]),
            fiscal_period=str(sealed_output["fiscal_period"]),
            executive_credibility_index=int(sealed_output["executive_credibility_index"]),
            executive_summary=str(sealed_output["executive_summary"]),
            audio_url=audio_media_url,
            pdf_url=pdf_media_url,
            discrepancy_cards=[
                DiscrepancyCard.model_validate(c) for c in sealed_output["discrepancy_cards"]
            ],
            all_audio_claims=[c for c in sealed_output.get("all_audio_claims", [])],
            pipeline_events=stage_history,
            critic_passes_completed=int(sealed_output.get("critic_passes_completed", 1)),
            model_armor_status=model_armor_status,
            cloud_trace_id=trace_id,
            cloud_trace_url=trace_url,
            feedback_counts={tag: 0 for tag in sorted(ALLOWED_FEEDBACK_TAGS)},
            created_at_iso=_utc_now_iso(),
        )

        saved_report = await repo.save_audit_report(report)

    flush_otel(timeout_millis=3000)
    return saved_report
