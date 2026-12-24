import { App, Button, Card, Form, Input, QRCode } from "antd";
import { useContext, useState } from "react";
import { api, t, useAct, type Row } from "../lib";
import { Head, UserContext } from "../ui";

export default function Account() {
  const user = useContext(UserContext);
  const act = useAct();
  const { message } = App.useApp();
  const [totp, setTotp] = useState<Row | null>(null);
  const [form] = Form.useForm();
  const need = [{ required: true, message: t("ត្រូវបំពេញ", "Required") }];
  return (
    <>
      <Head title={t("គណនីខ្ញុំ", "My account")} sub={user.username} />
      <div className="grid-2">
        <Card title={t("ប្តូរពាក្យសម្ងាត់", "Change password")}>
          <Form form={form} layout="vertical" onFinish={(v) => act.mutate({ path: "/me/password", body: v }, { onSuccess: () => form.resetFields() })}>
            <Form.Item name="current" label={t("ពាក្យសម្ងាត់បច្ចុប្បន្ន", "Current password")} rules={need}><Input.Password autoComplete="current-password" /></Form.Item>
            <Form.Item name="new" label={t("ពាក្យសម្ងាត់ថ្មី (១០ តួឡើង)", "New password (10+ characters)")} rules={need}><Input.Password autoComplete="new-password" /></Form.Item>
            <Button type="primary" htmlType="submit">{t("ប្តូរ", "Change")}</Button>
          </Form>
        </Card>
        <Card title={t("ការផ្ទៀងផ្ទាត់ ២ ជំហាន (2FA)", "Two-step sign-in (2FA)")}>
          {user.totp_enabled ? (
            <Form layout="vertical" onFinish={(v) => act.mutate({ path: "/me/totp/disable", body: { otp: "", ...v } })}>
              <p>{t("បានបើកហើយ។ ដើម្បីបិទ សូមបញ្ចូលពាក្យសម្ងាត់។", "It is on. Enter your password to turn it off.")}</p>
              <Form.Item name="password" label={t("ពាក្យសម្ងាត់", "Password")} rules={need}><Input.Password autoComplete="current-password" /></Form.Item>
              <Button danger htmlType="submit">{t("បិទ 2FA", "Turn off")}</Button>
            </Form>
          ) : totp ? (
            <Form layout="vertical" onFinish={(v) => act.mutate({ path: "/me/totp/enable", body: v }, { onSuccess: () => setTotp(null) })}>
              <p>{t("ស្កេនជាមួយ Google Authenticator ឬកម្មវិធីស្រដៀងគ្នា", "Scan this with Google Authenticator or a similar app")}</p>
              <QRCode value={totp.uri} />
              <p><code>{totp.secret}</code></p>
              <Form.Item name="otp" label={t("លេខកូដ ៦ ខ្ទង់", "6-digit code")} rules={need}><Input inputMode="numeric" autoComplete="one-time-code" /></Form.Item>
              <Button type="primary" htmlType="submit">{t("បញ្ជាក់", "Confirm")}</Button>
            </Form>
          ) : (
            <><p>{t("គណនីនេះអាចបញ្ជាកុំព្យូទ័រទាំងអស់ ដូច្នេះសូមបើក 2FA។", "This account can control every computer, so turn this on.")}</p>
              <Button type="primary" onClick={() => api("/me/totp/start", "POST").then(setTotp, (e) => message.error(e.message))}>{t("បើក 2FA", "Turn on")}</Button></>
          )}
        </Card>
      </div>
    </>
  );
}
