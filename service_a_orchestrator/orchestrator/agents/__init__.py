"""ADK 2.x specialist agents and Zero-Trust A2A math verifier client for VeriCall Service A."""

from orchestrator.agents.a2a_math_client import (
    invoke_service_b_math_verifier,
    pair_claims_with_filing_metrics,
)
from orchestrator.agents.forensic_agents import (
    SynthesizerDraft,
    WorkflowExecutionContext,
    create_audio_analyst_agent,
    create_critic_agent,
    create_filing_extractor_agent,
    create_historical_drift_agent,
    create_synthesizer_agent,
)

__all__ = [
    "SynthesizerDraft",
    "WorkflowExecutionContext",
    "create_audio_analyst_agent",
    "create_critic_agent",
    "create_filing_extractor_agent",
    "create_historical_drift_agent",
    "create_synthesizer_agent",
    "invoke_service_b_math_verifier",
    "pair_claims_with_filing_metrics",
]
