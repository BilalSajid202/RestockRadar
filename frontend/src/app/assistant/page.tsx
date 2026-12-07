"use client";

import React, { useState, useEffect } from "react";
import { apiFetch } from "@/lib/api";
import { useAuth } from "@/context/AuthContext";

interface ChatMessageItem {
  role: "user" | "assistant";
  content: string;
  language?: string;
  sql_query?: string | null;
  observed_facts?: string;
  ai_interpretation?: string;
}

export default function AssistantPage() {
  const { token } = useAuth();
  const [lang, setLang] = useState<"en" | "ur">("en");
  const [input, setInput] = useState("");
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessageItem[]>([]);
  const [sessions, setSessions] = useState<Array<{ session_id: string; title: string; language: string }>>([]);
  const [loading, setLoading] = useState(false);
  const [summaryText, setSummaryText] = useState<string | null>(null);

  useEffect(() => {
    if (token) {
      apiFetch<Array<{ session_id: string; title: string; language: string }>>("/ai/sessions", {}, token).then(
        (r) => r.ok && setSessions(r.data)
      );
    }
  }, [token]);

  const sendMessage = async (textOverride?: string) => {
    const q = (textOverride ?? input).trim();
    if (!q || !token) return;
    if (!textOverride) setInput("");
    setMessages((prev) => [...prev, { role: "user", content: q, language: lang }]);
    setLoading(true);
    try {
      const res = await apiFetch<{
        session_id: string;
        language: string;
        answer: string;
        sql_query?: string | null;
        observed_facts?: string;
        ai_interpretation?: string;
      }>(
        "/ai/chat",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ message: q, session_id: sessionId, language: lang }),
        },
        token
      );
      if (res.ok) {
        setSessionId(res.data.session_id);
        setMessages((prev) => [
          ...prev,
          {
            role: "assistant",
            content: res.data.answer,
            language: res.data.language,
            sql_query: res.data.sql_query,
            observed_facts: res.data.observed_facts,
            ai_interpretation: res.data.ai_interpretation,
          },
        ]);
      }
    } finally {
      setLoading(false);
    }
  };

  const generateSummary = async (period: "daily" | "weekly") => {
    if (!token) return;
    const res = await apiFetch<{ summary_text: string }>(
      "/ai/summary",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ period, language: lang }),
      },
      token
    );
    if (res.ok) setSummaryText(res.data.summary_text);
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "18px" }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "12px" }}>
        <div>
          <h1 style={{ margin: 0, fontSize: "24px", fontWeight: 700 }}>AI Manager Assistant</h1>
          <p style={{ margin: "4px 0 0", color: "#94a3b8", fontSize: "13px" }}>
            Read-only PostgreSQL Text-to-SQL, grounded answers, and English / Urdu operational summaries.
          </p>
        </div>
        <div style={{ display: "flex", gap: "8px" }}>
          <button onClick={() => setLang("en")} style={{ padding: "6px 14px", borderRadius: "8px", border: "none", background: lang === "en" ? "#2563eb" : "#1e293b", color: "#fff", cursor: "pointer", fontSize: "13px" }}>
            English
          </button>
          <button onClick={() => setLang("ur")} style={{ padding: "6px 14px", borderRadius: "8px", border: "none", background: lang === "ur" ? "#2563eb" : "#1e293b", color: "#fff", cursor: "pointer", fontSize: "13px" }}>
            اردو (Urdu)
          </button>
        </div>
      </div>

      {!token && (
        <div style={{ background: "#78350f", color: "#fde68a", padding: "12px 16px", borderRadius: "10px", fontSize: "13px" }}>
          Please sign in from the sidebar to query the AI Manager Assistant.
        </div>
      )}

      <div style={{ display: "grid", gridTemplateColumns: "1.4fr 1fr", gap: "18px", alignItems: "start" }}>
        <div style={{ background: "#111827", border: "1px solid #1f2937", borderRadius: "12px", padding: "16px" }}>
          <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", marginBottom: "12px" }}>
            {[
              "Which products were frequently classified as UNKNOWN?",
              "Show the latest snapshot for shelf 1",
              "آج کن شیلفز کا معائنہ کرنے کی ضرورت ہے؟",
            ].map((q) => (
              <button key={q} disabled={!token || loading} onClick={() => sendMessage(q)} style={{ padding: "5px 10px", borderRadius: "6px", border: "none", background: "#1e293b", color: "#cbd5e1", cursor: "pointer", fontSize: "11px" }}>
                {q}
              </button>
            ))}
          </div>

          <div style={{ height: "360px", overflowY: "auto", background: "#0b1120", borderRadius: "8px", padding: "12px", marginBottom: "12px", display: "flex", flexDirection: "column", gap: "10px" }}>
            {messages.map((m, i) => (
              <div key={i} style={{ alignSelf: m.role === "user" ? "flex-end" : "flex-start", maxWidth: "85%", background: m.role === "user" ? "#1d4ed8" : "#1e293b", padding: "10px 12px", borderRadius: "10px", fontSize: "13px", whiteSpace: "pre-wrap" }}>
                <div>{m.content}</div>
                {m.sql_query && (
                  <div style={{ marginTop: "8px", padding: "6px 8px", borderRadius: "6px", background: "#0f172a", fontSize: "11px", color: "#93c5fd", fontFamily: "monospace" }}>
                    SQL: {m.sql_query}
                  </div>
                )}
              </div>
            ))}
          </div>

          <div style={{ display: "flex", gap: "8px" }}>
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && sendMessage()}
              placeholder={lang === "ur" ? "اپنا سوال اردو میں لکھیں..." : "Ask a store operations question..."}
              style={{ flex: 1, padding: "10px", borderRadius: "8px", border: "1px solid #334155", background: "#0f172a", color: "#fff", fontSize: "13px" }}
            />
            <button disabled={!token || loading} onClick={() => sendMessage()} style={{ padding: "10px 18px", borderRadius: "8px", border: "none", background: "#2563eb", color: "#fff", cursor: "pointer", fontWeight: 600 }}>
              {loading ? "..." : "Send"}
            </button>
          </div>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: "16px" }}>
          <div style={{ background: "#111827", border: "1px solid #1f2937", borderRadius: "12px", padding: "16px" }}>
            <h2 style={{ margin: "0 0 10px", fontSize: "16px" }}>Operational Summaries ({lang.toUpperCase()})</h2>
            <div style={{ display: "flex", gap: "8px", marginBottom: "12px" }}>
              <button disabled={!token} onClick={() => generateSummary("daily")} style={{ padding: "8px 14px", borderRadius: "8px", border: "none", background: "#0f766e", color: "#fff", cursor: "pointer", fontSize: "12px", fontWeight: 600 }}>
                Daily Summary
              </button>
              <button disabled={!token} onClick={() => generateSummary("weekly")} style={{ padding: "8px 14px", borderRadius: "8px", border: "none", background: "#334155", color: "#fff", cursor: "pointer", fontSize: "12px", fontWeight: 600 }}>
                Weekly Summary
              </button>
            </div>
            <pre style={{ whiteSpace: "pre-wrap", fontSize: "12px", color: "#cbd5e1", background: "#0b1120", padding: "12px", borderRadius: "8px", minHeight: "200px", margin: 0 }}>
              {summaryText || "Generate a daily or weekly summary grounded in PostgreSQL observations."}
            </pre>
          </div>

          <div style={{ background: "#111827", border: "1px solid #1f2937", borderRadius: "12px", padding: "16px" }}>
            <h2 style={{ margin: "0 0 8px", fontSize: "15px" }}>Recent Chat Sessions ({sessions.length})</h2>
            <div style={{ maxHeight: "140px", overflowY: "auto", fontSize: "12px", color: "#94a3b8" }}>
              {sessions.map((s) => (
                <div key={s.session_id} style={{ padding: "5px 0", borderBottom: "1px solid #1e293b" }}>
                  [{s.language.toUpperCase()}] {s.title}
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
