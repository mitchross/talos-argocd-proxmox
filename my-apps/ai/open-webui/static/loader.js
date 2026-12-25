(() => {
  const formatNumber = (value, maximumFractionDigits = 0) =>
    new Intl.NumberFormat(undefined, { maximumFractionDigits }).format(value);

  const parseUsage = (text) => {
    const usage = {};
    if (typeof text !== 'string') return null;

    let depth = 0;
    let currentObj = null;
    for (const line of text.split('\n')) {
      const trimmed = line.trim();
      if (!trimmed) continue;

      if (/^[A-Za-z_][A-Za-z0-9_/]*:\s*\{\s*\}$/.test(trimmed)) continue;
      const openMatch = trimmed.match(/^([A-Za-z_][A-Za-z0-9_/]*):\s*\{$/);
      if (openMatch) {
        depth += 1;
        currentObj = depth === 1 ? openMatch[1] : currentObj;
        continue;
      }
      if (trimmed === '}') {
        if (depth === 0) return null;
        depth -= 1;
        if (depth === 0) currentObj = null;
        continue;
      }
      if (/^[A-Za-z_][A-Za-z0-9_/]*:\s*(?:true|false|null)$/.test(trimmed)) continue;

      const match = trimmed.match(/^([A-Za-z_][A-Za-z0-9_/]*):\s*(?:"([^"]*)"|(-?[\d,]+(?:\.\d+)?))$/);
      if (!match) return null;
      const key = match[1];
      const value =
        match[2] !== undefined ? match[2] : Number(match[3].replace(/,/g, ''));
      if (match[2] === undefined && !Number.isFinite(value)) return null;

      if (depth === 0) {
        usage[key] = value;
      } else if (
        depth === 1 &&
        currentObj === 'prompt_tokens_details' &&
        key === 'cached_tokens' &&
        !Number.isFinite(usage.cache_n) &&
        Number.isFinite(value)
      ) {
        usage.cache_n = value;
      }
    }
    if (depth !== 0) return null;

    const hasLlama =
      Number.isFinite(usage.predicted_per_second) ||
      (Number.isFinite(usage.prompt_n) && Number.isFinite(usage.predicted_n));
    const hasRates =
      Number.isFinite(usage['response_token/s']) ||
      Number.isFinite(usage['prompt_token/s']);
    if (!hasLlama && !hasRates) return null;
    return usage;
  };

  const getDecodeTps = (usage) => {
    if (!usage) return null;
    if (Number.isFinite(usage.predicted_per_second)) return usage.predicted_per_second;
    if (Number.isFinite(usage['response_token/s'])) return usage['response_token/s'];
    return null;
  };

  const getPrefillTps = (usage) => {
    if (!usage) return null;
    if (Number.isFinite(usage.prompt_per_second)) return usage.prompt_per_second;
    if (Number.isFinite(usage['prompt_token/s'])) return usage['prompt_token/s'];
    return null;
  };

  const formatUsage = (usage) => {
    const inputTokens =
      usage.input_tokens ??
      usage.prompt_tokens ??
      (Number.isFinite(usage.prompt_n) ? usage.prompt_n + (usage.cache_n ?? 0) : null);
    const outputTokens =
      usage.output_tokens ?? usage.completion_tokens ?? usage.predicted_n ?? null;
    const totalTokens =
      usage.total_tokens ??
      (Number.isFinite(inputTokens) && Number.isFinite(outputTokens)
        ? inputTokens + outputTokens
        : null);
    const promptSeconds = Number.isFinite(usage.prompt_ms) ? usage.prompt_ms / 1000 : null;
    const outputSeconds = Number.isFinite(usage.predicted_ms) ? usage.predicted_ms / 1000 : null;
    const prefillTps = getPrefillTps(usage);
    const decodeTps = getDecodeTps(usage);
    const lines = [];

    if (Number.isFinite(inputTokens) || promptSeconds !== null || prefillTps !== null) {
      const parts = [];
      if (Number.isFinite(inputTokens)) parts.push(`${formatNumber(inputTokens)} tokens`);
      if (promptSeconds !== null) parts.push(`${formatNumber(promptSeconds, 2)} s`);
      if (prefillTps !== null) parts.push(`${formatNumber(prefillTps, 1)} tok/s`);
      lines.push(`Input:  ${parts.join(' · ')}`);
    }
    if (Number.isFinite(outputTokens) || outputSeconds !== null || decodeTps !== null) {
      const parts = [];
      if (Number.isFinite(outputTokens)) parts.push(`${formatNumber(outputTokens)} tokens`);
      if (outputSeconds !== null) parts.push(`${formatNumber(outputSeconds, 2)} s`);
      if (decodeTps !== null) parts.push(`${formatNumber(decodeTps, 1)} tok/s`);
      lines.push(`Output: ${parts.join(' · ')}`);
    }

    if (Number.isFinite(usage.draft_n) && usage.draft_n > 0) {
      const accepted = usage.draft_n_accepted ?? 0;
      lines.push(
        `MTP:    ${formatNumber(accepted)}/${formatNumber(usage.draft_n)} accepted · ${formatNumber(
          (accepted / usage.draft_n) * 100,
          1
        )}%`
      );
    }

    const totalSeconds =
      Number.isFinite(usage.prompt_ms) && Number.isFinite(usage.predicted_ms)
        ? (usage.prompt_ms + usage.predicted_ms) / 1000
        : null;
    const totalParts = [];
    if (Number.isFinite(totalTokens)) totalParts.push(`${formatNumber(totalTokens)} tokens`);
    if (totalSeconds !== null) {
      totalParts.push(`${formatNumber(totalSeconds, 2)} s`);
    } else if (typeof usage.approximate_total === 'string' && usage.approximate_total) {
      totalParts.push(usage.approximate_total);
    }
    if (Number.isFinite(usage.cache_n)) {
      totalParts.push(usage.cache_n > 0 ? `${formatNumber(usage.cache_n)} cached` : 'uncached');
    }
    if (totalParts.length > 0) {
      lines.push(`Total:  ${totalParts.join(' · ')}`);
    }

    return lines.join('\n');
  };

  const formatInlineBadge = (usage) => {
    const decodeTps = getDecodeTps(usage);
    if (decodeTps !== null) return `${formatNumber(decodeTps, 1)} tok/s`;
    const prefillTps = getPrefillTps(usage);
    if (prefillTps !== null) return `${formatNumber(prefillTps, 1)} prefill tok/s`;
    return null;
  };

  const api = { parseUsage, formatUsage, formatInlineBadge, getDecodeTps, getPrefillTps };
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;
  }

  if (typeof document === 'undefined') return;

  const formatPre = (pre) => {
    if (pre.dataset.friendlyUsageMetrics === 'true') return;
    if (pre.id && pre.id.startsWith('usage-')) return;
    if (pre.querySelector('code')) return;
    if (!pre.closest('.tippy-content, [data-tippy-root]')) return;

    const usage = parseUsage(pre.textContent ?? '');
    if (!usage) return;

    pre.textContent = formatUsage(usage);
    pre.dataset.friendlyUsageMetrics = 'true';
  };

  const syncInlineBadge = (usageEl) => {
    if (!usageEl || !usageEl.id || !usageEl.id.startsWith('usage-')) return;
    const msgId = usageEl.id.slice('usage-'.length);
    if (!msgId) return;
    const usage = parseUsage(usageEl.textContent ?? '');
    const label = formatInlineBadge(usage);
    if (!label) return;

    const infoBtn = document.getElementById(`info-${msgId}`);
    if (!infoBtn || !infoBtn.parentElement) return;

    let badge = infoBtn.parentElement.querySelector(`[data-inline-tps-for="${msgId}"]`);
    if (!badge) {
      badge = document.createElement('span');
      badge.dataset.inlineTps = 'true';
      badge.dataset.inlineTpsFor = msgId;
      badge.className =
        'inline-flex items-center px-1.5 text-xs text-gray-500 dark:text-gray-400 tabular-nums whitespace-nowrap select-none';
      infoBtn.insertAdjacentElement('afterend', badge);
    }

    if (badge.textContent !== label) badge.textContent = label;
    const tooltip = formatUsage(usage);
    if (badge.title !== tooltip) badge.title = tooltip;
  };

  const scan = (node) => {
    if (!node) return;
    if (node.nodeType === 3) {
      const parent = node.parentElement;
      if (parent && parent.id && parent.id.startsWith('usage-')) syncInlineBadge(parent);
      return;
    }
    if (!(node instanceof Element)) return;
    if (node.dataset && node.dataset.inlineTps === 'true') return;

    if (node.matches('pre')) formatPre(node);
    node.querySelectorAll('pre').forEach(formatPre);

    if (node.id && node.id.startsWith('usage-')) syncInlineBadge(node);
    node.querySelectorAll('[id^="usage-"]').forEach(syncInlineBadge);
  };

  let scheduled = false;
  const pending = new Set();
  const flush = () => {
    scheduled = false;
    const nodes = Array.from(pending);
    pending.clear();
    for (const node of nodes) scan(node);
  };
  const queue = (node) => {
    if (!node) return;
    if (node instanceof Element && node.dataset && node.dataset.inlineTps === 'true') return;
    pending.add(node);
    if (!scheduled) {
      scheduled = true;
      (typeof requestAnimationFrame === 'function' ? requestAnimationFrame : setTimeout)(flush, 0);
    }
  };

  new MutationObserver((records) => {
    for (const record of records) {
      if (record.type === 'characterData') {
        queue(record.target);
      } else {
        record.addedNodes.forEach(queue);
      }
    }
  }).observe(document.documentElement, { childList: true, subtree: true, characterData: true });

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => scan(document.body), { once: true });
  } else {
    scan(document.body);
  }
})();
