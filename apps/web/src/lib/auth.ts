/** Email and password accounts. The token lives in this browser; the account id is the one credits are attached to. */

import { API_URL, accountId } from "@/lib/api";

export type Account = { account_id: string; email: string };

const TOKEN = "kone_token";
const EMAIL = "kone_email";
const ACCOUNT = "kone_account";

class HttpError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function call<T>(path: string, init?: { body?: unknown; token?: string | null }): Promise<T> {
  const headers: Record<string, string> = {};
  if (init?.body !== undefined) headers["Content-Type"] = "application/json";
  if (init?.token) headers.Authorization = `Bearer ${init.token}`;
  const post = init !== undefined && "body" in init;
  const res = await fetch(API_URL + path, { method: post ? "POST" : "GET", headers, body: init?.body === undefined ? undefined : JSON.stringify(init.body) });
  if (!res.ok) {
    const detail = await res.json().then((d) => d.detail).catch(() => null);
    throw new HttpError(res.status, typeof detail === "string" ? detail : `Request failed (${res.status})`);
  }
  return res.json();
}

function remember(session: { token: string; account: Account }): Account {
  localStorage.setItem(TOKEN, session.token);
  localStorage.setItem(EMAIL, session.account.email);
  localStorage.setItem(ACCOUNT, session.account.account_id);
  return session.account;
}

function forget() {
  localStorage.removeItem(TOKEN);
  localStorage.removeItem(EMAIL);
}

/** The new account adopts this browser's anonymous account id, so its credits carry over. */
export async function signup(email: string, password: string): Promise<Account> {
  return remember(await call<{ token: string; account: Account }>("/api/auth/signup", { body: { email, password, account_id: accountId() } }));
}

export async function login(email: string, password: string): Promise<Account> {
  return remember(await call<{ token: string; account: Account }>("/api/auth/login", { body: { email, password } }));
}

/** Signs out of this browser. The account id stays, so the browser keeps using the same account. */
export async function logout(): Promise<void> {
  const token = localStorage.getItem(TOKEN);
  forget();
  await call<{ ok: boolean }>("/api/auth/logout", { body: undefined, token }).catch(() => null);
}

/** The signed-in account, or null. A rejected token is forgotten; an unreachable server leaves it in place. */
export async function currentAccount(): Promise<Account | null> {
  const token = localStorage.getItem(TOKEN);
  if (!token) return null;
  try {
    return await call<Account>("/api/auth/me", { token });
  } catch (e) {
    if (e instanceof HttpError && e.status === 401) forget();
    return null;
  }
}

/** Email of the signed-in account as last seen by this browser (not checked with the server). */
export function signedInEmail(): string | null {
  if (typeof localStorage === "undefined" || !localStorage.getItem(TOKEN)) return null;
  return localStorage.getItem(EMAIL);
}

/** True when a request failed before the server answered. */
export const isNetworkError = (e: unknown) => !(e instanceof HttpError);
