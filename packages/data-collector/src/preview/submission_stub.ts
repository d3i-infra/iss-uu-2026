// Study preview builds (VITE_STANDALONE=true, the gh-pages try-out site) run on
// feldspar's FakeBridge, which POSTs each donation to /data-submission. A static
// host has no such route, so the try-out would end on the donate-failure page
// and the participant's data would leave the machine. Answer that one request
// here instead: FakeBridge still gets a real 200 and resolves the donation as
// usual (ADR-0036), and feldspar stays untouched (ADR-0002).

const SUBMISSION_PATH = "/data-submission"

export type FetchInput = Parameters<typeof fetch>[0]
export type FetchInit = Parameters<typeof fetch>[1]

function requestUrl(input: FetchInput): string {
  if (typeof input === "string") return input
  if (input instanceof URL) return input.href
  return input.url
}

export function isSubmissionRequest(input: FetchInput, init?: FetchInit): boolean {
  const method = init?.method ?? (input instanceof Request ? input.method : "GET")
  if (method.toUpperCase() !== "POST") return false
  return new URL(requestUrl(input), "http://localhost").pathname.endsWith(SUBMISSION_PATH)
}

export function wrapFetchForPreview(fetchFn: typeof fetch): typeof fetch {
  return (input, init) => {
    if (isSubmissionRequest(input, init)) {
      return Promise.resolve(new Response(null, { status: 200 }))
    }
    return fetchFn(input, init)
  }
}
