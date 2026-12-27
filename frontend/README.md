# Email Chatbot frontend

Start the FastAPI server on 127.0.0.1:8000. From the repository root with Node.js 24 and npm installed, run

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

Open http://127.0.0.1:5173 using the same browser as the API. Vite proxies the profile and chat endpoints during development. Sign in with Google in the separate tab, then return to the app. Connect Gmail and index mail through the API before asking questions.

The workshop conversation is a static example. Sending a question from it starts a separate conversation. The API receives only the current question. Conversations stay in memory and disappear on refresh. Run `npm.cmd run build` for type checking and a production build.
