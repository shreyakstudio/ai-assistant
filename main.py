from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from services.gemini_service import get_response, get_triage_result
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

TEAM_MAPPING = {
    "Payment Issues": "Payments Support",
    "Account & Login Issues": "Account Support",
    "Technical Issues": "Technical Support",
    "Refund & Cancellation": "Refunds Support"
}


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
        result = get_triage_result(request.message)

        result_dict = result.model_dump()

        result_dict["assigned_team"] = TEAM_MAPPING[result.category]

        return result_dict

    except RuntimeError:
        raise HTTPException(
            status_code=502,
            detail="Unable to process the support issue."
        )
