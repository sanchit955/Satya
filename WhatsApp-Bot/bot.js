// bot.js — SATYA WhatsApp Bot v4 — FIXED MESSAGE DETECTION
// 🔴 NO FILTERS | NO UNREAD BADGES | WATCHES ACTIVE CHAT DIRECTLY

const puppeteer = require("puppeteer");
const { analyzeText, checkHealth, testConnection } = require("./api");
const { formatResponse, formatError, formatHelp } = require("./formatter");

const DEBUG = true;
const CONFIG = {
  headless: false,
  userDataDir: "./whatsapp-session",
  pollIntervalMs: 2000,
  replyDelayMs: 1000,
  maxMessageLength: 5000,
  commandPrefix: "/",
};

// STATE — simple last-message tracking instead of giant Set
let lastMessageText = "";
let lastMessageTime = "";
const stats = { received: 0, analyzed: 0, errors: 0 };
let pollCount = 0;

function sleep(ms) { return new Promise(r => setTimeout(r, ms)); }
function now() { return new Date().toLocaleTimeString("en-IN", { hour12: false }); }
function dbg(emoji, ...a) { if (DEBUG) console.log(`[${now()}] ${emoji}`, ...a); }

// ═══════════════════════════════════════════════════════════
//  LAUNCH & LOGIN
// ═══════════════════════════════════════════════════════════
async function launchWhatsApp() {
  console.log("\n" + "═".repeat(55));
  console.log("  🚀 SATYA Bot v4 — FIXED MESSAGE DETECTION");
  console.log("═".repeat(55));

  dbg("🔌", "Checking backend...");
  const health = await checkHealth();
  if (health.status === "unreachable") {
    console.warn("[BOOT] ⚠️  Backend NOT reachable — start: cd Backend && python main.py");
  } else {
    dbg("✅", `Backend: ${health.status}`);
    const conn = await testConnection();
    dbg(conn.ok ? "✅" : "❌", `POST /analyze: ${conn.message}`);
  }

  dbg("🌐", "Launching browser...");
  const browser = await puppeteer.launch({
    headless: CONFIG.headless,
    userDataDir: CONFIG.userDataDir,
    args: ["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage",
           "--disable-gpu", "--window-size=1280,900"],
  });

  const page = await browser.newPage();
  await page.setViewport({ width: 1280, height: 900 });

  await page.goto("https://web.whatsapp.com", { waitUntil: "domcontentloaded", timeout: 60000 });

  console.log("\n[QR] Scan the QR code in the browser window\n");

  // Try multiple login selectors
  const loginSels = ['[data-testid="chat-list"]', "#pane-side", '[aria-label="Chat list"]', "div.two"];
  let loggedIn = false;
  for (const sel of loginSels) {
    if (loggedIn) break;
    try { await page.waitForSelector(sel, { timeout: 30000 }); loggedIn = true; dbg("✅", `Login via: ${sel}`); }
    catch { /* try next */ }
  }
  if (!loggedIn) { console.error("❌ Login timed out."); await browser.close(); process.exit(1); }

  console.log("[QR] ✅ Logged in!\n");
  return { browser, page };
}

// ═══════════════════════════════════════════════════════════
//  GET LAST MESSAGE FROM ACTIVE CHAT — THE FIX
//  No unread badges. No complex filtering.
//  Just reads the last message in whatever chat is open.
// ═══════════════════════════════════════════════════════════
async function getLastIncomingMessage(page) {
  return await page.evaluate(() => {
    // Strategy: find ALL message rows, get the last one that isn't ours

    // Try multiple container selectors (WhatsApp updates these)
    let msgEls = document.querySelectorAll('[data-testid="msg-container"]');
    if (msgEls.length === 0) msgEls = document.querySelectorAll('div[data-id]');
    if (msgEls.length === 0) msgEls = document.querySelectorAll('div[role="row"]');

    if (msgEls.length === 0) return { found: false, debug: "no-msg-containers", total: 0 };

    // Walk backwards from the end to find the last incoming message
    const arr = Array.from(msgEls);
    for (let i = arr.length - 1; i >= Math.max(0, arr.length - 10); i--) {
      const el = arr[i];

      // Detect if sent by me: check marks = my message
      const isMyMsg = !!(
        el.querySelector('[data-testid="msg-dblcheck"]') ||
        el.querySelector('[data-testid="msg-check"]') ||
        el.querySelector('[data-icon="msg-dblcheck"]') ||
        el.querySelector('[data-icon="msg-check"]') ||
        el.querySelector('[data-icon="msg-time"]')
      );

      if (isMyMsg) continue; // Skip our own messages

      // Skip system messages
      if (el.closest('[data-testid="system-message"]')) continue;

      // Extract text — try every known selector
      const textEl =
        el.querySelector('[data-testid="balloon-message-text"]') ||
        el.querySelector(".selectable-text.copyable-text") ||
        el.querySelector(".selectable-text") ||
        el.querySelector("span.selectable-text");

      // Fallback: just get innerText of the whole message bubble
      let text = textEl?.innerText?.trim() || textEl?.textContent?.trim() || "";

      if (!text) {
        // Nuclear fallback — get any text content from the message
        const bubble = el.querySelector('div[data-pre-plain-text]') || el;
        text = bubble.innerText?.trim() || "";
        // Remove timestamp/metadata that might be appended
        text = text.replace(/\d{1,2}:\d{2}\s*(am|pm|AM|PM)?\s*$/g, "").trim();
      }

      if (!text) continue;

      // Get timestamp
      const timeEl = el.querySelector('[data-testid="msg-meta"] span') ||
                     el.querySelector('span[data-testid="msg-time"]');
      const timestamp = timeEl?.textContent?.trim() || "";

      // Get chat name from header
      const headerEl = document.querySelector('[data-testid="conversation-header"] span[title]') ||
                       document.querySelector('header span[title]');
      const chatName = headerEl?.getAttribute("title") || headerEl?.textContent?.trim() || "Unknown";

      return { found: true, text, timestamp, chatName, total: msgEls.length, index: i };
    }

    return { found: false, debug: "all-msgs-are-outgoing-or-empty", total: msgEls.length };
  });
}

// ═══════════════════════════════════════════════════════════
//  SEND MESSAGE
// ═══════════════════════════════════════════════════════════
async function sendMessage(page, text) {
  dbg("📤", `Sending (${text.length} chars)...`);
  const sels = [
    '[data-testid="conversation-compose-box-input"]',
    'div[contenteditable="true"][data-tab="10"]',
    'div[contenteditable="true"][data-tab="1"]',
    'footer div[contenteditable="true"]',
  ];

  let box = null;
  for (const s of sels) {
    try { await page.waitForSelector(s, { timeout: 2000 }); box = await page.$(s); if (box) break; }
    catch { /* next */ }
  }
  if (!box) { console.error("[SEND] ❌ Input box not found!"); return false; }

  await box.click(); await sleep(300);
  const lines = text.split("\n");
  for (let i = 0; i < lines.length; i++) {
    if (i > 0) { await page.keyboard.down("Shift"); await page.keyboard.press("Enter"); await page.keyboard.up("Shift"); }
    await page.keyboard.type(lines[i], { delay: 3 });
  }
  await sleep(300);
  await page.keyboard.press("Enter");
  await sleep(300);
  dbg("✅", "Sent!");
  return true;
}

// ═══════════════════════════════════════════════════════════
//  PROCESS MESSAGE — NO FILTERS, FULL PIPELINE
// ═══════════════════════════════════════════════════════════
async function processMessage(page, chatName, messageText) {
  stats.received++;
  console.log("\n" + "▓".repeat(55));
  console.log("▓  📥 RAW EVENT TRIGGERED");
  console.log("▓".repeat(55));
  console.log(`📨 MESSAGE RECEIVED: "${messageText}"`);
  console.log(`👤 FROM: ${chatName}`);
  console.log(`🔍 LENGTH: ${messageText.length}`);

  // Command handling
  if (messageText.startsWith(CONFIG.commandPrefix)) {
    const parts = messageText.slice(1).trim().split(/\s+/);
    const cmd = parts[0]?.toLowerCase();
    if (cmd === "help") { await sendMessage(page, formatHelp()); return; }
    if (cmd === "status") {
      const h = await checkHealth();
      await sendMessage(page, `🤖 *SATYA Status*\nAPI: ${h.status === "ready" ? "✅" : "⚠️ " + h.status}`);
      return;
    }
    if (cmd === "analyze" && parts.length > 1) { messageText = parts.slice(1).join(" "); }
  }

  const finalText = (messageText.trim() || "test").slice(0, CONFIG.maxMessageLength);
  console.log(`\n➡️  Sending to API: "${finalText.slice(0, 80)}"`);

  try {
    const result = await analyzeText(finalText);
    console.log(`📦 API RESPONSE: score=${result.score} verdict=${result.verdict}`);

    const reply = formatResponse(result);
    console.log(`\n🧠 FORMATTED OUTPUT:\n${reply}`);

    await sleep(CONFIG.replyDelayMs);
    console.log(`\n📤 SENDING MESSAGE...`);
    const sent = await sendMessage(page, reply);

    if (sent) { stats.analyzed++; console.log(`✅ MESSAGE SENT SUCCESSFULLY`); }
    else { stats.errors++; console.error(`❌ Send failed`); }
  } catch (err) {
    stats.errors++;
    console.error(`❌ ERROR: ${err.message}`);
    try { await sendMessage(page, "⚠️ Unable to analyze this message right now. Please try again."); }
    catch (e) { console.error(`❌ Error reply also failed: ${e.message}`); }
  }

  console.log(`[STATS] 📊 Received: ${stats.received} | Analyzed: ${stats.analyzed} | Errors: ${stats.errors}`);
  console.log("▓".repeat(55) + "\n");
}

// ═══════════════════════════════════════════════════════════
//  POLLING LOOP — THE CORE FIX
//
//  OLD (broken): Depend on unread badges → badges not found → 0 msgs
//  NEW (fixed):  Always read last message in active chat → compare
//                with lastMessageText → if different → process it
// ═══════════════════════════════════════════════════════════
async function pollForMessages(page) {
  console.log("\n" + "═".repeat(55));
  console.log("  👂 SATYA Bot v4 — ACTIVE CHAT MONITORING");
  console.log("  ✅ Strategy: Read last message every 2s");
  console.log("  ✅ No unread badge dependency");
  console.log("  🔴 ALL FILTERS: DISABLED");
  console.log("═".repeat(55) + "\n");

  while (true) {
    pollCount++;

    try {
      if (pollCount % 15 === 0) {
        dbg("👀", `Heartbeat #${pollCount} | received=${stats.received} analyzed=${stats.analyzed}`);
      }

      // ── THE FIX: Just read the last incoming message ───
      const msg = await getLastIncomingMessage(page);

      if (pollCount % 30 === 0) {
        // Periodic DOM health check
        dbg("🔍", `DOM: ${msg.total || 0} msg containers, found=${msg.found}, debug=${msg.debug || "ok"}`);
      }

      if (!msg.found) {
        // No incoming message found — could be:
        // 1. No chat is open (user needs to open a chat)
        // 2. All messages are outgoing
        // 3. Selectors don't match
        if (pollCount % 30 === 0) {
          dbg("⚠️", `No incoming message detected. Reason: ${msg.debug || "unknown"}. Total containers: ${msg.total}`);
          if (msg.total === 0) {
            dbg("💡", "No message containers found. Is a chat open? Open any chat in the browser.");
          }
        }
        await sleep(CONFIG.pollIntervalMs);
        continue;
      }

      // ── Duplicate check: compare with last processed ───
      // Use text + timestamp as the unique key
      const msgKey = `${msg.text}::${msg.timestamp}`;
      const lastKey = `${lastMessageText}::${lastMessageTime}`;

      if (msgKey === lastKey) {
        // Same message as before — skip
        await sleep(CONFIG.pollIntervalMs);
        continue;
      }

      // ── NEW MESSAGE DETECTED! ──────────────────────────
      dbg("🔔", `NEW MESSAGE DETECTED!`);
      dbg("🔔", `Chat: "${msg.chatName}"`);
      dbg("🔔", `Text: "${msg.text.slice(0, 80)}"`);
      dbg("🔔", `Time: ${msg.timestamp}`);

      // Update tracking
      lastMessageText = msg.text;
      lastMessageTime = msg.timestamp;

      // PROCESS IT — no filters, no cooldown
      await processMessage(page, msg.chatName, msg.text);

    } catch (error) {
      if (error.message?.includes("Execution context was destroyed")) {
        dbg("⚠️", "Page reload — waiting 5s...");
        await sleep(5000);
        continue;
      }
      if (error.message?.includes("Target closed")) {
        console.error("[POLL] ❌ Browser closed."); process.exit(0);
      }
      console.error(`[POLL] ❌ ${error.message}`);
      if (DEBUG) console.error(error.stack);
    }

    await sleep(CONFIG.pollIntervalMs);
  }
}

// ═══════════════════════════════════════════════════════════
//  ENTRY
// ═══════════════════════════════════════════════════════════
async function main() {
  console.clear();
  console.log(`
  ╔══════════════════════════════════════════╗
  ║   🛡️  SATYA WhatsApp Bot v4             ║
  ║   🔧 FIXED MESSAGE DETECTION            ║
  ║   🔴 NO FILTERS — DEBUG MODE            ║
  ╚══════════════════════════════════════════╝
  `);

  try {
    const { browser, page } = await launchWhatsApp();
    const shutdown = async () => {
      console.log(`\n[SHUTDOWN] Stats: ${JSON.stringify(stats)}`);
      try { await browser.close(); } catch {}
      process.exit(0);
    };
    process.on("SIGINT", shutdown);
    process.on("SIGTERM", shutdown);
    await pollForMessages(page);
  } catch (error) {
    console.error("\n[FATAL]", error.message, error.stack);
    process.exit(1);
  }
}

main();
