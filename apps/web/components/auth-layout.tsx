import { Activity, CheckCircle2 } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

export function AuthLayout({ children }: { children: ReactNode }) {
  return <div className="auth-shell"><main className="auth-panel"><div className="auth-card"><Link className="brand" href="/" style={{ color: "var(--navy)", paddingLeft: 0 }}><span className="brand-mark"><Activity size={20} /></span>DocPulse</Link>{children}</div></main><aside className="auth-visual"><div className="auth-quote"><p className="eyebrow" style={{ color: "#5eead4" }}>Document intelligence, operationalized</p><h2>From scattered documents to trusted data in minutes.</h2><p style={{ color: "#b8c8dc", fontSize: 17, lineHeight: 1.7 }}>Define the fields you need, extract them with AI, and route uncertainty to a focused human review workflow.</p><div style={{ display: "grid", gap: 12, marginTop: 28 }}>{["Schema-driven extraction", "Confidence-aware review", "Tenant-safe exports and APIs"].map(item => <div key={item} style={{ display: "flex", gap: 10, alignItems: "center", color: "#dce7f4" }}><CheckCircle2 size={17} color="#5eead4" />{item}</div>)}</div></div></aside></div>;
}
