"use client";

import React, { useState, useCallback } from "react";
import { apiFetch } from "@/lib/api";
import { useAuth } from "@/context/AuthContext";
import { useApiData } from "@/lib/useApiData";
import { useShelves } from "@/components/ui";

export default function AgentsPage() {
  const { token } = useAuth();
  const [prompt, setPrompt] = useState("");
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const { shelfId } = useShelves();

  const fetcher = useCallback(async () => {
    const [a, t, e, r, tk] = await Promise.all([
      apiFetch<Array<Record<string, unknown>>>("/approvals", {}, token),
      apiFetch<Array<Record<string, unknown>>>("/tickets", {}, token),
      apiFetch<Array<Record<string, unknown>>>("/emails", {}, token),
      apiFetch<Array<Record<string, unknown>>>("/rechecks", {}, token),
      apiFetch<Array<Record<string, unknown>>>("/agents/tasks", {}, token),
    ]);
    return {
      approvals: a.ok ? a.data : [],
      tickets: t.ok ? t.data : [],
      emails: e.ok ? e.data : [],
      rechecks: r.ok ? r.data : [],
      tasks: tk.ok ? tk.data : [],
    };
  }, [token]);
  const { data, reload: loadAll } = useApiData(token ? fetcher : null);
  const { approvals = [], tickets = [], emails = [], rechecks = [], tasks = [] } = data ?? {};

  const runAgent = async (overrideText?: string) => {
    const text = (overrideText ?? prompt).trim();
    if (!text || !token) return;
    setStatusMsg("Executing LangGraph workflow...");
    const res = await apiFetch<{ response_text?: string; status?: string }>(
      "/agents/run",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ request_text: text, shelf_id: shelfId ?? undefined, supplier_id: 1 }),
      },
      token
    );
    setStatusMsg(res.data.response_text || `Status: ${res.data.status}`);
    if (!overrideText) setPrompt("");
    await loadAll();
  };

  const decideApproval = async (approvalId: number, approve: boolean) => {
    if (!token) return;
    const action = approve ? "approve" : "reject";
    await apiFetch(
      `/approvals/${approvalId}/${action}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ comment: approve ? "Approved in UI" : "Rejected in UI", send_immediately: true }),
      },
      token
    );
    await loadAll();
  };

  const updateTicket = async (ticketId: number, status: string) => {
    if (!token) return;
    await apiFetch(
      `/tickets/${ticketId}`,
      {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status }),
      },
      token
    );
    await loadAll();
  };

  const runDailyMonitoring = async () => {
    if (!token) return;
    setStatusMsg("Running daily monitoring workflow...");
    const res = await apiFetch<{ shelves_checked?: number }>("/agents/daily-monitoring/run", { method: "POST" }, token);
    if (res.ok) {
      setStatusMsg(`Daily monitoring completed across ${res.data.shelves_checked ?? 0} shelf/shelves.`);
      await loadAll();
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "18px" }}>
      <div>
        <h1 style={{ margin: 0, fontSize: "24px", fontWeight: 700 }}>Agent Activity & Human Approvals</h1>
        <p style={{ margin: "4px 0 0", color: "#94a3b8", fontSize: "13px" }}>
          Controlled LangGraph tool workflows: Inspection Tickets, Supplier Email Approvals, and Scheduled Camera Rechecks.
        </p>
      </div>

      {!token && (
        <div style={{ background: "#78350f", color: "#fde68a", padding: "12px 16px", borderRadius: "10px", fontSize: "13px" }}>
          Please sign in as Manager or Admin from the sidebar to run agent workflows and approve actions.
        </div>
      )}

      {/* Agent Runner */}
      <div style={{ background: "#111827", border: "1px solid #1f2937", borderRadius: "12px", padding: "16px" }}>
        <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
          <input
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder="e.g. Create an inspection ticket for the empty beverage shelf"
            style={{ flex: 1, minWidth: "260px", padding: "9px", borderRadius: "8px", border: "1px solid #334155", background: "#0f172a", color: "#fff", fontSize: "13px" }}
          />
          <button disabled={!token} onClick={() => runAgent()} style={{ padding: "9px 14px", borderRadius: "8px", border: "none", background: "#2563eb", color: "#fff", cursor: "pointer", fontWeight: 600 }}>
            Run Agent
          </button>
          <button disabled={!token} onClick={() => runAgent("Prepare an email to the supplier about low visible shelf availability")} style={{ padding: "9px 12px", borderRadius: "8px", border: "none", background: "#7c3aed", color: "#fff", cursor: "pointer", fontSize: "12px" }}>
            Draft Supplier Email
          </button>
          <button disabled={!token} onClick={() => runAgent("Schedule a camera recheck for shelf 1")} style={{ padding: "9px 12px", borderRadius: "8px", border: "none", background: "#0f766e", color: "#fff", cursor: "pointer", fontSize: "12px" }}>
            Schedule Recheck
          </button>
          <button disabled={!token} onClick={runDailyMonitoring} style={{ padding: "9px 12px", borderRadius: "8px", border: "none", background: "#334155", color: "#fff", cursor: "pointer", fontSize: "12px" }}>
            Run Daily Monitoring
          </button>
        </div>
        {statusMsg && <div style={{ marginTop: "10px", fontSize: "13px", color: "#93c5fd" }}>{statusMsg}</div>}
      </div>

      {/* Approvals & Tickets */}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "16px" }}>
        <div style={{ background: "#111827", border: "1px solid #1f2937", borderRadius: "12px", padding: "16px" }}>
          <h2 style={{ margin: "0 0 10px", fontSize: "16px" }}>Human Approval Queue ({approvals.length})</h2>
          <div style={{ maxHeight: "300px", overflowY: "auto" }}>
            {approvals.map((a) => (
              <div key={String(a.approval_id)} style={{ padding: "10px", background: "#1e293b", borderRadius: "8px", marginBottom: "8px", fontSize: "13px" }}>
                <div style={{ display: "flex", justifyContent: "space-between" }}>
                  <strong>#{String(a.approval_id)} {String(a.requested_action)}</strong>
                  <span style={{ color: a.status === "pending" ? "#fbbf24" : a.status === "approved" ? "#34d399" : "#f87171", fontWeight: 700 }}>{String(a.status)}</span>
                </div>
                {a.status === "pending" && (
                  <div style={{ display: "flex", gap: "8px", marginTop: "8px" }}>
                    <button onClick={() => decideApproval(Number(a.approval_id), true)} style={{ padding: "5px 10px", borderRadius: "6px", border: "none", background: "#16a34a", color: "#fff", cursor: "pointer", fontSize: "12px" }}>
                      Approve &amp; Send
                    </button>
                    <button onClick={() => decideApproval(Number(a.approval_id), false)} style={{ padding: "5px 10px", borderRadius: "6px", border: "none", background: "#dc2626", color: "#fff", cursor: "pointer", fontSize: "12px" }}>
                      Reject
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>

        <div style={{ background: "#111827", border: "1px solid #1f2937", borderRadius: "12px", padding: "16px" }}>
          <h2 style={{ margin: "0 0 10px", fontSize: "16px" }}>Inspection Tickets ({tickets.length})</h2>
          <div style={{ maxHeight: "300px", overflowY: "auto" }}>
            {tickets.map((t) => (
              <div key={String(t.ticket_id)} style={{ padding: "10px", background: "#1e293b", borderRadius: "8px", marginBottom: "8px", fontSize: "13px", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <div>
                  <strong>#{String(t.ticket_id)} {String(t.issue_type)}</strong> ({String(t.priority)})
                  <div style={{ fontSize: "11px", color: "#94a3b8" }}>{String(t.description)}</div>
                </div>
                {t.status !== "resolved" ? (
                  <button onClick={() => updateTicket(Number(t.ticket_id), "resolved")} style={{ padding: "4px 8px", borderRadius: "6px", border: "none", background: "#2563eb", color: "#fff", cursor: "pointer", fontSize: "11px" }}>
                    Resolve
                  </button>
                ) : (
                  <span style={{ color: "#34d399", fontSize: "11px" }}>resolved</span>
                )}
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Emails, Rechecks, Tasks */}
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: "16px" }}>
        <div style={{ background: "#111827", border: "1px solid #1f2937", borderRadius: "12px", padding: "16px" }}>
          <h3 style={{ margin: "0 0 8px", fontSize: "15px" }}>Supplier Emails ({emails.length})</h3>
          <div style={{ maxHeight: "220px", overflowY: "auto", fontSize: "12px" }}>
            {emails.map((e) => (
              <div key={String(e.email_id)} style={{ padding: "6px 0", borderBottom: "1px solid #1e293b" }}>
                <strong>#{String(e.email_id)}</strong> {String(e.recipient_email)} — <span style={{ color: "#c4b5fd" }}>{String(e.status)}</span>
              </div>
            ))}
          </div>
        </div>

        <div style={{ background: "#111827", border: "1px solid #1f2937", borderRadius: "12px", padding: "16px" }}>
          <h3 style={{ margin: "0 0 8px", fontSize: "15px" }}>Scheduled Rechecks ({rechecks.length})</h3>
          <div style={{ maxHeight: "220px", overflowY: "auto", fontSize: "12px" }}>
            {rechecks.map((r) => (
              <div key={String(r.recheck_id)} style={{ padding: "6px 0", borderBottom: "1px solid #1e293b" }}>
                <strong>#{String(r.recheck_id)}</strong> Shelf {String(r.shelf_id)} — <span style={{ color: "#67e8f9" }}>{String(r.status)}</span>
              </div>
            ))}
          </div>
        </div>

        <div style={{ background: "#111827", border: "1px solid #1f2937", borderRadius: "12px", padding: "16px" }}>
          <h3 style={{ margin: "0 0 8px", fontSize: "15px" }}>Agent Tasks ({tasks.length})</h3>
          <div style={{ maxHeight: "220px", overflowY: "auto", fontSize: "12px" }}>
            {tasks.map((tk) => (
              <div key={String(tk.task_id)} style={{ padding: "6px 0", borderBottom: "1px solid #1e293b" }}>
                {String(tk.task_type)} — <strong>{String(tk.status)}</strong>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
