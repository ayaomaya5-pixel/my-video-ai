import asyncio
import json
import os
import subprocess
import urllib.parse
import urllib.request
from google import genai
import edge_tts

os.makedirs("temp", exist_ok=True)
os.makedirs("output", exist_ok=True)

# 1. قراءة القصة
with open("input/story.txt", "r", encoding="utf-8") as f:
    story_text = f.read().strip()

# 2. تحويل القصة لصوت واقعي
VOICE = "ar-MA-JamalNeural"
AUDIO_PATH = "temp/voice.mp3"

async def generate_voice():
    communicate = edge_tts.Communicate(story_text, VOICE)
    await communicate.save(AUDIO_PATH)

print("1/5 جاري توليد الصوت...")
asyncio.run(generate_voice())

probe = subprocess.run(
    ["ffprobe", "-v", "error", "-show_entries", "format=duration",
     "-of", "default=noprint_wrappers=1:nokey=1", AUDIO_PATH],
    capture_output=True, text=True, check=True
)
total_duration = float(probe.stdout.strip())
print(f"مدة الصوت: {total_duration:.2f} ثانية")

# 3. تقسيم القصة لمشاهد بـ Gemini
print("2/5 جاري تقسيم القصة لمشاهد بـ Gemini...")
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

num_scenes = min(10, max(3, int(total_duration // 30)))
prompt = f"""
Divide the following story into {num_scenes} visual scenes suitable for a vertical short video.
Return ONLY a valid JSON array of {num_scenes} strings.
Each string must be a detailed English image generation prompt (cinematic, high quality, vivid lighting, vertical composition, no text in image).

Story:
{story_text}
"""

response = client.models.generate_content(
    model="gemini-3.5-flash-lite",
    contents=prompt,
)

raw = response.text.strip()
if raw.startswith("```"):
    raw = raw.split("```")[1]
    if raw.startswith("json"):
        raw = raw[4:]
prompts = json.loads(raw.strip())

scene_duration = total_duration / len(prompts)

# 4. تحميل الصور وتحويلها لمقاطع فيديو
print(f"3/5 جاري توليد {len(prompts)} مشاهد...")
clips = []
for i, p in enumerate(prompts):
    img_path = f"temp/scene_{i}.jpg"
    clip_path = f"temp/clip_{i}.mp4"
    got_image = False

    # محاولة 1: تحميل صورة من Picsum
    try:
        fallback_url = f"https://picsum.photos/seed/{i+100}/1080/1920"
        req = urllib.request.Request(fallback_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as resp, open(img_path, "wb") as out:
            out.write(resp.read())
        if os.path.exists(img_path) and os.path.getsize(img_path) > 5000:
            got_image = True
            print(f"  - مشهد {i+1}: تم تحميل الصورة بنجاح")
    except Exception as e:
        print(f"  - مشهد {i+1}: تعذر تحميل الصورة ({e})")

    # إنشاء المقطع الفيديو
    if got_image:
        res = subprocess.run([
            "ffmpeg", "-y", "-loop", "1", "-i", img_path,
            "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920",
            "-t", f"{scene_duration:.2f}",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-r", "24",
            clip_path
        ], capture_output=True, text=True)
    else:
        # حل احتياطي: خلفية ملونة داكنة
        res = subprocess.run([
            "ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c=#1a1a2e:s=1080x1920:d={scene_duration:.2f}",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-r", "24",
            clip_path
        ], capture_output=True, text=True)

    if res.returncode == 0 and os.path.exists(clip_path) and os.path.getsize(clip_path) > 1000:
        clips.append(clip_path)
    else:
        print(f"  - خطأ فـ ffmpeg للمشهد {i+1}: {res.stderr[-200:]}")

if not clips:
    raise RuntimeError("No valid video clips were generated!")

with open("temp/concat.txt", "w", encoding="utf-8") as f:
    for c in clips:
        f.write(f"file '{os.path.abspath(c)}'\n")

print("4/5 جاري دمج المشاهد مع الصوت...")
subprocess.run([
    "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "temp/concat.txt",
    "-i", AUDIO_PATH,
    "-c:v", "copy", "-c:a", "aac", "-shortest",
    "temp/merged.mp4"
], check=True)

# 5. توليد الترجمة بـ Whisper ودمجها
print("5/5 جاري إضافة الترجمة (Subtitles)...")
subprocess.run([
    "whisper", AUDIO_PATH, "--model", "base", "--output_format", "srt",
    "--output_dir", "temp"
], check=True)

srt_path = "temp/voice.srt"
output_path = "output/final_story.mp4"

subprocess.run([
    "ffmpeg", "-y", "-i", "temp/merged.mp4",
    "-vf", f"subtitles={srt_path}:force_style='FontSize=18,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,BorderStyle=1,Outline=2,Alignment=2,MarginV=80'",
    "-c:v", "libx264", "-preset", "fast", "-c:a", "copy",
    output_path
], check=True)

print("تم! الفيديو جاهز فـ:", output_path)
