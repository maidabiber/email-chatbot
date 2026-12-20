from fastapi import FastAPI

from app.routers import chat, users

app = FastAPI()

app.include_router(chat.router)
app.include_router(users.router)


@app.get("/")
def home():
    return {"message": "Email chatbot is running!"}
