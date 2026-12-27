import Link from "next/link";

type ExportActionsProps = {
  jobId: string;
  selectedExportUrl?: string | null;
  exportAllUrl?: string | null;
  longFormUrl?: string | null;
  downloadEnabled?: boolean;
};

export default function ExportActions({
  jobId,
  selectedExportUrl,
  exportAllUrl,
  longFormUrl,
  downloadEnabled = true,
}: ExportActionsProps) {

  return (
    <div className="flex flex-wrap gap-3">
      <Link
        href={`/jobs/${jobId}/exports`}
        className="inline-flex items-center rounded-xl bg-sky-500 px-4 py-2 text-sm font-semibold text-slate-950 transition hover:bg-sky-400"
      >
        Export Clips
      </Link>

      {downloadEnabled && selectedExportUrl ? (
        <a
          href={selectedExportUrl}
          download
          className="inline-flex items-center rounded-xl border border-white/10 bg-white/5 px-4 py-2 text-sm font-semibold text-white transition hover:bg-white/10"
        >
          Export This Clip
        </a>
      ) : !downloadEnabled ? (
          <Link
            href="/billing"
            className="inline-flex items-center rounded-xl border border-amber-500/20 bg-amber-500/10 px-4 py-2 text-sm font-semibold text-amber-200 transition hover:bg-amber-500/20"
          >
            Upgrade to Download
          </Link>
      ) : null}

      {downloadEnabled && exportAllUrl ? (
        <a
          href={exportAllUrl}
          className="inline-flex items-center rounded-xl border border-white/10 bg-white/5 px-4 py-2 text-sm font-semibold text-white transition hover:bg-white/10"
        >
          Export All Clips
        </a>
      ) : null}

      {downloadEnabled && longFormUrl ? (
        <a
          href={longFormUrl}
          className="inline-flex items-center rounded-xl bg-violet-500 px-4 py-2 text-sm font-semibold text-white transition hover:bg-violet-400"
        >
          Export Long-Form
        </a>
      ) : null}

    </div>
  );
}
