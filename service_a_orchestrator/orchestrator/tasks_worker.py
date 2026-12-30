"""Cloud Tasks asynchronous heavy-audit dispatcher and worker handler."""

from __future__ import annotations

import asyncio
import importlib
import logging
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from orchestrator.config import Settings, get_settings
from orchestrator.firestore_repo import AuditRepository
from orchestrator.storage_and_cache import load_audit_media_bytes
from orchestrator.workflow import execute_forensic_audit_pipeline
from vericall_shared.otel import inject_trace_headers
from vericall_shared.schemas import AuditReport, DatasetKey

logger = logging.getLogger(__name__)


class CloudTaskRunAuditPayload(BaseModel):
    """Payload dispatched to ``POST /internal/tasks/run-audit``."""

    audit_id: str
    dataset_key: DatasetKey = "US_10Q"
    owner_uid: str
    mode: str = "thorough"
    company_name: str = ""
    ticker: str = ""
    fiscal_period: str = ""
    audio_filename: str = "audio.wav"


async def dispatch_audit_job(
    payload: CloudTaskRunAuditPayload,
    *,
    repository: AuditRepository,
    settings: Settings | None = None,
) -> str:
    """Enqueue heavy audit on Cloud Tasks (GCP) or Service Bus (Azure), else local background task."""
    cfg = settings or get_settings()

    if (
        cfg.CLOUD_PROVIDER == "azure"
        and cfg.AZURE_SERVICE_BUS_CONNECTION_STRING.strip()
        and cfg.AZURE_SERVICE_BUS_QUEUE.strip()
        and not cfg.VERICALL_USE_MEMORY_STORE
        and not cfg.ADK_EVAL_MODE
    ):
        try:
            servicebus_mod: Any = importlib.import_module("azure.servicebus")

            def _enqueue_service_bus() -> str:
                conn_str = cfg.AZURE_SERVICE_BUS_CONNECTION_STRING.strip()
                queue_name = cfg.AZURE_SERVICE_BUS_QUEUE.strip()
                headers = inject_trace_headers(
                    {
                        "X-VeriCall-Task-Secret": cfg.INTERNAL_TASK_SECRET,
                    }
                )
                sb_client = servicebus_mod.ServiceBusClient.from_connection_string(conn_str)
                message = servicebus_mod.ServiceBusMessage(
                    body=payload.model_dump_json(),
                    content_type="application/json",
                    subject=payload.audit_id,
                    application_properties=headers,
                )
                with sb_client:
                    sender = sb_client.get_queue_sender(queue_name=queue_name)
                    with sender:
                        sender.send_messages(message)
                return f"azure-servicebus:{queue_name}:{payload.audit_id}"

            sb_ref = await asyncio.to_thread(_enqueue_service_bus)
            logger.info("Enqueued Azure Service Bus message %s for audit %s", sb_ref, payload.audit_id)
            return sb_ref
        except Exception as exc:
            logger.warning("Azure Service Bus enqueue fallback to local asyncio task: %s", exc)

    if (
        cfg.CLOUD_PROVIDER == "gcp"
        and cfg.ORCHESTRATOR_PUBLIC_URL.strip().startswith("https://")
        and not cfg.VERICALL_USE_MEMORY_STORE
        and not cfg.ADK_EVAL_MODE
    ):
        try:
            tasks_v2: Any = importlib.import_module("google.cloud.tasks_v2")

            def _enqueue_sync() -> str:
                client = tasks_v2.CloudTasksClient()
                parent = client.queue_path(cfg.GCP_PROJECT_ID, cfg.GCP_REGION, cfg.CLOUD_TASKS_QUEUE)
                target_url = f"{cfg.ORCHESTRATOR_PUBLIC_URL.rstrip('/')}/internal/tasks/run-audit"
                headers = inject_trace_headers(
                    {
                        "Content-Type": "application/json",
                        "X-VeriCall-Task-Secret": cfg.INTERNAL_TASK_SECRET,
                    }
                )
                task_dict = {
                    "http_request": {
                        "http_method": tasks_v2.HttpMethod.POST,
                        "url": target_url,
                        "headers": headers,
                        "body": payload.model_dump_json().encode("utf-8"),
                    }
                }
                created = client.create_task(request={"parent": parent, "task": task_dict})
                return str(created.name)

            task_name = await asyncio.to_thread(_enqueue_sync)
            logger.info("Enqueued Cloud Task %s for audit %s", task_name, payload.audit_id)
            return task_name
        except Exception as exc:
            logger.warning("Cloud Tasks enqueue fallback to local asyncio task: %s", exc)

    asyncio.create_task(run_queued_audit_worker(payload, repository=repository, settings=cfg))
    return f"local-async:{payload.audit_id}"


async def run_queued_audit_worker(
    payload: CloudTaskRunAuditPayload,
    *,
    repository: AuditRepository,
    settings: Settings | None = None,
) -> AuditReport:
    """Execute a queued heavy audit from persisted media cache or GCS vault."""
    cfg = settings or get_settings()
    pdf_bytes, _, _ = load_audit_media_bytes(
        payload.audit_id,
        "pdf",
        dataset_key=payload.dataset_key,
        settings=cfg,
    )
    audio_bytes, _, resolved_audio_name = load_audit_media_bytes(
        payload.audit_id,
        "audio",
        dataset_key=payload.dataset_key,
        settings=cfg,
    )
    audio_fname = payload.audio_filename or Path(resolved_audio_name).name

    return await execute_forensic_audit_pipeline(
        dataset_key=payload.dataset_key,
        pdf_bytes=pdf_bytes,
        audio_bytes=audio_bytes,
        audio_filename=audio_fname,
        audit_id=payload.audit_id,
        owner_uid=payload.owner_uid,
        is_showcase=False,
        mode=payload.mode,
        company_name=payload.company_name,
        ticker=payload.ticker,
        fiscal_period=payload.fiscal_period,
        repository=repository,
        settings=cfg,
    )
