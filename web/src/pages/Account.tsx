import { App, Button, Card, Form, Input, QRCode } from "antd";
import { useContext, useState } from "react";
import { api, useAct, type Row } from "../lib";
import { page } from "../i18n";
import { Head, UserContext } from "../ui";

const t = page("account");

export default function Account() {
  const user = useContext(UserContext);
  const act = useAct();
  const { message } = App.useApp();
  const [totp, setTotp] = useState<Row | null>(null);
  const [form] = Form.useForm();
  const need = [{ required: true, message: t("required") }];
  return (
    <>
      <Head title={t("my_account")} sub={user.username} />
      <div className="grid-2">
        <Card title={t("change_password")}>
          <Form form={form} layout="vertical" onFinish={(v) => act.mutate({ path: "/me/password", body: v }, { onSuccess: () => form.resetFields() })}>
            <Form.Item name="current" label={t("current_password")} rules={need}><Input.Password autoComplete="current-password" /></Form.Item>
            <Form.Item name="new" label={t("new_password_10_characters")} rules={need}><Input.Password autoComplete="new-password" /></Form.Item>
            <Button type="primary" htmlType="submit">{t("change")}</Button>
          </Form>
        </Card>
        <Card title={t("two_step_sign_in_2fa")}>
          {user.totp_enabled ? (
            <Form layout="vertical" onFinish={(v) => act.mutate({ path: "/me/totp/disable", body: { otp: "", ...v } })}>
              <p>{t("it_is_on_enter_your_password_to")}</p>
              <Form.Item name="password" label={t("password")} rules={need}><Input.Password autoComplete="current-password" /></Form.Item>
              <Button danger htmlType="submit">{t("turn_off")}</Button>
            </Form>
          ) : totp ? (
            <Form layout="vertical" onFinish={(v) => act.mutate({ path: "/me/totp/enable", body: v }, { onSuccess: () => setTotp(null) })}>
              <p>{t("scan_this_with_google")}</p>
              <QRCode value={totp.uri} />
              <p><code>{totp.secret}</code></p>
              <Form.Item name="otp" label={t("6_digit_code")} rules={need}><Input inputMode="numeric" autoComplete="one-time-code" /></Form.Item>
              <Button type="primary" htmlType="submit">{t("confirm")}</Button>
            </Form>
          ) : (
            <><p>{t("this_account_can_control_every")}</p>
              <Button type="primary" onClick={() => api("/me/totp/start", "POST").then(setTotp, (e) => message.error(e.message))}>{t("turn_on")}</Button></>
          )}
        </Card>
      </div>
    </>
  );
}
