from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from services.gemini_service import get_response
app = FastAPI()
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class ChatRequest(BaseModel):
    message: str


@app.get("/")
def home():
    return {"message": "AI Assistant is running!"}


@app.post("/chat")
def chat(request: ChatRequest):
    try:
        response = get_response(request.message)
        return {"response": response}

    except RuntimeError:
        raise HTTPException(
            status_code=502,
            detail="Unable to get a response from the AI service."
        )