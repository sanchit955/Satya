// ──────────────────────────────────────────────────────────────
//  api.js — SATYA Backend Communication Layer
//  Handles all HTTP calls to the FastAPI /analyze endpoint.
// ──────────────────────────────────────────────────────────────

const axios = require("axios");

// ── Configuration ────────────────────────────────────────────
const BACKEND_URL = process.env.SATYA_BACKEND_URL || "http://127.0.0.1:8000";
const ANALYZE_ENDPOINT = `${BACKEND_URL}/analyze`;
const HEALTH_ENDPOINT = `${BACKEND_URL}/health`;
const REQUEST_TIMEOUT_MS = 120_000; // 2 minutes — LLM can be slow

// ── Debug toggle — mirrors DEMO_MODE in bot.js ───────────────
const DEBUG = true;

/**
 * Send text to SATYA /analyze endpoint for fact-checking.
 *
 * @param {string} text — The message text to analyze.
 * @returns {Promise<Object>} Parsed response from SATYA backend.
 * @throws {Error} If the backend is unreachable or returns an error.
 */
async function analyzeText(text) {
  if (DEBUG) {
    console.log(`\n[API] ──────────────────────────────────────`);
    console.log(`[API] POST ${ANALYZE_ENDPOINT}`);
    console.log(`[API] Body: { text: "${text.slice(0, 80)}${text.length > 80 ? "…" : ""}" }`);
    console.log(`[API] Timeout: ${REQUEST_TIMEOUT_MS / 1000}s`);
    console.log(`[API] ──────────────────────────────────────`);
  }

  const startTime = Date.now();

  try {
    const response = await axios({
      method: "POST",
      url: ANALYZE_ENDPOINT,
      data: { text },
      timeout: REQUEST_TIMEOUT_MS,
      headers: { "Content-Type": "application/json" },
      // CRITICAL: Prevent axios from following redirects and changing method.
      // FastAPI can issue 307 redirects (e.g. /analyze → /analyze/) which
      // axios follows as GET, causing "Method Not Allowed".
      maxRedirects: 0,
      validateStatus: (status) => status >= 200 && status < 400,
    });

    const elapsed = ((Date.now() - startTime) / 1000).toFixed(2);

    if (DEBUG) {
      console.log(`[API] ✅ HTTP ${response.status} in ${elapsed}s`);
      console.log(`[API] Score: ${response.data.score} | Verdict: ${response.data.verdict}`);
    }

    return response.data;
  } catch (error) {
    const elapsed = ((Date.now() - startTime) / 1000).toFixed(2);

    // ── Connection refused — backend not running ─────────
    if (error.code === "ECONNREFUSED") {
      console.error(`[API] ❌ ECONNREFUSED — Backend not running at ${BACKEND_URL}`);
      console.error(`[API]    Fix: cd Backend && python main.py`);
      throw new Error("Backend not running. Start FastAPI first.");
    }

    // ── Timeout ──────────────────────────────────────────
    if (error.code === "ETIMEDOUT" || error.code === "ECONNABORTED") {
      console.error(`[API] ❌ Timeout after ${elapsed}s`);
      throw new Error("Analysis timed out. AI model may be overloaded.");
    }

    // ── HTTP error response (4xx/5xx) ────────────────────
    if (error.response) {
      const status = error.response.status;
      const detail = error.response.data?.detail || JSON.stringify(error.response.data);

      console.error(`[API] ❌ HTTP ${status}: ${detail}`);

      // 307/308 redirect — the real "Method Not Allowed" culprit
      if (status === 307 || status === 308) {
        const redirectUrl = error.response.headers?.location || "unknown";
        console.error(`[API] ⚠️  Redirect to: ${redirectUrl}`);
        console.error(`[API]    This causes GET fallback → "Method Not Allowed"`);
        console.error(`[API]    Fix: Use the redirect URL directly, or add trailing slash`);

        // Auto-retry with the redirect URL
        if (redirectUrl && redirectUrl !== "unknown") {
          console.log(`[API] 🔄 Retrying with redirect URL: ${redirectUrl}`);
          try {
            const retryResp = await axios.post(redirectUrl, { text }, {
              timeout: REQUEST_TIMEOUT_MS,
              headers: { "Content-Type": "application/json" },
            });
            if (DEBUG) console.log(`[API] ✅ Retry succeeded — score=${retryResp.data.score}`);
            return retryResp.data;
          } catch (retryErr) {
            console.error(`[API] ❌ Retry also failed: ${retryErr.message}`);
          }
        }
      }

      if (status === 405) {
        console.error(`[API] ⚠️  "Method Not Allowed" — endpoint only accepts POST`);
        console.error(`[API]    Verify: curl -X POST ${ANALYZE_ENDPOINT} -H "Content-Type: application/json" -d '{"text":"test"}'`);
      }

      if (status === 422) {
        console.error(`[API] ⚠️  Validation error — check request body format`);
        console.error(`[API]    Expected: { "text": "<string>" }`);
      }

      throw new Error(`Backend HTTP ${status}: ${detail}`);
    }

    // ── Unknown error ────────────────────────────────────
    console.error(`[API] ❌ Unexpected error after ${elapsed}s:`, error.message);
    throw error;
  }
}

/**
 * Check if the SATYA backend is healthy and ready.
 *
 * @returns {Promise<Object>} Health status from backend.
 */
async function checkHealth() {
  try {
    const response = await axios.get(HEALTH_ENDPOINT, { timeout: 5000 });
    return response.data;
  } catch (error) {
    return {
      status: "unreachable",
      error: error.message,
    };
  }
}

/**
 * Quick connectivity test — call this at boot to validate the full path.
 * Returns { ok, message, elapsed }
 */
async function testConnection() {
  console.log(`\n[API] 🔌 Testing connection to ${ANALYZE_ENDPOINT}...`);
  const start = Date.now();

  try {
    // Send a minimal test payload
    const resp = await axios.post(
      ANALYZE_ENDPOINT,
      { text: "test connection from WhatsApp bot" },
      { timeout: 30000, headers: { "Content-Type": "application/json" } }
    );
    const elapsed = ((Date.now() - start) / 1000).toFixed(2);
    console.log(`[API] ✅ Connection OK — HTTP ${resp.status} in ${elapsed}s`);
    console.log(`[API]    Score: ${resp.data.score} | Verdict: ${resp.data.verdict}`);
    return { ok: true, message: `HTTP ${resp.status}`, elapsed };
  } catch (error) {
    const elapsed = ((Date.now() - start) / 1000).toFixed(2);
    const msg = error.response
      ? `HTTP ${error.response.status}: ${error.response.data?.detail || error.message}`
      : error.code || error.message;
    console.error(`[API] ❌ Connection FAILED after ${elapsed}s — ${msg}`);
    return { ok: false, message: msg, elapsed };
  }
}

module.exports = { analyzeText, checkHealth, testConnection };
