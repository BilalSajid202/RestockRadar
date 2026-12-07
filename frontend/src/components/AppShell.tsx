"use client";

import React, { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useAuth } from "@/context/AuthContext";

const NAV_ITEMS = [
  { href: "/", label: "Overview", badge: "" },
  { href: "/monitoring", label: "Visual monitoring", badge: "YOLO" },
  { href: "/analytics", label: "History & alerts", badge: "" },
  { href: "/assistant", label: "AI assistant", badge: "EN/UR" },
  { href: "/agents", label: "Agents & approvals", badge: "" },
  { href: "/admin", label: "Administration", badge: "" },
];

export default function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { user, backendOnline, authError, login, logout } = useAuth();
  const [email, setEmail] = useState("manager@shelfwatcher.local");
  const [password, setPassword] = useState("manager123");

  return (
    <div style={{ display: "flex", minHeight: "100vh", background: "#0b1120", color: "#e2e8f0", fontFamily: "system-ui, sans-serif" }}>
      {/* Left Sidebar */}
      <aside
        style={{
          width: "260px",
          flexShrink: 0,
          background: "#0f172a",
          borderRight: "1px solid #1e293b",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          padding: "20px 16px",
        }}
      >
        <div>
          <div style={{ marginBottom: "24px", paddingBottom: "16px", borderBottom: "1px solid #1e293b" }}>
            <div style={{ fontSize: "18px", fontWeight: 800, color: "#f8fafc", letterSpacing: "-0.02em" }}>
              Restock Radar
            </div>
            <div style={{ fontSize: "11px", color: "#94a3b8", marginTop: "4px" }}>
              Visible-shelf monitoring
            </div>
            <div style={{ marginTop: "10px" }}>
              <span
                style={{
                  display: "inline-block",
                  padding: "3px 10px",
                  borderRadius: "999px",
                  fontSize: "11px",
                  fontWeight: 600,
                  background: backendOnline ? "#064e3b" : "#7f1d1d",
                  color: backendOnline ? "#34d399" : "#fca5a5",
                }}
              >
                {backendOnline ? "API Online" : "API Offline"}
              </span>
            </div>
          </div>

          <nav style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
            {NAV_ITEMS.map((item) => {
              const active = pathname === item.href;
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  style={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    padding: "10px 12px",
                    borderRadius: "8px",
                    textDecoration: "none",
                    fontSize: "13px",
                    fontWeight: active ? 700 : 500,
                    background: active ? "#2563eb" : "transparent",
                    color: active ? "#ffffff" : "#cbd5e1",
                  }}
                >
                  <span>{item.label}</span>
                  {item.badge && <span
                    style={{
                      fontSize: "10px",
                      padding: "2px 6px",
                      borderRadius: "6px",
                      background: active ? "rgba(255,255,255,0.2)" : "#1e293b",
                      color: active ? "#fff" : "#94a3b8",
                    }}
                  >
                    {item.badge}
                  </span>}
                </Link>
              );
            })}
          </nav>
        </div>

        {/* Sidebar Auth Box */}
        <div style={{ borderTop: "1px solid #1e293b", paddingTop: "16px", fontSize: "12px" }}>
          {user ? (
            <div style={{ background: "#1e293b", padding: "10px", borderRadius: "8px" }}>
              <div style={{ fontWeight: 600, color: "#f8fafc", wordBreak: "break-all" }}>{user.email}</div>
              <div style={{ color: "#38bdf8", fontSize: "11px", marginTop: "2px" }}>
                Role: {user.role} | Store #{user.store_id ?? 1}
              </div>
              <button
                onClick={logout}
                style={{
                  marginTop: "8px",
                  width: "100%",
                  padding: "6px",
                  borderRadius: "6px",
                  border: "none",
                  background: "#334155",
                  color: "#fff",
                  cursor: "pointer",
                  fontSize: "11px",
                }}
              >
                Sign Out
              </button>
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: "6px" }}>
              <div style={{ fontWeight: 600, color: "#94a3b8" }}>Sign In</div>
              <input
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="Email"
                style={{ padding: "6px 8px", borderRadius: "6px", border: "1px solid #334155", background: "#0b1120", color: "#fff", fontSize: "12px" }}
              />
              <input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Password"
                style={{ padding: "6px 8px", borderRadius: "6px", border: "1px solid #334155", background: "#0b1120", color: "#fff", fontSize: "12px" }}
              />
              {authError && <div style={{ color: "#fca5a5", fontSize: "11px" }}>{authError}</div>}
              <button
                onClick={() => login(email, password)}
                style={{ padding: "7px", borderRadius: "6px", border: "none", background: "#2563eb", color: "#fff", cursor: "pointer", fontWeight: 600 }}
              >
                Sign In
              </button>
              <div style={{ display: "flex", gap: "4px" }}>
                <button
                  onClick={() => login("manager@shelfwatcher.local", "manager123")}
                  style={{ flex: 1, padding: "5px", borderRadius: "6px", border: "none", background: "#1e293b", color: "#cbd5e1", cursor: "pointer", fontSize: "10px" }}
                >
                  Demo Manager
                </button>
                <button
                  onClick={() => login("admin@shelfwatcher.local", "admin123")}
                  style={{ flex: 1, padding: "5px", borderRadius: "6px", border: "none", background: "#1e293b", color: "#cbd5e1", cursor: "pointer", fontSize: "10px" }}
                >
                  Demo Admin
                </button>
              </div>
            </div>
          )}
        </div>
      </aside>

      {/* Main Content */}
      <main style={{ flex: 1, padding: "28px", overflowY: "auto" }}>
        <div style={{ maxWidth: "1280px", margin: "0 auto" }}>{children}</div>
      </main>
    </div>
  );
}
