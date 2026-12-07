
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, field_validator

from services.ai_service import get_response, get_triage_result


app = FastAPI(title="Intelligent Support Triage Agent")


app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    message: str

    @field_validator("message")
    @classmethod
    def validate_message(cls, value):
        value = value.strip()

        if not value:
            raise ValueError("Message cannot be empty.")

        return value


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


@app.post("/triage")
def triage(request: ChatRequest):
    try:
        result, assigned_team, routing_method, tools_used = (
            get_triage_result(request.message)
        )

        result_dict = result.model_dump()
        result_dict["assigned_team"] = assigned_team
        result_dict["routing_method"] = routing_method
        result_dict["tools_used"] = tools_used

        return result_dict

    except RuntimeError:
        raise HTTPException(
            status_code=502,
            detail="Unable to process the support issue."
        )
