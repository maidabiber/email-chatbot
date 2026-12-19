from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI()


class ChatRequest(BaseModel):
    question: str


@app.get("/")
def home():
    return {"message": "Email chatbot is running!"}


@app.post("/chat")
def chat(request: ChatRequest):
    return {"answer": f"I received your question: {request.question}"}
