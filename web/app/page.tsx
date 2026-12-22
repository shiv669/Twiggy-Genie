"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import type { Profile } from "@/lib/contracts";

export default function Home() {
  const [profile, setProfile] = useState<Profile | null>(null);
  const [busy, setBusy] = useState(true);
  useEffect(() => {
    fetch("/api/session", { cache: "no-store" }).then(async (reply) => {
      if (reply.ok) setProfile(await reply.json());
    }).finally(() => setBusy(false));
  }, []);
  return <main className="shell">
    <header className="topbar"><Link className="brand" href="/" aria-label="Twiggy Genie home"><span className="brand-mark">g</span><span>Twiggy <b>Genie</b></span></Link><span className="top-note">Good food, your way</span></header>
    <section className="welcome"><p className="eyebrow">A little help with the “what should I eat?”</p>
      <h1>Food that fits<br /><em>your mood.</em></h1>
      <p className="welcome-copy">Tell Genie what sounds good. It’ll find a meal around your preferences, then let you review everything before ordering.</p>
      {busy ? <div className="loading" aria-label="Checking your session" /> : profile ?
        <div className="signed-in"><span className="avatar">{profile.name.slice(0, 1).toUpperCase()}</span><div><strong>Welcome, {profile.name}</strong><p>{profile.city} · {profile.diet === "veg" ? "Vegetarian" : profile.diet}</p></div></div> :
        <AuthForm onAuthenticated={(next) => setProfile(next)} />}
      <p className="quiet-note">Orders are simulated. Ingredients follow the catalogue’s listed information.</p>
    </section>
    <footer>Made for the meals in between.</footer>
  </main>;
}

function AuthForm({ onAuthenticated }: { onAuthenticated: (profile: Profile) => void }) {
  const [mode, setMode] = useState<"login" | "register">("register");
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  async function submit(form: FormData) {
    setPending(true); setError("");
    const body: Record<string, unknown> = { email: form.get("email"), password: form.get("password") };
    if (mode === "register") Object.assign(body, { name: form.get("name"), city: form.get("city"), address: form.get("address") || null,
      diet: form.get("diet"), allergens: form.getAll("allergens"), default_budget: Number(form.get("budget")) || null });
    const reply = await fetch(`/api/auth/${mode}`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
    if (!reply.ok) { const data = await reply.json().catch(() => ({})); setError(data.code === "EMAIL_IN_USE" ? "That email already has an account. Sign in instead." : "We couldn’t complete that. Check your details and try again."); setPending(false); return; }
    const session = await fetch("/api/session", { cache: "no-store" });
    if (session.ok) onAuthenticated(await session.json());
    else setError("Your account is ready, but the profile could not be loaded. Please sign in.");
    setPending(false);
  }
  return <div className="auth-panel">
    <div className="auth-switch" role="tablist" aria-label="Account access">
      <button type="button" role="tab" aria-selected={mode === "register"} onClick={() => setMode("register")}>Create account</button>
      <button type="button" role="tab" aria-selected={mode === "login"} onClick={() => setMode("login")}>Sign in</button>
    </div>
    <form action={submit} className="auth-form">
      {mode === "register" && <><label>Your name<input required name="name" autoComplete="name" maxLength={120} /></label><label>City<input required name="city" defaultValue="Bengaluru" autoComplete="address-level2" /></label><label>Delivery address <span className="optional">(optional)</span><input name="address" autoComplete="street-address" /></label><div className="form-row"><label>Diet<select name="diet" defaultValue="veg"><option value="veg">Vegetarian</option><option value="jain">Jain</option><option value="eggetarian">Eggetarian</option><option value="nonveg">Non-vegetarian</option></select></label><label>Usual spend ₹<input name="budget" type="number" min="0" max="100000" placeholder="500" /></label></div><fieldset><legend>Avoid ingredients</legend>{["peanut", "tree_nut", "dairy", "egg", "gluten", "soy", "shellfish"].map((item) => <label className="check" key={item}><input type="checkbox" name="allergens" value={item} />{item.replace("_", " ")}</label>)}</fieldset></>}
      <label>Email<input name="email" type="email" autoComplete="email" required /></label><label>Password<input name="password" type="password" minLength={mode === "register" ? 12 : 1} autoComplete={mode === "register" ? "new-password" : "current-password"} required />{mode === "register" && <small>At least 12 characters</small>}</label>
      {error && <p className="form-error" role="alert">{error}</p>}
      <button className="primary-button" disabled={pending}>{pending ? "One moment…" : mode === "register" ? "Create my account" : "Sign in"}</button>
    </form>
  </div>;
}
