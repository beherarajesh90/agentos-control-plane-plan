import { API_URL } from "@/lib/api";

const KEY = "agentos.admin-token";

/** The admin token lives in sessionStorage only: it dies with the tab and never reaches the URL. */
export const adminToken = {
  get: () => (typeof window === "undefined" ? "" : (sessionStorage.getItem(KEY) ?? "")),
  set: (t: string) => sessionStorage.setItem(KEY, t),
  clear: () => sessionStorage.removeItem(KEY),
};

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${adminToken.get()}`,
      ...init.headers,
    },
  });
  if (!res.ok) {
    const detail = await res.json().then((j) => j.detail).catch(() => res.statusText);
    throw new Error(`${res.status}: ${typeof detail === "string" ? detail : JSON.stringify(detail)}`);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

export interface NewServer {
  name: string;
  transport: "stdio" | "http";
  command?: string;
  args: string[];
  url?: string;
  env: Record<string, string>;
}

export const listServers = () => call<Record<string, string[]>>("/admin/mcp/servers");
export const addServer = (s: NewServer) =>
  call<{ name: string; tools: string[] }>("/admin/mcp/servers", { method: "POST", body: JSON.stringify(s) });
export const removeServer = (name: string) => call<void>(`/admin/mcp/servers/${name}`, { method: "DELETE" });
export const listSecrets = () => call<string[]>("/admin/secrets");
export const putSecret = (name: string, value: string) =>
  call<void>(`/admin/secrets/${name}`, { method: "PUT", body: JSON.stringify({ value }) });
export const deleteSecret = (name: string) => call<void>(`/admin/secrets/${name}`, { method: "DELETE" });
