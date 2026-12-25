import { AimOutlined, CloseOutlined, CodeOutlined, FullscreenOutlined, HomeOutlined, SyncOutlined, UserOutlined } from "@ant-design/icons";
import { Alert, Button, Input, Popconfirm, Progress, Select, Space, Switch, Tag, type InputRef } from "antd";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { COLORS, LabScene, type Item, type Layer, type State } from "../lab3d/scene";
import { api, bytes, useAct, useGet, when, type Row } from "../lib";
import { FormModal, useCan, useDepartments } from "../ui";
import { page } from "../i18n";
import { JobModal } from "./Jobs";
import { RemoteButtons } from "./RemoteStart";
import { SeatingModal } from "./Seating";

const t = page("lab"), machineText = page("devices"), netText = page("network");

type Group = "type" | "os";
const KINDS = ["computer", "phone", "printer", "camera", "router", "nas", "tv"] as const;
const SYSTEMS = ["Windows", "macOS", "Linux", "iOS", "Android", "RouterOS"];
const kindName = (k: string) => (KINDS.includes(k as (typeof KINDS)[number]) ? netText(`kind_${k as (typeof KINDS)[number]}`) : t("unknown_type"));

const STATE_TEXT: Record<State, string> = { ok: t("normal"), warning: t("warning"), critical: t("critical"), blocked: t("cut_off"), offline: "Offline" };
const LAYERS: [Layer, string][] = [["traffic", t("traffic")], ["heat", t("heat_cpu")], ["score", t("productivity")], ["labels", t("labels")]];
const RANKED: State[] = ["ok", "warning", "critical"];

const owners = (d: Row): string => (d.assigned?.length ? d.assigned.map((a: Row) => a.name).join(", ") : d.assigned_user ?? "");

/** Live machines and network devices as things that stand in a room. */
function useItems(group: Group) {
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
        id, kind: server ? "server" : d.kind === "mobile" ? "device" : "pc", model: "phone", zone: server ? "server" : d.department_id ? `dept:${d.department_id}` : "none", name: d.name, person: d.person || undefined, sub: owners(d) ? `${t("assigned_to")}: ${owners(d)}` : d.ip || d.os, online: d.online,
        state: d.isolated ? "blocked" : !d.online ? "offline" : (worst.get(d.id) ?? "ok"), cpu: m.cpu, mem: m.mem, disk: m.disks?.length ? Math.max(...m.disks.map((x: Row) => x.percent)) : undefined,
        temp: m.temp, rate: d.online ? ((m.sent ?? 0) + (m.recv ?? 0)) / 60 : 0, score: scores.get(d.id),
      });
    }
    for (const h of net?.hosts ?? []) {
      if (h.device_id) continue; // it already stands there as a computer
      const id = `h:${h.id}`;
      rows.set(id, h);
      items.push({ id, kind: h.protected ? "server" : "device", model: h.kind, zone: h.protected ? "server" : `net:${(group === "os" ? h.os : h.kind) || "?"}`, name: h.name, sub: [h.name !== h.ip && h.ip, h.os || h.vendor].filter(Boolean).join(" · ") || kindName(h.kind), online: h.online, rate: 0, state: h.blocked ? "blocked" : !h.online ? "offline" : h.trusted ? "ok" : "warning" });
    }
    const names: Record<string, string> = { server: t("servers_router"), none: t("no_department"), ...Object.fromEntries([...(group === "os" ? SYSTEMS : KINDS), "?"].map((k) => [`net:${k}`, t("no_agent_group", { name: group === "type" ? kindName(k) : k === "?" ? t("unknown_os") : k })])), ...Object.fromEntries(departments.map((d) => [`dept:${d.id}`, d.name])) };
    const order = ["server", ...departments.map((d) => `dept:${d.id}`), "none", ...(group === "os" ? SYSTEMS : KINDS).map((k) => `net:${k}`), "net:?"].filter((k) => items.some((i) => i.zone === k));
    return { items, rows, order, names, ready: !!devices && !!net, router: !!net?.router_can?.includes("block") };
  }, [devices, net, alerts, departments, work, group]);
}

export default function Lab({ dark }: { dark: boolean }) {
  const [group, setGroup] = useState<Group>("type");
  const lab = useItems(group);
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
  if (failed) return <Alert type="warning" showIcon title={t("this_browser_cannot_show_3d")} description={<>{t("switch_on_webgl_or_use_the")} <Link to="/devices">{t("machine_list")}</Link>.</>} />;
  return (
    <div className={full ? "lab full" : "lab"} ref={shell}>
      <div className="lab-view" ref={box} role="img" aria-label={t("3d_lab_of_online", { n: online, total: lab.items.length })} />
      <div className="lab-top">
        <div className="lab-bar">
          <Select showSearch allowClear={false} value={null} optionFilterProp="label" placeholder={t("find_a_machine")} style={{ width: 210 }} getPopupContainer={() => shell.current!} onChange={(v: string | null) => v && open(v)} options={lab.items.map((i) => ({ value: i.id, label: [i.name, i.person, i.sub].filter(Boolean).join(" · ") }))} />
          <Button size="small" icon={<HomeOutlined />} onClick={() => { setOrbit(false); scene.current?.home(); }}>{t("all")}</Button>
          {lab.order.map((k) => <Button key={k} size="small" onClick={() => { setOrbit(false); scene.current?.goZone(k); }}>{lab.names[k]} <b>{lab.items.filter((i) => i.zone === k).length}</b></Button>)}
          {lab.items.some((i) => i.id.startsWith("h:")) && <Select<Group> size="small" value={group} aria-label={t("group_devices_without_an_agent")} title={t("group_devices_without_an_agent")} popupMatchSelectWidth={false} getPopupContainer={() => shell.current!} onChange={(v) => { setOrbit(false); setGroup(v); }} options={[{ value: "type", label: t("group_by_type") }, { value: "os", label: t("group_by_os") }]} />}
        </div>
        <div className="lab-bar">
          {LAYERS.map(([l, name]) => <label key={l}><Switch size="small" checked={layers[l]} onChange={(v) => setLayers({ ...layers, [l]: v })} /> {name}</label>)}
          <Button size="small" type={orbit ? "primary" : "default"} icon={<SyncOutlined />} onClick={() => setOrbit(!orbit)}>{t("orbit")}</Button>
          <Button size="small" icon={<FullscreenOutlined />} aria-label={t("full_screen")} onClick={() => (document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen()).catch(() => null)} />
        </div>
      </div>
      <div className="lab-bar lab-legend">{(Object.keys(COLORS) as State[]).map((s) => <span key={s}><i style={{ background: COLORS[s] }} />{STATE_TEXT[s]} <b>{lab.items.filter((i) => i.state === s).length}</b></span>)}<span><UserOutlined /> {t("in_use")} <b>{lab.items.filter((i) => i.person).length}</b></span></div>
      {shown && !picked.includes(shown.id) && <div className="tip lab-tip" style={{ left: hover!.x + 14, top: hover!.y + 14 }}><b>{shown.name}</b><div><span>{STATE_TEXT[shown.state]}</span><span>{shown.sub}</span></div>{shown.person && <div><span>{t("using_it_now")}</span><b>{shown.person}</b></div>}{shown.cpu != null && <div><span>CPU {Math.round(shown.cpu)}%</span><span>RAM {Math.round(shown.mem ?? 0)}%</span></div>}</div>}
      {chosen.length === 1 && <One key={chosen[0].id} item={chosen[0]} row={lab.rows.get(chosen[0].id)!} router={lab.router} box={() => shell.current!} onFly={() => scene.current?.goItem(chosen[0].id)} onClose={() => setPicked([])} />}
      {chosen.length > 1 && <Many items={chosen} box={() => shell.current!} onClose={() => setPicked([])} />}
      {operator && <Console target={chosen.length === 1 ? chosen[0] : undefined} row={chosen.length === 1 ? lab.rows.get(chosen[0].id) : undefined} />}
      {lab.ready && !lab.items.length && <div className="lab-empty"><Alert type="info" showIcon title={t("no_machines_yet")} description={<Link to="/devices?add=1">{t("add_machines")}</Link>} /></div>}
    </div>
  );
}

const Bar = ({ name, v }: { name: string; v?: number }) => (v == null ? null : <div className="lab-meter"><span>{name}</span><Progress size="small" percent={Math.round(v)} status={v > 90 ? "exception" : "normal"} /></div>);

function One({ item, row, router, box, onFly, onClose }: { item: Item; row: Row; router: boolean; box: () => HTMLElement; onFly: () => void; onClose: () => void }) {
  const act = useAct();
  const operator = useCan("operator");
  const admin = useCan("admin");
  const [seating, setSeating] = useState(false);
  const [ask, setAsk] = useState<"isolate" | "screenshot" | "block" | "message" | null>(null);
  const [job, setJob] = useState(false);
  const agent = item.id.startsWith("d:");
  const run = (kind: string, extra: Row = {}) => act.mutateAsync({ path: "/jobs", body: { kind, device_ids: [row.id], ...extra }, ok: t("sent_2") });
  const sure = (kind: string, name: string, title: string) => <Popconfirm title={title} getPopupContainer={box} onConfirm={() => run(kind, { delay: 300 })}><Button size="small" danger={kind === "shutdown"}>{name}</Button></Popconfirm>;
  const m = row.metrics ?? {};
  const phone = row.kind === "mobile";
  return (
    <aside className="lab-panel" aria-label={item.name}>
      <header><div><b>{item.name}</b><Tag color={COLORS[item.state]}>{STATE_TEXT[item.state]}</Tag></div><Space size={4}><Button size="small" type="text" icon={<AimOutlined />} aria-label={t("look_closer")} onClick={onFly} /><Button size="small" type="text" icon={<CloseOutlined />} aria-label={t("close")} onClick={onClose} /></Space></header>
      <p>{agent ? `${row.os} ${row.os_version}` : <>{t("type")}: <b>{kindName(row.kind)}</b><br />OS: <b>{row.os || t("unknown_os")}</b>{(row.vendor || row.mac) && <><br />{row.vendor || row.mac}</>}</>}<br />{row.ip}</p>
      {!agent && <p className="stat-label">{t("guessed_from_the_scan")}</p>}
      {agent && <p>{item.online && <><UserOutlined /> {item.person ? <>{t("using_it_now")}: <b>{item.person}</b></> : t("nobody_is_using_it")}<br /></>}{owners(row) && <>{t("assigned_to")}: {owners(row)}</>}</p>}
      {agent && !phone && item.online && <>
        <Bar name="CPU" v={item.cpu} /><Bar name="RAM" v={item.mem} /><Bar name="Disk" v={item.disk} />
        <p>↑ {bytes(m.sent)} · ↓ {bytes(m.recv)} {t("per_minute")}{m.temp != null && ` · ${Math.round(m.temp)}°C`}{item.score != null && <><br />{t("productivity_today")}: {item.score}%</>}</p>
      </>}
      {!item.online && <p>{t("last_seen")} {when(row.last_seen)}</p>}
      {(row.isolate_reason || row.block_reason) && <Alert type="error" title={row.isolate_reason || row.block_reason} style={{ marginBottom: 10 }} />}
      {agent && !phone && !row.enforcing && <p className="stat-label">{t("this_agent_only_observes_commands")}</p>}
      {phone && <p className="stat-label">{t("phone_it_can_only_receive_messages")}{m.battery_pct != null && ` · ${t("battery")} ${m.battery_pct}%`}</p>}
      {operator && phone && <Button size="small" onClick={() => setAsk("message")}>{t("lab_message")}</Button>}
      {operator && agent && !phone && <Space wrap size={6}>
        {row.isolated ? <Button size="small" type="primary" onClick={() => act.mutate({ path: `/devices/${row.id}/release` })}>{t("reconnect")}</Button> : <Button size="small" danger onClick={() => setAsk("isolate")}>{t("cut_off_2")}</Button>}
        {item.online ? <>
          <RemoteButtons device={row} size="small" />
          <Button size="small" onClick={() => run("lock").catch(() => null)}>{t("lock")}</Button>
          <Button size="small" onClick={() => setAsk("message")}>{t("lab_message")}</Button>
          <Button size="small" onClick={() => setAsk("screenshot")}>{t("screenshot")}</Button>
          {sure("sleep", "Sleep", t("put_it_to_sleep_now"))}
          {sure("restart", t("restart"), t("restart_in_5_minutes"))}
          {sure("shutdown", t("shut_down"), t("shut_down_in_5_minutes"))}
        </> : <Button size="small" onClick={() => run("wake").catch(() => null)}>{t("wake_up")}</Button>}
        <Button size="small" onClick={() => setJob(true)}>{t("script_install")}</Button>
      </Space>}
      {admin && agent && !phone && <p style={{ margin: "10px 0" }}><Button size="small" icon={<UserOutlined />} onClick={() => setSeating(true)}>{machineText("users_and_sign_in")}</Button></p>}
      {operator && !agent && (row.blocked ? <Button size="small" type="primary" onClick={() => act.mutate({ path: `/hosts/${row.id}/unblock` })}>{t("unblock")}</Button>
        : <Button size="small" danger disabled={!router || row.protected} onClick={() => setAsk("block")}>{t("block_internet")}</Button>)}
      {!agent && !router && <p className="stat-label">{t("connect_the_router_first_to_block")}</p>}
      <p style={{ marginBottom: 0 }}><Link to={agent ? `/devices/${row.id}` : "/network"}>{t("full_details")}</Link></p>
      <FormModal title={{ isolate: t("cut_off_the_network"), screenshot: t("take_a_screenshot"), block: t("block_internet"), message: t("send_a_message") }[ask ?? "message"]} row={ask ? {} : null} onClose={() => setAsk(null)} okText={t("continue")}
        fields={ask === "message" ? [{ name: "text", label: t("message"), type: "area", required: true }] : [{ name: "reason", label: t("reason"), required: true, help: ask === "screenshot" ? t("the_person_at_the_machine_sees") : undefined }]}
        onSave={(v) => (ask === "message" ? run("message", v) : act.mutateAsync({ path: ask === "block" ? `/hosts/${row.id}/block` : `/devices/${row.id}/${ask}`, body: v, ok: t("sent_2") }))} />
      {seating && <SeatingModal devices={[row]} onClose={() => setSeating(false)} />}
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
    <aside className="lab-panel" aria-label={t("selected")}>
      <header><b>{t("selected_2", { n: items.length })}</b><Button size="small" type="text" icon={<CloseOutlined />} aria-label={t("close")} onClick={onClose} /></header>
      <p>{items.map((i) => i.name).join(", ")}</p>
      {ids.length < items.length && <p className="stat-label">{t("commands_only_go_to_machines_with")}</p>}
      {operator && ids.length > 0 && <Space wrap size={6}>
        <Popconfirm title={t("lock_machines", { n: ids.length })} getPopupContainer={box} onConfirm={() => act.mutate({ path: "/jobs", body: { kind: "lock", device_ids: ids }, ok: t("sent_2") })}><Button size="small">{t("lock")}</Button></Popconfirm>
        <Button size="small" type="primary" onClick={() => setJob(true)}>{t("other_commands")}</Button>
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
  if (!open) return <Button className="lab-console-open" icon={<CodeOutlined />} onClick={() => setOpen(true)}>{t("console")}</Button>;
  return (
    <section className="lab-console" aria-label={t("console")}>
      <header><b><CodeOutlined /> {t("console")}</b><Button size="small" type="text" icon={<CloseOutlined />} aria-label={t("close")} onClick={() => setOpen(false)} /></header>
      <div className="lab-log" role="log">{log.length ? log.map((l, i) => <div key={i} className={l.me ? "me" : ""}>{l.me ? `› ${l.text}` : l.text}</div>) : t("pick_a_command_or_type_help_click")}<div ref={end} /></div>
      <div className="lab-chips">{COMMANDS.map((c) => <Button key={c} size="small" disabled={busy} onClick={() => choose(c)}>/{c}</Button>)}</div>
      <Input ref={input} autoFocus value={text} placeholder="/lock 192.168.1.50" aria-label={t("command")} onChange={(e) => setText(e.target.value)} onPressEnter={() => send(text)} onKeyDown={(e) => {
        if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
        e.preventDefault();
        at.current = Math.max(0, Math.min(past.current.length, at.current + (e.key === "ArrowUp" ? -1 : 1)));
        setText(past.current[at.current] ?? "");
      }} />
    </section>
  );
}
