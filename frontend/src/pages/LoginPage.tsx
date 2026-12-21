import { useMutation } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { api } from "../api/client";
import { Disclaimer } from "../App";
import { ErrorNote } from "../components/ui";
import { useAuth } from "../hooks/useAuth";

export default function LoginPage() {
  const { user, signedIn } = useAuth();
  const [registering, setRegistering] = useState(false);
  const from = (useLocation().state as { from?: string } | null)?.from ?? "/";
  const submit = useMutation({
    mutationFn: (form: FormData) => {
      const email = String(form.get("email"));
      const password = String(form.get("password"));
      return registering
        ? api.register({ email, password, display_name: String(form.get("display_name")) })
        : api.login({ email, password });
    },
    onSuccess: signedIn,
  });
  if (user) return <Navigate to={from} replace />;

  const onSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    submit.mutate(new FormData(event.currentTarget));
  };
  return (
    <>
      <main className="page narrow">
        <h1>CivicLens</h1>
        <p className="lead">Report a local problem, and help an operations team see which reports describe the same incident.</p>
        <form className="card form" onSubmit={onSubmit}>
          <h2>{registering ? "Create an account" : "Sign in"}</h2>
          {registering && (
            <label>Display name<input name="display_name" required maxLength={80} autoComplete="name" /></label>
          )}
          <label>Email<input name="email" type="email" required autoComplete="email" /></label>
          <label>
            Password
            <input
              name="password" type="password" required minLength={registering ? 10 : undefined} maxLength={128}
              autoComplete={registering ? "new-password" : "current-password"}
            />
            {registering && <small>At least 10 characters.</small>}
          </label>
          <ErrorNote error={submit.error} />
          <button className="primary" disabled={submit.isPending}>
            {submit.isPending ? "Please wait…" : registering ? "Create account" : "Sign in"}
          </button>
          <button type="button" className="link" onClick={() => { setRegistering(!registering); submit.reset(); }}>
            {registering ? "I already have an account" : "Create a citizen account"}
          </button>
        </form>
      </main>
      <Disclaimer />
    </>
  );
}
