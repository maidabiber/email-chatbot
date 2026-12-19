# Email Chatbot

A FastAPI backend for a planned Gmail assistant. The goal is to answer questions about emails and attachments and link each answer to its source.

**Current behavior:** The chat endpoint validates a question and echoes it back. It does not access Gmail, store messages, or call an AI model. No API keys are needed.

## Run locally

Use Python 3.13. From the project root in Windows PowerShell, create a virtual environment on the first run.

```powershell
py -3.13 -m venv .venv
```

Activate the environment, install the dependencies, and start the development server.

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```

In a new terminal, activate the environment again. Repeat the install step when requirements change. Press Ctrl+C to stop the server.

## Try the API

Open [Swagger UI](http://127.0.0.1:8000/docs). Expand **POST /chat**, select **Try it out**, enter the following JSON, and select **Execute**.

```json
{
  "question": "Who sent the invoice?"
}
```

Expected response (HTTP 200)

```json
{
  "answer": "I received your question: Who sent the invoice?"
}
```

A missing or numeric `question` returns HTTP 422. To check whether the server is running, open [GET /](http://127.0.0.1:8000/).

## Code structure

| File | Responsibility |
| --- | --- |
| `app/main.py` | Creates the FastAPI app, registers the chat router, and serves the root endpoint. |
| `app/routers/chat.py` | Handles POST requests to `/chat`. |
| `app/schemas/chat.py` | Defines the request and response models. |
| `app/services/chat_service.py` | Generates the placeholder reply. |

Keep credentials, tokens, and personal email exports out of Git.
