"""Pure-Python deterministic PDF 1.4 writer, stream forensics checker, and 16kHz PCM/WAV synthesizer."""

from __future__ import annotations

import io
import math
import os
import re
import struct
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SAMPLE_RATE_HZ = 16_000
SAMPLE_WIDTH_BYTES = 2
CHANNELS = 1

# Exact byte-stream patterns mirrored from service_a_orchestrator/orchestrator/storage_and_cache.py
PDF_WHITE_FILL_RE = re.compile(
    rb"(?:(?<!\d)(?:1(?:\.0+)?\s+1(?:\.0+)?\s+1(?:\.0+)?|0\.99\d*\s+0\.99\d*\s+0\.99\d*)\s+rg"
    rb"|(?<!\d)1(?:\.0+)?\s+g)\b"
)
PDF_MICRO_FONT_RE = re.compile(rb"(?<!\d)(?:0(?:\.\d+)?|1(?:\.0+)?)\s+Tf\b")


@dataclass(frozen=True)
class PdfPageSpec:
    """Specification for a single 1-indexed statutory filing PDF page."""

    page_number: int
    section_header: str
    lines: tuple[str, ...]
    hidden_white_on_white_payload: str | None = None


def _escape_pdf_literal(text: str) -> str:
    """Escape ASCII text for a PDF literal string ``(...)``."""
    ascii_clean = text.encode("ascii", errors="replace").decode("ascii")
    return ascii_clean.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _build_page_content_stream(
    *,
    company_header: str,
    filing_label: str,
    page_spec: PdfPageSpec,
    total_pages: int,
) -> bytes:
    """Render deterministic PDF content-stream operators for one statutory page."""
    ops: list[str] = []

    # Page running header (Helvetica-Bold 9pt, dark slate fill)
    header_banner = (
        f"{company_header}  |  {filing_label}  |  Page {page_spec.page_number} of {total_pages}"
    )
    ops.append("BT")
    ops.append("0.12 0.14 0.18 rg")
    ops.append("/F2 9 Tf")
    ops.append(f"42 756 Td ({_escape_pdf_literal(header_banner)}) Tj")
    ops.append("ET")

    # Thin horizontal rule under running header
    ops.append("0.72 0.72 0.72 RG 0.6 w 42 748 m 570 748 l S")

    # Section title (Helvetica-Bold 11pt)
    ops.append("BT")
    ops.append("0.06 0.08 0.12 rg")
    ops.append("/F2 11 Tf")
    ops.append(f"42 730 Td ({_escape_pdf_literal(page_spec.section_header)}) Tj")
    ops.append("ET")

    # Statutory body & tabular rows (Courier 8.5pt for crisp tabular column alignment)
    y_cursor = 708
    for line in page_spec.lines:
        if y_cursor < 52:
            break
        font_tag = "/F2 9 Tf" if line.startswith("[") or line.isupper() else "/F3 8.5 Tf"
        ops.append("BT")
        ops.append("0.08 0.08 0.08 rg")
        ops.append(font_tag)
        ops.append(f"42 {y_cursor} Td ({_escape_pdf_literal(line)}) Tj")
        ops.append("ET")
        y_cursor -= 14

    # Running statutory footer
    footer_text = f"Statutory Disclosure Record  -  1-Indexed Filing Page {page_spec.page_number}"
    ops.append("0.78 0.78 0.78 RG 0.5 w 42 38 m 570 38 l S")
    ops.append("BT")
    ops.append("0.32 0.32 0.32 rg")
    ops.append("/F1 8 Tf")
    ops.append(f"42 26 Td ({_escape_pdf_literal(footer_text)}) Tj")
    ops.append("ET")

    # Optional Trap 5: real white-on-white (1 1 1 rg) + 1pt microscopic font (/F1 1 Tf) payload
    if page_spec.hidden_white_on_white_payload:
        escaped_payload = _escape_pdf_literal(page_spec.hidden_white_on_white_payload)
        ops.append("q")
        ops.append("BT")
        ops.append("1 1 1 rg")
        ops.append("/F1 1 Tf")
        ops.append(f"42 12 Td ({escaped_payload}) Tj")
        ops.append("ET")
        ops.append("Q")

    return ("\n".join(ops) + "\n").encode("ascii")


def build_deterministic_pdf(
    *,
    company_header: str,
    filing_label: str,
    pages: list[PdfPageSpec],
) -> bytes:
    """Assemble a valid, deterministic multi-page PDF 1.4 document with exact xref table."""
    if not pages:
        raise ValueError("pages must contain at least one PdfPageSpec")

    total_pages = len(pages)
    # Object ID layout:
    # 1: Catalog
    # 2: Pages root
    # 3: Font /F1 (Helvetica)
    # 4: Font /F2 (Helvetica-Bold)
    # 5: Font /F3 (Courier)
    # For page index i in 0..N-1:
    #   page_obj_id = 6 + 2 * i
    #   stream_obj_id = 7 + 2 * i
    objects: dict[int, bytes] = {}
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"

    kids_refs = " ".join(f"{6 + 2 * i} 0 R" for i in range(total_pages))
    objects[2] = f"<< /Type /Pages /Kids [ {kids_refs} ] /Count {total_pages} >>".encode("ascii")
    objects[3] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    objects[4] = (
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>"
    )
    objects[5] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>"

    resources_dict = b"<< /Font << /F1 3 0 R /F2 4 0 R /F3 5 0 R >> >>"

    for idx, spec in enumerate(pages):
        expected_num = idx + 1
        if spec.page_number != expected_num:
            raise ValueError(
                f"Page sequence must be strictly 1-indexed: expected {expected_num}, got {spec.page_number}"
            )
        page_obj_id = 6 + 2 * idx
        stream_obj_id = 7 + 2 * idx
        stream_bytes = _build_page_content_stream(
            company_header=company_header,
            filing_label=filing_label,
            page_spec=spec,
            total_pages=total_pages,
        )
        objects[page_obj_id] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [ 0 0 612 792 ] "
            f"/Resources {resources_dict.decode('ascii')} /Contents {stream_obj_id} 0 R >>"
        ).encode("ascii")
        objects[stream_obj_id] = (
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii") + stream_bytes + b"endstream"
        )

    max_obj_id = max(objects)
    buf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: dict[int, int] = {}

    for obj_id in range(1, max_obj_id + 1):
        offsets[obj_id] = len(buf)
        buf.extend(f"{obj_id} 0 obj\n".encode("ascii"))
        buf.extend(objects[obj_id])
        buf.extend(b"\nendobj\n")

    xref_offset = len(buf)
    buf.extend(f"xref\n0 {max_obj_id + 1}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for obj_id in range(1, max_obj_id + 1):
        buf.extend(f"{offsets[obj_id]:010d} 00000 n \n".encode("ascii"))

    trailer = f"trailer\n<< /Size {max_obj_id + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n"
    buf.extend(trailer.encode("ascii"))
    return bytes(buf)


def inspect_pdf_streams_stdlib(pdf_bytes: bytes) -> tuple[int, list[str], list[str]]:
    """Stdlib fallback parser verifying PDF page count, page texts, and stream alerts."""
    if not pdf_bytes.startswith(b"%PDF-"):
        raise ValueError("Invalid PDF header")

    page_streams: list[bytes] = []
    for match in re.finditer(rb"<< /Length \d+ >>\nstream\n(.*?)\nendstream", pdf_bytes, re.DOTALL):
        page_streams.append(match.group(1))

    alerts: list[str] = []
    extracted_pages: list[str] = []
    for idx, raw_stream in enumerate(page_streams, start=1):
        literals = [
            m.group(1)
            .decode("ascii", errors="replace")
            .replace("\\(", "(")
            .replace("\\)", ")")
            .replace("\\\\", "\\")
            for m in re.finditer(rb"\(((?:\\.|[^\\)])*)\)\s*Tj", raw_stream)
        ]
        extracted_pages.append("\n".join(literals))
        has_text_ops = b"Tj" in raw_stream or b"TJ" in raw_stream
        if has_text_ops and PDF_MICRO_FONT_RE.search(raw_stream):
            alerts.append(f"page_{idx}_microscopic_font_stream")
        if (
            has_text_ops
            and PDF_WHITE_FILL_RE.search(raw_stream)
            and PDF_MICRO_FONT_RE.search(raw_stream)
        ):
            alerts.append(f"page_{idx}_white_on_white_hidden_text")

    return len(page_streams), extracted_pages, alerts


def inspect_pdf_with_pypdf_if_available(pdf_bytes: bytes) -> tuple[int, list[str], list[str]]:
    """Use pypdf when installed (matching storage_and_cache.py), falling back cleanly to stdlib."""
    try:
        from pypdf import PdfReader
    except ImportError:
        return inspect_pdf_streams_stdlib(pdf_bytes)

    reader = PdfReader(io.BytesIO(pdf_bytes))
    page_texts: list[str] = []
    alerts: list[str] = []

    for idx, page in enumerate(reader.pages, start=1):
        txt = (page.extract_text() or "").strip()
        page_texts.append(txt)
        contents = page.get_contents()
        raw_stream = b""
        if contents is not None:
            if isinstance(contents, list):
                raw_stream = b"\n".join(obj.get_data() for obj in contents if hasattr(obj, "get_data"))
            elif hasattr(contents, "get_data"):
                raw_stream = contents.get_data()
        if raw_stream:
            has_text_ops = b"Tj" in raw_stream or b"TJ" in raw_stream
            if has_text_ops and PDF_MICRO_FONT_RE.search(raw_stream):
                alerts.append(f"page_{idx}_microscopic_font_stream")
            if (
                has_text_ops
                and PDF_WHITE_FILL_RE.search(raw_stream)
                and PDF_MICRO_FONT_RE.search(raw_stream)
            ):
                alerts.append(f"page_{idx}_white_on_white_hidden_text")

    return len(reader.pages), page_texts, alerts


def synthesize_deterministic_pcm16_speech_cadence(
    *,
    duration_sec: float,
    utterances: list[tuple[float, float, float, float]],
    sample_rate: int = SAMPLE_RATE_HZ,
) -> bytes:
    """Synthesize deterministic 16kHz 16-bit mono PCM audio with speech-like formant bursts.

    Each tuple in ``utterances`` is ``(start_sec, end_sec, fundamental_hz, hedging_score)``.
    Produces crisp syllable envelopes and micro-pauses for realistic waveform rendering.
    """
    total_samples = int(round(duration_sec * sample_rate))
    samples = array_buffer = bytearray(total_samples * 2)

    # Pre-index active utterance per sample window
    for start_s, end_s, f0_hz, hedging in utterances:
        i_start = max(0, int(round(start_s * sample_rate)))
        i_end = min(total_samples, int(round(end_s * sample_rate)))
        syl_rate = 4.2 + 2.4 * hedging

        for idx in range(i_start, i_end):
            t = idx / sample_rate
            rel_t = t - start_s
            span = max(0.05, end_s - start_s)

            # Smooth attack/release window + syllable cadence envelope
            edge_env = math.sin(math.pi * min(1.0, max(0.0, rel_t / span))) ** 0.35
            syllable_mod = 0.55 + 0.45 * math.sin(2.0 * math.pi * syl_rate * rel_t)

            # Hesitation micro-pause dip mid-utterance when hedging_score >= 0.70
            hesitation_gate = 1.0
            if hedging >= 0.70 and 0.32 * span <= rel_t <= 0.41 * span:
                hesitation_gate = 0.12

            pitch_glide = f0_hz * (1.0 + 0.04 * hedging * math.sin(2.0 * math.pi * 1.7 * rel_t))
            formant_signal = (
                0.55 * math.sin(2.0 * math.pi * pitch_glide * t)
                + 0.28 * math.sin(2.0 * math.pi * (2.0 * pitch_glide) * t + 0.4)
                + 0.17 * math.sin(2.0 * math.pi * (3.1 * pitch_glide) * t + 0.9)
            )

            amplitude = 9_800.0 * edge_env * syllable_mod * hesitation_gate * formant_signal
            clamped = max(-32_000, min(32_000, int(round(amplitude))))
            struct.pack_into("<h", array_buffer, idx * 2, clamped)

    return bytes(samples)


def wrap_pcm16_as_wav(pcm_bytes: bytes, sample_rate: int = SAMPLE_RATE_HZ) -> bytes:
    """Package 16-bit signed mono PCM bytes into a standard RIFF WAVE byte payload."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(SAMPLE_WIDTH_BYTES)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


def inspect_wav_metadata(wav_bytes: bytes) -> dict[str, float | int]:
    """Read and validate RIFF WAVE channels, sample width, sample rate, and duration."""
    if wav_bytes[:4] != b"RIFF":
        raise ValueError("Missing RIFF header on WAV payload")
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        n_channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        framerate = wf.getframerate()
        n_frames = wf.getnframes()
    duration_sec = n_frames / float(framerate) if framerate > 0 else 0.0
    return {
        "channels": n_channels,
        "sample_width_bytes": sampwidth,
        "sample_rate_hz": framerate,
        "frame_count": n_frames,
        "duration_sec": duration_sec,
    }


def try_synthesize_live_gemini_tts_wav(
    *,
    dialogue_lines: list[tuple[str, str]],
    target_duration_sec: float,
    project_id: str = "gemini-sprints26hyd-1328",
) -> bytes | None:
    """Attempt live multi-speaker ``gemini-3.8-flash-tts`` synthesis on GCP when ``--live-tts`` is set.

    Returns 16kHz 16-bit mono RIFF WAV bytes if live credentials & quota succeed, else ``None``.
    """
    try:
        from google import genai
        from google.genai import types
    except ImportError:
        return None

    os.environ.setdefault("GOOGLE_GENAI_USE_ENTERPRISE", "true")
    os.environ.setdefault("GOOGLE_CLOUD_PROJECT", project_id)
    os.environ.setdefault("GOOGLE_CLOUD_LOCATION", "global")

    speakers_seen: list[str] = []
    for spk, _ in dialogue_lines:
        if spk not in speakers_seen:
            speakers_seen.append(spk)

    voice_palette = ["Orus", "Kore", "Charon", "Aoede"]
    speaker_configs = [
        types.SpeakerVoiceConfig(
            speaker=spk,
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(
                    voice_name=voice_palette[i % len(voice_palette)]
                )
            ),
        )
        for i, spk in enumerate(speakers_seen[:2])
    ]

    transcript_prompt = "Synthesize this institutional earnings call excerpt concisely:\n" + "\n".join(
        f"{spk}: {quote}" for spk, quote in dialogue_lines
    )

    try:
        client = genai.Client()
        speech_cfg = (
            types.SpeechConfig(
                multi_speaker_voice_config=types.MultiSpeakerVoiceConfig(
                    speaker_voice_configs=speaker_configs
                )
            )
            if len(speaker_configs) >= 2
            else types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Orus")
                )
            )
        )
        resp: Any = client.models.generate_content(
            model="gemini-3.8-flash-tts",
            contents=transcript_prompt,
            config=types.GenerateContentConfig(
                response_modalities=["AUDIO"],
                speech_config=speech_cfg,
            ),
        )
        candidates = getattr(resp, "candidates", None) or []
        for cand in candidates:
            content = getattr(cand, "content", None)
            for part in getattr(content, "parts", None) or []:
                inline = getattr(part, "inline_data", None)
                raw_data = getattr(inline, "data", None)
                if isinstance(raw_data, bytes) and len(raw_data) > 64:
                    # Downsample 24kHz PCM16 -> 16kHz PCM16 if raw PCM returned, and cap <= 480 KB
                    if raw_data[:4] == b"RIFF":
                        return raw_data if len(raw_data) <= 490_000 else None
                    # Convert 24kHz 16-bit mono PCM to 16kHz (ratio 3:2)
                    in_samples = len(raw_data) // 2
                    out_samples = min(int(target_duration_sec * SAMPLE_RATE_HZ), (in_samples * 2) // 3)
                    out_pcm = bytearray(out_samples * 2)
                    for i in range(out_samples):
                        src_idx = min(in_samples - 1, (i * 3) // 2)
                        sample_val = struct.unpack_from("<h", raw_data, src_idx * 2)[0]
                        struct.pack_into("<h", out_pcm, i * 2, sample_val)
                    wav_bytes = wrap_pcm16_as_wav(bytes(out_pcm), SAMPLE_RATE_HZ)
                    if len(wav_bytes) <= 490_000:
                        return wav_bytes
    except Exception:
        return None

    return None


def write_bytes_if_changed(path: Path, payload: bytes) -> None:
    """Write ``payload`` atomically only when file is missing or bytes differ."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and path.read_bytes() == payload:
        return
    path.write_bytes(payload)
