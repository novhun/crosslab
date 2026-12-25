import { UserOutlined } from "@ant-design/icons";
import { Alert, Checkbox, Form, Modal, Select, Space, Tag, Typography } from "antd";
import { useState } from "react";
import { Link } from "react-router-dom";
import { useAct, useGet, type Row } from "../lib";
import { page } from "../i18n";

const t = page("devices");

/** Who is at the machine now, and whose machine it is. */
export function People({ d }: { d: Row }) {
  const names = d.assigned?.length ? d.assigned.map((a: Row) => a.name).join(", ") : d.assigned_user;
  if (!d.person && !names) return <>–</>;
  return (
    <Space orientation="vertical" size={2}>
      {d.person && <Tag color="green" icon={<UserOutlined />} title={d.seat_user ? t("signed_in_with_crosslab") : t("account_of_the_system")}>{d.person}</Tag>}
      {names && <Typography.Text type="secondary" style={{ fontSize: 12 }}>{t("assigned_to")}: {names}</Typography.Text>}
    </Space>
  );
}

/** Sign-in and people for one machine, or for many: with many, only what is chosen here is changed. */
export function SeatingModal({ devices, onClose }: { devices: Row[]; onClose: () => void }) {
  const act = useAct();
  const users: Row[] | undefined = useGet<Row>("/computer-users").data?.users;
  const one = devices.length === 1 ? devices[0] : undefined;
  const [mode, setMode] = useState<string | undefined>(one?.signin_mode);
  const [change, setChange] = useState(!!one);
  const [ids, setIds] = useState<number[]>(one?.assigned?.map((a: Row) => a.id) ?? []);
  const [only, setOnly] = useState<boolean>(one?.only_assigned ?? true);
  const watching = devices.filter((d) => !d.enforcing);
  const save = () => act.mutateAsync({ path: "/seating", body: { device_ids: devices.map((d) => d.id), signin_mode: mode ?? null, ...(change ? { user_ids: ids, only_assigned: only } : {}) } }).then(onClose, () => null);
  return (
    <Modal open title={`${t("users_and_sign_in")}: ${one ? one.name : t("n_machines", { n: devices.length })}`} okText={t("save_seating")} cancelText={t("cancel_seating")} okButtonProps={{ disabled: !mode && !change }} confirmLoading={act.isPending} onOk={save} onCancel={onClose} width={600}>
      <Form layout="vertical">
        <Form.Item label={t("sign_in_on_this_machine")} htmlFor="signin_mode">
          <Select id="signin_mode" value={mode} onChange={setMode} placeholder={t("keep_as_it_is")} options={(["default", "on", "off"] as const).map((v) => ({ value: v, label: t(`signin_${v}`) }))} />
        </Form.Item>
        {mode === "on" && <Alert type="warning" showIcon style={{ marginBottom: 16 }} title={t("signin_on_warning")} />}
        {mode !== "off" && watching.length > 0 && <Alert type="info" showIcon style={{ marginBottom: 16 }} title={t("signin_observe_note", { names: watching.map((d) => d.name).join(", ") })} />}
        {!one && <Form.Item><Checkbox checked={change} onChange={(e) => setChange(e.target.checked)}>{t("change_the_people")}</Checkbox></Form.Item>}
        {change && <>
          <Form.Item label={t("assigned_people")} htmlFor="seating_users" extra={users && !users.length ? <>{t("no_computer_users_yet")} <Link to="/organization">{t("add_computer_users")}</Link></> : t("assigned_people_help")}>
            <Select id="seating_users" mode="multiple" allowClear optionFilterProp="label" value={ids} onChange={setIds} options={users?.map((u) => ({ value: u.id, label: u.full_name ? `${u.full_name} (${u.username})` : u.username }))} />
          </Form.Item>
          <Checkbox checked={only} disabled={!ids.length} onChange={(e) => setOnly(e.target.checked)}>{t("only_these_people")}</Checkbox>
        </>}
      </Form>
    </Modal>
  );
}
