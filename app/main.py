from fastapi import FastAPI

from app.routers import chat, gmail, google_auth, users

app = FastAPI()

app.include_router(chat.router)
app.include_router(google_auth.router)
app.include_router(gmail.router)
app.include_router(users.router)


@app.get("/")
def home():
    return {"message": "Email chatbot is running!"}
