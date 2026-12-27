(function () {
  'use strict';

  const SOURCE_LABELS = {
    'https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth': 'HDFC Mid Cap Fund',
    'https://groww.in/mutual-funds/hdfc-small-cap-fund-direct-growth': 'HDFC Small Cap Fund',
    'https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth': 'HDFC Large Cap Fund',
    'https://groww.in/mutual-funds/hdfc-silver-etf-fof-direct-growth': 'HDFC Silver ETF FoF',
    'https://groww.in/mutual-funds/hdfc-multi-cap-fund-direct-growth': 'HDFC Multi Cap Fund',
  };

  const BADGE_BASE = 'inline-flex items-center gap-xs px-md py-xs rounded-full border';

  const STATES = {
    loading: {
      label: 'Checking official sources…',
      icon: 'schedule',
      tone: 'bg-surface-subtle text-on-surface-muted border-outline-subtle',
    },
    factual: {
      label: 'Factual answer',
      icon: 'check_circle',
      tone: 'bg-status-factual-bg text-status-factual-text border-status-factual-border',
    },
    refusal: {
      label: 'Advice not provided',
      icon: 'info',
      tone: 'bg-status-refusal-bg text-status-refusal-text border-status-refusal-border',
    },
    performance: {
      label: 'Performance info',
      icon: 'info',
      tone: 'bg-status-performance-bg text-status-performance-text border-status-performance-border',
    },
    unavailable: {
      label: 'Fact not available',
      icon: 'help',
      tone: 'bg-status-unavailable-bg text-status-unavailable-text border-status-unavailable-border',
    },
    pii: {
      label: 'Personal data warning',
      icon: 'shield',
      tone: 'bg-status-pii-bg text-status-pii-text border-status-pii-border',
    },
    error: {
      label: 'Unable to answer',
      icon: 'error',
      tone: 'bg-status-unavailable-bg text-status-unavailable-text border-status-unavailable-border',
    },
  };

  // Mirrors PII_PATTERNS in src/query/guardrails.py. The server check stays authoritative.
  const PII_PATTERNS = [
    /[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}/i,
    /\b[a-z]{5}\d{4}[a-z]\b/i,
    /(?<!\d)[2-9]\d{3}[\s-]?\d{4}[\s-]?\d{4}(?!\d)/,
    /\b(?:otp|one[\s-]?time[\s-]?password|verification\s+code)\b\D{0,20}\d{4,8}(?!\d)|(?<!\d)\d{4,8}\s+is\s+(?:my|the)\s+(?:otp|one[\s-]?time[\s-]?password)\b/i,
    /(?<![\d+])(?:\+?91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}(?!\d)/,
    /(?:\b(?:folio|account|acct|a\/c|demat|dp\s+id|client\s+id|customer\s+id|crn)\b)(?:\s*(?:number|no\.?|num|id|#))?\s*(?:is\s+)?[:#-]?\s*\d{4,}|(?<!\d)\d{9,18}(?!\d)/i,
  ];

  const INPUT_NORMAL = ['border-outline-subtle', 'focus:border-primary', 'focus:ring-primary/20'];
  const INPUT_PII = ['border-status-pii-border', 'focus:border-status-pii-text', 'focus:ring-status-pii-border'];

  const FALLBACK_ERROR = 'Something went wrong. No answer was generated.';
  const NETWORK_ERROR = 'Could not reach the assistant. Check that the API is running and try again.';

  const el = (id) => document.getElementById(id);
  const form = el('faq-form');
  const input = el('question-input');
  const askButton = el('ask-button');
  const piiAlert = el('pii-inline-alert');
  const answerSection = el('answer-section');
  const badge = el('answer-status-badge');
  const badgeIcon = el('answer-status-icon');
  const badgeLabel = el('answer-status-label');
  const copyButton = el('copy-answer-btn');
  const copyIcon = el('copy-answer-icon');
  const questionText = el('answer-question');
  const answerText = el('answer-text');
  const answerSkeleton = el('answer-skeleton');
  const answerFooter = el('answer-footer');
  const footerSkeleton = el('footer-skeleton');
  const sourceRow = el('answer-source-row');
  const sourceLink = el('answer-source-link');
  const updatedRow = el('answer-updated-row');
  const updatedText = el('answer-updated');

  let busy = false;
  let piiFlagged = false;
  let copyText = '';

  function containsPii(text) {
    return PII_PATTERNS.some((pattern) => pattern.test(text));
  }

  function syncPiiGuard() {
    piiFlagged = containsPii(input.value);
    piiAlert.hidden = !piiFlagged;
    input.classList.remove(...(piiFlagged ? INPUT_NORMAL : INPUT_PII));
    input.classList.add(...(piiFlagged ? INPUT_PII : INPUT_NORMAL));
    if (piiFlagged) {
      input.setAttribute('aria-invalid', 'true');
      input.setAttribute('aria-describedby', 'pii-inline-alert question-helper-text');
      answerSection.hidden = true;
    } else {
      input.removeAttribute('aria-invalid');
      input.setAttribute('aria-describedby', 'question-helper-text');
    }
    askButton.disabled = busy || piiFlagged;
  }

  function setBadge(state) {
    badge.className = BADGE_BASE + ' ' + state.tone;
    badgeIcon.textContent = state.icon;
    badgeLabel.textContent = state.label;
  }

  function showLoading(question) {
    answerSection.hidden = false;
    setBadge(STATES.loading);
    questionText.textContent = question;
    answerText.hidden = true;
    answerSkeleton.hidden = false;
    answerFooter.hidden = true;
    footerSkeleton.hidden = false;
    copyButton.hidden = true;
    copyText = '';
  }

  function showResult(state, answer, citationUrl, lastUpdated) {
    answerSection.hidden = false;
    setBadge(state);
    answerText.textContent = answer;
    answerText.hidden = false;
    answerSkeleton.hidden = true;
    footerSkeleton.hidden = true;

    const lines = [answer];
    sourceRow.hidden = !citationUrl;
    if (citationUrl) {
      const scheme = SOURCE_LABELS[citationUrl];
      sourceLink.href = citationUrl;
      sourceLink.textContent = scheme ? 'groww.in · ' + scheme : citationUrl;
      lines.push('Source: ' + citationUrl);
    } else {
      sourceLink.removeAttribute('href');
      sourceLink.textContent = '';
    }

    updatedRow.hidden = !lastUpdated;
    if (lastUpdated) {
      updatedText.textContent = 'Last updated from sources: ' + lastUpdated;
      lines.push(updatedText.textContent);
    }

    answerFooter.hidden = !citationUrl && !lastUpdated;
    copyText = lines.join('\n');
    copyButton.hidden = false;
  }

  function showResponse(body) {
    const state = STATES[body.route] || STATES.unavailable;
    showResult(state, body.answer || '', body.citation_url || null, body.last_updated || null);
  }

  function showError(detail) {
    showResult(STATES.error, detail || FALLBACK_ERROR, null, null);
    copyButton.hidden = true;
  }

  async function ask(question) {
    busy = true;
    askButton.disabled = true;
    showLoading(question);
    try {
      const response = await fetch('/api/ask', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question: question }),
      });
      const body = await response.json().catch(() => ({}));
      if (response.ok) {
        showResponse(body);
      } else {
        showError(typeof body.detail === 'string' ? body.detail : FALLBACK_ERROR);
      }
    } catch (error) {
      showError(NETWORK_ERROR);
    } finally {
      busy = false;
      syncPiiGuard();
    }
  }

  input.addEventListener('input', syncPiiGuard);

  document.querySelectorAll('.example-card').forEach((card) => {
    card.addEventListener('click', () => {
      input.value = card.getAttribute('data-example-question') || '';
      syncPiiGuard();
      input.focus();
    });
  });

  form.addEventListener('submit', (event) => {
    event.preventDefault();
    const question = input.value.trim();
    if (!question || busy) return;
    syncPiiGuard();
    if (piiFlagged) return;
    ask(question);
  });

  copyButton.addEventListener('click', () => {
    if (!copyText || !navigator.clipboard) return;
    navigator.clipboard.writeText(copyText).then(() => {
      copyIcon.textContent = 'check';
      setTimeout(() => { copyIcon.textContent = 'content_copy'; }, 1500);
    }).catch(() => {});
  });

  syncPiiGuard();
})();
