import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Fragment, useState } from "react";
import { useTranslation } from "react-i18next";

import { apiFetch, apiPost, ApiError } from "../api/client";
import type { Artifact, Tab } from "../api/types";
import { ErrorNote } from "../components";

interface Format {
  format: string;
  extension: string;
  capabilities: string[];
}

const LAYOUTS = ["exact", "flow"] as const;
type Layout = (typeof LAYOUTS)[number];

/** One click from a Document to a file: DOCX, ODT, MD… whatever export modules are
 * installed. The new file opens in its tab. Where a format loses something (MD has no
 * comments), it says what and asks first, as the chat's card does. A format that can copy a
 * scan's pages as they were printed offers that, or running text that is easier to rewrite. */
export function ExportButtons({
  projectId,
  artifactId,
  hasLayout = false,
  onOpen,
  note,
}: {
  projectId: number;
  artifactId: number; // what to export: a session's document.md, a Markdown file…
  hasLayout?: boolean; // it was read with its pages' layout
  onOpen: (tab: Tab) => void;
  note?: string; // beside the buttons: what an export now would be ("as it is, with …")
}) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const formats = useQuery({
    queryKey: ["exporters"],
    queryFn: () => apiFetch<Format[]>("/api/exporters"),
    staleTime: Infinity, // modules don't change while the page is open
  });
  // A format that loses something: what it loses, until the person says go on or not
  const [asking, setAsking] = useState<{ format: string; detail: string } | null>(null);
  const [layout, setLayout] = useState<Layout>("exact");
  const copies = (format: string) =>
    hasLayout && !!formats.data?.some((f) => f.format === format && f.capabilities.includes("layout"));
  const run = useMutation({
    mutationFn: ({ format, accept }: { format: string; accept: boolean }) =>
      apiPost<Artifact>(`/api/projects/${projectId}/export`, {
        artifact_id: artifactId,
        format,
        accept_loss: accept,
        ...(copies(format) ? { layout } : {}),
      }),
    onSuccess: (file) => {
      setAsking(null);
      void queryClient.invalidateQueries({ queryKey: ["items", projectId] });
      onOpen({ kind: "artifact", id: file.id });
    },
    onError: (error, { format }) => {
      if (error instanceof ApiError && error.status === 409) setAsking({ format, detail: error.detail });
    },
  });
  // The formats couldn't be read: said, not taken for "no export module installed"
  if (formats.isError) {
    return (
      <ErrorNote
        message={t("export.formatsFailed", {
          detail: formats.error instanceof ApiError ? formats.error.detail : t("common.loadFailed"),
        })}
      />
    );
  }
  if (!formats.data?.length) return null;
  const failed = run.error && !(run.error instanceof ApiError && run.error.status === 409);

  return (
    <div className="grid gap-2 text-sm" data-testid="export">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-muted">{t("export.label")}</span>
        {formats.data.map((f) => (
          <Fragment key={f.format}>
            <button
              className="btn-secondary px-2 py-0.5 text-xs"
              disabled={run.isPending}
              onClick={() => run.mutate({ format: f.format, accept: false })}
            >
              {f.format.toUpperCase()}
            </button>
            {copies(f.format) && (
              <select
                aria-label={t("export.layout.label", { format: f.format.toUpperCase() })}
                className="rounded border border-line bg-paper px-1 py-0.5 text-xs"
                value={layout}
                onChange={(e) => setLayout(e.target.value as Layout)}
              >
                {LAYOUTS.map((choice) => (
                  <option key={choice} value={choice}>
                    {t(`export.layout.${choice}`)}
                  </option>
                ))}
              </select>
            )}
          </Fragment>
        ))}
        {note && <span className="text-xs text-muted">{note}</span>}
      </div>
      {asking && (
        <div className="flex flex-wrap items-center gap-2" role="alert">
          <span>{asking.detail}</span>
          <button
            className="btn-primary px-2 py-0.5 text-xs"
            disabled={run.isPending}
            onClick={() => run.mutate({ format: asking.format, accept: true })}
          >
            {t("export.anyway")}
          </button>
          <button className="btn-secondary px-2 py-0.5 text-xs" onClick={() => setAsking(null)}>
            {t("export.cancel")}
          </button>
        </div>
      )}
      {failed && (
        <ErrorNote message={run.error instanceof ApiError ? run.error.detail : t("common.loadFailed")} />
      )}
    </div>
  );
}
