# Email Chatbot

A FastAPI backend for answering questions about indexed Gmail messages and PDFs with local retrieval and source citations.

Sign in with Google and link Gmail separately. This project is for local development.

## Repository layout

- `backend/` contains the FastAPI app, migrations, scripts, tests and Python dependencies.
- `frontend/` contains the [React and TypeScript client](frontend/README.md).
- The repository root holds Docker Compose, the Python environment (`.venv/`), local models (`.models/`) and private configuration (`.env` and `credentials.json`). Only Docker Compose is tracked among these files.

## Run locally

Run Python commands from `backend/` after the initial environment setup. Run Docker Compose from the repository root.

Use Python 3.13. From the project root in Windows PowerShell, create a virtual environment on the first run.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend/requirements.txt
```

Create a local `.env` file with `POSTGRES_PASSWORD` and `GMAIL_TOKEN_KEY`. Generate a Fernet key once with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` after installing dependencies. Keep the key private and stable across restarts.

Enable the Gmail API and download your Google web OAuth client configuration to `credentials.json` in the project root. Register `http://127.0.0.1:8000/auth/google/callback` as the redirect URI. Add your test account to the OAuth audience.

Start Docker Desktop, then run the following commands. PostgreSQL uses local port 5432 and Redis uses local port 6380.

```powershell
docker compose up -d db redis
Set-Location backend
python -m alembic upgrade head
python -m uvicorn app.main:app --reload --no-access-log
```

In a new terminal, activate the environment again. Repeat the install step when requirements change. Press Ctrl+C to stop the server.

## Google sign-in

Open [Sign in](http://127.0.0.1:8000/auth/google/login) in a browser, then [Connect Gmail](http://127.0.0.1:8000/auth/google/connect) in the same browser. Only connect accounts you control. Gmail access is read-only. The app stores an encrypted refresh token in PostgreSQL. Redis holds one-time OAuth sessions for 10 minutes and login sessions for one hour.

Use `GET /auth/google/me` to check your profile. `POST /auth/google/logout` ends the login session. It does not revoke Google's grant. Legacy profiles created through `POST /users` do not have Google authentication. Keep this development server on loopback.

## Preview your Gmail inbox

After connecting Gmail, open [GET /gmail/messages](http://127.0.0.1:8000/gmail/messages) in the same browser. Returns up to ten inbox messages, newest first, with an ID, subject, sender, UTC timestamp and snippet. Message content is not saved to the database.

If you have multiple linked accounts, find your user ID with `GET /auth/google/me`, then check `GET /users/{user_id}/email-accounts`. Specify the connected account ID, for example `GET /gmail/messages?account_id=2`. Manually added addresses without OAuth credentials cannot read Gmail.

An empty inbox returns `[]`. Sign in again after a 401. If Google revoked authorization, reconnect Gmail. Run `python -m unittest discover` to test with simulated Google responses.

## Prepare recent email for chat

After signing in, linking Gmail and installing the local E5 model, call `POST /gmail/sync-and-index`. Add `?account_id=1` to select one linked account. Use the local account ID. The request waits for processing to finish. It runs once and does not schedule future imports.

This saves up to ten recent inbox previews, stores missing message bodies as plain text in PostgreSQL and indexes them for search and chat. It also saves and indexes PDF attachments, including on previously imported messages when first checked. To save only previews, keep using `POST /gmail/sync`.

- `fetched`, `saved` and `skipped` refer to previews. A skipped preview can still need a body or vectors.
- `bodies_saved` counts newly fetched bodies. `ready` includes messages already indexed. `empty` counts messages without readable text.
- `failed_email_ids` lists local message IDs for individual failures. Retry while those messages are still in the recent batch or use the individual body and embedding endpoints for older messages. Account, rate limit or model availability errors can stop a run. Successful writes are retained.

## Prepare the inbox in the background

Start Docker Compose and the API as above. In a second terminal activate the virtual environment and run `Set-Location backend` from the repository root before starting one Celery worker.

```powershell
python -m celery -A app.services.inbox_jobs:celery_app worker --pool=solo --concurrency=1 --hostname=inbox@localhost --loglevel=WARNING --without-mingle --without-gossip
```

This local setup processes one job at a time. Celery does not officially support Windows. Run the worker on Linux for a supported deployment. Restart the worker after code changes.

1. Sign in and call `POST /gmail/jobs`. Include `?account_id=1` to select one linked account. This starts one run with the same storage and indexing behavior as `POST /gmail/sync-and-index`. Each call creates a new job. For older mail, use ?account_id=1&pages=2 to fetch up to 20 individual messages starting from the newest. Manual jobs allow 1-5 pages of 10 messages. The default and scheduled runs use one page.
2. HTTP 202 means the request was queued. Poll the URL in the `Location` header, `GET /gmail/jobs/{job_id}`, with the same signed-in user.
3. Status moves from `queued` to `running` and then `completed`, `partial` or `failed`. Check `result.ready` and `result.failed_email_ids` for completed or partial runs. A failed run can be submitted again to resume saved work.

Redis database 1 holds the queue and database 2 holds job status for one hour after each update. Expired jobs and jobs owned by another user return 404. If the worker is offline, queued jobs wait up to an hour. An interrupted worker can leave a running status until expiry. This does not schedule recurring imports.

To run the isolated queue test against local Redis, set `$env:RUN_REDIS_TESTS='1'` and run `python -m unittest tests.test_inbox_jobs`. The test uses simulated Gmail work and a temporary queue.

## Schedule recurring inbox sync

Run `python -m alembic upgrade head` and restart the API and worker. In another activated terminal inside `backend/` run exactly one scheduler alongside the worker.

```powershell
python -m celery -A app.services.inbox_jobs:celery_app beat --schedule ../.venv/inbox-beat --loglevel=INFO
```

Automatic imports are off by default. In a signed-in session, use the linked Gmail account ID in `GET /gmail/accounts/1/schedule` to check the settings. Send `PUT /gmail/accounts/1/schedule` with `{"enabled": true}` to opt in or `{"enabled": false}` to disable. Enabling authorizes recurring local storage of message bodies and vectors even after sign-out. Disabling cancels queued automatic work when it reaches the worker. An import already in progress can finish. Saved data remains local.

Beat sends a check every minute. The worker queues the first import on the next check, then at most once every 15 minutes per enabled account. It skips active scheduled jobs. Check `last_job_id` via `GET /gmail/jobs/{job_id}`. The API, Redis, PostgreSQL, worker and Beat run locally. When the machine is offline, missed runs are not replayed. Each run checks only the ten most recent inbox messages, so higher-volume accounts can miss older mail. Manual and scheduled jobs automatically import PDFs. Other files require separate imports. Results count searchable, textless and failed PDFs in pdfs_ready, pdfs_empty and pdfs_failed. File errors mark the job partial without blocking other files.

## Save inbox previews

In the same browser, open [Swagger UI](http://127.0.0.1:8000/docs) and run `POST /gmail/sync`. Use the optional `account_id` to select a linked account. The response counts fetched, saved and skipped messages.

This is a manual import of up to ten recent inbox previews. PostgreSQL stores the Gmail ID, sender, subject, timestamp and snippet in plain text. Repeating the request skips duplicates per account. It does not retrieve older pages, store attachments or remove saved previews when messages disappear from Gmail. `GET /gmail/messages` still reads directly from Gmail without saving.

## Read saved previews

Open [GET /emails](http://127.0.0.1:8000/emails) after signing in. This reads local previews across your accounts without contacting Gmail. Results are ordered by receipt time, then local ID, newest first. Use `account_id` to filter, `limit` (1–100, default 10) for page size and `offset` (default 0) to skip rows. For example, `/emails?limit=10&offset=10` retrieves the second page. An empty result returns `[]`.

Use `/emails?q=interview` to search the subject, sender or snippet of saved messages. The search ignores case and surrounding whitespace and treats `%` and `_` as literal characters. Omit `q` to list all previews. Empty, whitespace-only or over 200-character queries return HTTP 422. Filters apply before pagination, for example `/emails?q=interview&account_id=1&limit=5`.

Open `GET /emails/{email_id}` with the local `id` returned by `GET /emails` (for example, `/emails/2`). This returns one saved preview, including its snippet, without fetching the full body from Gmail. Missing messages and messages outside your accounts both return HTTP 404.

Use `GET /emails/{email_id}/body` to read the current message text from its linked Gmail account. For example, `/emails/2/body` returns `{"id": 2, "body": "Meeting at noon"}`. The server prefers plain text, extracts text from HTML when needed and skips file attachments. Messages without readable text return an empty string. Treat the result as untrusted text in the UI. This GET does not save the body. This request requires a live Gmail connection and returns HTTP 404 if the message is no longer available.

## Save a single email body

Run `python -m alembic upgrade head` before using body storage. Existing previews start with no saved text.

- `POST /emails/{email_id}/body` fetches the text from Gmail and stores it in PostgreSQL, returning HTTP 204. A successful repeat replaces the saved copy. Failed fetches leave it unchanged.
- `GET /emails/{email_id}/body?source=local` reads only the saved copy. HTTP 404 means no copy is available. A saved empty message returns HTTP 200 with an empty body string.

Saved text is stored in plain text and remains local even if the message disappears from Gmail. Preview sync and search do not fetch or search full bodies.

## Ask a question

### Answer provider

Ollama is the default. A Groq key alone does not enable cloud inference. To opt in, set `LLM_PROVIDER=groq` and `GROQ_API_KEY` in the local root `.env` and restart the API. Use `LLM_PROVIDER=ollama` and restart to switch back.

Groq receives the question and selected passages, which can include email subjects, messages and PDF text. This applies to every account served by this API. Only enable it for content you are allowed to share. Groq uses `openai/gpt-oss-20b`. Retrieval and citation checks run locally with either provider. Requests never fall back to a different provider.

### Local setup

Install Ollama, download the model with `ollama pull llama3.2:1b` and start Ollama on the same machine. The API uses `http://127.0.0.1:11434/api/chat`. Install the local E5 model as described below. Sign in and prepare recent email as shown above, or save and index an individual body or PDF.

In [Swagger UI](http://127.0.0.1:8000/docs), open `POST /chat` and send a question. Set the optional `account_id` to search only one of your accounts.

```json
{"question": "How much was the electricity bill?"}
```

The response contains `answer` and `sources`. When available, one citation includes the email ID, subject, quote and any PDF filename, page and part ID. The API checks up to three indexed passages and uses an initial E5 similarity cutoff of 0.80. An empty sources list means no supported answer was found. Matching keywords in subjects and passage text improve ranking. Chat checks quoted terms, likely names and identifiers before asking the selected model to answer from subjects and passages. Capitalization and the similarity cutoff can cause missed matches. A quote from an email subject has no PDF page or filename. An unavailable local model can return 503.

Treat the answer as a draft and check the quote against the original. Matching a quote and checking numeric strings cannot guarantee factual accuracy. Each successful POST /chat stores the question, answer and citations in the local database in plain text. Omit conversation_id to start a conversation or pass the returned conversation_id to append a turn. Follow-ups search both the inbox and the last cited email within the previous three turns. Earlier questions about that source are used for local embeddings only. The answer model receives the current question and retrieved passages, with recent sources marked. It does not receive the chat transcript. Starting a new conversation clears this context.

GET /conversations returns the signed-in user's conversation summaries (id, title, updated_at), most recently active first. Use limit (default 20, maximum 100) and offset (default 0) to page through results. GET /conversations/{conversation_id} returns the owner's messages and citations in order.

PATCH /conversations/{conversation_id} accepts a title of 1 to 200 characters. DELETE /conversations/{conversation_id} returns 204 and hides the conversation from history. This is a soft delete. Titles, messages and citations remain in the database. Deleted conversations cannot be read, renamed or continued through the API.

For a synthetic end-to-end test, enable both `$env:RUN_PGVECTOR_TESTS='1'` and `$env:RUN_OLLAMA_TESTS='1'` in PowerShell and run `python -m unittest tests.test_semantic_search`. The test uses the migrated database, E5 and the local Ollama model.

## Code structure

| File | Responsibility |
| --- | --- |
| `backend/app/main.py` | Creates the FastAPI app, registers the chat router, and serves the root endpoint. |
| `backend/app/routers/chat.py` | Handles POST requests to `/chat`. |
| `backend/app/schemas/chat.py` | Defines the request and response models. |
| `backend/app/services/chat_service.py` | Calls the selected model and checks citations. |

Keep credentials, tokens, and personal email exports out of Git.

## Gmail attachments

`GET /emails/{email_id}/attachments` lists files in a linked message. Each item includes `part_id`, `filename`, `mime_type` and `size_bytes`. Inline resources are skipped. The list is empty when there are no files. The service reads the Gmail payload on demand without storing files.

`GET /emails/{email_id}/attachments/{part_id}/download` returns a file as a download. Use the part ID from the same message. Files larger than 10 MiB return HTTP 413. Treat filenames and files as untrusted input.

`GET /emails/{email_id}/attachments/{part_id}/text` reads a PDF on demand and returns a list of `page` and `text` values starting at page 1. No OCR is performed. Scanned or blank pages may have empty text. This GET does not save results. Limits are 10 MiB, 100 pages, 500,000 characters and 15 seconds of parsing. Encrypted and unreadable PDFs return 422. Non-PDF files return 415.

## Save an attachment locally

Run `python -m alembic upgrade head`. After signing in, choose the part ID from the attachment list.

- `POST /emails/{email_id}/attachments/{part_id}` saves one file in PostgreSQL and returns HTTP 204. PDF text is extracted by page before saving. A failed download or extraction leaves any previous copy intact.
- Add `?source=local` to the attachment list, download or text GET routes to read only saved copies. The default source is Gmail. Local reads still require a signed-in session and ownership of the message.
- For example, `GET /emails/2/attachments/1/text?source=local` reads saved pages for part 1 of email 2. Missing copies return 404 and non-PDF files return 415 for text requests.

The database stores the original bytes, metadata and PDF text without application-level encryption. Only save files you intend to retain. Removing a Gmail message does not remove its local copy. Deleting the local parent message row cascades to its attachments.

## Preview text chunks

Use `GET /emails/2/chunks` for the saved email body or `GET /emails/2/chunks?part_id=1.2` for a saved PDF. Replace the example IDs with your local email ID and attachment part ID. Missing copies return 404. Non-PDF attachments return 415. Blank sources return an empty list.

Each chunk includes its email ID, optional attachment part ID and page number, and zero-based character offsets. The end offset is exclusive. Offsets restart on every PDF page. Chunks contain up to 1,000 characters with up to 120 characters of overlap. The preview is computed locally on demand without storing chunks, generating embeddings or calling Gmail.

## Local embeddings

Install the dependencies with `python -m pip install -r requirements.txt`. Run `python scripts/download_embeddings.py` once to download and verify the quantized [multilingual E5 Small ONNX model](https://huggingface.co/Xenova/multilingual-e5-small/tree/761b726dd34fb83930e26aab4e9ac3899aa1fa78) and tokenizer (about 135 MB). The files stay in `.models/` outside Git. The model runs on the CPU without sending text to a remote service.

After signing in and saving a body or PDF, use `GET /emails/2/embeddings` or `GET /emails/2/embeddings?part_id=1.2` with your local IDs. This returns one chunk by default. Set `offset` and `limit` (1 to 8) to preview more. Results include the original text, source offsets, model ID and 384 normalized vector coordinates. Treat these responses as private. The preview does not persist vectors.

The encoder uses separate question and passage prefixes. Long inputs are split into token windows and pooled before normalization. Compare unit vectors by dot product. Run `python -m unittest tests.test_embeddings` to try the local ranking example. The model test is skipped until the model is installed.

## Store vectors in PostgreSQL

Compose uses PostgreSQL 17 with pgvector. Run `docker compose up -d db redis` and `python -m alembic upgrade head` to enable the extension and create `chunk_vectors`. Keep the existing PostgreSQL 17 volume.

1. Save the message body or PDF locally and install the local model.
2. Use `POST /emails/2/embeddings` for a body or `POST /emails/2/embeddings?part_id=1.2` for one PDF. This indexes the entire selected source and returns its chunk count. A blank source produces zero vectors.
3. Read saved vectors without model inference via `GET /emails/2/embeddings?source=local` or `GET /emails/2/embeddings?source=local&part_id=1.2`. Use the same offset and limit as the preview. The default GET still computes an on-demand preview.

Each row stores a 384-dimensional vector, model identifier and source positions. The original text stays in its source table. Treat stored vectors as private. Indexing an already indexed source reuses matching rows. Saving a new copy of the body or attachment clears only its vectors, so repeat step 2 after a refresh. If the source changes while encoding, retry after HTTP 409. A failed indexing request does not store partial results.

## Semantic search

Sign in, save a body or PDF, and index it using `POST /emails/{email_id}/embeddings`. For a PDF include `?part_id=...`. Only indexed passages from your own accounts and the current model are eligible.

Send `POST /emails/search` with this JSON body.

```json
{"question": "How much was the electricity bill?", "limit": 5}
```

The local model encodes the question. PostgreSQL ranks passages by cosine similarity. Each hit includes the text, subject, email ID, offsets, similarity score and, for PDFs, the part ID, filename and page number. Higher scores indicate closer matches. Scores are not probabilities. An empty index returns `[]`. The closest passages may still be unrelated to your question.

The question accepts 1 to 1,000 characters. The optional `limit` accepts 1 to 20 and defaults to 5. Add `account_id` to narrow the search to one of your accounts. This endpoint does not call Gmail or generate an answer.

To run the PostgreSQL tests in PowerShell with a migrated local database, set `$env:RUN_PGVECTOR_TESTS='1'` and run `python -m unittest tests.test_semantic_search`. Fixtures run inside a rolled-back transaction. The ranking example in Bosnian also requires the local model.
