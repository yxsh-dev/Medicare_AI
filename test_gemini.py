
from google import genai
from google.genai import types
from config import Config

client = genai.Client(
    api_key=Config.GEMINI_API_KEY,
    http_options=types.HttpOptions(timeout=60000)
)

print("Testing Gemini Flash Lite...")

try:
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents="Say hello in one sentence."
    )

    print("\nSUCCESS!")
    print(response.text)

except Exception as e:
    print("\nERROR:")
    print(e)
