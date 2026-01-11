"""
AutoCut Backend - MVP Version
Simple video processing with subtitles
"""
import os
import uuid
import shutil
import subprocess
import json
from pathlib import Path
from fastapi import FastAPI, UploadFile, File, Form, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel
from typing import Optional
import asyncio

app = FastAPI(title="AutoCut API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Directories
UPLOAD_DIR = Path("/tmp/autocut/uploads")
OUTPUT_DIR = Path("/tmp/autocut/outputs")
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# Job storage
jobs = {}

class JobStatus(BaseModel):
    job_id: str
    status: str
    progress: int
    message: str
    output_url: Optional[str] = None
    error: Optional[str] = None

# Style configurations
STYLES = {
    "tiktok": {
        "font": "Impact",
        "fontsize": 58,
        "color": "&H00FFFFFF",
        "outline_color": "&H00000000",
        "outline": 5,
        "position": 5,  # Center
        "animation": "pop",
        "margin_v": 100
    },
    "youtube": {
        "font": "Arial",
        "fontsize": 42,
        "color": "&H00FFFFFF",
        "outline_color": "&H00000000",
        "outline": 3,
        "position": 2,  # Bottom
        "animation": "fade",
        "margin_v": 60
    },
    "mrbeast": {
        "font": "Impact",
        "fontsize": 68,
        "color": "&H0000FFFF",  # Yellow
        "outline_color": "&H00000000",
        "outline": 6,
        "position": 5,  # Center
        "animation": "pop",
        "margin_v": 80
    },
    "minimal": {
        "font": "Arial",
        "fontsize": 36,
        "color": "&H00FFFFFF",
        "outline_color": "&H00333333",
        "outline": 2,
        "position": 2,  # Bottom
        "animation": "fade",
        "margin_v": 50
    }
}

@app.get("/")
async def root():
    return {"message": "AutoCut API v1.0", "status": "running"}

@app.get("/health")
async def health():
    return {"status": "healthy"}

@app.get("/styles")
async def get_styles():
    return list(STYLES.keys())

@app.post("/upload")
async def upload_video(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    style: str = Form("tiktok"),
    subtitles_text: str = Form("")
):
    """Upload video and start processing"""
    
    if not file.filename:
        raise HTTPException(400, "No file provided")
    
    ext = Path(file.filename).suffix.lower()
    if ext not in {".mp4", ".mov", ".avi", ".mkv", ".webm"}:
        raise HTTPException(400, "Format not supported")
    
    if style not in STYLES:
        style = "tiktok"
    
    job_id = str(uuid.uuid4())[:8]
    input_path = UPLOAD_DIR / f"{job_id}{ext}"
    output_path = OUTPUT_DIR / f"{job_id}_processed.mp4"
    
    # Save uploaded file
    with open(input_path, "wb") as f:
        shutil.copyfileobj(file.file, f)
    
    jobs[job_id] = JobStatus(
        job_id=job_id,
        status="pending",
        progress=0,
        message="Starting..."
    )
    
    background_tasks.add_task(
        process_video,
        job_id,
        str(input_path),
        str(output_path),
        style,
        subtitles_text
    )
    
    return {"job_id": job_id}

async def process_video(job_id: str, input_path: str, output_path: str, style: str, subtitles_text: str):
    """Process video with subtitles"""
    try:
        jobs[job_id].status = "processing"
        jobs[job_id].progress = 10
        jobs[job_id].message = "Analyzing video..."
        
        # Get video info
        video_info = get_video_info(input_path)
        
        jobs[job_id].progress = 30
        jobs[job_id].message = "Generating subtitles..."
        
        # Generate subtitle file
        work_dir = Path("/tmp/autocut/processing") / job_id
        work_dir.mkdir(parents=True, exist_ok=True)
        
        subtitle_path = work_dir / "subs.ass"
        
        # If user provided subtitles text, use it; otherwise generate demo
        if subtitles_text.strip():
            generate_subtitles_from_text(subtitles_text, str(subtitle_path), video_info, style)
        else:
            generate_demo_subtitles(str(subtitle_path), video_info, style)
        
        jobs[job_id].progress = 60
        jobs[job_id].message = "Rendering video..."
        
        # Render with FFmpeg
        await asyncio.to_thread(
            render_video,
            input_path,
            output_path,
            str(subtitle_path),
            style
        )
        
        jobs[job_id].status = "completed"
        jobs[job_id].progress = 100
        jobs[job_id].message = "Done!"
        jobs[job_id].output_url = f"/download/{job_id}"
        
        # Cleanup
        shutil.rmtree(work_dir, ignore_errors=True)
        os.remove(input_path)
        
    except Exception as e:
        jobs[job_id].status = "failed"
        jobs[job_id].error = str(e)
        jobs[job_id].message = f"Error: {str(e)}"
        print(f"Error: {e}")

def get_video_info(path: str) -> dict:
    """Get video metadata"""
    cmd = ["ffprobe", "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", path]
    result = subprocess.run(cmd, capture_output=True, text=True)
    data = json.loads(result.stdout)
    
    video_stream = next((s for s in data["streams"] if s["codec_type"] == "video"), None)
    
    return {
        "width": int(video_stream["width"]) if video_stream else 1080,
        "height": int(video_stream["height"]) if video_stream else 1920,
        "duration": float(data["format"]["duration"])
    }

def generate_subtitles_from_text(text: str, output_path: str, video_info: dict, style_name: str):
    """Generate ASS subtitles from user-provided text"""
    style = STYLES[style_name]
    lines = [l.strip() for l in text.strip().split('\n') if l.strip()]
    
    if not lines:
        lines = ["AutoCut"]
    
    duration = video_info["duration"]
    time_per_line = duration / len(lines)
    
    ass_content = generate_ass_header(video_info, style)
    
    for i, line in enumerate(lines):
        start = i * time_per_line
        end = (i + 1) * time_per_line
        ass_content += format_dialogue(start, end, line, style)
    
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(ass_content)

def generate_demo_subtitles(output_path: str, video_info: dict, style_name: str):
    """Generate demo subtitles"""
    style = STYLES[style_name]
    duration = video_info["duration"]
    
    demo_texts = [
        "AutoCut Demo",
        "Sous-titres automatiques",
        "Style: " + style_name.upper(),
        "Upload ta vidéo",
        "Choisis ton style",
        "C'est automatique!"
    ]
    
    ass_content = generate_ass_header(video_info, style)
    
    time_per_sub = min(4.0, duration / len(demo_texts))
    
    for i, text in enumerate(demo_texts):
        start = i * time_per_sub
        end = start + time_per_sub - 0.2
        if end > duration:
            break
        ass_content += format_dialogue(start, end, text, style)
    
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(ass_content)

def generate_ass_header(video_info: dict, style: dict) -> str:
    """Generate ASS file header"""
    return f"""[Script Info]
Title: AutoCut Subtitles
ScriptType: v4.00+
PlayResX: {video_info['width']}
PlayResY: {video_info['height']}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{style['font']},{style['fontsize']},{style['color']},&H000000FF,{style['outline_color']},&H80000000,1,0,0,0,100,100,2,0,1,{style['outline']},0,{style['position']},20,20,{style['margin_v']},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

def format_dialogue(start: float, end: float, text: str, style: dict) -> str:
    """Format a dialogue line with animation"""
    start_str = format_time(start)
    end_str = format_time(end)
    
    if style['animation'] == 'pop':
        anim = "{\\fscx0\\fscy0\\t(0,100,\\fscx105\\fscy105)\\t(100,200,\\fscx100\\fscy100)}"
    elif style['animation'] == 'fade':
        anim = "{\\fad(200,200)}"
    else:
        anim = ""
    
    return f"Dialogue: 0,{start_str},{end_str},Default,,0,0,0,,{anim}{text}\n"

def format_time(seconds: float) -> str:
    """Format seconds to ASS time format"""
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds % 60
    return f"{h}:{m:02d}:{s:05.2f}"

def render_video(input_path: str, output_path: str, subtitle_path: str, style_name: str):
    """Render video with subtitles using FFmpeg"""
    
    # Escape subtitle path for FFmpeg
    sub_path_escaped = subtitle_path.replace("\\", "/").replace(":", "\\:")
    
    cmd = [
        "ffmpeg", "-y",
        "-i", input_path,
        "-vf", f"ass={sub_path_escaped}",
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "23",
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        output_path
    ]
    
    result = subprocess.run(cmd, capture_output=True, text=True)
    
    if result.returncode != 0:
        print(f"FFmpeg error: {result.stderr}")
        # Fallback: simple copy
        cmd_fallback = [
            "ffmpeg", "-y", "-i", input_path,
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
            "-c:a", "aac", "-b:a", "128k",
            output_path
        ]
        subprocess.run(cmd_fallback, capture_output=True)

@app.get("/status/{job_id}")
async def get_status(job_id: str):
    if job_id not in jobs:
        raise HTTPException(404, "Job not found")
    return jobs[job_id]

@app.get("/download/{job_id}")
async def download(job_id: str):
    if job_id not in jobs:
        raise HTTPException(404, "Job not found")
    
    if jobs[job_id].status != "completed":
        raise HTTPException(400, "Not ready")
    
    output_path = OUTPUT_DIR / f"{job_id}_processed.mp4"
    
    if not output_path.exists():
        raise HTTPException(404, "File not found")
    
    return FileResponse(
        path=str(output_path),
        filename=f"autocut_{job_id}.mp4",
        media_type="video/mp4"
    )

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)
