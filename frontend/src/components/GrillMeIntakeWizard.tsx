import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowLeft,
  ArrowRight,
  Check,
  CheckCircle2,
  Download,
  FileText,
  Loader2,
  Sparkles,
  Upload,
  Volume2,
  X,
} from 'lucide-react';
import {
  fetchAutoAudioClipAsFile,
  fetchAutoPreparePlan,
  fetchFilingBlobAsFile,
  triggerBrowserFileDownload,
} from '../hooks/useAuditPipeline';
import type {
  AutoPreparePlan,
  DatasetKey,
  GrillQuestionOption,
  GrillQuestionSpec,
} from '../types/vericall';

export interface GrillWizardCompletionPayload {
  datasetKey: DatasetKey;
  mode: 'fast' | 'thorough';
  companyName: string;
  ticker: string;
  fiscalPeriod: string;
  pdfFile: File | null;
  audioFile: File | null;
  customPrompt?: string;
  useLiveSecFeed: boolean;
}

export interface GrillMeIntakeWizardProps {
  isOpen: boolean;
  initialQuery: string;
  preloadedPlan?: AutoPreparePlan | null;
  onClose: () => void;
  onCompleteAndAnalyze: (payload: GrillWizardCompletionPayload) => Promise<void> | void;
}

type ExecutionPhase = 'IDLE' | 'STEP_1_PDF' | 'STEP_2_AUDIO' | 'STEP_3_LAUNCH' | 'DONE';

const OTHER_OPTION_VALUE = '__OTHER__';

function stripRecommendedPrefix(rawLabel: string): {
  cleanLabel: string;
  hadRecommendedPrefix: boolean;
} {
  const trimmed = rawLabel.trim();
  const match = /^\(Recommended\)\s*/i.exec(trimmed);
  if (match) {
    return {
      cleanLabel: trimmed.slice(match[0].length).trim(),
      hadRecommendedPrefix: true,
    };
  }
  return { cleanLabel: trimmed, hadRecommendedPrefix: false };
}

function isPasteNotesOption(optionValue: string): boolean {
  return optionValue === 'UPLOAD_PDF_AND_QUOTE' || optionValue === 'UPLOAD_PDF_AND_NOTES';
}

function optionNeedsAudioFile(question: GrillQuestionSpec, optionValue: string): boolean {
  if (optionValue === 'UPLOAD_AUDIO' || optionValue === 'UPLOAD_BOTH') {
    return true;
  }
  if (
    question.requires_audio_upload &&
    !isPasteNotesOption(optionValue) &&
    optionValue !== OTHER_OPTION_VALUE
  ) {
    return true;
  }
  return false;
}

function optionNeedsPdfFile(question: GrillQuestionSpec, optionValue: string): boolean {
  if (optionValue === 'UPLOAD_BOTH' || isPasteNotesOption(optionValue)) {
    return true;
  }
  return Boolean(question.requires_pdf_upload && optionValue !== OTHER_OPTION_VALUE);
}

function optionNeedsInlineText(optionValue: string): boolean {
  return (
    optionValue === 'CUSTOM_QUOTE' ||
    isPasteNotesOption(optionValue) ||
    optionValue === OTHER_OPTION_VALUE
  );
}

function optionNeedsExtraInput(question: GrillQuestionSpec, optionValue: string): boolean {
  return (
    optionNeedsAudioFile(question, optionValue) ||
    optionNeedsPdfFile(question, optionValue) ||
    optionNeedsInlineText(optionValue)
  );
}

function formatFileSizeKb(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) {
    return '0 KB';
  }
  if (bytes >= 1024 * 1024) {
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  }
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

export const GrillMeIntakeWizard: React.FC<GrillMeIntakeWizardProps> = ({
  isOpen,
  initialQuery,
  preloadedPlan,
  onClose,
  onCompleteAndAnalyze,
}) => {
  const [plan, setPlan] = useState<AutoPreparePlan | null>(preloadedPlan ?? null);
  const [isLoadingPlan, setIsLoadingPlan] = useState<boolean>(false);
  const [planError, setPlanError] = useState<string | null>(null);

  const [stepIdx, setStepIdx] = useState<number>(0);
  const [answersByQuestionId, setAnswersByQuestionId] = useState<Record<string, string>>({});
  const [customTextByQuestionId, setCustomTextByQuestionId] = useState<Record<string, string>>({});
  const [uploadedPdfFile, setUploadedPdfFile] = useState<File | null>(null);
  const [uploadedAudioFile, setUploadedAudioFile] = useState<File | null>(null);
  const [validationError, setValidationError] = useState<string | null>(null);

  const [executionPhase, setExecutionPhase] = useState<ExecutionPhase>('IDLE');
  const [executionError, setExecutionError] = useState<string | null>(null);

  const dialogSheetRef = useRef<HTMLDivElement | null>(null);
  const firstOptionBtnRef = useRef<HTMLButtonElement | null>(null);
  const inlineTextInputRef = useRef<HTMLInputElement | null>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const autoAdvanceTimerRef = useRef<number | null>(null);

  const isExecuting = executionPhase !== 'IDLE';

  const clearAutoAdvanceTimer = useCallback(() => {
    if (autoAdvanceTimerRef.current !== null) {
      window.clearTimeout(autoAdvanceTimerRef.current);
      autoAdvanceTimerRef.current = null;
    }
  }, []);

  // Initialize or load AutoPreparePlan when wizard opens
  useEffect(() => {
    if (!isOpen) {
      clearAutoAdvanceTimer();
      setExecutionPhase('IDLE');
      setExecutionError(null);
      setValidationError(null);
      return undefined;
    }

    previousFocusRef.current = document.activeElement as HTMLElement | null;
    setStepIdx(0);
    setValidationError(null);
    setExecutionPhase('IDLE');
    setExecutionError(null);
    setUploadedPdfFile(null);
    setUploadedAudioFile(null);
    setCustomTextByQuestionId({});

    const seedDefaults = (loadedPlan: AutoPreparePlan) => {
      const defaults: Record<string, string> = {};
      for (const q of loadedPlan.questions) {
        if (q.options.length > 0) {
          const rec = q.options.find((o) => o.recommended) ?? q.options[0];
          defaults[q.id] = rec.value;
        }
      }
      setAnswersByQuestionId(defaults);
    };

    if (preloadedPlan && preloadedPlan.questions) {
      setPlan(preloadedPlan);
      setPlanError(null);
      setIsLoadingPlan(false);
      seedDefaults(preloadedPlan);
      return () => {
        clearAutoAdvanceTimer();
      };
    }

    let cancelled = false;
    setIsLoadingPlan(true);
    setPlanError(null);

    const targetQuery = initialQuery.trim() || 'NVDA';
    fetchAutoPreparePlan(targetQuery)
      .then((resolved) => {
        if (cancelled) return;
        setPlan(resolved);
        seedDefaults(resolved);
      })
      .catch((err) => {
        if (cancelled) return;
        setPlanError(
          (err as Error)?.message || 'Unable to prepare company filing intake questions.',
        );
      })
      .finally(() => {
        if (!cancelled) {
          setIsLoadingPlan(false);
        }
      });

    return () => {
      cancelled = true;
      clearAutoAdvanceTimer();
    };
  }, [isOpen, initialQuery, preloadedPlan, clearAutoAdvanceTimer]);

  // Restore focus to opener when wizard closes
  useEffect(() => {
    if (isOpen) {
      const focusTimer = window.setTimeout(() => {
        if (firstOptionBtnRef.current) {
          firstOptionBtnRef.current.focus();
        } else {
          dialogSheetRef.current?.focus();
        }
      }, 25);
      return () => window.clearTimeout(focusTimer);
    }

    if (previousFocusRef.current && typeof previousFocusRef.current.focus === 'function') {
      try {
        previousFocusRef.current.focus();
      } catch {
        // Ignore if opener unmounted
      }
      previousFocusRef.current = null;
    }
    return undefined;
  }, [isOpen, stepIdx, isLoadingPlan]);

  const questions: GrillQuestionSpec[] = useMemo(() => {
    if (!plan) return [];
    if (plan.questions.length > 0) {
      return plan.questions;
    }
    // Fallback single confirmation step if opened on an already-ready plan
    return [
      {
        id: 'analysis_mode',
        kind: 'single_choice',
        question: `How deep should MarginCall cross-examine ${plan.company_name} (${plan.ticker})?`,
        allow_other: true,
        other_placeholder: 'Optional focus note for this audit…',
        options: [
          {
            label: '(Recommended) Fast Headline & Margin Check (~20s)',
            value: 'fast',
            description: 'Rapid cross-check of headline revenue, margins, and operating income.',
            recommended: true,
          },
          {
            label: 'Thorough Full-Filing & Footnote Audit (~45s)',
            value: 'thorough',
            description: 'Full pass across accounting reconciliations and footnote disclosures.',
          },
        ],
      },
    ];
  }, [plan]);

  const totalSteps = Math.max(questions.length, 1);
  const safeStepIdx = Math.min(stepIdx, totalSteps - 1);
  const currentQuestion: GrillQuestionSpec | undefined = questions[safeStepIdx];

  const displayOptions = useMemo(() => {
    if (!currentQuestion) return [];
    const base: Array<GrillQuestionOption & { isOtherSynthetic?: boolean }> =
      currentQuestion.options.map((opt, idx) => ({
        ...opt,
        recommended: opt.recommended ?? idx === 0,
      }));
    if (currentQuestion.allow_other !== false) {
      base.push({
        label: 'Other — custom note or focus…',
        value: OTHER_OPTION_VALUE,
        description:
          currentQuestion.other_placeholder ||
          'Provide a custom instruction, transcript excerpt, or audit angle.',
        recommended: false,
        isOtherSynthetic: true,
      });
    }
    return base;
  }, [currentQuestion]);

  const selectedValue = currentQuestion
    ? (answersByQuestionId[currentQuestion.id] ?? displayOptions[0]?.value ?? '')
    : '';

  // Auto-focus inline text input when user picks CUSTOM_QUOTE or Other
  useEffect(() => {
    if (!isOpen || !currentQuestion) return undefined;
    if (optionNeedsInlineText(selectedValue)) {
      const id = window.setTimeout(() => {
        inlineTextInputRef.current?.focus();
      }, 30);
      return () => window.clearTimeout(id);
    }
    return undefined;
  }, [isOpen, currentQuestion, selectedValue]);

  const validateStepSelection = useCallback(
    (q: GrillQuestionSpec | undefined, chosenVal: string): string | null => {
      if (!q) return null;
      if (!chosenVal) {
        return 'Select an option to continue.';
      }
      if (optionNeedsPdfFile(q, chosenVal) && !uploadedPdfFile && !plan?.pdf_ready) {
        return 'Attach the statutory filing PDF (or choose another option) before continuing.';
      }
      if (optionNeedsAudioFile(q, chosenVal) && !uploadedAudioFile) {
        return 'Attach an MP3 or WAV call recording (or choose Option 1 to auto-generate the clip).';
      }
      if (optionNeedsInlineText(chosenVal)) {
        const typed = (customTextByQuestionId[q.id] || '').trim();
        if (!typed) {
          return chosenVal === 'CUSTOM_QUOTE' || isPasteNotesOption(chosenVal)
            ? 'Paste or type a brief executive quote or call note to synthesize.'
            : 'Enter your custom note or focus instruction.';
        }
      }
      return null;
    },
    [customTextByQuestionId, plan?.pdf_ready, uploadedAudioFile, uploadedPdfFile],
  );

  const handleSelectOption = useCallback(
    (optionValue: string) => {
      if (!currentQuestion || isExecuting) return;
      clearAutoAdvanceTimer();
      setValidationError(null);

      setAnswersByQuestionId((prev) => ({
        ...prev,
        [currentQuestion.id]: optionValue,
      }));

      const needsExtra = optionNeedsExtraInput(currentQuestion, optionValue);
      const isFinalQuestion = safeStepIdx >= totalSteps - 1;

      if (!needsExtra && !isFinalQuestion) {
        autoAdvanceTimerRef.current = window.setTimeout(() => {
          setStepIdx((prev) => Math.min(prev + 1, totalSteps - 1));
          autoAdvanceTimerRef.current = null;
        }, 180);
      }
    },
    [clearAutoAdvanceTimer, currentQuestion, isExecuting, safeStepIdx, totalSteps],
  );

  const handleAdvanceStep = useCallback(() => {
    if (!currentQuestion || isExecuting) return;
    const err = validateStepSelection(currentQuestion, selectedValue);
    if (err) {
      setValidationError(err);
      return;
    }
    setValidationError(null);
    setStepIdx((prev) => Math.min(prev + 1, totalSteps - 1));
  }, [currentQuestion, isExecuting, selectedValue, totalSteps, validateStepSelection]);

  const handleBackStep = useCallback(() => {
    if (isExecuting) return;
    clearAutoAdvanceTimer();
    setValidationError(null);
    setStepIdx((prev) => Math.max(prev - 1, 0));
  }, [clearAutoAdvanceTimer, isExecuting]);

  const executeCompletion = useCallback(async () => {
    if (!plan || isExecuting) return;

    const currentErr = validateStepSelection(currentQuestion, selectedValue);
    if (currentErr) {
      setValidationError(currentErr);
      return;
    }

    setValidationError(null);
    setExecutionError(null);

    const companyChoiceAnswer = answersByQuestionId.company_choice;
    const customCompanyTicker =
      companyChoiceAnswer === OTHER_OPTION_VALUE
        ? (customTextByQuestionId.company_choice || '').trim()
        : '';
    const resolvedTicker = (
      customCompanyTicker ||
      (companyChoiceAnswer && companyChoiceAnswer !== OTHER_OPTION_VALUE
        ? companyChoiceAnswer
        : plan.ticker || initialQuery.trim())
    )
      .trim()
      .toUpperCase();

    const resolvedCompanyName = plan.company_name || initialQuery.trim() || resolvedTicker;
    const regimeAnswer = answersByQuestionId.dataset_regime;
    const resolvedDatasetKey: DatasetKey =
      regimeAnswer === 'US_10Q' || regimeAnswer === 'SEBI_LODR' || regimeAnswer === 'IPO_DRHP'
        ? regimeAnswer
        : plan.dataset_key || 'US_10Q';

    const modeAnswer = answersByQuestionId.analysis_mode;
    const resolvedMode: 'fast' | 'thorough' =
      modeAnswer === 'thorough'
        ? 'thorough'
        : modeAnswer === 'fast'
          ? 'fast'
          : plan.recommended_mode || 'fast';

    const customQuoteNotes: string[] = [];
    for (const q of questions) {
      if (q.id === 'company_choice') continue;
      const ans = answersByQuestionId[q.id];
      const textVal = (customTextByQuestionId[q.id] || '').trim();
      if (
        textVal &&
        (ans === 'CUSTOM_QUOTE' || isPasteNotesOption(ans || '') || ans === OTHER_OPTION_VALUE)
      ) {
        customQuoteNotes.push(textVal);
      }
    }
    const combinedCustomNote = customQuoteNotes.join(' | ');
    const customQuoteText = (
      answersByQuestionId.audio_source === 'CUSTOM_QUOTE' ||
      isPasteNotesOption(answersByQuestionId.files_upload || '')
        ? customTextByQuestionId.audio_source ||
          customTextByQuestionId.files_upload ||
          combinedCustomNote
        : combinedCustomNote
    ).trim();

    const audioChoice = answersByQuestionId.audio_source;
    const planTickerUpper = (plan.ticker || '').trim().toUpperCase();

    try {
      setExecutionPhase('STEP_1_PDF');

      const resolvePdfFile = async (): Promise<File | null> => {
        if (uploadedPdfFile) {
          return uploadedPdfFile;
        }
        if (!plan.pdf_download_url) {
          return null;
        }
        const pdfUrl =
          companyChoiceAnswer &&
          companyChoiceAnswer !== OTHER_OPTION_VALUE &&
          companyChoiceAnswer.toUpperCase() !== planTickerUpper
            ? `/api/feeds/files/pdf?item_id=sec:${encodeURIComponent(resolvedTicker)}`
            : plan.pdf_download_url;
        const pdfName =
          plan.pdf_filename || `${resolvedTicker}_Official_Statutory_Filing.pdf`;
        return fetchFilingBlobAsFile(pdfUrl, pdfName, 'application/pdf');
      };

      const resolveAudioFile = async (): Promise<File | null> => {
        if (uploadedAudioFile) {
          return uploadedAudioFile;
        }
        if (
          plan.audio_ready &&
          plan.audio_download_url &&
          audioChoice !== 'CUSTOM_QUOTE'
        ) {
          return fetchFilingBlobAsFile(
            plan.audio_download_url,
            plan.audio_filename || `${resolvedTicker}_Earnings_Call.wav`,
            'audio/wav',
          );
        }
        return fetchAutoAudioClipAsFile(
          resolvedTicker,
          customQuoteText || undefined,
        );
      };

      // Fetch PDF and Audio in parallel via Promise.all
      const [finalPdfFile, finalAudioFile] = await Promise.all([
        resolvePdfFile(),
        resolveAudioFile(),
      ]);

      if (finalPdfFile) {
        triggerBrowserFileDownload(finalPdfFile, finalPdfFile.name);
      }

      setExecutionPhase('STEP_2_AUDIO');
      if (finalAudioFile) {
        triggerBrowserFileDownload(finalAudioFile, finalAudioFile.name);
      }

      // Step 3: Handoff to Cross-Examination Pipeline
      setExecutionPhase('STEP_3_LAUNCH');
      const payload: GrillWizardCompletionPayload = {
        datasetKey: resolvedDatasetKey,
        mode: resolvedMode,
        companyName: resolvedCompanyName,
        ticker: resolvedTicker,
        fiscalPeriod: plan.fiscal_period || 'Latest Statutory Filing',
        pdfFile: finalPdfFile,
        audioFile: finalAudioFile,
        customPrompt: combinedCustomNote || undefined,
        useLiveSecFeed: Boolean(plan.resolved && !plan.audio_ready),
      };

      await onCompleteAndAnalyze(payload);
      setExecutionPhase('DONE');
      onClose();
    } catch (err) {
      setExecutionPhase('IDLE');
      setExecutionError(
        (err as Error)?.message ||
          'Unable to download filing package and start cross-examination.',
      );
    }
  }, [
    answersByQuestionId,
    currentQuestion,
    customTextByQuestionId,
    initialQuery,
    isExecuting,
    onClose,
    onCompleteAndAnalyze,
    plan,
    questions,
    selectedValue,
    uploadedAudioFile,
    uploadedPdfFile,
    validateStepSelection,
  ]);

  const handleLaunchAnalysis = executeCompletion;

  // Modal keyboard handler: Escape, Tab focus trap, and 1/2/3/4 quick-select keys
  useEffect(() => {
    if (!isOpen) return undefined;

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (!isExecuting) {
          e.preventDefault();
          e.stopPropagation();
          onClose();
        }
        return;
      }

      if (e.key === 'Tab' && dialogSheetRef.current) {
        const focusables = Array.from(
          dialogSheetRef.current.querySelectorAll<HTMLElement>(
            'button:not([disabled]), input:not([disabled]), textarea:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])',
          ),
        ).filter((el) => el.offsetParent !== null);

        if (focusables.length > 0) {
          const first = focusables[0];
          const last = focusables[focusables.length - 1];
          const active = document.activeElement as HTMLElement | null;

          if (e.shiftKey && (active === first || !dialogSheetRef.current.contains(active))) {
            e.preventDefault();
            last.focus();
          } else if (!e.shiftKey && active === last) {
            e.preventDefault();
            first.focus();
          }
        }
        return;
      }

      const target = e.target as HTMLElement | null;
      const tagName = target?.tagName?.toLowerCase() || '';
      const isTypingField =
        tagName === 'input' || tagName === 'textarea' || Boolean(target?.isContentEditable);

      if (isTypingField || isExecuting || isLoadingPlan || e.metaKey || e.ctrlKey || e.altKey) {
        return;
      }

      if (/^[1-9]$/.test(e.key)) {
        const idx = Number.parseInt(e.key, 10) - 1;
        if (idx >= 0 && idx < displayOptions.length) {
          e.preventDefault();
          handleSelectOption(displayOptions[idx].value);
        }
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [displayOptions, handleSelectOption, isExecuting, isLoadingPlan, isOpen, onClose]);

  if (!isOpen) {
    return null;
  }

  const progressPct = isExecuting
    ? executionPhase === 'STEP_1_PDF'
      ? 42
      : executionPhase === 'STEP_2_AUDIO'
        ? 76
        : 100
    : Math.round(((safeStepIdx + 1) / totalSteps) * 100);

  const isFinalStep = safeStepIdx >= totalSteps - 1;

  const checklistSteps: Array<{
    key: ExecutionPhase;
    label: string;
    sublabel: string;
  }> = [
    {
      key: 'STEP_1_PDF',
      label: '1. Downloading Official Filing PDF…',
      sublabel:
        uploadedPdfFile?.name ||
        plan?.pdf_filename ||
        `${plan?.ticker || 'ISSUER'}_Statutory_Filing.pdf`,
    },
    {
      key: 'STEP_2_AUDIO',
      label: '2. Preparing & Downloading Earnings Call Audio Clip…',
      sublabel:
        uploadedAudioFile?.name ||
        plan?.audio_filename ||
        `${plan?.ticker || 'ISSUER'}_Earnings_Call_Clip.wav`,
    },
    {
      key: 'STEP_3_LAUNCH',
      label: '3. Launching Cross-Examination…',
      sublabel: 'Streaming PDF & call audio into Model Armor + Decimal Math Verifier',
    },
  ];

  const getChecklistState = (
    itemKey: ExecutionPhase,
  ): 'PENDING' | 'RUNNING' | 'COMPLETED' => {
    const order: ExecutionPhase[] = ['STEP_1_PDF', 'STEP_2_AUDIO', 'STEP_3_LAUNCH', 'DONE'];
    const currentPos = order.indexOf(executionPhase);
    const itemPos = order.indexOf(itemKey);
    if (currentPos < 0) return 'PENDING';
    if (currentPos > itemPos) return 'COMPLETED';
    if (currentPos === itemPos) return 'RUNNING';
    return 'PENDING';
  };

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="grill-wizard-question-heading"
      data-testid="grill-me-wizard-modal"
      onClick={(e) => {
        if (e.target === e.currentTarget && !isExecuting) {
          onClose();
        }
      }}
    >
      <div
        ref={dialogSheetRef}
        tabIndex={-1}
        className="modal-sheet"
        style={{
          maxWidth: '600px',
          width: '100%',
          outline: 'none',
        }}
      >
        {/* Sleek Top Progress Line */}
        <div
          aria-hidden="true"
          style={{
            width: '100%',
            height: '3px',
            backgroundColor: 'var(--surface-3)',
            overflow: 'hidden',
            flexShrink: 0,
          }}
        >
          <div
            style={{
              width: `${progressPct}%`,
              height: '100%',
              backgroundColor: 'var(--accent-brand)',
              transition: 'width 200ms var(--ease-out-expo)',
            }}
          />
        </div>

        {/* Modal Masthead */}
        <div
          className="sheet-panel-header"
          style={{
            flexWrap: 'wrap',
            gap: '8px',
          }}
        >
          <div style={{ minWidth: 0, flex: '1 1 220px' }}>
            <div
              className="sheet-panel-kicker"
              style={{
                color: 'var(--ink-secondary)',
                display: 'flex',
                alignItems: 'center',
                gap: '6px',
                flexWrap: 'wrap',
              }}
            >
              <Sparkles size={12} aria-hidden="true" />
              <span>Guided Filing &amp; Call Intake</span>
              {plan?.ticker && (
                <>
                  <span aria-hidden="true">·</span>
                  <span className="tabular-mono" style={{ fontWeight: 700, color: 'var(--ink-primary)' }}>
                    {plan.ticker}
                  </span>
                </>
              )}
            </div>
            <div
              style={{
                marginTop: '2px',
                fontSize: '14px',
                fontWeight: 700,
                color: 'var(--ink-primary)',
                overflowWrap: 'anywhere',
              }}
            >
              {plan?.company_name || initialQuery.trim() || 'Company Audit Preparation'}
            </div>
          </div>

          <div style={{ display: 'inline-flex', alignItems: 'center', gap: '8px', flexShrink: 0 }}>
            {!isLoadingPlan && !isExecuting && (
              <span
                data-testid="grill-wizard-step-pill"
                className="tabular-mono"
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  padding: '3px 9px',
                  borderRadius: '999px',
                  fontSize: '11.5px',
                  fontWeight: 600,
                  backgroundColor: 'var(--surface-elevated)',
                  color: 'var(--ink-primary)',
                  border: '1px solid var(--border-2)',
                }}
              >
                Question {safeStepIdx + 1} of {totalSteps}
              </span>
            )}

            <button
              type="button"
              className="btn-editorial btn-quiet"
              onClick={onClose}
              disabled={isExecuting}
              aria-label="Close intake wizard"
            >
              <X size={15} />
            </button>
          </div>
        </div>

        {/* Top Auto-Fetch Status Strip */}
        {plan && (
          <div
            data-testid="grill-wizard-autofetch-strip"
            style={{
              padding: '9px 18px',
              borderBottom: '1px solid var(--border-1)',
              backgroundColor: 'var(--surface-primary)',
              display: 'flex',
              flexWrap: 'wrap',
              alignItems: 'center',
              gap: '8px',
              fontSize: '12px',
            }}
          >
            {plan.pdf_ready ? (
              <span
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '6px',
                  padding: '3px 9px',
                  borderRadius: '6px',
                  backgroundColor: 'var(--verified-bg)',
                  color: 'var(--verified-text)',
                  border: '1px solid var(--verified-border)',
                  fontWeight: 600,
                  minWidth: 0,
                  overflowWrap: 'anywhere',
                }}
              >
                <CheckCircle2 size={13} aria-hidden="true" style={{ flexShrink: 0 }} />
                <span>
                  Official {plan.filing_form || 'Form 10-Q'} PDF ready ({plan.ticker}
                  {plan.filing_date ? ` · ${plan.filing_date}` : ''})
                </span>
              </span>
            ) : (
              <span
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '6px',
                  padding: '3px 9px',
                  borderRadius: '6px',
                  backgroundColor: 'var(--surface-2)',
                  color: 'var(--ink-primary)',
                  border: '1px solid var(--border-2)',
                  fontWeight: 600,
                }}
              >
                <FileText size={13} aria-hidden="true" style={{ flexShrink: 0 }} />
                <span>PDF &amp; call clip setup ({plan.company_name})</span>
              </span>
            )}

            {plan.audio_ready && (
              <span
                style={{
                  display: 'inline-flex',
                  alignItems: 'center',
                  gap: '5px',
                  padding: '3px 9px',
                  borderRadius: '6px',
                  backgroundColor: 'var(--verified-bg)',
                  color: 'var(--verified-text)',
                  border: '1px solid var(--verified-border)',
                  fontWeight: 600,
                }}
              >
                <Volume2 size={13} aria-hidden="true" style={{ flexShrink: 0 }} />
                <span>✔ Earnings Call Audio ready</span>
              </span>
            )}
          </div>
        )}

        {/* Body: Loading / Execution Checklist / Single Question */}
        <div
          className="sheet-panel-body"
          style={{
            padding: '18px',
            backgroundColor: 'var(--surface-elevated)',
          }}
        >
          {isLoadingPlan ? (
            <div
              style={{
                padding: '28px 12px',
                display: 'flex',
                flexDirection: 'column',
                alignItems: 'center',
                gap: '10px',
                textAlign: 'center',
              }}
            >
              <Loader2
                size={22}
                aria-hidden="true"
                style={{ color: 'var(--accent-brand)', animation: 'spin 1s linear infinite' }}
              />
              <h2
                id="grill-wizard-question-heading"
                style={{
                  margin: 0,
                  fontFamily: 'var(--font-serif)',
                  fontSize: '19px',
                  fontWeight: 600,
                  color: 'var(--ink-primary)',
                }}
              >
                Checking official SEC &amp; SEBI filings for {initialQuery.trim() || 'issuer'}…
              </h2>
              <p style={{ margin: 0, fontSize: '13px', color: 'var(--ink-secondary)' }}>
                Locating the latest statutory filing PDF and call recording options.
              </p>
            </div>
          ) : planError ? (
            <div role="alert" style={{ padding: '12px 0' }}>
              <h2
                id="grill-wizard-question-heading"
                style={{
                  margin: '0 0 8px',
                  fontFamily: 'var(--font-serif)',
                  fontSize: '19px',
                  color: 'var(--ink-primary)',
                }}
              >
                Unable to prepare filing package
              </h2>
              <p style={{ margin: '0 0 12px', fontSize: '13.5px', color: 'var(--sev-critical-text)' }}>
                {planError}
              </p>
              <button type="button" className="btn-editorial" onClick={onClose}>
                Close
              </button>
            </div>
          ) : isExecuting ? (
            <div data-testid="grill-wizard-execution-checklist">
              <h2
                id="grill-wizard-question-heading"
                style={{
                  margin: '0 0 6px',
                  fontFamily: 'var(--font-serif)',
                  fontSize: '20px',
                  fontWeight: 600,
                  lineHeight: 1.35,
                  color: 'var(--ink-primary)',
                }}
              >
                Downloading files &amp; starting cross-examination…
              </h2>
              <p
                style={{
                  margin: '0 0 16px',
                  fontSize: '13px',
                  color: 'var(--ink-secondary)',
                }}
              >
                Both the statutory filing PDF and earnings call audio clip are being saved to your
                Downloads folder and streamed into the audit pipeline.
              </p>

              <div style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
                {checklistSteps.map((step) => {
                  const st = getChecklistState(step.key);
                  const isDone = st === 'COMPLETED';
                  const isCurrent = st === 'RUNNING';

                  return (
                    <div
                      key={step.key}
                      style={{
                        padding: '12px 14px',
                        borderRadius: '10px',
                        border: isDone
                          ? '1px solid var(--verified-border)'
                          : isCurrent
                            ? '1.5px solid var(--border-active)'
                            : '1px solid var(--border-1)',
                        backgroundColor: isDone
                          ? 'var(--verified-bg)'
                          : isCurrent
                            ? 'var(--surface-2)'
                            : 'var(--surface-elevated)',
                        display: 'flex',
                        alignItems: 'flex-start',
                        gap: '10px',
                      }}
                    >
                      <span
                        aria-hidden="true"
                        style={{
                          marginTop: '2px',
                          flexShrink: 0,
                          color: isDone
                            ? 'var(--verified-text)'
                            : isCurrent
                              ? 'var(--ink-primary)'
                              : 'var(--ink-secondary)',
                        }}
                      >
                        {isDone ? (
                          <CheckCircle2 size={16} />
                        ) : isCurrent ? (
                          <Loader2 size={16} className="filing-vault-spinner" />
                        ) : (
                          <Download size={15} />
                        )}
                      </span>
                      <div style={{ minWidth: 0, flex: 1 }}>
                        <div
                          style={{
                            fontSize: '13.5px',
                            fontWeight: 600,
                            color: isDone ? 'var(--verified-text)' : 'var(--ink-primary)',
                          }}
                        >
                          {step.label}
                        </div>
                        <div
                          className="tabular-mono"
                          style={{
                            marginTop: '2px',
                            fontSize: '11.5px',
                            color: isDone ? 'var(--verified-text)' : 'var(--ink-secondary)',
                            overflowWrap: 'anywhere',
                          }}
                        >
                          {step.sublabel}
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          ) : currentQuestion ? (
            <div>
              <h2
                id="grill-wizard-question-heading"
                data-testid="grill-wizard-question-heading"
                style={{
                  margin: '0 0 14px',
                  fontFamily: 'var(--font-serif)',
                  fontSize: '20px',
                  fontWeight: 600,
                  lineHeight: 1.35,
                  color: 'var(--ink-primary)',
                  overflowWrap: 'anywhere',
                }}
              >
                {currentQuestion.question}
              </h2>

              <div
                role="radiogroup"
                aria-labelledby="grill-wizard-question-heading"
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  gap: '10px',
                }}
              >
                {displayOptions.map((opt, idx) => {
                  const isSelected = selectedValue === opt.value;
                  const { cleanLabel, hadRecommendedPrefix } = stripRecommendedPrefix(opt.label);
                  const showRecommendedPill = Boolean(opt.recommended || hadRecommendedPrefix);
                  const needsPdf = optionNeedsPdfFile(currentQuestion, opt.value);
                  const needsAudio = optionNeedsAudioFile(currentQuestion, opt.value);
                  const needsText = optionNeedsInlineText(opt.value);
                  const testId = opt.isOtherSynthetic
                    ? 'grill-option-other'
                    : `grill-option-${idx + 1}`;

                  return (
                    <div
                      key={opt.value}
                      style={{
                        borderRadius: '10px',
                        border: isSelected
                          ? '1.5px solid var(--border-active)'
                          : '1px solid var(--border-2)',
                        backgroundColor: isSelected
                          ? 'var(--surface-2)'
                          : 'var(--surface-elevated)',
                        boxShadow: isSelected ? 'var(--card-shadow)' : 'none',
                        transition:
                          'border-color 140ms ease, background-color 140ms ease, box-shadow 140ms ease',
                        overflow: 'hidden',
                      }}
                    >
                      <button
                        ref={idx === 0 ? firstOptionBtnRef : undefined}
                        type="button"
                        role="radio"
                        aria-checked={isSelected}
                        data-testid={testId}
                        onClick={() => handleSelectOption(opt.value)}
                        style={{
                          appearance: 'none',
                          border: 0,
                          background: 'transparent',
                          width: '100%',
                          minHeight: '48px',
                          padding: '12px 14px',
                          display: 'flex',
                          alignItems: 'flex-start',
                          gap: '12px',
                          textAlign: 'left',
                          cursor: 'pointer',
                          color: 'var(--ink-primary)',
                        }}
                      >
                        {/* Numbered Shortcut Keycap */}
                        <span
                          className="tabular-mono"
                          aria-hidden="true"
                          style={{
                            width: '24px',
                            height: '24px',
                            borderRadius: '6px',
                            display: 'inline-flex',
                            alignItems: 'center',
                            justifyContent: 'center',
                            fontSize: '12px',
                            fontWeight: 700,
                            flexShrink: 0,
                            marginTop: '1px',
                            backgroundColor: isSelected
                              ? 'var(--ink-primary)'
                              : 'var(--surface-2)',
                            color: isSelected
                              ? 'var(--surface-elevated)'
                              : 'var(--ink-primary)',
                            border: '1px solid var(--border-2)',
                          }}
                        >
                          {idx + 1}
                        </span>

                        <span style={{ flex: 1, minWidth: 0 }}>
                          <span
                            style={{
                              display: 'flex',
                              flexWrap: 'wrap',
                              alignItems: 'center',
                              gap: '6px',
                              fontSize: '14px',
                              fontWeight: 600,
                              lineHeight: 1.4,
                              color: 'var(--ink-primary)',
                              overflowWrap: 'anywhere',
                            }}
                          >
                            {showRecommendedPill && (
                              <span
                                style={{
                                  display: 'inline-flex',
                                  alignItems: 'center',
                                  padding: '1px 7px',
                                  borderRadius: '999px',
                                  fontSize: '11px',
                                  fontWeight: 700,
                                  backgroundColor: 'var(--verified-bg)',
                                  color: 'var(--verified-text)',
                                  border: '1px solid var(--verified-border)',
                                }}
                              >
                                (Recommended)
                              </span>
                            )}
                            <span>{cleanLabel}</span>
                          </span>

                          {opt.description && (
                            <span
                              style={{
                                display: 'block',
                                marginTop: '3px',
                                fontSize: '12.5px',
                                lineHeight: 1.45,
                                color: 'var(--ink-secondary)',
                                overflowWrap: 'anywhere',
                              }}
                            >
                              {opt.description}
                            </span>
                          )}
                        </span>

                        {isSelected && (
                          <span
                            aria-hidden="true"
                            style={{
                              color: 'var(--ink-primary)',
                              flexShrink: 0,
                              marginTop: '3px',
                            }}
                          >
                            <Check size={16} />
                          </span>
                        )}
                      </button>

                      {/* Smooth Inline Inputs when option needs file(s) or text */}
                      {isSelected && (needsPdf || needsAudio || needsText) && (
                        <div
                          style={{
                            padding: '0 14px 14px 50px',
                            display: 'flex',
                            flexDirection: 'column',
                            gap: '10px',
                          }}
                        >
                          {needsPdf && (
                            <div>
                              <label
                                htmlFor="grill-pdf-upload-control"
                                style={{
                                  display: 'flex',
                                  alignItems: 'center',
                                  gap: '6px',
                                  fontSize: '12px',
                                  fontWeight: 600,
                                  color: 'var(--ink-primary)',
                                  marginBottom: '5px',
                                }}
                              >
                                <Upload size={13} aria-hidden="true" />
                                <span>Statutory Filing PDF (.pdf)</span>
                              </label>
                              <input
                                id="grill-pdf-upload-control"
                                data-testid="grill-pdf-file-input"
                                type="file"
                                accept=".pdf,application/pdf"
                                className="form-input"
                                onChange={(e) => {
                                  const f = e.target.files?.[0] ?? null;
                                  setUploadedPdfFile(f);
                                  setValidationError(null);
                                }}
                              />
                              {uploadedPdfFile && (
                                <div
                                  className="tabular-mono"
                                  style={{
                                    marginTop: '4px',
                                    fontSize: '11.5px',
                                    color: 'var(--verified-text)',
                                    fontWeight: 600,
                                    overflowWrap: 'anywhere',
                                  }}
                                >
                                  ✔ Attached {uploadedPdfFile.name} (
                                  {formatFileSizeKb(uploadedPdfFile.size)})
                                </div>
                              )}
                            </div>
                          )}

                          {needsAudio && (
                            <div>
                              <label
                                htmlFor="grill-audio-upload-control"
                                style={{
                                  display: 'flex',
                                  alignItems: 'center',
                                  gap: '6px',
                                  fontSize: '12px',
                                  fontWeight: 600,
                                  color: 'var(--ink-primary)',
                                  marginBottom: '5px',
                                }}
                              >
                                <Volume2 size={13} aria-hidden="true" />
                                <span>Earnings Call Recording (.mp3 or .wav)</span>
                              </label>
                              <input
                                id="grill-audio-upload-control"
                                data-testid="grill-audio-file-input"
                                type="file"
                                accept=".mp3,.wav,.m4a,audio/*"
                                className="form-input"
                                onChange={(e) => {
                                  const f = e.target.files?.[0] ?? null;
                                  setUploadedAudioFile(f);
                                  setValidationError(null);
                                }}
                              />
                              {uploadedAudioFile && (
                                <div
                                  className="tabular-mono"
                                  style={{
                                    marginTop: '4px',
                                    fontSize: '11.5px',
                                    color: 'var(--verified-text)',
                                    fontWeight: 600,
                                    overflowWrap: 'anywhere',
                                  }}
                                >
                                  ✔ Attached {uploadedAudioFile.name} (
                                  {formatFileSizeKb(uploadedAudioFile.size)})
                                </div>
                              )}
                            </div>
                          )}

                          {needsText && (
                            <div>
                              <label
                                htmlFor="grill-inline-note-control"
                                style={{
                                  display: 'block',
                                  fontSize: '12px',
                                  fontWeight: 600,
                                  color: 'var(--ink-primary)',
                                  marginBottom: '5px',
                                }}
                              >
                                {opt.value === 'CUSTOM_QUOTE' ||
                                isPasteNotesOption(opt.value)
                                  ? 'Management quote or transcript excerpt'
                                  : 'Custom audit instruction or note'}
                              </label>
                              <input
                                ref={inlineTextInputRef}
                                id="grill-inline-note-control"
                                data-testid="grill-inline-text-input"
                                type="text"
                                className="form-input"
                                placeholder={
                                  opt.value === 'CUSTOM_QUOTE' ||
                                  isPasteNotesOption(opt.value)
                                    ? 'e.g., Gross margin expanded 220 bps year over year to 75.0%…'
                                    : currentQuestion.other_placeholder ||
                                      'Specify what MarginCall should focus on…'
                                }
                                value={customTextByQuestionId[currentQuestion.id] || ''}
                                onChange={(e) => {
                                  const val = e.target.value;
                                  setCustomTextByQuestionId((prev) => ({
                                    ...prev,
                                    [currentQuestion.id]: val,
                                  }));
                                  setValidationError(null);
                                }}
                                onKeyDown={(e) => {
                                  if (e.key === 'Enter') {
                                    e.preventDefault();
                                    if (isFinalStep) {
                                      void handleLaunchAnalysis();
                                    } else {
                                      handleAdvanceStep();
                                    }
                                  }
                                }}
                              />
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>

              {(validationError || executionError) && (
                <div
                  role="alert"
                  data-testid="grill-wizard-alert"
                  style={{
                    marginTop: '12px',
                    padding: '9px 12px',
                    borderRadius: '8px',
                    backgroundColor: 'var(--sev-critical-bg)',
                    border: '1px solid var(--sev-critical-border)',
                    color: 'var(--sev-critical-text)',
                    fontSize: '12.5px',
                    fontWeight: 600,
                  }}
                >
                  {validationError || executionError}
                </div>
              )}

              <div
                style={{
                  marginTop: '12px',
                  fontSize: '12px',
                  color: 'var(--ink-secondary)',
                }}
              >
                Tip: Press keys <strong className="tabular-mono">1</strong>–
                <strong className="tabular-mono">{displayOptions.length}</strong> to choose an
                option, or <strong className="tabular-mono">Esc</strong> to close.
              </div>
            </div>
          ) : null}
        </div>

        {/* Footer Navigation & Primary Launch Button */}
        {!isLoadingPlan && !planError && !isExecuting && (
          <div
            className="modal-footer-bar"
            style={{
              justifyContent: 'space-between',
              alignItems: 'center',
              flexWrap: 'wrap',
              gap: '8px',
            }}
          >
            <div>
              {safeStepIdx > 0 ? (
                <button
                  type="button"
                  data-testid="grill-wizard-back-btn"
                  className="btn-editorial"
                  onClick={handleBackStep}
                  style={{ minHeight: '38px' }}
                >
                  <ArrowLeft size={14} aria-hidden="true" />
                  <span>Back</span>
                </button>
              ) : (
                <button
                  type="button"
                  className="btn-editorial btn-quiet"
                  onClick={onClose}
                  style={{ minHeight: '38px' }}
                >
                  Cancel
                </button>
              )}
            </div>

            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px' }}>
              {!isFinalStep ? (
                <button
                  type="button"
                  data-testid="grill-wizard-next-btn"
                  className="btn-editorial btn-editorial-primary"
                  onClick={handleAdvanceStep}
                  style={{
                    minHeight: '38px',
                    height: 'auto',
                    padding: '8px 14px',
                    whiteSpace: 'normal',
                  }}
                >
                  <span>Continue</span>
                  <ArrowRight size={14} aria-hidden="true" />
                </button>
              ) : (
                <button
                  type="button"
                  data-testid="grill-wizard-launch-btn"
                  className="btn-editorial btn-editorial-primary"
                  onClick={() => void handleLaunchAnalysis()}
                  style={{
                    minHeight: '40px',
                    height: 'auto',
                    padding: '8px 16px',
                    fontWeight: 600,
                    whiteSpace: 'normal',
                    textAlign: 'center',
                  }}
                >
                  <Download size={14} aria-hidden="true" style={{ flexShrink: 0 }} />
                  <span>Download Audio + PDF &amp; Start Analysis</span>
                </button>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};

export default GrillMeIntakeWizard;
