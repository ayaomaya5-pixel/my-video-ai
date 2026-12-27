import os
from google import genai

client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

# قرا النص اللي خرجو Whisper
with open("temp/video.srt", "r", encoding="utf-8") as f:
    transcript = f.read()

prompt = f"""
هاد النص خرجناه من فيديو بـ timestamps.
لخص ليا الأفكار الأساسية وعطيني 3 عناوين قصيرة وجذابة نقدر نزيدها فالفيديو:
{transcript}
"""

response = client.models.generate_content(
    model="gemini-2.5-flash",
    contents=prompt,
)

# حفظ النتيجة في ملف نصي
with open("output/gemini_summary.txt", "w", encoding="utf-8") as out:
    out.write(response.text)

print("Gemini سالا الخدمة بنجاح!")
