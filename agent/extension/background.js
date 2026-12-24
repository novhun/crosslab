// Talks only to the CrossLab agent on this computer. The agent keeps the domain; it keeps the page address too only when
// an admin switched that on. The part after ? or #, which can hold searches and secrets, is never sent.
const AGENT = "http://127.0.0.1:47615/ext/";

async function send(path, body) {
  try {
    const r = await fetch(AGENT + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (r.ok) await applyBlocks((await r.json()).blocked || []);
  } catch {
    // The agent is not running; the last rules stay in force.
  }
}

async function applyBlocks(domains) {
  const old = await chrome.declarativeNetRequest.getDynamicRules();
  const have = old.flatMap((r) => r.condition.requestDomains || []).sort().join();
  if (have === [...domains].sort().join()) return;
  await chrome.declarativeNetRequest.updateDynamicRules({
    removeRuleIds: old.map((r) => r.id),
    addRules: domains.length
      ? [{ id: 1, priority: 1, action: { type: "block" }, condition: { requestDomains: domains, resourceTypes: ["main_frame", "sub_frame", "xmlhttprequest", "websocket", "media", "script"] } }]
      : [],
  });
}

async function report() {
  const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  let domain = "", url = "";
  try {
    const u = new URL(tab.url);
    if (u.protocol.startsWith("http") && !tab.incognito) {
      domain = u.hostname;
      url = u.origin + u.pathname;
    }
  } catch {
    // A new tab or a browser page.
  }
  await send("activity", { domain, url });
}

chrome.tabs.onActivated.addListener(report);
chrome.tabs.onUpdated.addListener((_, change) => change.url && report());
chrome.windows.onFocusChanged.addListener(report);
chrome.alarms.create("tick", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(report);
chrome.runtime.onMessage.addListener((m, sender) => {
  if (m.files?.length && sender.url) send("upload", { domain: new URL(sender.url).hostname, files: m.files });
});
report();
