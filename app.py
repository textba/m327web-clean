import json
import os
import re
import subprocess
import tempfile
import textwrap
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from flask import Flask, jsonify, render_template, request, send_from_directory
from PIL import Image, ImageDraw, ImageFont
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.utils import secure_filename

app = Flask(__name__)

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_FOLDER = BASE_DIR / 'uploads'
GENERATED_FOLDER = BASE_DIR / 'generated'
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'txt', 'md', 'json'}
TEXT_EXTENSIONS = {'txt', 'md', 'json'}
SCREENSHOT_WIDTH = 1440
SCREENSHOT_HEIGHT = 1800
CHAT_CARD_BG = '#0f172a'
CHAT_PANEL_BG = '#111827'
CHAT_ACCENT = '#10a37f'
CHAT_PROMPT_BG = '#1e293b'
CHAT_ANSWER_BG = '#0b1220'
CHAT_MODELS = {
    'gpt-4.1-mini': 'GPT-4.1 mini',
    'gpt-4.1': 'GPT-4.1',
    'gpt-5-mini': 'GPT-5 mini',
}
DEFAULT_CHAT_MODEL = 'gpt-4.1-mini'
app.config['UPLOAD_FOLDER'] = str(UPLOAD_FOLDER)
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16 MB

UPLOAD_FOLDER.mkdir(exist_ok=True)
GENERATED_FOLDER.mkdir(exist_ok=True)

WORDS_PER_MINUTE = 155
BACKGROUND = '#111827'
TEXT_COLOR = '#dbeafe'
MUTED_TEXT = '#94a3b8'
HIGHLIGHT_BG = '#2563eb'
CARD_BG = '#1f2937'
CARD_BORDER = '#334155'
FONT_PATH = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
SENTENCE_REGEX = re.compile(r'[^.!?\n]+[.!?]?|\n+')
VIDEO_PRESETS = {
    'landscape-240p': {'label': 'Landscape 240p', 'width': 426, 'height': 240},
    'landscape-360p': {'label': 'Landscape 360p', 'width': 640, 'height': 360},
    'landscape-480p': {'label': 'Landscape 480p', 'width': 854, 'height': 480},
    'landscape-720p': {'label': 'Landscape 720p', 'width': 1280, 'height': 720},
    'landscape-1080p': {'label': 'Landscape 1080p', 'width': 1920, 'height': 1080},
    'landscape-4k': {'label': 'Landscape 4K', 'width': 3840, 'height': 2160},
    'portrait-240p': {'label': 'Portrait 240p', 'width': 240, 'height': 426},
    'portrait-360p': {'label': 'Portrait 360p', 'width': 360, 'height': 640},
    'portrait-480p': {'label': 'Portrait 480p', 'width': 480, 'height': 854},
    'portrait-720p': {'label': 'Portrait 720p', 'width': 720, 'height': 1280},
    'portrait-1080p': {'label': 'Portrait 1080p', 'width': 1080, 'height': 1920},
    'portrait-4k': {'label': 'Portrait 4K', 'width': 2160, 'height': 3840},
}
DEFAULT_VIDEO_PRESET = 'landscape-720p'


def allowed_file(filename: str) -> bool:
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def is_text_file(filename: str) -> bool:
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in TEXT_EXTENSIONS


def safe_existing_upload(filename: str) -> Path | None:
    safe_name = secure_filename(filename)
    if not safe_name or safe_name != filename:
        return None

    path = UPLOAD_FOLDER / safe_name
    if not path.is_file():
        return None
    return path


def read_text_file(path: Path) -> str:
    return path.read_text(encoding='utf-8', errors='replace').strip()


def generated_names(source_name: str) -> tuple[str, str]:
    stem = Path(source_name).stem
    safe_stem = secure_filename(stem) or 'file'
    return f'{safe_stem}.wav', f'{safe_stem}.mp4'


def preset_video_name(source_name: str, preset_key: str) -> str:
    stem = Path(source_name).stem
    safe_stem = secure_filename(stem) or 'file'
    return f'{safe_stem}-{preset_key}.mp4'


def openai_artifact_base(question: str) -> str:
    safe_stem = secure_filename(question[:50]) or 'chatgpt-answer'
    unique = datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + uuid4().hex[:8]
    return f'{safe_stem}-{unique}'


def openai_artifact_names(question: str) -> tuple[str, str, str]:
    base = openai_artifact_base(question)
    return f'{base}.png', f'{base}.txt', f'{base}.mp4'


def synthesize_speech(text: str, audio_path: Path) -> None:
    subprocess.run(
        [
            'espeak-ng',
            '-s', '165',
            '-w', str(audio_path),
            text,
        ],
        check=True,
        capture_output=True,
        text=True,
    )


def split_sentences(text: str) -> list[str]:
    parts = []
    for token in SENTENCE_REGEX.findall(text):
        cleaned = token.strip()
        if cleaned:
            parts.append(cleaned)
    return parts or ['Empty file']


def chunk_sentences(sentences: list[str], size: int = 3) -> list[list[str]]:
    return [sentences[i:i + size] for i in range(0, len(sentences), size)]


def estimate_chunk_duration(chunk: list[str]) -> float:
    words = sum(len(sentence.split()) for sentence in chunk)
    seconds = max(2.5, words / WORDS_PER_MINUTE * 60)
    return seconds


def load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.truetype(FONT_PATH, size=size)
    except OSError:
        return ImageFont.load_default()


def wrap_sentence(draw: ImageDraw.ImageDraw, sentence: str, font, max_width: int) -> list[str]:
    words = sentence.split()
    if not words:
        return ['']

    lines = []
    current = words[0]
    for word in words[1:]:
        trial = f'{current} {word}'
        width = draw.textbbox((0, 0), trial, font=font)[2]
        if width <= max_width:
            current = trial
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def wrap_text_block(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    wrapped_lines = []
    for paragraph in text.splitlines() or ['']:
        if not paragraph.strip():
            wrapped_lines.append('')
            continue
        wrapped = textwrap.wrap(
            paragraph,
            width=120,
            break_long_words=False,
            break_on_hyphens=False,
        ) or ['']
        for candidate in wrapped:
            parts = wrap_sentence(draw, candidate, font, max_width)
            wrapped_lines.extend(parts)
    return wrapped_lines or ['']


def render_chunk_frame(chunk: list[str], active_index: int, title: str, output_path: Path, width: int, height: int) -> None:
    image = Image.new('RGB', (width, height), BACKGROUND)
    draw = ImageDraw.Draw(image)

    shortest_side = min(width, height)
    title_font = load_font(max(20, int(shortest_side * 0.047)))
    body_font = load_font(max(20, int(shortest_side * 0.055)))
    small_font = load_font(max(14, int(shortest_side * 0.032)))

    outer_pad = max(18, int(shortest_side * 0.05))
    margin_x = max(28, int(width * 0.056))
    top = max(24, int(height * 0.075))
    radius = max(16, int(shortest_side * 0.04))

    draw.rounded_rectangle(
        (outer_pad, outer_pad, width - outer_pad, height - outer_pad),
        radius=radius,
        fill=CARD_BG,
        outline=CARD_BORDER,
        width=max(2, shortest_side // 240),
    )

    draw.text((margin_x, top), title, font=title_font, fill='white')
    top += max(34, int(height * 0.06))
    draw.text((margin_x, top), 'Current sentence group', font=small_font, fill=MUTED_TEXT)
    top += max(26, int(height * 0.05))

    max_width = width - (margin_x * 2) - max(16, int(width * 0.03))
    line_gap = max(8, int(shortest_side * 0.015))
    sentence_gap = max(14, int(shortest_side * 0.03))

    for idx, sentence in enumerate(chunk):
        wrapped = wrap_sentence(draw, sentence, body_font, max_width - max(20, int(width * 0.04)))
        line_boxes = [draw.textbbox((0, 0), line, font=body_font) for line in wrapped]
        line_heights = [box[3] - box[1] for box in line_boxes]
        sentence_height = sum(line_heights) + line_gap * (len(wrapped) - 1)

        is_active = idx == active_index
        if is_active:
            draw.rounded_rectangle(
                (
                    margin_x - max(12, int(width * 0.018)),
                    top - max(10, int(height * 0.012)),
                    width - margin_x + max(8, int(width * 0.01)),
                    top + sentence_height + max(12, int(height * 0.015)),
                ),
                radius=max(16, int(shortest_side * 0.035)),
                fill=HIGHLIGHT_BG,
            )

        current_y = top
        for line, line_height in zip(wrapped, line_heights):
            draw.text(
                (margin_x, current_y),
                line,
                font=body_font,
                fill='white' if is_active else TEXT_COLOR,
            )
            current_y += line_height + line_gap

        top += sentence_height + sentence_gap

    footer = 'Narration by espeak-ng · Highlight follows the current sentence'
    draw.text((margin_x, height - max(40, int(height * 0.08))), footer, font=small_font, fill=MUTED_TEXT)

    image.save(output_path)


def render_chatgpt_screenshot(question: str, answer: str, output_path: Path, model_label: str) -> None:
    image = Image.new('RGB', (SCREENSHOT_WIDTH, SCREENSHOT_HEIGHT), CHAT_PANEL_BG)
    draw = ImageDraw.Draw(image)

    title_font = load_font(46)
    label_font = load_font(24)
    body_font = load_font(28)
    meta_font = load_font(22)

    outer = 42
    draw.rounded_rectangle(
        (outer, outer, SCREENSHOT_WIDTH - outer, SCREENSHOT_HEIGHT - outer),
        radius=28,
        fill=CHAT_CARD_BG,
        outline='#1f2937',
        width=2,
    )

    top = 78
    left = 82
    content_width = SCREENSHOT_WIDTH - (left * 2)

    draw.text((left, top), 'ChatGPT Answer Screenshot', font=title_font, fill='white')
    top += 68
    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    draw.text((left, top), f'Generated by m327web · {timestamp} · {model_label}', font=meta_font, fill=MUTED_TEXT)
    top += 56

    prompt_lines = wrap_text_block(draw, question, body_font, content_width - 64)
    prompt_heights = [draw.textbbox((0, 0), line or ' ', font=body_font)[3] for line in prompt_lines]
    prompt_box_height = max(140, 72 + sum(prompt_heights) + 10 * max(0, len(prompt_lines) - 1))

    draw.rounded_rectangle((left, top, SCREENSHOT_WIDTH - left, top + prompt_box_height), radius=24, fill=CHAT_PROMPT_BG)
    draw.text((left + 28, top + 20), 'You asked', font=label_font, fill='#bfdbfe')
    y = top + 58
    for line, height in zip(prompt_lines, prompt_heights):
        draw.text((left + 28, y), line, font=body_font, fill='white')
        y += height + 10

    top += prompt_box_height + 28

    answer_lines = wrap_text_block(draw, answer, body_font, content_width - 64)
    line_heights = [draw.textbbox((0, 0), line or ' ', font=body_font)[3] for line in answer_lines]
    answer_box_height = max(240, 72 + sum(line_heights) + 10 * max(0, len(answer_lines) - 1))
    answer_box_bottom = min(SCREENSHOT_HEIGHT - 84, top + answer_box_height)

    draw.rounded_rectangle((left, top, SCREENSHOT_WIDTH - left, answer_box_bottom), radius=24, fill=CHAT_ANSWER_BG, outline=CHAT_ACCENT, width=2)
    draw.text((left + 28, top + 20), 'ChatGPT replied', font=label_font, fill='#a7f3d0')

    y = top + 58
    max_text_bottom = answer_box_bottom - 28
    for line, height in zip(answer_lines, line_heights):
        if y + height > max_text_bottom:
            draw.text((left + 28, max_text_bottom - height), '…', font=body_font, fill=MUTED_TEXT)
            break
        draw.text((left + 28, y), line, font=body_font, fill='#e5e7eb')
        y += height + 10

    image.save(output_path)


def ask_chatgpt(question: str, model: str) -> str:
    api_key = os.environ.get('OPENAI_API_KEY')
    if not api_key:
        raise RuntimeError('OPENAI_API_KEY is not set on the server.')

    payload = {
        'model': model,
        'input': question,
    }
    req = urllib.request.Request(
        'https://api.openai.com/v1/responses',
        data=json.dumps(payload).encode('utf-8'),
        headers={
            'Authorization': f'Bearer {api_key}',
            'Content-Type': 'application/json',
        },
        method='POST',
    )

    try:
        with urllib.request.urlopen(req, timeout=120) as response:
            data = json.loads(response.read().decode('utf-8'))
    except urllib.error.HTTPError as error:
        detail = error.read().decode('utf-8', errors='replace')
        raise RuntimeError(f'OpenAI API error: {detail}') from error
    except urllib.error.URLError as error:
        raise RuntimeError(f'Could not reach OpenAI API: {error.reason}') from error

    output_text = data.get('output_text')
    if output_text:
        return output_text.strip()

    output = data.get('output', [])
    texts = []
    for item in output:
        for content in item.get('content', []):
            if content.get('type') == 'output_text' and content.get('text'):
                texts.append(content['text'])
    if texts:
        return '\n\n'.join(texts).strip()

    raise RuntimeError('OpenAI API returned no text output.')


def make_video_from_text(source_name: str, text: str, audio_path: Path, video_path: Path, width: int, height: int) -> None:
    probe = subprocess.run(
        ['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'default=noprint_wrappers=1:nokey=1', str(audio_path)],
        check=True,
        capture_output=True,
        text=True,
    )
    audio_duration = max(3.0, float(probe.stdout.strip() or '3'))

    sentences = split_sentences(text)
    chunks = chunk_sentences(sentences, size=3)
    per_chunk_estimates = [estimate_chunk_duration(chunk) for chunk in chunks]
    total_estimate = sum(per_chunk_estimates) or 1.0
    scale = audio_duration / total_estimate
    durations = [max(2.0, estimate * scale) for estimate in per_chunk_estimates]

    if durations:
        durations[-1] += max(0.0, audio_duration - sum(durations))

    title = f'{source_name} · {width}x{height}'

    with tempfile.TemporaryDirectory(prefix='m327web-frames-') as tmpdir:
        frames_dir = Path(tmpdir)
        concat_lines = []
        frame_index = 0
        for chunk, chunk_duration in zip(chunks, durations):
            sentence_duration = chunk_duration / max(1, len(chunk))
            for active_index, _sentence in enumerate(chunk):
                frame_path = frames_dir / f'frame-{frame_index:04d}.png'
                render_chunk_frame(chunk, active_index, title, frame_path, width, height)
                concat_lines.append(f"file '{frame_path}'")
                concat_lines.append(f'duration {sentence_duration:.3f}')
                frame_index += 1

        if frame_index == 1:
            concat_lines.append(f"file '{frames_dir / 'frame-0000.png'}'")
        else:
            concat_lines.append(f"file '{frames_dir / f'frame-{frame_index - 1:04d}.png'}'")

        concat_path = frames_dir / 'frames.txt'
        concat_path.write_text('\n'.join(concat_lines) + '\n', encoding='utf-8')

        subprocess.run(
            ['ffmpeg', '-y', '-f', 'concat', '-safe', '0', '-i', str(concat_path), '-i', str(audio_path), '-vsync', 'vfr', '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-c:a', 'aac', '-shortest', str(video_path)],
            check=True,
            capture_output=True,
            text=True,
        )


def available_generated_videos(source_name: str) -> list[dict[str, str]]:
    videos = []
    for preset_key, preset in VIDEO_PRESETS.items():
        video_name = preset_video_name(source_name, preset_key)
        video_path = GENERATED_FOLDER / video_name
        if video_path.exists():
            videos.append({'preset': preset_key, 'label': preset['label'], 'url': f'/generated/{video_name}'})
    return videos


def list_generated_artifacts() -> list[dict[str, object]]:
    items = []
    for path in sorted(GENERATED_FOLDER.glob('*'), key=lambda p: p.stat().st_mtime, reverse=True):
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        if suffix not in {'.png', '.txt', '.mp4', '.wav'}:
            continue
        stat = path.stat()
        kind = {
            '.png': 'image',
            '.txt': 'text',
            '.mp4': 'video',
            '.wav': 'audio',
        }[suffix]
        items.append({
            'name': path.name,
            'url': f'/generated/{path.name}',
            'size': stat.st_size,
            'modified': int(stat.st_mtime),
            'kind': kind,
        })
    return items


@app.route('/')
def index():
    return render_template('index.html', video_presets=VIDEO_PRESETS, default_video_preset=DEFAULT_VIDEO_PRESET, chat_models=CHAT_MODELS, default_chat_model=DEFAULT_CHAT_MODEL)


@app.route('/api/health')
def health():
    return jsonify(status='ok')


@app.route('/api/video-presets')
def video_presets():
    return jsonify(presets=[{'key': key, **preset} for key, preset in VIDEO_PRESETS.items()], defaultPreset=DEFAULT_VIDEO_PRESET)


@app.route('/api/generated')
def generated_files():
    return jsonify(files=list_generated_artifacts())


@app.route('/api/chatgpt-screenshot', methods=['POST'])
def chatgpt_screenshot():
    payload = request.get_json(silent=True) or {}
    question = (payload.get('question') or '').strip()
    if not question:
        return jsonify(error='Question is required.'), 400

    model = payload.get('model') or DEFAULT_CHAT_MODEL
    if model not in CHAT_MODELS:
        return jsonify(error='Invalid model selected.'), 400

    make_video = bool(payload.get('makeVideo'))
    answer = ask_chatgpt(question, model)
    image_name, text_name, chat_video_name = openai_artifact_names(question)
    image_path = GENERATED_FOLDER / image_name
    text_path = GENERATED_FOLDER / text_name

    render_chatgpt_screenshot(question, answer, image_path, CHAT_MODELS[model])
    text_path.write_text(answer, encoding='utf-8')

    response = {
        'message': 'ChatGPT answer captured.',
        'question': question,
        'answer': answer,
        'model': model,
        'modelLabel': CHAT_MODELS[model],
        'screenshotUrl': f'/generated/{image_name}',
        'textUrl': f'/generated/{text_name}',
    }

    if make_video:
        audio_path = GENERATED_FOLDER / f'{Path(chat_video_name).stem}.wav'
        video_path = GENERATED_FOLDER / chat_video_name
        synthesize_speech(answer, audio_path)
        make_video_from_text(text_name, answer, audio_path, video_path, VIDEO_PRESETS[DEFAULT_VIDEO_PRESET]['width'], VIDEO_PRESETS[DEFAULT_VIDEO_PRESET]['height'])
        response['audioUrl'] = f'/generated/{audio_path.name}'
        response['videoUrl'] = f'/generated/{chat_video_name}'

    return jsonify(response)


@app.route('/api/uploads')
def list_uploads():
    files = []
    for name in sorted(os.listdir(app.config['UPLOAD_FOLDER']), reverse=True):
        path = UPLOAD_FOLDER / name
        if path.is_file():
            stat = path.stat()
            audio_name, legacy_video_name = generated_names(name)
            audio_path = GENERATED_FOLDER / audio_name
            legacy_video_path = GENERATED_FOLDER / legacy_video_name
            generated_videos = available_generated_videos(name)
            if legacy_video_path.exists() and not generated_videos:
                generated_videos.append({'preset': 'legacy', 'label': 'Video', 'url': f'/generated/{legacy_video_name}'})
            files.append({
                'name': name,
                'size': stat.st_size,
                'url': f'/uploads/{name}',
                'modified': int(stat.st_mtime),
                'isText': is_text_file(name),
                'audioUrl': f'/generated/{audio_name}' if audio_path.exists() else None,
                'videoUrl': generated_videos[0]['url'] if generated_videos else None,
                'videoOutputs': generated_videos,
            })
    return jsonify(files=files)


@app.route('/uploads/<path:filename>')
def serve_upload(filename):
    return send_from_directory(app.config['UPLOAD_FOLDER'], filename)


@app.route('/generated/<path:filename>')
def serve_generated(filename):
    return send_from_directory(GENERATED_FOLDER, filename)


@app.route('/upload', methods=['POST'])
def upload_file():
    if 'file' not in request.files:
        return jsonify(error='No file part in the request'), 400

    file = request.files['file']
    if file.filename == '':
        return jsonify(error='No file selected for uploading'), 400
    if not allowed_file(file.filename):
        return jsonify(error='File type not allowed. Use PNG, JPG, JPEG, GIF, TXT, MD, or JSON.'), 400

    filename = secure_filename(file.filename)
    save_path = UPLOAD_FOLDER / filename
    file.save(save_path)

    return jsonify(message='File successfully uploaded', filename=filename, path=f'uploads/{filename}', size=save_path.stat().st_size), 201


@app.route('/api/uploads/<path:filename>/read-aloud', methods=['POST'])
def read_aloud(filename):
    path = safe_existing_upload(filename)
    if not path:
        return jsonify(error='File not found'), 404
    if not is_text_file(path.name):
        return jsonify(error='Read Aloud is only available for TXT, MD, and JSON files.'), 400

    text = read_text_file(path)
    if not text:
        return jsonify(error='Text file is empty'), 400

    audio_name, _ = generated_names(path.name)
    audio_path = GENERATED_FOLDER / audio_name
    synthesize_speech(text, audio_path)
    return jsonify(message='Audio generated', audioUrl=f'/generated/{audio_name}')


@app.route('/api/uploads/<path:filename>/make-video', methods=['POST'])
def make_video(filename):
    path = safe_existing_upload(filename)
    if not path:
        return jsonify(error='File not found'), 404
    if not is_text_file(path.name):
        return jsonify(error='Make Video is only available for TXT, MD, and JSON files.'), 400

    text = read_text_file(path)
    if not text:
        return jsonify(error='Text file is empty'), 400

    payload = request.get_json(silent=True) or {}
    requested_presets = payload.get('presets') or [DEFAULT_VIDEO_PRESET]
    selected_presets = []
    for preset_key in requested_presets:
        if preset_key in VIDEO_PRESETS and preset_key not in selected_presets:
            selected_presets.append(preset_key)

    if not selected_presets:
        return jsonify(error='No valid video presets selected'), 400

    audio_name, _ = generated_names(path.name)
    audio_path = GENERATED_FOLDER / audio_name
    synthesize_speech(text, audio_path)

    outputs = []
    for preset_key in selected_presets:
        preset = VIDEO_PRESETS[preset_key]
        video_name = preset_video_name(path.name, preset_key)
        video_path = GENERATED_FOLDER / video_name
        make_video_from_text(path.name, text, audio_path, video_path, preset['width'], preset['height'])
        outputs.append({'preset': preset_key, 'label': preset['label'], 'videoUrl': f'/generated/{video_name}'})

    return jsonify(message=f'Generated {len(outputs)} video format(s)', audioUrl=f'/generated/{audio_name}', videos=outputs, videoUrl=outputs[0]['videoUrl'] if outputs else None)


@app.route('/api/uploads/<path:filename>', methods=['DELETE'])
def delete_upload(filename):
    path = safe_existing_upload(filename)
    if not path:
        return jsonify(error='File not found'), 404

    audio_name, legacy_video_name = generated_names(path.name)
    generated_paths = [GENERATED_FOLDER / audio_name, GENERATED_FOLDER / legacy_video_name]
    generated_paths.extend(GENERATED_FOLDER / preset_video_name(path.name, preset_key) for preset_key in VIDEO_PRESETS)

    for generated_path in generated_paths:
        if generated_path.exists():
            generated_path.unlink()

    path.unlink()
    return jsonify(message='File deleted', filename=path.name)


@app.errorhandler(RequestEntityTooLarge)
def handle_large_file(_error):
    return jsonify(error='File too large. Max size is 16 MB.'), 413


@app.errorhandler(subprocess.CalledProcessError)
def handle_subprocess_error(error):
    detail = (error.stderr or error.stdout or str(error)).strip()
    return jsonify(error='Media generation failed', detail=detail), 500


@app.errorhandler(RuntimeError)
def handle_runtime_error(error):
    return jsonify(error=str(error)), 500


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=8000, debug=True)
