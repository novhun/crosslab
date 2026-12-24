import { AimOutlined, CloseOutlined, CodeOutlined, FullscreenOutlined, HomeOutlined, SyncOutlined } from "@ant-design/icons";
import { Alert, Button, Input, Popconfirm, Progress, Select, Space, Switch, Tag, type InputRef } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { COLORS, LabScene, type Item, type Layer, type State } from "../lab3d/scene";
import { api, bytes, t, useAct, useGet, when, type Row } from "../lib";
import { FormModal, useCan, useDepartments } from "../ui";
import { JobModal } from "./Jobs";

const STATE_TEXT: Record<State, string> = { ok: t("ធម្មតា", "Normal"), warning: t("ប្រុងប្រយ័ត្ន", "Warning"), critical: t("ធ្ងន់ធ្ងរ", "Critical"), blocked: t("ផ្តាច់ពីបណ្តាញ", "Cut off"), offline: "Offline" };
const LAYERS: [Layer, string][] = [["traffic", t("ចរាចរណ៍", "Traffic")], ["heat", t("កម្តៅ / CPU", "Heat / CPU")], ["score", t("ផលិតភាព", "Productivity")], ["labels", t("ឈ្មោះ", "Labels")]];
const RANKED: State[] = ["ok", "warning", "critical"];

/** Live machines and network devices as things that stand in a room. */
function useItems() {
  const devices = useGet<Row[]>("/devices").data;
  const net = useGet<Row>("/hosts").data;
  const alerts = useGet<Row[]>("/alerts").data;
  const departments = useDepartments().list;
  const today = new Date().toLocaleDateString("sv"); // YYYY-MM-DD in local time
  const work = useGet<Row>(`/productivity?start=${today}&end=${today}`).data;
  return useMemo(() => {
    const worst = new Map<string, State>();
    for (const a of alerts ?? []) {
      const s: State = a.severity === "critical" ? "critical" : a.severity === "warning" ? "warning" : "ok";
      if (a.device_id && RANKED.indexOf(s) > RANKED.indexOf(worst.get(a.device_id) ?? "ok")) worst.set(a.device_id, s);
    }
    const scores = new Map<string, number | null>((work?.devices ?? []).map((d: Row) => [d.id, d.score]));
    const rows = new Map<string, Row>();
    const items: Item[] = [];
    for (const d of devices ?? []) {
      if (d.revoked) continue;
      const m = d.metrics ?? {}, server = /server/i.test(d.os_version ?? "");
      const id = `d:${d.id}`;
      rows.set(id, d);
      items.push({
        id, kind: server ? "server" : d.kind === "mobile" ? "device" : "pc", zone: server ? "server" : d.department_id ? `dept:${d.department_id}` : "none", name: d.name, sub: d.assigned_user || d.ip || d.os, online: d.online,
        state: d.isolated ? "blocked" : !d.online ? "offline" : (worst.get(d.id) ?? "ok"), cpu: m.cpu, mem: m.mem, disk: m.disks?.length ? Math.max(...m.disks.map((x: Row) => x.percent)) : undefined,
        temp: m.temp, rate: d.online ? ((m.sent ?? 0) + (m.recv ?? 0)) / 60 : 0, score: scores.get(d.id),
      });
    }
    for (const h of net?.hosts ?? []) {
      if (h.device_id) continue; // it already stands there as a computer
      const id = `h:${h.id}`;
      rows.set(id, h);
      items.push({ id, kind: h.protected ? "server" : "device", zone: h.protected ? "server" : "network", name: h.name, sub: h.name === h.ip ? h.vendor || h.mac : h.ip, online: h.online, rate: 0, state: h.blocked ? "blocked" : !h.online ? "offline" : h.trusted ? "ok" : "warning" });
    }
    const names: Record<string, string> = { server: t("Server និង Router", "Servers & router"), none: t("មិនទាន់មានផ្នែក", "No department"), network: t("ឧបករណ៍គ្មាន Agent", "Devices without an agent"), ...Object.fromEntries(departments.map((d) => [`dept:${d.id}`, d.name])) };
    const order = ["server", ...departments.map((d) => `dept:${d.id}`), "none", "network"].filter((k) => items.some((i) => i.zone === k));
    return { items, rows, order, names, ready: !!devices && !!net, router: !!net?.router_enabled };
  }, [devices, net, alerts, departments, work]);
}

export default function Lab({ dark }: { dark: boolean }) {
  const lab = useItems();
  const shell = useRef<HTMLDivElement>(null), box = useRef<HTMLDivElement>(null), scene = useRef<LabScene>(null);
  const [failed, setFailed] = useState(false);
  const [picked, setPicked] = useState<string[]>([]);
  const [hover, setHover] = useState<{ id: string; x: number; y: number } | null>(null);
  const [layers, setLayers] = useState<Record<Layer, boolean>>({ traffic: true, heat: false, score: false, labels: true });
  const [orbit, setOrbit] = useState(false);
  const operator = useCan("operator");
  // The whole document goes full screen, not just the lab: dialogs live outside it and would be invisible.
  const [full, setFull] = useState(false);
  useEffect(() => {
    const change = () => setFull(!!document.fullscreenElement);
    document.addEventListener("fullscreenchange", change);
    return () => {
      document.removeEventListener("fullscreenchange", change);
      if (document.fullscreenElement) document.exitFullscreen().catch(() => null);
    };
  }, []);

  useEffect(() => {
    let s: LabScene | null = null, gone = false;
    // The labels are drawn on canvases, so the Khmer font has to be there first.
    document.fonts.load('700 20px "Noto Sans Khmer Variable"', "កខ").catch(() => null).then(() => {
      if (gone || !box.current) return;
      try {
        s = new LabScene(box.current);
      } catch {
        return setFailed(true);
      }
      s.onHover = (id, x, y) => setHover(id ? { id, x, y } : null);
      s.onPick = (id, add) => setPicked((p) => (add ? (p.includes(id) ? p.filter((i) => i !== id) : [...p, id]) : [id]));
      scene.current = s;
      setStarted((n) => n + 1);
    });
    return () => {
      gone = true;
      scene.current = null;
      s?.dispose();
    };
  }, []);
  const [started, setStarted] = useState(0);
  useEffect(() => { scene.current?.setTheme(dark); }, [dark, started]);
  useEffect(() => { if (lab.ready) scene.current?.setItems(lab.items, lab.order, (k) => lab.names[k]); }, [lab, started]);
  useEffect(() => { for (const [l] of LAYERS) scene.current?.setLayer(l, layers[l]); }, [layers, started]);
  useEffect(() => { scene.current?.setSelected(picked); }, [picked, started]);
  useEffect(() => { if (scene.current) scene.current.orbit = orbit; }, [orbit, started]);

  const find = (id: string) => lab.items.find((i) => i.id === id);
  const chosen = picked.map(find).filter((i): i is Item => !!i);
  const shown = hover && find(hover.id);
  const online = lab.items.filter((i) => i.online).length;
  const open = (id: string) => { setPicked([id]); scene.current?.goItem(id); };
  if (failed) return <Alert type="warning" showIcon title={t("Browser នេះបើក 3D មិនបានទេ", "This browser cannot show 3D")} description={<>{t("សូមបើក WebGL ឬប្រើ", "Switch on WebGL, or use the")} <Link to="/devices">{t("បញ្ជីម៉ាស៊ីន", "machine list")}</Link>.</>} />;
  return (
    <div className={full ? "lab full" : "lab"} ref={shell}>
      <div className="lab-view" ref={box} role="img" aria-label={t(`Lab 3D៖ ${online} ក្នុងចំណោម ${lab.items.length} Online`, `3D lab: ${online} of ${lab.items.length} online`)} />
      <div className="lab-top">
        <div className="lab-bar">
          <Select showSearch allowClear={false} value={null} optionFilterProp="label" placeholder={t("ស្វែងរកម៉ាស៊ីន", "Find a machine")} style={{ width: 210 }} getPopupContainer={() => shell.current!} onChange={(v: string | null) => v && open(v)} options={lab.items.map((i) => ({ value: i.id, label: `${i.name} · ${i.sub}` }))} />
          <Button size="small" icon={<HomeOutlined />} onClick={() => { setOrbit(false); scene.current?.home(); }}>{t("ទាំងអស់", "All")}</Button>
          {lab.order.map((k) => <Button key={k} size="small" onClick={() => { setOrbit(false); scene.current?.goZone(k); }}>{lab.names[k]}</Button>)}
        </div>
        <div className="lab-bar">
          {LAYERS.map(([l, name]) => <label key={l}><Switch size="small" checked={layers[l]} onChange={(v) => setLayers({ ...layers, [l]: v })} /> {name}</label>)}
          <Button size="small" type={orbit ? "primary" : "default"} icon={<SyncOutlined />} onClick={() => setOrbit(!orbit)}>{t("បង្វិល", "Orbit")}</Button>
          <Button size="small" icon={<FullscreenOutlined />} aria-label={t("ពេញអេក្រង់", "Full screen")} onClick={() => (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen()).catch(() => null)} />
        </div>
      </div>
      <div className="lab-bar lab-legend">{(Object.keys(COLORS) as State[]).map((s) => <span key={s}><i style={{ background: COLORS[s] }} />{STATE_TEXT[s]} <b>{lab.items.filter((i) => i.state === s).length}</b></span>)}</div>
      {shown && !picked.includes(shown.id) && <div className="tip lab-tip" style={{ left: hover!.x + 14, top: hover!.y + 14 }}><b>{shown.name}</b><div><span>{STATE_TEXT[shown.state]}</span><span>{shown.sub}</span></div>{shown.cpu != null && <div><span>CPU {Math.round(shown.cpu)}%</span><span>RAM {Math.round(shown.mem ?? 0)}%</span></div>}</div>}
      {chosen.length === 1 && <One key={chosen[0].id} item={chosen[0]} row={lab.rows.get(chosen[0].id)!} router={lab.router} box={() => shell.current!} onFly={() => scene.current?.goItem(chosen[0].id)} onClose={() => setPicked([])} />}
      {chosen.length > 1 && <Many items={chosen} box={() => shell.current!} onClose={() => setPicked([])} />}
      {operator && <Console target={chosen.length === 1 ? chosen[0] : undefined} row={chosen.length === 1 ? lab.rows.get(chosen[0].id) : undefined} />}
      {lab.ready && !lab.items.length && <div className="lab-empty"><Alert type="info" showIcon title={t("មិនទាន់មានម៉ាស៊ីនទេ", "No machines yet")} description={<Link to="/devices?add=1">{t("បន្ថែមម៉ាស៊ីន", "Add machines")}</Link>} /></div>}
    </div>
  );
}

const Bar = ({ name, v }: { name: string; v?: number }) => (v == null ? null : <div className="lab-meter"><span>{name}</span><Progress size="small" percent={Math.round(v)} status={v > 90 ? "exception" : "normal"} /></div>);

function One({ item, row, router, box, onFly, onClose }: { item: Item; row: Row; router: boolean; box: () => HTMLElement; onFly: () => void; onClose: () => void }) {
  const act = useAct();
  const operator = useCan("operator");
  const [ask, setAsk] = useState<"isolate" | "screenshot" | "block" | "message" | null>(null);
  const [job, setJob] = useState(false);
  const agent = item.id.startsWith("d:");
  const run = (kind: string, extra: Row = {}) => act.mutateAsync({ path: "/jobs", body: { kind, device_ids: [row.id], ...extra }, ok: t("បានផ្ញើ", "Sent") });
  const sure = (kind: string, name: string, title: string) => <Popconfirm title={title} getPopupContainer={box} onConfirm={() => run(kind, { delay: 300 })}><Button size="small" danger={kind === "shutdown"}>{name}</Button></Popconfirm>;
  const m = row.metrics ?? {};
  const phone = row.kind === "mobile";
  return (
    <aside className="lab-panel" aria-label={item.name}>
      <header><div><b>{item.name}</b><Tag color={COLORS[item.state]}>{STATE_TEXT[item.state]}</Tag></div><Space size={4}><Button size="small" type="text" icon={<AimOutlined />} aria-label={t("មើលជិត", "Look closer")} onClick={onFly} /><Button size="small" type="text" icon={<CloseOutlined />} aria-label={t("បិទផ្ទាំង", "Close")} onClick={onClose} /></Space></header>
      <p>{agent ? `${row.os} ${row.os_version}` : row.vendor || row.mac}<br />{row.ip}{row.assigned_user && ` · ${row.assigned_user}`}</p>
      {agent && !phone && item.online && <>
        <Bar name="CPU" v={item.cpu} /><Bar name="RAM" v={item.mem} /><Bar name="Disk" v={item.disk} />
        <p>↑ {bytes(m.sent)} · ↓ {bytes(m.recv)} {t("ក្នុងមួយនាទី", "per minute")}{m.temp != null && ` · ${Math.round(m.temp)}°C`}{item.score != null && <><br />{t("ពិន្ទុផលិតភាពថ្ងៃនេះ", "Productivity today")}: {item.score}%</>}</p>
      </>}
      {!item.online && <p>{t("ឃើញចុងក្រោយ", "Last seen")} {when(row.last_seen)}</p>}
      {(row.isolate_reason || row.block_reason) && <Alert type="error" title={row.isolate_reason || row.block_reason} style={{ marginBottom: 10 }} />}
      {agent && !phone && !row.enforcing && <p className="stat-label">{t("Agent នេះមើលប៉ុណ្ណោះ៖ ការបញ្ជាដែលប្តូរម៉ាស៊ីននឹងត្រូវបដិសេធ។", "This agent only observes: commands that change the machine are refused.")}</p>}
      {phone && <p className="stat-label">{t("ទូរសព្ទ៖ ទទួលបានតែសារ។", "Phone: it can only receive messages.")}{m.battery_pct != null && ` · ${t("ថ្ម", "Battery")} ${m.battery_pct}%`}</p>}
      {operator && phone && <Button size="small" onClick={() => setAsk("message")}>{t("ផ្ញើសារ", "Message")}</Button>}
      {operator && agent && !phone && <Space wrap size={6}>
        {row.isolated ? <Button size="small" type="primary" onClick={() => act.mutate({ path: `/devices/${row.id}/release` })}>{t("ភ្ជាប់បណ្តាញវិញ", "Reconnect")}</Button> : <Button size="small" danger onClick={() => setAsk("isolate")}>{t("ផ្តាច់បណ្តាញ", "Cut off")}</Button>}
        {item.online ? <>
          <Button size="small" onClick={() => run("lock").catch(() => null)}>{t("ចាក់សោ", "Lock")}</Button>
          <Button size="small" onClick={() => setAsk("message")}>{t("ផ្ញើសារ", "Message")}</Button>
          <Button size="small" onClick={() => setAsk("screenshot")}>{t("ថតអេក្រង់", "Screenshot")}</Button>
          {sure("sleep", "Sleep", t("ដាក់ឱ្យគេងឥឡូវនេះ?", "Put it to sleep now?"))}
          {sure("restart", t("ចាប់ផ្តើមឡើងវិញ", "Restart"), t("ចាប់ផ្តើមឡើងវិញក្នុង ៥ នាទី?", "Restart in 5 minutes?"))}
          {sure("shutdown", t("បិទម៉ាស៊ីន", "Shut down"), t("បិទក្នុង ៥ នាទី?", "Shut down in 5 minutes?"))}
        </> : <Button size="small" onClick={() => run("wake").catch(() => null)}>{t("បើកម៉ាស៊ីន (WoL)", "Wake up")}</Button>}
        <Button size="small" onClick={() => setJob(true)}>{t("Script, ដំឡើង…", "Script, install…")}</Button>
      </Space>}
      {operator && !agent && (row.blocked ? <Button size="small" type="primary" onClick={() => act.mutate({ path: `/hosts/${row.id}/unblock` })}>{t("បើកអ៊ីនធឺណិតវិញ", "Unblock")}</Button>
        : <Button size="small" danger disabled={!router || row.protected} onClick={() => setAsk("block")}>{t("បិទអ៊ីនធឺណិត", "Block internet")}</Button>)}
      {!agent && !router && <p className="stat-label">{t("ត្រូវភ្ជាប់ Router ជាមុន ដើម្បីបិទ។", "Connect the router first to block it.")}</p>}
      <p style={{ marginBottom: 0 }}><Link to={agent ? `/devices/${row.id}` : "/network"}>{t("ព័ត៌មានលម្អិត", "Full details")}</Link></p>
      <FormModal title={{ isolate: t("ផ្តាច់ពីបណ្តាញ", "Cut off the network"), screenshot: t("ថតអេក្រង់", "Take a screenshot"), block: t("បិទអ៊ីនធឺណិត", "Block internet"), message: t("ផ្ញើសារ", "Send a message") }[ask ?? "message"]} row={ask ? {} : null} onClose={() => setAsk(null)} okText={t("បន្ត", "Continue")}
        fields={ask === "message" ? [{ name: "text", label: t("សារ", "Message"), type: "area", required: true }] : [{ name: "reason", label: t("មូលហេតុ", "Reason"), required: true, help: ask === "screenshot" ? t("អ្នកប្រើម៉ាស៊ីននឹងឃើញមូលហេតុនេះ។", "The person at the machine sees this.") : undefined }]}
        onSave={(v) => (ask === "message" ? run("message", v) : act.mutateAsync({ path: ask === "block" ? `/hosts/${row.id}/block` : `/devices/${row.id}/${ask}`, body: v, ok: t("បានផ្ញើ", "Sent") }))} />
      {job && <JobModal deviceIds={[row.id]} onClose={() => setJob(false)} />}
    </aside>
  );
}

function Many({ items, box, onClose }: { items: Item[]; box: () => HTMLElement; onClose: () => void }) {
  const [job, setJob] = useState(false);
  const act = useAct();
  const operator = useCan("operator");
  const ids = items.filter((i) => i.id.startsWith("d:")).map((i) => i.id.slice(2));
  return (
    <aside className="lab-panel" aria-label={t("បានជ្រើស", "Selected")}>
      <header><b>{t(`បានជ្រើស ${items.length}`, `${items.length} selected`)}</b><Button size="small" type="text" icon={<CloseOutlined />} aria-label={t("បិទផ្ទាំង", "Close")} onClick={onClose} /></header>
      <p>{items.map((i) => i.name).join(", ")}</p>
      {ids.length < items.length && <p className="stat-label">{t("ការបញ្ជាទៅតែម៉ាស៊ីនដែលមាន Agent។", "Commands only go to machines with an agent.")}</p>}
      {operator && ids.length > 0 && <Space wrap size={6}>
        <Popconfirm title={t(`ចាក់សោ ${ids.length} ម៉ាស៊ីន?`, `Lock ${ids.length} machines?`)} getPopupContainer={box} onConfirm={() => act.mutate({ path: "/jobs", body: { kind: "lock", device_ids: ids }, ok: t("បានផ្ញើ", "Sent") })}><Button size="small">{t("ចាក់សោ", "Lock")}</Button></Popconfirm>
        <Button size="small" type="primary" onClick={() => setJob(true)}>{t("បញ្ជាផ្សេងទៀត…", "Other commands…")}</Button>
      </Space>}
      {job && <JobModal deviceIds={ids} onClose={() => setJob(false)} />}
    </aside>
  );
}

const COMMANDS = ["status", "devices", "hosts", "scan", "alerts", "device", "block", "unblock", "lock", "message", "restart", "shutdown", "wake", "help"];
const ALONE = new Set(["status", "devices", "hosts", "scan", "alerts", "help"]);

/** The same commands as the Telegram bot. */
function Console({ target, row }: { target?: Item; row?: Row }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [log, setLog] = useState<{ me: boolean; text: string }[]>([]);
  const past = useRef<string[]>([]), at = useRef(0), end = useRef<HTMLDivElement>(null), input = useRef<InputRef>(null);
  // Braces matter: newer browsers return a promise here, and React would call it as a clean-up.
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [log, open]);
  const send = async (line: string) => {
    if (!line.trim() || busy) return;
    past.current.push(line);
    at.current = past.current.length;
    setText("");
    setBusy(true);
    setLog((l) => [...l, { me: true, text: line }]);
    const reply = await api("/console", "POST", { text: line }).then((r) => r.reply, (e) => e.message);
    setLog((l) => [...l, { me: false, text: reply }].slice(-100));
    setBusy(false);
  };
  const choose = (c: string) => {
    if (ALONE.has(c)) return send(`/${c}`);
    // Only fills the line in: the person still presses Enter.
    setText(`/${c} ${row?.ip ?? target?.name ?? ""}${c === "message" && target ? " " : ""}`);
    input.current?.focus();
  };
  if (!open) return <Button className="lab-console-open" icon={<CodeOutlined />} onClick={() => setOpen(true)}>{t("ផ្ទាំងបញ្ជា", "Console")}</Button>;
  return (
    <section className="lab-console" aria-label={t("ផ្ទាំងបញ្ជា", "Console")}>
      <header><b><CodeOutlined /> {t("ផ្ទាំងបញ្ជា", "Console")}</b><Button size="small" type="text" icon={<CloseOutlined />} aria-label={t("បិទផ្ទាំង", "Close")} onClick={() => setOpen(false)} /></header>
      <div className="lab-log" role="log">{log.length ? log.map((l, i) => <div key={i} className={l.me ? "me" : ""}>{l.me ? `› ${l.text}` : l.text}</div>) : t("ជ្រើសពាក្យបញ្ជា ឬវាយ /help។ ចុចលើម៉ាស៊ីនជាមុន ដើម្បីបំពេញ IP ដោយស្វ័យប្រវត្តិ។", "Pick a command or type /help. Click a machine first to have its IP filled in.")}<div ref={end} /></div>
      <div className="lab-chips">{COMMANDS.map((c) => <Button key={c} size="small" disabled={busy} onClick={() => choose(c)}>/{c}</Button>)}</div>
      <Input ref={input} autoFocus value={text} placeholder="/lock 192.168.1.50" aria-label={t("ពាក្យបញ្ជា", "Command")} onChange={(e) => setText(e.target.value)} onPressEnter={() => send(text)} onKeyDown={(e) => {
        if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
        e.preventDefault();
        at.current = Math.max(0, Math.min(past.current.length, at.current + (e.key === "ArrowUp" ? -1 : 1)));
        setText(past.current[at.current] ?? "");
      }} />
    </section>
  );
}
