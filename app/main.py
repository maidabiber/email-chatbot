from fastapi import FastAPI

from app.routers import chat

app = FastAPI()

app.include_router(chat.router)


@app.get("/")
def home():
    return {"message": "Email chatbot is running!"}
