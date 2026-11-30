import { Check, Circle } from "lucide-react";
import { cn } from "@/lib/cn";
import type { Project } from "@/api/types";

/**
 * What is still outstanding, and for which step.
 *
 * FORGE lets a proposal arrive unfinished on purpose — a student with a real
 * problem and no plan yet is who the platform is for. The cost of that is
 * that "what do I still have to do?" becomes a real question, and the answer
 * has to be visible rather than discovered by pressing a button and being
 * refused.
 *
 * Shown to everyone, not only the lead. A reviewer judging whether a
 * proposal is ready, and a student deciding whether to join, both benefit
 * from seeing the same list.
 */

type Readiness = NonNullable<Project["readiness"]>;

const STEPS: {
  key: keyof Readiness & `missing_to_${string}`;
  done: keyof Readiness & `can_${string}`;
  title: string;
  when: string;
  /** Statuses at which this step is still ahead of the project. */
  relevant: (status: string) => boolean;
}[] = [
  {
    key: "missing_to_submit",
    done: "can_submit",
    title: "Ready to send for review",
    when: "What it is, what it solves, and the skills it needs.",
    relevant: (status) => ["draft", "returned", "declined"].includes(status),
  },
  {
    key: "missing_to_recruit",
    done: "can_recruit",
    title: "Ready to take applications",
    when: "A role, so that somebody has something to apply for.",
    relevant: (status) =>
      ["draft", "returned", "submitted", "under_review", "recruiting"].includes(status),
  },
  {
    key: "missing_to_complete",
    done: "can_complete",
    title: "Ready to be called finished",
    when: "Objectives to be judged against, and evidence to judge.",
    relevant: (status) =>
      !["draft", "declined", "archived", "abandoned", "completed"].includes(status),
  },
];

export function ReadinessChecklist({
  readiness,
  status,
  className,
}: {
  readiness: Readiness;
  status: string;
  className?: string;
}) {
  const steps = STEPS.filter((step) => step.relevant(status));
  if (steps.length === 0) return null;

  return (
    <div className={cn("space-y-4", className)}>
      {steps.map((step) => {
        const missing = (readiness[step.key] ?? []) as string[];
        const done = Boolean(readiness[step.done]);

        return (
          <div key={step.key}>
            <div className="flex items-center gap-2">
              <span
                className={cn(
                  "grid size-5 shrink-0 place-items-center rounded-full",
                  done
                    ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300"
                    : "bg-sunken text-muted",
                )}
              >
                {done ? (
                  <Check className="size-3" aria-hidden />
                ) : (
                  <Circle className="size-2 fill-current" aria-hidden />
                )}
              </span>
              <h4
                className={cn(
                  "text-sm font-medium",
                  done ? "text-strong" : "text-body",
                )}
              >
                {step.title}
              </h4>
            </div>

            {done ? (
              <p className="text-xs text-muted mt-1 ml-7">{step.when}</p>
            ) : (
              <ul className="mt-1.5 ml-7 space-y-1">
                {missing.map((item) => (
                  <li key={item} className="text-sm text-body flex gap-2">
                    <span className="text-muted" aria-hidden>
                      —
                    </span>
                    <span>
                      {/* Capitalised here rather than at the source: the
                          server composes these into a sentence too. */}
                      {item.charAt(0).toUpperCase() + item.slice(1)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        );
      })}
    </div>
  );
}
