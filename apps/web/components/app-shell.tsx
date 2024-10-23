"use client";

import { useQuery } from "@tanstack/react-query";
import { Activity, BarChart3, Bell, BookOpen, FileOutput, FileSearch, Files, KeyRound, LayoutDashboard, LogOut, Menu, Plus, Settings, ShieldCheck, Users } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";
import { authApi } from "@/lib/api";

const primary = [
  ["/dashboard", "Overview", LayoutDashboard], ["/documents", "Documents", Files], ["/review-queue", "Review queue", FileSearch], ["/schemas", "Schemas", BookOpen], ["/export", "Export", FileOutput], ["/analytics", "Analytics", BarChart3],
] as const;
const admin = [["/settings/team", "Team", Users], ["/settings/api-keys", "API keys", KeyRound]] as const;

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const me = useQuery({ queryKey: ["me"], queryFn: async () => (await authApi.me()).data, retry: false });
  useEffect(() => { if (me.isError) router.replace("/login"); }, [me.isError, router]);
  const user = me.data;
  const active = (href: string) => pathname === href || (href !== "/dashboard" && pathname.startsWith(`${href}/`));
  const logout = async () => { try { await authApi.logout(); } finally { router.replace("/login"); } };
  return <div className="app-grid">
    <aside className="sidebar">
      <Link className="brand" href="/dashboard"><span className="brand-mark"><Activity size={20} /></span>DocPulse</Link>
      <nav className="nav" aria-label="Main navigation">
        <div className="nav-label">Workspace</div>
        {primary.map(([href, label, Icon]) => <Link className={`nav-link ${active(href) ? "active" : ""}`} href={href} key={href}><Icon size={17} />{label}</Link>)}
        {user?.role === "admin" && <><div className="nav-label">Administration</div>{admin.map(([href, label, Icon]) => <Link className={`nav-link ${active(href) ? "active" : ""}`} href={href} key={href}><Icon size={17} />{label}</Link>)}</>}
      </nav>
      <div className="sidebar-foot"><div className="user-chip"><span className="avatar">{user?.name?.split(" ").map(p => p[0]).join("").slice(0,2).toUpperCase() ?? "DP"}</span><div style={{ minWidth: 0, flex: 1 }}><div style={{ color: "white", fontSize: 13, fontWeight: 700, overflow: "hidden", textOverflow: "ellipsis" }}>{user?.name ?? "Loading…"}</div><div style={{ fontSize: 11, color: "#7f96b5", textTransform: "capitalize" }}>{user?.role ?? ""}</div></div><button className="btn btn-ghost" onClick={logout} aria-label="Log out" style={{ color: "#9eb0ca" }}><LogOut size={16} /></button></div></div>
    </aside>
    <main className="main">
      <header className="topbar"><div className="toolbar"><button className="btn btn-ghost mobile-menu" aria-label="Open navigation"><Menu size={19} /></button><span className="small subtle">{user?.organization.name ?? "DocPulse workspace"}</span></div><div className="toolbar"><Link className="btn btn-secondary" href="/documents/upload"><Plus size={15} />Upload</Link><button className="btn btn-ghost" aria-label="Notifications"><Bell size={18} /></button><Link className="btn btn-ghost" href="/settings/team" aria-label="Settings"><Settings size={18} /></Link></div></header>
      {me.isLoading ? <div className="page"><div className="skeleton" style={{ height: 220 }} /></div> : children}
    </main>
  </div>;
}

export function PermissionNotice() { return <div className="alert alert-info"><ShieldCheck size={16} style={{ verticalAlign: "-3px", marginRight: 7 }} />This action is available to organization admins.</div>; }
