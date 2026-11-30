import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { KeyRound, XCircle } from "lucide-react";
import { api, toForgeError } from "@/api/client";
import { AuthFooter, AuthLayout } from "@/components/layout/AuthLayout";
import { Button, FormError, Loading } from "@/components/ui";
import { useAuth } from "@/features/auth/useAuth";
import { AFTER_SIGN_IN } from "@/features/auth/afterSignIn";
import {
  ChoosePasswordFields,
  passwordReady,
} from "@/features/auth/ChoosePasswordFields";
import type { Session } from "@/features/auth/AuthContext";

type Preview = {
  email: string;
  full_name: string;
  reason: "new_account" | "reset";
  expires_at: string;
};

/**
 * Choosing a password from an emailed link.
 *
 * This is the last step of registering and the only way back in after a
 * steward resets an account, so it is the first screen many members ever use.
 * It looks the link up before showing the form — greeting somebody by name
 * and naming the address the password is for — because a bare password field
 * behind a link from an email is indistinguishable from a phishing page, and
 * because finding out the link is dead *after* filling in a form is a bad way
 * to meet a platform.
 *
 * Succeeding signs them straight in. There is no reason to hand somebody a
 * sign-in form for a password they chose four seconds ago.
 */
export function SetPassword() {
  const [params] = useSearchParams();
  const token = params.get("token") ?? "";
  const navigate = useNavigate();
  const { adoptSession } = useAuth();

  const [preview, setPreview] = useState<Preview | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "invalid">("loading");
  const [message, setMessage] = useState("");
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // StrictMode runs effects twice in development. The lookup is harmless to
  // repeat — it does not consume the link — but the second failure resolving
  // last once produced a "that link did not work" on a link that had worked,
  // and the guard is cheap insurance against that pattern returning.
  const looked = useRef(false);

  useEffect(() => {
    if (looked.current) return;
    looked.current = true;

    if (!token) {
      setState("invalid");
      setMessage(
        "That link is missing its token. Use the link from your email exactly as it was sent — some mail apps cut long links in half.",
      );
      return;
    }
    api
      .get<Preview>("/accounts/password-setup/", { params: { token } })
      .then(({ data }) => {
        setPreview(data);
        setState("ready");
      })
      .catch((caught) => {
        setState("invalid");
        setMessage(toForgeError(caught).message);
      });
  }, [token]);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const { data } = await api.post<Session>("/accounts/password-setup/", {
        token,
        password,
      });
      adoptSession(data);
      navigate(AFTER_SIGN_IN, { replace: true });
    } catch (caught) {
      setError(toForgeError(caught).message);
      setBusy(false);
    }
  }

  const similarTo = [preview?.full_name ?? "", preview?.email.split("@")[0] ?? ""];
  const ready = passwordReady(password, confirmation, similarTo);
  const isReset = preview?.reason === "reset";

  return (
    <AuthLayout>
      <div>
        {state === "loading" ? <Loading label="Checking your link" /> : null}

        {state === "invalid" ? (
          <div className="text-center">
            <XCircle className="size-12 text-red-500 mx-auto" aria-hidden />
            <h1 className="text-2xl font-bold text-strong mt-5">
              That link no longer works
            </h1>
            <p className="text-sm text-body mt-3 leading-relaxed">{message}</p>
            <p className="text-sm text-muted mt-4 leading-relaxed">
              Links expire so that a forgotten email cannot be used to open your
              account later. Ask for a new one and it will arrive in a moment.
            </p>
            <Link
              to="/resend-verification"
              className="inline-flex items-center justify-center mt-7 h-11 px-6 rounded-lg bg-brand-600 text-white font-medium hover:bg-brand-700"
            >
              Send me a new link
            </Link>
            <p className="mt-4">
              <Link to="/sign-in" className="text-sm text-brand-600 hover:underline">
                Back to sign in
              </Link>
            </p>
          </div>
        ) : null}

        {state === "ready" && preview ? (
          <>
            <img
              src="/forge-logo.png"
              srcSet="/forge-logo.png 1x, /forge-logo@2x.png 2x"
              alt=""
              className="size-12 mb-6 lg:hidden"
            />
            <div className="flex items-center gap-2 text-brand-600">
              <KeyRound className="size-4" aria-hidden />
              <span className="text-xs font-semibold uppercase tracking-wider">
                {isReset ? "Password reset" : "Last step"}
              </span>
            </div>
            <h1 className="text-2xl font-bold text-strong mt-2">
              {isReset ? "Choose a new password" : "Choose your password"}
            </h1>
            <p className="text-sm text-muted mt-1.5">
              For <strong className="text-strong">{preview.email}</strong>
            </p>

            <form onSubmit={onSubmit} className="mt-6 space-y-4">
              <FormError message={error} />

              <ChoosePasswordFields
                password={password}
                confirmation={confirmation}
                onPassword={setPassword}
                onConfirmation={setConfirmation}
                similarTo={similarTo}
                autoFocus
              />

              <Button
                type="submit"
                loading={busy}
                disabled={!ready}
                className="w-full"
                size="lg"
              >
                {isReset ? "Set my new password" : "Set my password and sign in"}
              </Button>

              <p className="text-xs text-muted leading-relaxed">
                This link works once. After this you sign in with{" "}
                {preview.email} and the password you just chose.
              </p>
            </form>
          </>
        ) : null}
      </div>
      <AuthFooter />
    </AuthLayout>
  );
}
