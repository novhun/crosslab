import { FullscreenOutlined } from "@ant-design/icons";
import { FitAddon } from "@xterm/addon-fit";
import { Terminal } from "@xterm/xterm";
import "@xterm/xterm/css/xterm.css";
import { Alert, Button, Select, Space, Spin, Switch, Tag } from "antd";
import { useCallback, useEffect, useRef, useState } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { page } from "../i18n";
import type { Row } from "../lib";
import { Head } from "../ui";

const t = page("remote");
type State = "waiting" | "asking" | "on" | "over";
type Send = (m: Row) => void;

/** One connection, one session: leaving this page ends it. */
export default function Remote() {
  const start = useLocation().state as { id: string; kind: "terminal" | "screen"; device: string; device_id: string } | null;
  const go = useNavigate();
  const [state, setState] = useState<State>("waiting");
  const [why, setWhy] = useState("");
  const [info, setInfo] = useState<Row>({ control: false, monitors: 1 });
  const socket = useRef<WebSocket>(null);
  const onData = useRef<(d: ArrayBuffer) => void>(() => {});
  const send: Send = useCallback((m) => { if (socket.current?.readyState === 1) socket.current.send(JSON.stringify(m)); }, []);

  useEffect(() => {
    if (!start) return;
    let refused = "";
    // Later than the first render: React mounts twice while developing, and a session can only be joined once.
    const timer = setTimeout(() => {
      const ws = (socket.current = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/remote/${start.id}`));
      ws.binaryType = "arraybuffer";
      ws.onmessage = (e) => {
        if (typeof e.data !== "string") return onData.current(e.data);
        const m = JSON.parse(e.data);
        if (m.t === "connected") setState(start.kind === "terminal" ? "on" : "asking");
        else if (m.t === "refused") refused = String(m.reason).startsWith("Nobody is signed in") ? t("nobody_at_desktop") : m.reason;
        else if (m.t === "state") {
          if (m.state === "accepted") {
            setInfo(m);
            setState("on");
          } else refused = { denied: t("the_person_refused"), stopped: t("the_person_ended_it"), cannot_ask: t("cannot_ask"), no_picture: t("no_picture") }[m.state as string] ?? m.state;
        } else if (m.t === "end") refused ||= m.reason === "The machine did not answer" ? t("machine_did_not_answer") : m.reason;
      };
      ws.onclose = () => {
        setWhy(refused || t("session_not_available"));
        setState("over");
      };
    });
    return () => {
      clearTimeout(timer);
      if (socket.current) {
        socket.current.onclose = null;
        socket.current.close();
      }
    };
  }, [start]);

  if (!start) return <Navigate to="/devices" replace />;
  return (
    <>
      <Head title={`${start.device} · ${start.kind === "terminal" ? t("remote_terminal") : t("remote_screen")}`} sub={t("this_session_is_logged")}>
        <Tag color={{ waiting: "processing", asking: "processing", on: "green", over: "default" }[state]}>{{ waiting: t("connecting"), asking: t("waiting_for_consent"), on: t("connected"), over: t("ended") }[state]}</Tag>
        <Button danger={state !== "over"} onClick={() => go(`/devices/${start.device_id}`)}>{state === "over" ? t("back") : t("end_session")}</Button>
      </Head>
      {state === "over" && <Alert type="info" showIcon title={why} style={{ marginBottom: 12 }} />}
      {(state === "waiting" || state === "asking") && <Space style={{ margin: 24 }}><Spin /> {state === "asking" ? t("the_person_is_being_asked") : t("connecting_to_the_machine")}</Space>}
      {start.kind === "terminal" ? <Shell on={state === "on"} shown={state !== "waiting"} send={send} onData={onData} /> : <Screen on={state === "on"} info={info} send={send} onData={onData} />}
    </>
  );
}

function Shell({ on, shown, send, onData }: { on: boolean; shown: boolean; send: Send; onData: { current: (d: ArrayBuffer) => void } }) {
  const box = useRef<HTMLDivElement>(null), term = useRef<Terminal>(null), fit = useRef<FitAddon>(null);
  useEffect(() => {
    const x = (term.current = new Terminal({ cursorBlink: true, fontSize: 14, fontFamily: 'ui-monospace, Menlo, Consolas, "Noto Sans Khmer Variable", monospace', scrollback: 5000, theme: { background: "#14171c" } }));
    const f = (fit.current = new FitAddon());
    x.loadAddon(f);
    x.open(box.current!);
    onData.current = (d) => x.write(new Uint8Array(d));
    const typed = x.onData((d) => send({ t: "in", d })), sized = x.onResize((s) => send({ t: "size", r: s.rows, c: s.cols }));
    const watch = new ResizeObserver(() => f.fit());
    watch.observe(box.current!);
    return () => {
      watch.disconnect();
      typed.dispose();
      sized.dispose();
      x.dispose();
    };
  }, [send, onData]);
  useEffect(() => {
    if (!on) return;
    fit.current!.fit();
    send({ t: "size", r: term.current!.rows, c: term.current!.cols });
    term.current!.focus();
  }, [on, send]);
  return <div className="remote-term" style={{ visibility: shown ? undefined : "hidden" }}><div ref={box} /></div>;
}

function Screen({ on, info, send, onData }: { on: boolean; info: Row; send: Send; onData: { current: (d: ArrayBuffer) => void } }) {
  const canvas = useRef<HTMLCanvasElement>(null), keys = useRef<HTMLTextAreaElement>(null), shell = useRef<HTMLDivElement>(null);
  const [control, setControl] = useState(false);
  const moved = useRef(0);
  const active = on && control;
  useEffect(() => {
    onData.current = async (d) => {
      try {
        const img = await createImageBitmap(new Blob([d], { type: "image/jpeg" })), c = canvas.current;
        if (c) {
          if (c.width !== img.width || c.height !== img.height) (c.width = img.width), (c.height = img.height);
          c.getContext("2d")!.drawImage(img, 0, 0);
        }
        img.close();
      } finally {
        send({ t: "drawn" }); // asks for the next picture
      }
    };
  }, [send, onData]);
  const at = (e: { clientX: number; clientY: number }) => {
    const r = canvas.current!.getBoundingClientRect();
    return { x: (e.clientX - r.left) / r.width, y: (e.clientY - r.top) / r.height };
  };
  useEffect(() => {
    const c = canvas.current!;
    // Not through React: its wheel listeners cannot stop the page from scrolling.
    const wheel = (e: WheelEvent) => {
      if (!active) return;
      e.preventDefault();
      send({ t: "wheel", ...at(e), dy: Math.sign(e.deltaY) * Math.max(1, Math.round(Math.abs(e.deltaY) / 100)) });
    };
    c.addEventListener("wheel", wheel, { passive: false });
    if (active) keys.current!.focus();
    return () => c.removeEventListener("wheel", wheel);
  }, [active, send]);
  const held = useRef(new Set<string>());
  const key = (down: boolean) => (e: React.KeyboardEvent) => {
    if (!active) return;
    e.stopPropagation();
    // Plain letters arrive through the text field below, which also covers input methods (Khmer, Chinese, …).
    // What was sent as pressed must be sent as released, whatever is held by then.
    const plain = e.nativeEvent.isComposing || (e.key.length === 1 && !e.ctrlKey && !e.altKey && !e.metaKey) || ["Process", "Dead", "Unidentified"].includes(e.key);
    if (down ? plain : !held.current.has(e.key)) return;
    e.preventDefault();
    // Ctrl and the like may have been pressed before this field had the focus.
    if (down) for (const [name, on] of [["Control", e.ctrlKey], ["Alt", e.altKey], ["Meta", e.metaKey], ["Shift", e.shiftKey]] as const) {
      if (on && !held.current.has(name)) {
        held.current.add(name);
        if (name !== e.key) send({ t: "key", k: name, down: true });
      }
    }
    down ? held.current.add(e.key) : held.current.delete(e.key);
    send({ t: "key", k: e.key, down });
  };
  const typed = (e: { currentTarget: HTMLTextAreaElement }) => {
    const text = e.currentTarget.value;
    e.currentTarget.value = "";
    if (active && text) send({ t: "text", d: text.slice(0, 5000) });
  };
  const mouse = (a: "down" | "up") => (e: React.PointerEvent) => {
    if (!active) return;
    e.preventDefault();
    keys.current!.focus();
    if (a === "down") canvas.current!.setPointerCapture(e.pointerId);
    send({ t: "mouse", a, ...at(e), b: e.button });
  };
  return (
    <div style={{ display: on ? undefined : "none" }}>
      <Space wrap style={{ marginBottom: 12 }}>
        {info.control ? <label><Switch checked={control} onChange={setControl} /> {t("control_mouse_and_keyboard")}</label> : <span className="stat-label">{t("view_only")}</span>}
        {info.monitors > 1 && <Select defaultValue={0} onChange={(n) => send({ t: "monitor", n })} options={Array.from({ length: info.monitors }, (_, n) => ({ value: n, label: t("monitor", { n: n + 1 }) }))} />}
        {active && ["Escape", "Tab", "Meta"].map((k) => <Button key={k} size="small" onClick={() => { send({ t: "key", k, down: true }); send({ t: "key", k, down: false }); keys.current!.focus(); }}>{k === "Meta" ? "Win / ⌘" : k}</Button>)}
        <Button size="small" icon={<FullscreenOutlined />} onClick={() => shell.current?.requestFullscreen().then(() => keys.current?.focus())}>{t("full_screen")}</Button>
      </Space>
      <div className="remote-screen" ref={shell}>
        <textarea ref={keys} className="remote-keys" aria-label={t("control_mouse_and_keyboard")} autoCapitalize="off" autoComplete="off" spellCheck={false} onKeyDown={key(true)} onKeyUp={key(false)}
          onInput={(e) => !(e.nativeEvent as InputEvent).isComposing && typed(e)} onCompositionEnd={typed} onBlur={() => { for (const k of held.current) send({ t: "key", k, down: false }); held.current.clear(); }} />
        <canvas ref={canvas} role="img" aria-label={t("remote_screen")} style={{ cursor: active ? "crosshair" : "default" }} onContextMenu={(e) => active && e.preventDefault()}
          onPointerDown={mouse("down")} onPointerUp={mouse("up")} onPointerMove={(e) => {
            if (!active || e.timeStamp - moved.current < 40) return;
            moved.current = e.timeStamp;
            send({ t: "mouse", a: "move", ...at(e) });
          }} />
      </div>
    </div>
  );
}
