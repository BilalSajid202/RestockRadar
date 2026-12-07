"use client";

import React, { useEffect, useState } from "react";
import { API_BASE } from "@/lib/api";
import { useAuth } from "@/context/AuthContext";

/**
 * Media endpoints require a bearer token, which a plain <img src> cannot send.
 * Fetch the image with the token and display it through an object URL.
 */
export default function AuthImage({
  path,
  alt,
  style,
  onClick,
}: {
  path: string | null | undefined;
  alt: string;
  style?: React.CSSProperties;
  onClick?: () => void;
}) {
  const { token } = useAuth();
  const [src, setSrc] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!path || !token) return;
    let objectUrl: string | null = null;
    let cancelled = false;
    fetch(`${API_BASE}${path}`, { headers: { Authorization: `Bearer ${token}` } })
      .then((r) => (r.ok ? r.blob() : Promise.reject(new Error(String(r.status)))))
      .then((blob) => {
        if (cancelled) return;
        objectUrl = URL.createObjectURL(blob);
        setSrc(objectUrl);
        setFailed(false);
      })
      .catch(() => !cancelled && setFailed(true));
    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [path, token]);

  if (!path) return null;
  if (failed) {
    return <div style={{ ...style, color: "#64748b", fontSize: "12px", padding: "8px" }}>Image unavailable</div>;
  }
  if (!src) {
    return <div style={{ ...style, background: "#0f172a", minHeight: "40px" }} aria-busy="true" />;
  }
  // eslint-disable-next-line @next/next/no-img-element -- authenticated blob URL, not an optimizable asset
  return <img src={src} alt={alt} style={style} onClick={onClick} />;
}
