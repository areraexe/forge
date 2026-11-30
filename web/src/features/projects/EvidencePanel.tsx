import { useRef, useState, type FormEvent } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  FileText,
  Film,
  GitBranch,
  HelpCircle,
  Image as ImageIcon,
  Link2,
  Loader2,
  Paperclip,
  Plus,
  RefreshCw,
  Rocket,
  Shapes,
  Table,
  Trash2,
  X,
} from "lucide-react";
import { toForgeError } from "@/api/client";
import { useEvidenceMutations } from "@/api/queries";
import { Button, Field, FormError, Input, Pill, Select, Textarea } from "@/components/ui";
import { cn } from "@/lib/cn";
import type { Artefact, ArtefactKind } from "@/api/types";

/**
 * Proof of work: the files, links and recordings that back a claim.
 *
 * The link status is the point of this component, not decoration. A link the
 * author can open and nobody else can is the commonest way evidence fails,
 * and the author is the one person who cannot notice — their browser is
 * signed in as the owner. So the result of FORGE opening it as a stranger is
 * shown right next to the link, in words that say what to change rather than
 * just that something is wrong.
 */

const KIND_ICONS: Record<string, typeof Link2> = {
  repository: GitBranch,
  video: Film,
  document: FileText,
  design: Shapes,
  dataset: Table,
  deployment: Rocket,
  presentation: FileText,
  image: ImageIcon,
  other: Paperclip,
};

const KIND_LABELS: Record<ArtefactKind, string> = {
  repository: "Code repository",
  video: "Video or demonstration",
  document: "Document or report",
  design: "Design or prototype",
  dataset: "Data set",
  deployment: "Live deployment",
  presentation: "Slides or presentation",
  image: "Screenshot or image",
  other: "Something else",
};

/** How each check result is presented. */
const STATUS_TONE: Record<string, {
  icon: typeof CheckCircle2;
  className: string;
  label: string;
}> = {
  ok: {
    icon: CheckCircle2,
    className: "text-emerald-600 dark:text-emerald-400",
    label: "Anyone can open this",
  },
  sign_in_required: {
    icon: AlertTriangle,
    className: "text-ember-700 dark:text-ember-300",
    label: "Asks for a sign-in",
  },
  not_found: {
    icon: AlertTriangle,
    className: "text-red-600 dark:text-red-400",
    label: "Nothing there",
  },
  unreachable: {
    icon: AlertTriangle,
    className: "text-red-600 dark:text-red-400",
    label: "Could not be reached",
  },
  blocked: {
    icon: AlertTriangle,
    className: "text-red-600 dark:text-red-400",
    label: "Not a public address",
  },
  unknown: {
    icon: HelpCircle,
    className: "text-muted",
    label: "Could not be checked",
  },
  unchecked: {
    icon: HelpCircle,
    className: "text-muted",
    label: "Not checked yet",
  },
};

function humanSize(bytes?: number | null): string {
  if (!bytes) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function EvidencePanel({
  artefacts,
  projectSlug,
  contributionId,
  canEdit,
  emptyHint,
}: {
  artefacts: Artefact[];
  projectSlug?: string;
  contributionId?: string;
  canEdit: boolean;
  emptyHint?: string;
}) {
  const [adding, setAdding] = useState(false);
  const { recheck, remove } = useEvidenceMutations({ projectSlug, contributionId });
  const [busyId, setBusyId] = useState<string | null>(null);

  const problems = artefacts.filter((a) => a.needs_attention);

  return (
    <div className="space-y-4">
      {problems.length > 0 ? (
        <p className="rounded-lg border border-ember-300 bg-ember-50 px-3.5 py-2.5 text-sm text-ember-800 dark:border-ember-700 dark:bg-ember-700/15 dark:text-ember-200">
          {problems.length === 1 ? "One link cannot" : `${problems.length} links cannot`}{" "}
          be opened by anyone else. Whoever reviews this will see the same thing you
          would see signed out — which is nothing.
        </p>
      ) : null}

      {artefacts.length === 0 ? (
        <p className="text-sm text-muted leading-relaxed">
          {emptyHint ??
            "Nothing attached yet. A repository, a demonstration video or a report is what lets somebody else confirm the work."}
        </p>
      ) : (
        <ul className="space-y-2">
          {artefacts.map((artefact) => (
            <ArtefactRow
              key={artefact.id}
              artefact={artefact}
              canEdit={canEdit}
              busy={busyId === artefact.id}
              onRecheck={async () => {
                setBusyId(artefact.id!);
                try {
                  await recheck.mutateAsync(artefact.id!);
                } finally {
                  setBusyId(null);
                }
              }}
              onRemove={async () => {
                setBusyId(artefact.id!);
                try {
                  await remove.mutateAsync(artefact.id!);
                } finally {
                  setBusyId(null);
                }
              }}
            />
          ))}
        </ul>
      )}

      {canEdit ? (
        adding ? (
          <AddArtefactForm
            projectSlug={projectSlug}
            contributionId={contributionId}
            onDone={() => setAdding(false)}
          />
        ) : (
          <Button
            variant="secondary"
            size="sm"
            icon={<Plus className="size-4" aria-hidden />}
            onClick={() => setAdding(true)}
          >
            Add evidence
          </Button>
        )
      ) : null}
    </div>
  );
}

function ArtefactRow({
  artefact,
  canEdit,
  busy,
  onRecheck,
  onRemove,
}: {
  artefact: Artefact;
  canEdit: boolean;
  busy: boolean;
  onRecheck: () => void;
  onRemove: () => void;
}) {
  const Icon = KIND_ICONS[artefact.kind ?? "other"] ?? Paperclip;
  const tone = STATUS_TONE[artefact.link_status ?? "unchecked"] ?? STATUS_TONE.unknown;
  const StatusIcon = tone.icon;
  const href = artefact.is_link ? artefact.url : artefact.file_url;

  return (
    <li
      className={cn(
        "rounded-lg border bg-card p-3.5",
        artefact.needs_attention ? "border-ember-300 dark:border-ember-700" : "border-line",
      )}
    >
      <div className="flex items-start gap-3">
        <Icon className="size-4 mt-0.5 shrink-0 text-muted" aria-hidden />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2 flex-wrap">
            <a
              href={href ?? undefined}
              target="_blank"
              rel="noopener noreferrer"
              className="text-sm font-medium text-strong hover:text-brand-600 hover:underline truncate"
            >
              {artefact.title}
            </a>
            <Pill>{KIND_LABELS[(artefact.kind ?? "other") as ArtefactKind]}</Pill>
          </div>

          {artefact.description ? (
            <p className="text-sm text-body mt-1">{artefact.description}</p>
          ) : null}

          <p className="text-xs text-muted mt-1 truncate">
            {artefact.is_link
              ? artefact.url
              : `${artefact.original_filename} · ${humanSize(artefact.file_size)}`}
          </p>

          {artefact.is_link ? (
            <div className={cn("flex items-start gap-1.5 mt-2 text-xs", tone.className)}>
              <StatusIcon className="size-3.5 mt-px shrink-0" aria-hidden />
              <span>
                <strong className="font-medium">{tone.label}.</strong>{" "}
                {artefact.link_status_detail}
              </span>
            </div>
          ) : null}
        </div>

        <div className="flex items-center gap-1 shrink-0">
          {artefact.is_link ? (
            <button
              type="button"
              onClick={onRecheck}
              disabled={busy}
              title="Check this link again"
              className="grid size-8 place-items-center rounded-md text-muted hover:bg-sunken hover:text-strong disabled:opacity-50"
            >
              {busy ? (
                <Loader2 className="size-4 animate-spin" aria-hidden />
              ) : (
                <RefreshCw className="size-4" aria-hidden />
              )}
              <span className="sr-only">Check again</span>
            </button>
          ) : null}
          {canEdit ? (
            <button
              type="button"
              onClick={onRemove}
              disabled={busy}
              title="Remove"
              className="grid size-8 place-items-center rounded-md text-muted hover:bg-red-50 hover:text-red-600 disabled:opacity-50 dark:hover:bg-red-950/40"
            >
              <Trash2 className="size-4" aria-hidden />
              <span className="sr-only">Remove</span>
            </button>
          ) : null}
        </div>
      </div>
    </li>
  );
}

function AddArtefactForm({
  projectSlug,
  contributionId,
  onDone,
}: {
  projectSlug?: string;
  contributionId?: string;
  onDone: () => void;
}) {
  const { add } = useEvidenceMutations({ projectSlug, contributionId });
  const [mode, setMode] = useState<"link" | "file">("link");
  const [form, setForm] = useState({
    kind: "repository" as ArtefactKind,
    title: "",
    description: "",
    url: "",
  });
  const [file, setFile] = useState<File | null>(null);
  const [error, setError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);
    try {
      if (mode === "file") {
        if (!file) {
          setError("Choose a file, or switch to adding a link.");
          return;
        }
        const body = new FormData();
        body.append("kind", form.kind);
        body.append("title", form.title);
        if (form.description) body.append("description", form.description);
        body.append("file", file);
        await add.mutateAsync(body);
      } else {
        await add.mutateAsync({
          kind: form.kind,
          title: form.title,
          description: form.description || undefined,
          url: form.url,
        });
      }
      onDone();
    } catch (caught) {
      setError(toForgeError(caught).message);
    }
  }

  return (
    <form
      onSubmit={onSubmit}
      className="rounded-lg border border-line bg-sunken p-4 space-y-3.5"
    >
      <div className="flex items-center justify-between">
        <h4 className="text-sm font-semibold text-strong">Add evidence</h4>
        <button
          type="button"
          onClick={onDone}
          className="grid size-7 place-items-center rounded-md text-muted hover:text-strong"
        >
          <X className="size-4" aria-hidden />
          <span className="sr-only">Cancel</span>
        </button>
      </div>

      <FormError message={error} />

      <div className="inline-flex rounded-lg border border-line bg-card p-0.5">
        {(["link", "file"] as const).map((option) => (
          <button
            key={option}
            type="button"
            onClick={() => setMode(option)}
            className={cn(
              "px-3 py-1.5 text-sm rounded-md transition-colors",
              mode === option
                ? "bg-brand-600 text-white font-medium"
                : "text-muted hover:text-strong",
            )}
          >
            {option === "link" ? "Link to it" : "Upload a file"}
          </button>
        ))}
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="What is it" required>
          <Select
            value={form.kind}
            onChange={(event) =>
              setForm((c) => ({ ...c, kind: event.target.value as ArtefactKind }))
            }
          >
            {(Object.keys(KIND_LABELS) as ArtefactKind[]).map((value) => (
              <option key={value} value={value}>
                {KIND_LABELS[value]}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Title" required>
          <Input
            value={form.title}
            onChange={(event) => setForm((c) => ({ ...c, title: event.target.value }))}
            placeholder="Demonstration video"
            required
          />
        </Field>
      </div>

      {mode === "link" ? (
        <Field
          label="Link"
          required
          hint="Set it so that anyone with the link can open it — FORGE will check, and tell you if it cannot."
        >
          <Input
            type="url"
            value={form.url}
            onChange={(event) => setForm((c) => ({ ...c, url: event.target.value }))}
            placeholder="https://github.com/…  ·  https://youtu.be/…  ·  https://drive.google.com/…"
            required
          />
        </Field>
      ) : (
        <Field
          label="File"
          required
          hint="Up to 25 MB. For a longer recording, put it on YouTube or Drive and add the link instead."
        >
          <input
            ref={fileInput}
            type="file"
            onChange={(event) => setFile(event.target.files?.[0] ?? null)}
            className="block w-full text-sm text-body file:mr-3 file:rounded-md file:border-0 file:bg-brand-600 file:px-3 file:py-2 file:text-sm file:font-medium file:text-white hover:file:bg-brand-700"
          />
        </Field>
      )}

      <Field label="Anything to point out" hint="Optional. Where should a reviewer start?">
        <Textarea
          value={form.description}
          onChange={(event) => setForm((c) => ({ ...c, description: event.target.value }))}
          rows={2}
        />
      </Field>

      <div className="flex gap-2">
        <Button type="submit" size="sm" loading={add.isPending}>
          {mode === "link" ? "Add and check the link" : "Upload"}
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={onDone}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
