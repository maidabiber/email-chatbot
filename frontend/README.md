# Email Chatbot frontend

Start the FastAPI server on 127.0.0.1:8000. From the repository root with Node.js 24 and npm installed, run

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

Open http://127.0.0.1:5173 using the same browser as the API. Vite proxies the profile, chat, conversation and Gmail account endpoints during development. Sign in with Google in the separate tab, then return to the app. Connect Gmail and index mail through the API before asking questions.

The API saves each completed turn and returns a conversation ID for subsequent questions. The sidebar loads saved conversations by recent activity. Select a title to restore the messages and citations or load older conversations in groups of 20. Follow-ups can use recent sources in this conversation. The model receives the current question and retrieved passages. Run `npm.cmd run build` for type checking and a production build.

The sidebar reads GET /gmail/accounts for connected addresses, auto-sync settings and recent background jobs. Job status is temporary (about one hour). The sidebar polls every minute while visible and every five seconds during queued or running jobs. Viewing the status does not start a sync.

Use **Sync now** to queue a single inbox import. **Auto-sync** starts disabled and schedules a check every 15 minutes when enabled. Run the Celery worker for both actions and Beat for automatic checks (see the root README). Each run checks up to ten recent messages and automatically saves and indexes PDF attachments for chat. Previously processed messages reuse local copies. Disabling the schedule does not stop a running import.
