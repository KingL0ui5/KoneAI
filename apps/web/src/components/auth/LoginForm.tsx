import { useEffect, useState } from "react";
import { currentAccount, isNetworkError, login, logout, signedInEmail, signup, type Account } from "@/lib/auth";

type Mode = "signin" | "create";

const MODES: { id: Mode; label: string }[] = [
  { id: "signin", label: "Sign in" },
  { id: "create", label: "Create account" },
];

const INPUT = "h-10 w-full rounded-[3px] border border-line bg-white px-3 text-[15px] outline-none focus:border-accent";
const PRIMARY = "label flex h-10 w-full items-center justify-between rounded-[3px] bg-ink px-4 text-white transition-colors hover:bg-accent disabled:bg-neutral-300";

/** Where to go after signing in: the `next` parameter when it is a path on this site, else the home page. */
function nextPath(): string {
  const next = new URLSearchParams(window.location.search).get("next");
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.includes("://") || next.includes("\\")) return "/";
  return next;
}

export default function LoginForm() {
  const [mode, setMode] = useState<Mode>("signin");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const [account, setAccount] = useState<Account | null>(null);

  useEffect(() => {
    if (!signedInEmail()) return;
    setChecking(true);
    currentAccount().then((a) => {
      setAccount(a);
      setChecking(false);
    });
  }, []);

  const submit = async () => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await (mode === "create" ? signup : login)(email.trim(), password);
      window.location.href = nextPath();
    } catch (e) {
      setError(isNetworkError(e) ? "Can't reach the server. Is the backend running?" : (e as Error).message);
      setBusy(false);
    }
  };

  const signOut = async () => {
    await logout();
    setAccount(null);
  };

  return (
    <div className="w-full">
      <div className="rounded-[6px] bg-white p-6 shadow-[0_0_0_1px_rgb(12_33_38/0.06)]">
        {checking ? (
          <p className="label py-6 text-center text-[10px] text-ink/45">Checking session</p>
        ) : account ? (
          <div>
            <p className="label text-[10px] text-ink/45">Signed in as</p>
            <p className="mt-2 truncate text-[17px]" title={account.email}>
              {account.email}
            </p>
            <a href={nextPath()} className={`${PRIMARY} mt-6`}>
              Continue <span aria-hidden="true">→</span>
            </a>
            <button type="button" onClick={signOut} className="label mt-4 text-[10px] text-ink/55 underline-offset-4 transition-colors hover:text-ink hover:underline">
              Sign out
            </button>
          </div>
        ) : (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              submit();
            }}
          >
            <div className="label flex gap-5 border-b border-line" role="tablist">
              {MODES.map((m) => (
                <button
                  key={m.id}
                  type="button"
                  role="tab"
                  aria-selected={mode === m.id}
                  onClick={() => {
                    setMode(m.id);
                    setError(null);
                  }}
                  className={`-mb-px border-b pb-3 uppercase transition-colors ${mode === m.id ? "border-ink text-ink" : "border-transparent text-ink/45 hover:text-ink"}`}
                >
                  {m.label}
                </button>
              ))}
            </div>

            <label htmlFor="login-email" className="label mt-6 block text-[10px] text-ink/55">
              Email
            </label>
            <input id="login-email" type="email" name="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} className={`${INPUT} mt-1.5`} />

            <div className="mt-4 flex items-baseline justify-between">
              <label htmlFor="login-password" className="label text-[10px] text-ink/55">
                Password
              </label>
              <button type="button" onClick={() => setShow(!show)} aria-pressed={show} className="label text-[10px] text-ink/45 transition-colors hover:text-ink">
                {show ? "Hide" : "Show"}
              </button>
            </div>
            <input
              id="login-password"
              type={show ? "text" : "password"}
              name="password"
              autoComplete={mode === "create" ? "new-password" : "current-password"}
              minLength={mode === "create" ? 8 : undefined}
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className={`${INPUT} mt-1.5`}
            />
            {mode === "create" && <p className="mt-1.5 text-[12.5px] text-ink/45">At least 8 characters.</p>}

            <button type="submit" disabled={busy} className={`${PRIMARY} mt-6`}>
              {busy ? "One moment" : mode === "create" ? "Create account" : "Sign in"} <span aria-hidden="true">→</span>
            </button>

            {error && (
              <p role="alert" className="mt-4 text-[13.5px] text-red-700">
                {error}
              </p>
            )}
          </form>
        )}
      </div>
      <p className="mt-4 text-center text-[12.5px] text-ink/45">Your layouts and credits in this browser stay with your account.</p>
    </div>
  );
}
