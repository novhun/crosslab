import { CodeOutlined, DesktopOutlined } from "@ant-design/icons";
import { App, Button } from "antd";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { page } from "../i18n";
import { api, type Row } from "../lib";
import { FormModal, useCan } from "../ui";

const t = page("remote");

/** The two buttons that start a session, for a machine that is online. */
export function RemoteButtons({ device, size }: { device: Row; size?: "small" }) {
  const [kind, setKind] = useState<"terminal" | "screen" | null>(null);
  const go = useNavigate();
  const admin = useCan("admin");
  const operator = useCan("operator");
  const { message } = App.useApp();
  if (!operator || !device.online || device.kind === "mobile") return null;
  return (
    <>
      <Button size={size} icon={<DesktopOutlined />} onClick={() => setKind("screen")}>{t("remote_screen")}</Button>
      {admin && <Button size={size} icon={<CodeOutlined />} disabled={!device.enforcing} title={device.enforcing ? undefined : t("observe_only_no_terminal")} onClick={() => setKind("terminal")}>{t("remote_terminal")}</Button>}
      <FormModal title={kind === "terminal" ? t("remote_terminal") : t("remote_screen")} okText={t("connect")} row={kind ? {} : null} onClose={() => setKind(null)}
        fields={[{ name: "reason", label: t("reason"), required: true, help: kind === "terminal" ? t("terminal_help") : t("screen_help") }]}
        onSave={async (v) => {
          try {
            const s = await api(`/devices/${device.id}/remote`, "POST", { ...v, kind });
            go("/remote", { state: s });
          } catch (e) {
            message.error((e as Error).message, 6);
            throw e;
          }
        }} />
    </>
  );
}
