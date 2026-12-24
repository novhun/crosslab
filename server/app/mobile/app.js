"use strict";
const $ = (id) => document.getElementById(id);
const LANGUAGES = { en: "English", km: "ខ្មែរ", zh: "中文", vi: "Tiếng Việt", lo: "ລາວ" };
let texts = {};
let last = null; // what the server sent last, to draw it again in another language
const t = (key) => texts[key] || key;

/** The person's own choice, else the phone's language, else the one set for the company. */
async function language(choice) {
  let own = null;
  try {
    if (choice) localStorage.setItem("lang", choice);
    own = localStorage.getItem("lang");
  } catch {
    own = choice; // private window: remembered until the page closes
  }
  const l = own || navigator.languages.map((x) => x.split("-")[0]).find((x) => x in LANGUAGES) || "default";
  texts = await fetch(`langs/${l}.json`).then((r) => r.json());
  document.documentElement.lang = texts.lang === "zh" ? "zh-CN" : texts.lang;
  for (const e of document.querySelectorAll("[data-t]")) e.textContent = t(e.dataset.t);
  $("language").setAttribute("aria-label", t("language"));
  $("language").value = texts.lang;
  if (last) draw(last);
}

let connected = false;
let seen = [];

function about() {
  const a = navigator.userAgent;
  // An iPad calls itself a Mac, but a Mac has no touch screen.
  const [os, version] = /CrOS/.test(a) ? ["ChromeOS", ""]
    : /Android/.test(a) ? ["Android", (a.match(/Android ([\d.]+)/) || [])[1]]
    : /iPhone|iPod/.test(a) ? ["iOS", ((a.match(/OS ([\d_]+)/) || [])[1] || "").replace(/_/g, ".")]
    : /iPad/.test(a) || (/Macintosh/.test(a) && navigator.maxTouchPoints > 1) ? ["iPadOS", (a.match(/Version\/([\d.]+)/) || [])[1]]
    : /Windows/.test(a) ? ["Windows", ""] : /Mac/.test(a) ? ["macOS", ""] : ["Mobile", ""];
  return { os, os_version: version || "" };
}

async function post(path, body) {
  let r;
  try {
    r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json", "X-CrossLab": "1" }, body: JSON.stringify(body) });
  } catch {
    throw Object.assign(new Error(t("offline")), { status: 0 });
  }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(typeof d.detail === "string" ? d.detail : `Error ${r.status}`), { status: r.status });
  return d;
}

function fail(e) {
  $("error").textContent = e ? e.message : "";
  $("error").hidden = !e;
  if (e) $("error").scrollIntoView({ block: "nearest" });
}

function show(on) {
  connected = on;
  $("home").hidden = $("leave").hidden = !on;
  $("join").hidden = on;
}

function draw(d) {
  last = d;
  $("org").textContent = d.org;
  $("who").textContent = `${d.user} · ${d.name}`;
  for (const m of d.messages) {
    if (document.querySelector(`[data-id="${m.id}"]`)) continue;
    const box = document.createElement("article"), ok = document.createElement("button");
    box.dataset.id = m.id;
    box.textContent = m.text;
    ok.dataset.t = "read";
    ok.textContent = t("read");
    // Reported as delivered only when the person says so, not when the page happened to load it.
    ok.onclick = () => { seen.push(m.id); box.remove(); sync(); };
    box.append(ok);
    $("messages").append(box);
    navigator.vibrate?.(200);
  }
  $("tickets").replaceChildren(...(d.tickets.length ? d.tickets : [{ title: t("none_yet") }]).map((x) => {
    const li = document.createElement("li"), s = document.createElement("span");
    li.textContent = x.id ? `#${x.id} ${x.title}` : x.title;
    s.textContent = x.status ? t(`status_${x.status}`) : "";
    li.append(s);
    return li;
  }));
}

async function sync() {
  const sent = seen.slice();
  try {
    const b = await navigator.getBattery?.().catch(() => null);
    const d = await post("m/sync", { ...about(), battery: b ? b.level * 100 : null, seen: sent });
    seen = seen.filter((x) => !sent.includes(x));
    show(true);
    draw(d);
    $("state").textContent = "● Online";
    $("state").className = "on";
  } catch (e) {
    $("state").className = "";
    $("state").textContent = e.status === 401 ? "" : "○ Offline";
    if (e.status === 401) show(false);
  }
}

/** Smaller, upright and always JPEG, whatever the camera makes. Also drops the place where it was taken. */
async function photo(file) {
  const img = await createImageBitmap(file, { imageOrientation: "from-image" });
  const k = Math.min(1, 1800 / Math.max(img.width, img.height)), c = document.createElement("canvas");
  c.width = Math.round(img.width * k);
  c.height = Math.round(img.height * k);
  c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
  return c.toDataURL("image/jpeg", 0.8).split(",")[1];
}

function onSubmit(id, fn) {
  $(id).addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = e.target, button = form.querySelector("button");
    button.disabled = true;
    fail(null);
    try {
      await fn(form.elements, form);
    } catch (x) {
      fail(x);
    } finally {
      button.disabled = false;
    }
  });
}

onSubmit("join", async (f) => {
  await post("m/join", { ...about(), token: f.token.value.trim(), name: f.name.value, user: f.user.value });
  await sync();
});

onSubmit("ticket", async (f, form) => {
  let image = null;
  if (f.photo.files[0]) {
    try {
      image = await photo(f.photo.files[0]);
    } catch {
      throw new Error(t("bad_photo"));
    }
  }
  await post("m/tickets", { title: f.title.value, description: f.description.value, priority: f.priority.value, image });
  form.reset();
  await sync();
});

$("leave").onclick = async () => {
  if (!confirm(t("leave_sure"))) return;
  await post("m/leave", {}).catch(fail);
  location.reload();
};

// The code sits behind the # of the link, which browsers never send to any server. Remove it from the address at once.
const code = new URLSearchParams(location.hash.slice(1)).get("join");
if (code) {
  $("join").elements.token.value = code;
  $("code").hidden = true;
  history.replaceState(null, "", location.pathname);
}
$("join").elements.name.value = `${about().os} ${about().os_version}`.trim();
for (const [k, name] of Object.entries(LANGUAGES)) $("language").add(new Option(name, k));
$("language").onchange = (e) => language(e.target.value);
language().finally(sync);
setInterval(() => connected && !document.hidden && sync(), 20000);
document.addEventListener("visibilitychange", () => connected && !document.hidden && sync());
