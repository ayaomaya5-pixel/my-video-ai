import os
from google import genai

client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

# 1. قرا النص اللي خرجو Whisper
with open("temp/video.srt", "r", encoding="utf-8") as f:
    transcript = f.read()

# 2. Gemini كيكتب عنوان جذاب + كود HTML/CSS (HyperFrames Overlay)
prompt = f"""
أنت مصمم فيديوهات محترف. ها هو النص (SRT) ديال واحد الفيديو:
{transcript}

المطلوب:
صايب ليا غير كود HTML كامل (مع CSS وسط <style>) لبطاقة عنوان عصرية (Title Banner Overlay) اللي غاتلصق فوق الفيديو لتحت ولا الفوق.
الشروط:
- خلفية شفافة تماماً: background: transparent;
- الأبعاد: 1080px عرض و 300px طول.
- تصميم عصري (Glassmorphism أو Neon) بخط كبير وواضح بالعربية أو لغة الفيديو.
- عطيني غير الكود بين ```html و ``` بلا حتى شي هضرة أخرى.
"""

response = client.models.generate_content(
    model="gemini-2.5-flash",
    contents=prompt,
)

html_code = response.text
# تنظيف الكود إلى كان فيه ```html
if "```html" in html_code:
    html_code = html_code.split("```html")[1].split("```")[0].strip()
elif "```" in html_code:
    html_code = html_code.split("```")[1].split("```")[0].strip()

with open("temp/overlay.html", "w", encoding="utf-8") as f:
    f.write(html_code)

print("Gemini صايب كود HTML/CSS ديال الـ Overlay بنجاح!")
