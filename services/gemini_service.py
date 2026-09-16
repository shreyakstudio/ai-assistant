import os
from dotenv import load_dotenv
from google import genai

load_dotenv()


client = genai.Client(
    api_key=os.getenv("GEMINI_API_KEY")
)


def get_response(message: str):
    try:
        chat = client.chats.create(
            model="gemini-3.6-flash"
        )

        response = chat.send_message(message)

        return response.text

    except Exception as e:
         raise RuntimeError("Gemini request failed") from e