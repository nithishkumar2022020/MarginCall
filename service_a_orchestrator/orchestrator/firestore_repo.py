"""Firestore persistence repository for AuditReport, live pipeline stage events, and feedback tags."""

from __future__ import annotations

import asyncio
import importlib
import logging
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException, status

from orchestrator.config import Settings, get_settings
from vericall_shared.schemas import AuditReport, PipelineStageEvent

logger = logging.getLogger(__name__)

ALLOWED_FEEDBACK_TAGS: frozenset[str] = frozenset(
    {
        "Sharpest Density",
        "Clearer Audio Cue",
        "Better Math Proof",
    }
)


class AuditRepository:
    """Persists sealed & in-flight AuditReports to Firestore with clean in-memory test fallback."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._memory_audits: dict[str, dict[str, Any]] = {}
        self._memory_stage_events: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)
        self._firestore_client: Any | None = None

    @property
    def use_memory_only(self) -> bool:
        return bool(self.settings.VERICALL_USE_MEMORY_STORE)

    def _get_firestore_client(self) -> Any | None:
        if self.use_memory_only:
            return None
        if self._firestore_client is not None:
            return self._firestore_client
        try:
            firestore: Any = importlib.import_module("google.cloud.firestore")

            self._firestore_client = firestore.Client(project=self.settings.GCP_PROJECT_ID)
            return self._firestore_client
        except Exception as exc:
            logger.warning("Firestore client unavailable, falling back to memory store: %s", exc)
            return None

    # ------------------------------------------------------------------
    # Pub/Sub for SSE (/api/audits/{audit_id}/stream)
    # ------------------------------------------------------------------

    def subscribe(self, audit_id: str) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=128)
        self._subscribers[audit_id].add(queue)
        return queue

    def unsubscribe(self, audit_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        subs = self._subscribers.get(audit_id)
        if subs:
            subs.discard(queue)
            if not subs:
                self._subscribers.pop(audit_id, None)

    def _broadcast(self, audit_id: str, event_type: str, payload: dict[str, Any]) -> None:
        envelope = {"event": event_type, "data": payload}
        for queue in list(self._subscribers.get(audit_id, ())):
            try:
                queue.put_nowait(envelope)
            except asyncio.QueueFull:
                pass

    # ------------------------------------------------------------------
    # Stage Progression
    # ------------------------------------------------------------------

    async def record_stage_event(
        self,
        audit_id: str,
        event: PipelineStageEvent,
    ) -> None:
        event_dict = event.model_dump(mode="json")
        existing = self._memory_stage_events[audit_id]
        replaced = False
        for idx, prev in enumerate(existing):
            if prev.get("stage") == event.stage and event.stage != "CRITIC_AUDIT":
                existing[idx] = event_dict
                replaced = True
                break
        if not replaced:
            existing.append(event_dict)

        if audit_id in self._memory_audits:
            self._memory_audits[audit_id]["pipeline_events"] = list(existing)

        client = self._get_firestore_client()
        if client is not None:
            try:
                doc_ref = client.collection(self.settings.FIRESTORE_COLLECTION).document(audit_id)
                await asyncio.to_thread(
                    doc_ref.set,
                    {
                        "audit_id": audit_id,
                        "pipeline_events": list(existing),
                        "updated_at_iso": datetime.now(timezone.utc).isoformat(),
                    },
                    merge=True,
                )
            except Exception as exc:
                logger.debug("Firestore stage progression update skipped for %s: %s", audit_id, exc)

        self._broadcast(audit_id, "stage", event_dict)

    def get_recorded_stage_events(self, audit_id: str) -> list[PipelineStageEvent]:
        raw_list = self._memory_stage_events.get(audit_id, [])
        return [PipelineStageEvent.model_validate(item) for item in raw_list]

    # ------------------------------------------------------------------
    # AuditReport CRUD
    # ------------------------------------------------------------------

    async def save_audit_report(self, report: AuditReport) -> AuditReport:
        # Preserve default 0 keys for all 3 seeded feedback tags if absent
        counts = {tag: int(report.feedback_counts.get(tag, 0)) for tag in sorted(ALLOWED_FEEDBACK_TAGS)}
        for extra_k, extra_v in report.feedback_counts.items():
            counts[extra_k] = int(extra_v)
        report = report.model_copy(update={"feedback_counts": counts})

        doc_dict = report.model_dump(mode="json")
        self._memory_audits[report.audit_id] = doc_dict
        self._memory_stage_events[report.audit_id] = list(doc_dict.get("pipeline_events", []))

        client = self._get_firestore_client()
        if client is not None:
            try:
                doc_ref = client.collection(self.settings.FIRESTORE_COLLECTION).document(report.audit_id)
                await asyncio.to_thread(doc_ref.set, doc_dict)
            except Exception as exc:
                logger.warning(
                    "Firestore save_audit_report fallback to memory for %s: %s", report.audit_id, exc
                )

        self._broadcast(report.audit_id, "complete", doc_dict)
        return report

    async def get_audit_report(self, audit_id: str) -> AuditReport | None:
        client = self._get_firestore_client()
        if client is not None:
            try:
                doc_ref = client.collection(self.settings.FIRESTORE_COLLECTION).document(audit_id)
                snap = await asyncio.to_thread(doc_ref.get)
                if snap.exists:
                    data = snap.to_dict() or {}
                    if "dataset_key" in data and "discrepancy_cards" in data:
                        report = AuditReport.model_validate(data)
                        self._memory_audits[audit_id] = report.model_dump(mode="json")
                        return report
            except Exception as exc:
                logger.warning("Firestore get_audit_report fallback to memory for %s: %s", audit_id, exc)

        cached = self._memory_audits.get(audit_id)
        if cached and "dataset_key" in cached and "discrepancy_cards" in cached:
            return AuditReport.model_validate(cached)
        return None

    async def list_audits(self, *, viewer_uid: str | None = None) -> list[AuditReport]:
        reports_by_id: dict[str, AuditReport] = {}

        client = self._get_firestore_client()
        if client is not None:
            try:
                col = client.collection(self.settings.FIRESTORE_COLLECTION)
                showcase_snaps = await asyncio.to_thread(
                    lambda: list(col.where("is_showcase", "==", True).limit(20).stream())
                )
                for snap in showcase_snaps:
                    data = snap.to_dict() or {}
                    if "dataset_key" in data and "discrepancy_cards" in data:
                        rep = AuditReport.model_validate(data)
                        reports_by_id[rep.audit_id] = rep

                if viewer_uid:
                    owner_snaps = await asyncio.to_thread(
                        lambda: list(col.where("owner_uid", "==", viewer_uid).limit(30).stream())
                    )
                    for snap in owner_snaps:
                        data = snap.to_dict() or {}
                        if "dataset_key" in data and "discrepancy_cards" in data:
                            rep = AuditReport.model_validate(data)
                            reports_by_id[rep.audit_id] = rep
            except Exception as exc:
                logger.warning("Firestore list_audits fallback to memory: %s", exc)

        for audit_id, data in self._memory_audits.items():
            if audit_id in reports_by_id:
                continue
            if "dataset_key" not in data or "discrepancy_cards" not in data:
                continue
            is_showcase = bool(data.get("is_showcase"))
            owner_uid = str(data.get("owner_uid") or "")
            if is_showcase or (viewer_uid and owner_uid == viewer_uid):
                reports_by_id[audit_id] = AuditReport.model_validate(data)

        results = list(reports_by_id.values())
        results.sort(key=lambda r: (not r.is_showcase, r.created_at_iso), reverse=False)
        return results

    # ------------------------------------------------------------------
    # Reviewer Feedback Tags
    # ------------------------------------------------------------------

    async def record_feedback(
        self,
        audit_id: str,
        *,
        tag: str,
        author_uid: str,
        card_id: str = "general",
        note: str | None = None,
    ) -> dict[str, int]:
        clean_tag = tag.strip()
        if clean_tag not in ALLOWED_FEEDBACK_TAGS:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"Unsupported feedback tag {clean_tag!r}. "
                    f"Allowed tags: {sorted(ALLOWED_FEEDBACK_TAGS)}"
                ),
            )

        report = await self.get_audit_report(audit_id)
        if report is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Audit '{audit_id}' not found.",
            )

        updated_counts = dict(report.feedback_counts)
        for seeded in sorted(ALLOWED_FEEDBACK_TAGS):
            updated_counts.setdefault(seeded, 0)
        updated_counts[clean_tag] = int(updated_counts.get(clean_tag, 0)) + 1

        updated_report = report.model_copy(update={"feedback_counts": updated_counts})
        self._memory_audits[audit_id] = updated_report.model_dump(mode="json")

        client = self._get_firestore_client()
        if client is not None:
            try:
                firestore: Any = importlib.import_module("google.cloud.firestore")

                audit_ref = client.collection(self.settings.FIRESTORE_COLLECTION).document(audit_id)
                feedback_ref = audit_ref.collection("feedback").document()

                def _tx_write() -> None:
                    audit_ref.set({"feedback_counts": updated_counts}, merge=True)
                    fb_doc: dict[str, Any] = {
                        "audit_id": audit_id,
                        "card_id": card_id or "general",
                        "tag": clean_tag,
                        "author_uid": author_uid,
                        "created_at": firestore.SERVER_TIMESTAMP,
                    }
                    if note:
                        fb_doc["note"] = note[:500]
                    feedback_ref.set(fb_doc)

                await asyncio.to_thread(_tx_write)
            except Exception as exc:
                logger.warning("Firestore feedback write fallback to memory for %s: %s", audit_id, exc)

        return updated_counts


_REPO_SINGLETON: AuditRepository | None = None


def get_audit_repository() -> AuditRepository:
    global _REPO_SINGLETON
    if _REPO_SINGLETON is None:
        _REPO_SINGLETON = AuditRepository(get_settings())
    return _REPO_SINGLETON


def reset_audit_repository(settings: Settings | None = None) -> AuditRepository:
    global _REPO_SINGLETON
    _REPO_SINGLETON = AuditRepository(settings or get_settings())
    return _REPO_SINGLETON
