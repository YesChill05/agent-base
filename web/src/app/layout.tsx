import "./globals.css";

export const metadata = { title: "agent基座 · 对话" };
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>{children}</body>
    </html>
  );
}
