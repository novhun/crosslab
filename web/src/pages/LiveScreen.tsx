import { CameraOutlined, DesktopOutlined, ExpandOutlined, StopOutlined } from "@ant-design/icons";
import { App, Button, Modal, Space, Spin, Tag, Typography } from "antd";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { page } from "../i18n";
import { type Row, when } from "../lib";
import { OsIcon } from "../ui";

const t = page("devices");
const tr = page("remote");

export type LiveSession = { id: string; device_id: string; device: string; kind: "screen" };
type StreamState = "waiting" | "asking" | "on" | "over";

/** Connects to /api/remote/<session.id> and paints live JPEG desktop frames onto a canvas. */
export function LiveCanvas({
  session,
  onEnded,
  onStateChange,
}: {
  session: LiveSession;
  onEnded?: (reason: string) => void;
  onStateChange?: (state: StreamState) => void;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [state, setState] = useState<StreamState>("waiting");
  const [why, setWhy] = useState("");

  useEffect(() => {
    onStateChange?.(state);
  }, [state, onStateChange]);

  useEffect(() => {
    let refused = "";
    let ws: WebSocket | null = null;
    // Slight delay matches Remote.tsx so React StrictMode double-mount does not burn the single-join session.
    const timer = setTimeout(() => {
      ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/remote/${session.id}`);
      ws.binaryType = "arraybuffer";
      ws.onmessage = async (e) => {
        if (typeof e.data !== "string") {
          try {
            const img = await createImageBitmap(new Blob([e.data], { type: "image/jpeg" }));
            const c = canvas.current;
            if (c) {
              if (c.width !== img.width || c.height !== img.height) {
                c.width = img.width;
                c.height = img.height;
              }
              c.getContext("2d")?.drawImage(img, 0, 0);
            }
            img.close();
          } finally {
            if (ws?.readyState === 1) ws.send(JSON.stringify({ t: "drawn" }));
          }
          return;
        }
        const m = JSON.parse(e.data);
        if (m.t === "connected") setState("asking");
        else if (m.t === "refused") {
          refused = String(m.reason).startsWith("Nobody is signed in") ? tr("nobody_at_desktop") : m.reason;
        } else if (m.t === "state") {
          if (m.state === "accepted") setState("on");
          else {
            refused =
              {
                denied: tr("the_person_refused"),
                stopped: tr("the_person_ended_it"),
                cannot_ask: tr("cannot_ask"),
                no_picture: tr("no_picture"),
              }[m.state as string] ?? m.state;
          }
        } else if (m.t === "end") {
          refused ||= m.reason === "The machine did not answer" ? tr("machine_did_not_answer") : m.reason;
        }
      };
      ws.onclose = () => {
        const msg = refused || tr("session_not_available");
        setWhy(msg);
        setState("over");
        onEnded?.(msg);
      };
    });
    return () => {
      clearTimeout(timer);
      if (ws) {
        ws.onclose = null;
        ws.close();
      }
    };
  }, [session.id, onEnded]);

  return (
    <>
      <canvas ref={canvas} role="img" aria-label={tr("remote_screen")} style={{ display: state === "on" ? "block" : "none" }} />
      {state === "on" && (
        <span className="screen-badge">
          <i /> LIVE
        </span>
      )}
      {(state === "waiting" || state === "asking") && (
        <div className="screen-overlay">
          <Spin />
          <span>{state === "asking" ? tr("the_person_is_being_asked") : tr("connecting_to_the_machine")}</span>
        </div>
      )}
      {state === "over" && (
        <div className="screen-overlay">
          <span>{why}</span>
        </div>
      )}
    </>
  );
}

/** Modal live desktop viewer used when clicking Live in the Devices table. */
export function LiveScreenModal({
  device,
  session,
  onClose,
}: {
  device: Row | null;
  session: LiveSession | null;
  onClose: () => void;
}) {
  if (!device || !session) return null;
  return (
    <Modal
      open
      width={980}
      destroyOnHidden
      onCancel={onClose}
      title={
        <Space>
          <OsIcon os={device.os} size={18} />
          <span>{device.name}</span>
          <Tag color="green">{t("live")}</Tag>
        </Space>
      }
      footer={
        <Space>
          <Button onClick={onClose}>{t("stop")}</Button>
        </Space>
      }
    >
      <div className="screen-modal-stage">
        <LiveCanvas session={session} />
      </div>
      <div style={{ marginTop: 8 }}>
        <Typography.Text type="secondary">{tr("this_session_is_logged")}</Typography.Text>
      </div>
    </Modal>
  );
}

/** Card tile for the /devices Screens wall view. */
export function ScreenTile({
  device,
  session,
  canWatch,
  onWatch,
  onStop,
}: {
  device: Row;
  session?: LiveSession;
  canWatch: boolean;
  onWatch: (d: Row) => void;
  onStop: (deviceId: string) => void;
}) {
  const stageRef = useRef<HTMLDivElement>(null);
  const [snapUrl, setSnapUrl] = useState<string>();
  const [snapLoading, setSnapLoading] = useState(false);
  const { message } = App.useApp();

  useEffect(() => () => {
    if (snapUrl) URL.revokeObjectURL(snapUrl);
  }, [snapUrl]);

  const loadSnapshot = async () => {
    if (!device.latest_screenshot_id) return;
    setSnapLoading(true);
    try {
      const r = await fetch(`/api/screenshots/${device.latest_screenshot_id}`);
      if (!r.ok) {
        message.error((await r.json().catch(() => null))?.detail ?? `HTTP ${r.status}`);
        return;
      }
      const next = URL.createObjectURL(await r.blob());
      setSnapUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev);
        return next;
      });
    } finally {
      setSnapLoading(false);
    }
  };

  const isAgent = device.kind === "agent";
  const online = !!device.online && !device.revoked;
  const cpu = device.metrics?.cpu != null ? `${Math.round(device.metrics.cpu)}%` : "–";
  const mem = device.metrics?.mem != null ? `${Math.round(device.metrics.mem)}%` : "–";

  return (
    <div className="screen-card">
      <div className="screen-card-head">
        <div className="screen-card-title">
          <OsIcon os={device.os} size={18} />
          <Link to={`/devices/${device.id}`}>{device.name}</Link>
        </div>
        <Tag color={device.revoked ? "red" : online ? "green" : "default"} style={{ margin: 0 }}>
          {device.revoked ? t("revoked") : online ? "Online" : t("offline")}
        </Tag>
      </div>
      <div className="screen-stage" ref={stageRef}>
        {session ? (
          <LiveCanvas session={session} />
        ) : snapUrl ? (
          <img src={snapUrl} alt={device.name} />
        ) : (
          <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 8, opacity: 0.9 }}>
            <OsIcon os={device.os} size={34} />
            <span style={{ fontSize: 12, color: "#94a3b8" }}>
              {device.os} {device.os_version}
            </span>
            {canWatch && isAgent && online ? (
              <Space>
                <Button size="small" type="primary" icon={<DesktopOutlined />} onClick={() => onWatch(device)}>
                  {t("watch_live")}
                </Button>
                {device.latest_screenshot_id && (
                  <Button size="small" loading={snapLoading} icon={<CameraOutlined />} onClick={loadSnapshot}>
                    {t("snapshot")}
                  </Button>
                )}
              </Space>
            ) : !isAgent ? (
              <Tag color="purple">{t("phone")}</Tag>
            ) : (
              <span style={{ fontSize: 12, color: "#64748b" }}>{t("offline")}</span>
            )}
          </div>
        )}
      </div>
      <div className="screen-card-foot">
        <span>
          {device.ip || "–"} · CPU {cpu} · RAM {mem}
        </span>
        <Space size={4}>
          {session ? (
            <>
              <Button size="small" type="text" icon={<ExpandOutlined />} title={t("expand")} onClick={() => stageRef.current?.requestFullscreen?.().catch(() => null)} />
              <Button size="small" danger icon={<StopOutlined />} onClick={() => onStop(device.id)}>
                {t("stop")}
              </Button>
            </>
          ) : (
            snapUrl && (
              <Button size="small" type="text" onClick={() => setSnapUrl(undefined)}>
                {t("stop")}
              </Button>
            )
          )}
          {!session && device.latest_screenshot_at && !snapUrl && (
            <span title={when(device.latest_screenshot_at)}>{when(device.latest_screenshot_at)}</span>
          )}
        </Space>
      </div>
    </div>
  );
}
