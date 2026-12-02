import { JSX } from "react"

/**
 * Shown above every screen of a study preview build (the gh-pages try-out
 * site) so researchers never mistake it for the live study. Researcher-facing,
 * so English regardless of the task's locale.
 */
export function PreviewBanner(): JSX.Element {
  return (
    <div
      role="note"
      className="w-full mb-6 bg-warninglight border-b-2 border-warning px-4 py-2 font-body text-bodysmall text-grey1 flex flex-wrap items-center justify-between gap-x-4 gap-y-1"
    >
      <span>
        <strong>Test version</strong>, for trying out only. Nothing you upload is sent or stored.
        The real study runs on Next.
      </span>
      <a href="../" className="underline whitespace-nowrap">
        ← Choose another platform
      </a>
    </div>
  )
}
