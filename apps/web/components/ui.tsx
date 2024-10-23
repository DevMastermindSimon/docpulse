import { AlertTriangle, Inbox, LoaderCircle } from "lucide-react";
import type { ReactNode } from "react";

export function PageHeader({ eyebrow, title, description, action }: { eyebrow?: string; title: string; description?: string; action?: ReactNode }) {
  return <div className="page-head"><div>{eyebrow && <p className="eyebrow">{eyebrow}</p>}<h1>{title}</h1>{description && <p className="subtle" style={{ marginBottom: 0 }}>{description}</p>}</div>{action}</div>;
}

export function StatusBadge({ status }: { status: string }) {
  const cls = status === "reviewed" || status === "extracted" || status === "active" ? "badge-success" : status === "review_required" || status === "processing" ? "badge-warning" : status === "failed" || status === "archived" ? "badge-danger" : status === "uploaded" ? "badge-info" : "badge-neutral";
  return <span className={`badge ${cls}`}>{status.replaceAll("_", " ")}</span>;
}

export function LoadingBlock({ rows = 4 }: { rows?: number }) {
  return <div className="card card-pad" style={{ display: "grid", gap: 14 }}>{Array.from({ length: rows }).map((_, index) => <div className="skeleton" style={{ height: index === 0 ? 28 : 44, width: index === 0 ? "35%" : "100%" }} key={index} />)}</div>;
}

export function EmptyState({ title, detail, action }: { title: string; detail: string; action?: ReactNode }) {
  return <div className="empty"><div><div className="empty-icon"><Inbox size={23} /></div><h3>{title}</h3><p>{detail}</p>{action}</div></div>;
}

export function ErrorState({ message = "Something went wrong while loading this view." }: { message?: string }) {
  return <div className="alert alert-error" role="alert"><AlertTriangle size={15} style={{ verticalAlign: "-3px", marginRight: 7 }} />{message}</div>;
}

export function SubmitButton({ pending, children, disabled }: { pending?: boolean; children: ReactNode; disabled?: boolean }) {
  return <button className="btn btn-primary" type="submit" disabled={pending || disabled}>{pending && <LoaderCircle size={15} className="spin" />}{children}</button>;
}

export function formatDate(value?: string | null) {
  if (!value) return "—";
  return new Intl.DateTimeFormat("en", { month: "short", day: "numeric", year: "numeric" }).format(new Date(value));
}

export function formatBytes(value: number) {
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / (1024 * 1024)).toFixed(1)} MB`;
}
