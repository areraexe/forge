import { useState } from "react";
import { Check, Eye, EyeOff, X } from "lucide-react";
import { Field, Input } from "@/components/ui";
import { cn } from "@/lib/cn";

/**
 * The password half of a form, shared by the two places somebody picks one:
 * setting a password from a link, and accepting an invitation.
 *
 * Both need the same three things and had no business growing two versions
 * of them — a reveal toggle, because a password typed once and never seen is
 * a password typed wrong; a live checklist rather than a strength meter,
 * because "weak" tells you nothing about what to change; and a confirmation
 * that only complains once there is something to complain about.
 */

export type PasswordRule = { label: string; met: boolean };

/**
 * Mirrors Django's AUTH_PASSWORD_VALIDATORS closely enough to be honest.
 *
 * The server is the authority and rejects things this cannot see — a
 * password on the common-passwords list, or one too close to the member's own
 * name. This exists so that the ordinary failures are caught before a round
 * trip, not so that passing it guarantees acceptance.
 */
export function passwordRules(password: string, similarTo: string[] = []): PasswordRule[] {
  const lowered = password.toLowerCase();
  return [
    { label: "At least 10 characters", met: password.length >= 10 },
    { label: "Not only numbers", met: !/^\d*$/.test(password) },
    {
      label: "Not your name or email address",
      met:
        password.length > 0 &&
        !similarTo
          .filter(Boolean)
          .some((value) => value.length > 3 && lowered.includes(value.toLowerCase())),
    },
  ];
}

export function ChoosePasswordFields({
  password,
  confirmation,
  onPassword,
  onConfirmation,
  similarTo = [],
  autoFocus,
}: {
  password: string;
  confirmation: string;
  onPassword: (value: string) => void;
  onConfirmation: (value: string) => void;
  /** Values the password should not simply repeat — name, email. */
  similarTo?: string[];
  autoFocus?: boolean;
}) {
  const [revealed, setRevealed] = useState(false);
  const rules = passwordRules(password, similarTo);
  // Silent until they have typed enough of the second field for a mismatch to
  // be real rather than merely incomplete.
  const mismatch = confirmation.length > 0 && !password.startsWith(confirmation);

  return (
    <>
      <Field label="Choose a password" required>
        <div className="relative">
          <Input
            type={revealed ? "text" : "password"}
            value={password}
            onChange={(event) => onPassword(event.target.value)}
            autoComplete="new-password"
            autoFocus={autoFocus}
            required
            className="pr-11"
          />
          <button
            type="button"
            onClick={() => setRevealed((shown) => !shown)}
            className="absolute inset-y-0 right-0 grid w-11 place-items-center text-muted hover:text-strong"
            aria-label={revealed ? "Hide password" : "Show password"}
          >
            {revealed ? <EyeOff className="size-4" /> : <Eye className="size-4" />}
          </button>
        </div>
      </Field>

      <ul className="space-y-1.5 -mt-1">
        {rules.map((rule) => (
          <li
            key={rule.label}
            className={cn(
              "flex items-center gap-2 text-xs",
              rule.met ? "text-emerald-600 dark:text-emerald-400" : "text-muted",
            )}
          >
            {rule.met ? (
              <Check className="size-3.5 shrink-0" aria-hidden />
            ) : (
              <span className="size-3.5 shrink-0 rounded-full border border-current opacity-40" />
            )}
            {rule.label}
          </li>
        ))}
      </ul>

      <Field
        label="Type it again"
        required
        error={mismatch ? "These two do not match." : undefined}
      >
        <div className="relative">
          <Input
            type={revealed ? "text" : "password"}
            value={confirmation}
            onChange={(event) => onConfirmation(event.target.value)}
            autoComplete="new-password"
            aria-invalid={mismatch}
            required
            className="pr-11"
          />
          {confirmation.length > 0 ? (
            <span className="absolute inset-y-0 right-0 grid w-11 place-items-center">
              {password === confirmation ? (
                <Check className="size-4 text-emerald-600 dark:text-emerald-400" aria-hidden />
              ) : (
                <X className="size-4 text-red-500" aria-hidden />
              )}
            </span>
          ) : null}
        </div>
      </Field>
    </>
  );
}

/** Whether the form may be submitted. The server still has the final say. */
export function passwordReady(
  password: string,
  confirmation: string,
  similarTo: string[] = [],
): boolean {
  return (
    password === confirmation &&
    passwordRules(password, similarTo).every((rule) => rule.met)
  );
}
