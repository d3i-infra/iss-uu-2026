import { FetchInit, FetchInput, isSubmissionRequest, wrapFetchForPreview } from "./submission_stub"

function recordingFetch() {
  const calls: Array<[FetchInput, FetchInit]> = []
  const fn = (async (input: FetchInput, init?: FetchInit) => {
    calls.push([input, init])
    return new Response("real", { status: 299 })
  }) as typeof fetch
  return { fn, calls }
}

describe("wrapFetchForPreview", () => {
  test("stubs POST /data-submission with 200 without calling the real fetch", async () => {
    const real = recordingFetch()
    const response = await wrapFetchForPreview(real.fn)("/data-submission", {
      method: "POST",
      body: "{}",
    })
    expect(response.status).toBe(200)
    expect(real.calls).toHaveLength(0)
  })

  test("stubs absolute URL and Request-object forms", async () => {
    const real = recordingFetch()
    const wrapped = wrapFetchForPreview(real.fn)
    const absolute = await wrapped("https://someone.github.io/data-submission", { method: "post" })
    const request = await wrapped(new Request("https://someone.github.io/data-submission", { method: "POST" }))
    expect(absolute.status).toBe(200)
    expect(request.status).toBe(200)
    expect(real.calls).toHaveLength(0)
  })

  test("passes GET /data-submission through", async () => {
    const real = recordingFetch()
    const response = await wrapFetchForPreview(real.fn)("/data-submission")
    expect(response.status).toBe(299)
    expect(real.calls).toHaveLength(1)
  })

  test("passes other URLs (./py_worker.js) through unchanged", async () => {
    const real = recordingFetch()
    const init = { method: "POST" }
    await wrapFetchForPreview(real.fn)("./py_worker.js", init)
    expect(real.calls).toEqual([["./py_worker.js", init]])
  })
})

describe("isSubmissionRequest", () => {
  test("does not match a path that merely contains the name", () => {
    expect(isSubmissionRequest("/data-submission-docs", { method: "POST" })).toBe(false)
  })
})
