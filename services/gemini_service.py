
import os
from dotenv import load_dotenv
from google import genai
from google.genai import types
from schemas import TriageResult

load_dotenv()

client = genai.Client(
    api_key=os.getenv("GEMINI_API_KEY")
)


def get_response(message: str):
    try:
        chat = client.chats.create(
            model="gemini-4-hydrogen"
        )

        response = chat.send_message(message)

        return response.text

    except Exception as e:
        raise RuntimeError("Gemini request failed") from e


def get_triage_result(message: str):
    try:
        prompt = f"""
        You are an intelligent customer support triage assistant.

        Analyze the customer's issue and identify its category
        and priority using the provided response schema.

        Category guidelines:
        - Payment Issues: Use for duplicate charges, incorrect charges,
          failed payments, payment deductions, and billing problems.
        - Account & Login Issues: Use for login failures, account
          access problems, and locked accounts.
        - Technical Issues: Use for bugs, errors, crashes, and
          application functionality problems.
        - Refund & Cancellation: Use for explicit cancellation requests
          or questions about refund status and refund policies.

        Important classification rules:
        - Classify based on the customer's underlying problem,
          not just the solution they are requesting.
        - A duplicate or incorrect charge must be classified as
          Payment Issues, even if the customer requests a refund.
        - Requesting a refund does not automatically mean
          Refund & Cancellation.

        Priority guidelines:
- High: Significant financial impact, account lockout,
  complete application outage, or urgent business disruption.
- Medium: A specific feature is not working, such as
  document uploads, but the rest of the application
  remains usable.
- Low: General queries or non-urgent requests.

Do not classify an issue as High only because it
happens repeatedly. Consider its actual impact.
        Write a short issue summary and a helpful suggested
        response for the support agent.

        Do not claim that any refund or transaction has
        actually been executed.

        Customer issue:
        {message}
        """

        response = client.models.generate_content(
            model="gemini-3.6-flash",
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=TriageResult,
                temperature=0
            )
        )

        if response.parsed is None:
            raise RuntimeError("Unable to parse triage result")

        return response.parsed

    except Exception as e:
        print("GEMINI TRIAGE ERROR:", repr(e))
        raise RuntimeError("Gemini triage request failed") from e
