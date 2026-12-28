import asyncio
import json
import math
import os
import re
import subprocess
import urllib.request
import edge_tts
from google import genai

os.makedirs("temp", exist_ok=True)
os.makedirs("output", exist_ok=True)

# 1. قراءة القصة
with open("input/story.txt", "r", encoding="utf-8") as f:
    story_text = f.read().strip()

if not story_text:
    raise RuntimeError("input/story.txt is empty!")

# 2. توليد الصوت (Voiceover)
VOICE = "ar-MA-JamalNeural"
AUDIO_PATH = "temp/voice.mp3"

async def generate_voice():
    communicate = edge_tts.Communicate(story_text, VOICE)
    await communicate.save(AUDIO_PATH)

print("1/5 جاري توليد الصوت...")
asyncio.run(generate_voice())

probe = subprocess.run(
    [
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", AUDIO_PATH,
    ],
    capture_output=True, text=True, check=True,
)
total_duration = float(probe.stdout.strip())
print(f"مدة الصوت: {total_duration:.2f} ثانية")

# 3. توليد ملف الشخصيات والأماكن + مشاهد متناسقة عبر Gemini
print("2/5 جاري بناء الشخصيات والأماكن وتقسيم المشاهد بـ Gemini...")
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

num_scenes = min(10, max(4, int(total_duration // 30)))
prompt = f"""
You are a vertical short-film director. Read the story and return ONLY valid JSON (no markdown, no extra text) with this exact structure:
{{
  "character_bible": "Fixed visual description of the main character (age, face, hair, outfit, art style, lighting).",
  "location_bible": "Fixed visual description of the main setting/world.",
  "scenes": [
    {{
      "prompt": "Detailed vertical 9:16 scene prompt reusing character_bible and location_bible, camera angle, action/pose, no text in image.",
      "motion": "zoom_in | zoom_out | pan_left | pan_right | pan_up"
    }}
  ]
}}

Create exactly {num_scenes} scenes.

Story:
{story_text}
"""

response = client.models.generate_content(
    model="gemini-3.5-flash-lite",
    contents=prompt,
)

raw = response.text.strip()
raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.MULTILINE).strip()

try:
    plan = json.loads(raw)
except json.JSONDecodeError:
    match = re.search(r"\{.*\}", raw, flags=re.DOTALL)
    plan = json.loads(match.group(0)) if match else {}

char_bible = plan.get("character_bible", "Cinematic protagonist, consistent outfit, dramatic lighting")
loc_bible = plan.get("location_bible", "Atmospheric vertical environment, rich depth")
scenes = plan.get("scenes", [])

if not isinstance(scenes, list) or not scenes:
    scenes = [
        {"prompt": f"{char_bible}, {loc_bible}, wide establishing shot", "motion": "zoom_in"}
        for _ in range(num_scenes)
    ]
scenes = scenes[:num_scenes]

# 4. تحضير الصور وتحريكها بحركة كاميرا (Pan/Zoom + Shake خفيف)
print(f"3/5 جاري تحضير وتحريك {len(scenes)} مشاهد...")
fade_dur = 0.6
scene_duration = max(3.0, (total_duration + fade_dur * (len(scenes) - 1)) / len(scenes))
fps = 24
motions = ["zoom_in", "pan_right", "zoom_out", "pan_left", "pan_up"]

clips = []
clip_durations = []

for i, scene in enumerate(scenes):
    if isinstance(scene, dict):
        motion = scene.get("motion", motions[i % len(motions)])
    else:
        motion = motions[i % len(motions)]

    img_path = f"temp/scene_{i}.jpg"
    clip_path = f"temp/clip_{i}.mp4"
    got_image = False

    try:
        fallback_url = f"https://picsum.photos/seed/{i+2026}/1080/1920"
        req = urllib.request.Request(fallback_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as resp, open(img_path, "wb") as out:
            out.write(resp.read())
        if os.path.exists(img_path) and os.path.getsize(img_path) > 5000:
            got_image = True
    except Exception as e:
        print(f"  - مشهد {i+1}: تعذر تحميل الصورة ({e})")

    frames = max(24, int(math.ceil(scene_duration * fps)))
    shake_x = "2*sin(on*0.35)"
    shake_y = "2*cos(on*0.28)"

    if motion == "zoom_out":
        z_expr = "if(eq(on,1),1.16,max(1.0,zoom-0.0009))"
        x_expr = f"(iw-iw/zoom)/2+{shake_x}"
        y_expr = f"(ih-ih/zoom)/2+{shake_y}"
    elif motion == "pan_left":
        z_expr = "1.14"
        x_expr = f"(iw-iw/zoom)*(1-(on/{frames}))+{shake_x}"
        y_expr = f"(ih-ih/zoom)/2+{shake_y}"
    elif motion == "pan_right":
        z_expr = "1.14"
        x_expr = f"(iw-iw/zoom)*(on/{frames})+{shake_x}"
        y_expr = f"(ih-ih/zoom)/2+{shake_y}"
    elif motion == "pan_up":
        z_expr = "1.14"
        x_expr = f"(iw-iw/zoom)/2+{shake_x}"
        y_expr = f"(ih-ih/zoom)*(1-(on/{frames}))+{shake_y}"
    else:  # zoom_in
        z_expr = "min(1.18,1.02+0.0010*on)"
        x_expr = f"(iw-iw/zoom)/2+{shake_x}"
        y_expr = f"(ih-ih/zoom)/2+{shake_y}"

    zoom_filter = (
        f"scale=2160:3840:force_original_aspect_ratio=increase,crop=2160:3840,"
        f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={frames}:s=1080x1920:fps={fps},"
        f"eq=contrast=1.06:saturation=1.12,format=yuv420p"
    )

    if got_image:
        res = subprocess.run(
            [
                "ffmpeg", "-y", "-loop", "1", "-i", img_path,
                "-vf", zoom_filter,
                "-t", f"{scene_duration:.2f}",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                clip_path,
            ],
            capture_output=True, text=True,
        )
    else:
        res = subprocess.run(
            [
                "ffmpeg", "-y", "-f", "lavfi",
                "-i", f"color=c=#141829:s=1080x1920:r={fps}:d={scene_duration:.2f}",
                "-vf", "eq=contrast=1.06:saturation=1.1,format=yuv420p",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                clip_path,
            ],
            capture_output=True, text=True,
        )

    if res.returncode == 0 and os.path.exists(clip_path) and os.path.getsize(clip_path) > 1000:
        clips.append(clip_path)
        clip_durations.append(scene_duration)
        print(f"  - مشهد {i+1} ({motion}): جاهز")
    else:
        print(f"  - خطأ فـ مشهد {i+1}: {res.stderr[-200:]}")

if not clips:
    raise RuntimeError("No valid video clips were generated!")

# 5. دمج المشاهد بانتقالات xfade + الصوت
print("4/5 جاري دمج المشاهد بانتقالات ناعمة مع الصوت...")
merged_path = "temp/merged.mp4"

if len(clips) == 1:
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", clips[0], "-i", AUDIO_PATH,
            "-c:v", "libx264", "-profile:v", "high", "-level", "4.1",
            "-pix_fmt", "yuv420p", "-preset", "fast", "-crf", "20",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            "-shortest", merged_path,
        ],
        check=True,
    )
else:
    transitions = ["fade", "smoothleft", "smoothright", "fadeblack", "distance"]
    cmd = ["ffmpeg", "-y"]
    for c in clips:
        cmd.extend(["-i", c])
    cmd.extend(["-i", AUDIO_PATH])

    filter_parts = []
    last_label = "[0:v]"
    accumulated = clip_durations[0]

    for idx in range(1, len(clips)):
        out_label = f"[v{idx}]"
        offset = max(0.0, accumulated - fade_dur)
        t_name = transitions[(idx - 1) % len(transitions)]
        filter_parts.append(
            f"{last_label}[{idx}:v]xfade=transition={t_name}:duration={fade_dur}:offset={offset:.2f}{out_label}"
        )
        last_label = out_label
        accumulated = offset + clip_durations[idx]

    filter_parts.append(f"{last_label}format=yuv420p[vout]")

    cmd.extend([
        "-filter_complex", ";".join(filter_parts),
        "-map", "[vout]",
        "-map", f"{len(clips)}:a",
        "-c:v", "libx264", "-profile:v", "high", "-level", "4.1",
        "-preset", "fast", "-crf", "20",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
        "-shortest",
        merged_path,
    ])
    subprocess.run(cmd, check=True)

# 6. توليد الترجمة بـ Whisper ودمجها بتوافق عالٍ مع ويندوز
print("5/5 جاري إضافة الترجمة (Subtitles)...")
output_path = "output/final_story.mp4"
srt_path = "temp/voice.srt"

whisper_res = subprocess.run(
    [
        "whisper", AUDIO_PATH, "--model", "base", "--output_format", "srt",
        "--output_dir", "temp",
    ],
    capture_output=True, text=True,
)

sub_ok = False
if whisper_res.returncode == 0 and os.path.exists(srt_path) and os.path.getsize(srt_path) > 0:
    escaped_srt = os.path.abspath(srt_path).replace("\\", "/").replace(":", "\\:")
    sub_res = subprocess.run(
        [
            "ffmpeg", "-y", "-i", merged_path,
            "-vf", (
                f"subtitles='{escaped_srt}':force_style="
                "'FontSize=18,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
                "BorderStyle=1,Outline=2,Alignment=2,MarginV=80',format=yuv420p"
            ),
            "-c:v", "libx264", "-profile:v", "high", "-level", "4.1",
            "-preset", "fast", "-crf", "20",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            output_path,
        ],
        capture_output=True, text=True,
    )
    if sub_res.returncode == 0 and os.path.exists(output_path) and os.path.getsize(output_path) > 10000:
        sub_ok = True
    else:
        print("تنبيه: تعذر حرق الترجمة، سيتم حفظ الفيديو بدونها:", sub_res.stderr[-200:])

if not sub_ok:
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", merged_path,
            "-vf", "format=yuv420p",
            "-c:v", "libx264", "-profile:v", "high", "-level", "4.1",
            "-preset", "fast", "-crf", "20",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            output_path,
        ],
        check=True,
    )

print("تم! الفيديو جاهز فـ:", output_path)
