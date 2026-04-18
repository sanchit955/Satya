// ──────────────────────────────────────────────────────────────
//  formatter.js — WhatsApp Message Formatter (v2 — Hackathon)
//  Compact, mobile-optimized, judge-impressive output.
// ──────────────────────────────────────────────────────────────

const MAX_EXPLANATION_CHARS = 180;
const MAX_ISSUES = 3;
const MAX_COUNTER_CHARS = 140;

/** Verdict → emoji mapping */
function getVerdictEmoji(verdict) {
  const v = (verdict || "").toLowerCase();
  if (v === "fake" || v === "likely fake") return "❌";
  if (v === "uncertain") return "⚠️";
  if (v === "real") return "✅";
  return "⚠️";
}

/** Trim explanation to ~2 mobile lines */
function trimExplanation(text) {
  if (!text) return "Analysis could not be completed.";
  const clean = text.replace(/\s+/g, " ").trim();
  if (clean.length <= MAX_EXPLANATION_CHARS) return clean;
  const slice = clean.slice(0, MAX_EXPLANATION_CHARS);
  const lastDot = Math.max(slice.lastIndexOf(". "), slice.lastIndexOf("! "), slice.lastIndexOf("? "));
  if (lastDot > MAX_EXPLANATION_CHARS * 0.4) return slice.slice(0, lastDot + 1);
  return slice.trimEnd().replace(/[.,;:!?\s]+$/, "") + "…";
}

/** Format issues into max 3 bullet points */
function formatIssues(issues) {
  if (!issues) return "• No specific issues detected.";
  let lines = Array.isArray(issues) ? issues.map(String) : String(issues).split("\n");
  const cleaned = lines
    .map((l) => l.trim().replace(/^[-•*]\s*/, "").trim())
    .filter((l) => l.length > 0)
    .slice(0, MAX_ISSUES);
  if (cleaned.length === 0) return "• No specific issues detected.";
  return cleaned.map((l) => `• ${l}`).join("\n");
}

/** Trim counter message */
function trimCounter(c) {
  if (!c) return "";
  const clean = c.replace(/\s+/g, " ").trim();
  if (clean.length <= MAX_COUNTER_CHARS) return clean;
  const slice = clean.slice(0, MAX_COUNTER_CHARS);
  const sp = slice.lastIndexOf(" ");
  return (sp > MAX_COUNTER_CHARS * 0.6 ? slice.slice(0, sp) : slice) + "…";
}

/**
 * Format SATYA API response → compact WhatsApp message (~12 lines).
 */
function formatResponse(data) {
  const score = data.score ?? 50;
  const verdict = data.verdict ?? "Uncertain";
  const emoji = getVerdictEmoji(verdict);

  const parts = [
    `🚨 *SATYA Fact Check*`,
    ``,
    `📊 *Truth Score:* ${score}/100`,
    `${emoji} *Verdict:* ${verdict.toUpperCase()}`,
    ``,
    `🧠 *Why?* ${trimExplanation(data.explanation)}`,
    ``,
    `⚠️ *Key Issues:*`,
    formatIssues(data.issues),
    ``,
  ];

  const counter = trimCounter(data.counter);
  if (counter) {
    parts.push(`📢 *Reply to Forward:*`);
    parts.push(`"${counter}"`);
    parts.push(``);
  }

  parts.push(`━━━━━━━━━━━━━━━`);
  parts.push(`🤖 SATYA AI`);

  return parts.join("\n");
}

/** One-line error — clean, non-scary */
function formatError() {
  return `⚠️ Unable to analyze this message right now. Please try again.`;
}

/** Compact help message */
function formatHelp() {
  return [
    `🛡️ *SATYA AI Fact Checker*`,
    ``,
    `Forward any suspicious message to me`,
    `and I'll fact-check it instantly.`,
    ``,
    `*Commands:*`,
    `• /analyze <text> — Check a claim`,
    `• /help — This message`,
    `• /status — Backend health`,
    ``,
    `━━━━━━━━━━━━━━━`,
    `🤖 SATYA AI`,
  ].join("\n");
}

module.exports = { formatResponse, formatError, formatHelp };
