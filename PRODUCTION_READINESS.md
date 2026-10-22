# Production readiness checklist

This checklist prepares ManualChat to serve 2 to 5 users at one time.
Every choice below assumes that size.
A larger group changes the choices.

## Phases

- Now: do this before the first group of users.
- MVP+1: do this after that group is stable.
- MVP+2: do this when paid use starts.
- Later: optional. Do it only when a measure shows a need.

## Already in place

The ingest work from the last change is done:

- Ingest runs in a child process, so a memory failure kills the child, not the API.
- The PDF and its progress record survive a crash.
- On start the server marks a stuck manual as an error.
- A re-ingest endpoint restarts a manual from its stored PDF.
- The converter pins the CPU, and the container has a memory cap.

## Ingest: scale and memory

| Item | Phase | Note |
| --- | --- | --- |
| Concurrent uploads | Now | Send each upload to a worker through a job queue. The API accepts the file and returns. A worker converts the manual off the request path. |
| Autoscale the worker | MVP+1 | Add a worker for each manual that waits, and remove it when the queue is empty. This is how more than one upload runs at once. |
| Stream the upload | Now | Write the PDF to disk in parts and set a size limit. The upload today holds the whole file in memory. |
| Check the PDF early | Now | Open the file once with PyMuPDF before the long run, and refuse a bad file. Only the first bytes are checked today. |
| Per-page and per-chunk processing | MVP+1 | Rework the convert step to write one page or one chunk, free its memory, and move on. Docling today holds the whole document. Design this before coding it. |
| Clean up failed runs | Now | Remove temp files and stop idle workers after every run. A timed sweep catches what a crash leaves behind. |

## Jobs and events

| Item | Phase | Note |
| --- | --- | --- |
| Pick a queue first | Now | Use a managed queue. On GCP use Cloud Tasks or Pub/Sub. On AWS use SQS. For 2 to 5 users a queue costs less and is simpler than Kafka. |
| Keep Kafka open | Later | Move to Kafka when the event volume grows or when you want the portfolio work. Put the worker behind a small producer and consumer seam so the swap stays small. |
| Durable jobs | Now | The queue keeps a job until a worker ends it. A restart cannot lose a run. |
| Retries and dead letters | Now | Retry a failed job with backoff, then move it to a dead-letter list after a set count. |

## Model calls: reliability and visibility

An LLM (large language model) is the model that writes the answers.

| Item | Phase | Note |
| --- | --- | --- |
| Split retryable and terminal errors | Now | Retry 429, 5xx, and timeout errors with backoff. Stop at once on 400, 401, and 422 errors. |
| Split the timeouts | Now | Replace the one 120 second timeout with a connect timeout and a read timeout. Put both in the configuration. |
| Name the error for the user | Now | Show the user whether the network, the rate limit, or the provider failed. The API today sends one generic error. |
| Add a fallback family | Now | Add a second model provider to the selector, and fail over to it when the first errors. Today both choices are DeepSeek. |
| Extend LangSmith traces | Now | LangSmith traces every call already. Add runs that link a chat to its tool calls. Copy the patterns from the aie cohort repo. |

## Cost and deployment

| Item | Phase | Note |
| --- | --- | --- |
| Run a cost spike | Now | Compare GCP with AWS for compute, the queue, storage, and the vector index before you choose. |
| Back up the data | Now | Back up the manuals, vehicles, and qdrant directories, and run one restore drill. These directories hold all state. |
| Managed vector index | MVP+1 | Move Qdrant from a local directory to a managed instance. |

## Security and access

| Item | Phase | Note |
| --- | --- | --- |
| Log in | Now | Add a simple log in. Every route is open today, and one user id is hardcoded. |
| Bring your own key | Now | Store each user's OpenRouter key. Never store one shared key. |
| Secrets | Now | Use GCP Secret Manager or AWS Secrets Manager. 1Password Connect can be the one source if you want one vault. |
| Origin rules | Now | Read the allowed web origin from the configuration. The code hardcodes two localhost origins today. |
| Limits | Now | Cap the upload size and the request rate for each user. |
| Billing | MVP+2 | Add paid plans. A one-time upload cost and a subscription are both open. The scanned-manual OCR path costs more, so price it separately. |

## Operability

| Item | Phase | Note |
| --- | --- | --- |
| Readiness | Now | Add a `/ready` endpoint. It fails while models load, so a load balancer waits before sending traffic. |
| Structured logs | Now | Log JSON with a request id through every stage, from upload to worker to error record. |
| Metrics and Grafana | MVP+1 | Track ingest time, peak memory, and OOM events on a dashboard. |

## Quality and CI

| Item | Phase | Note |
| --- | --- | --- |
| Lint and format | Now | The backend has no linter today. Add Ruff for lint and format. |
| Type check the backend | Now | The backend has no type checker. Add one. |
| Dependency updates | Now | Add Dependabot or Renovate for automated upgrade requests. |