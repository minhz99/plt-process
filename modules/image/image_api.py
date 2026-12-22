from __future__ import annotations
import os
import io
import json
import re
from flask import Blueprint, jsonify, current_app, request, send_file
from PIL import Image, ImageDraw
from modules.compress.rust_backend import ImgcoreMissingError
from modules.image.kew6315_layout import SCREENS, KEW6315_REF_WIDTH, KEW6315_REF_HEIGHT

image_bp = Blueprint('image_bp', __name__)

# ── Toạ độ dán chữ số thời gian ────────────────────────────────────────────────
# Mỗi chữ số PNG 6×9 px; các số được dán từ trái sang phải từ điểm (x, y).
TIME_FIELDS = {
    # Ngày
    'dd': {'x': 258, 'y': 1},
    'mo': {'x': 276, 'y': 1},  # tháng (mm)
    'yyyy': {'x': 294, 'y': 1},
    # Giờ
    'hh': {'x': 264, 'y': 11},
    'mi': {'x': 282, 'y': 11},  # phút (mm)
    'ss': {'x': 300, 'y': 11},
}
DIGIT_W = 6
DIGIT_H = 9
TIME_BLANK_RGB = (182, 218, 255)
# Vùng giờ trên thanh tiêu đề (bao gồm hai đầu): xoá sạch chữ số + dấu / : + chấm anti-alias.
# Không đụng pin (x≈233–253) và viền trắng y=20.
TIME_AREA_BOX = (256, 0, 319, 19)          # x0, y0, x1, y1
TIME_ICONS = (                               # (tên file trong static/time-icons, góc trên trái)
    ('wifi.png', (265, 3)),
    ('bluetooth.png', (292, 2)),
)


def clear_time_area(img, icons_dir):
    """Tô vùng TIME_AREA_BOX bằng TIME_BLANK_RGB rồi dán các icon trong TIME_ICONS (mask alpha).

    Sửa trực tiếp img (mode RGB hoặc RGBA) và trả về chính img.
    Raises FileNotFoundError nếu thiếu file icon (thông báo có tên file).
    """
    paths = []
    for name, pos in TIME_ICONS:
        path = os.path.join(icons_dir, name)
        if not os.path.isfile(path):
            raise FileNotFoundError(name)
        paths.append((path, pos))

    fill = TIME_BLANK_RGB + (255,) if img.mode == 'RGBA' else TIME_BLANK_RGB
    ImageDraw.Draw(img).rectangle(TIME_AREA_BOX, fill=fill)
    for path, pos in paths:
        icon = Image.open(path).convert('RGBA')
        img.paste(icon.convert(img.mode), pos, icon.split()[3])
    return img


def _time_icons_dir():
    return os.path.join(current_app.static_folder, 'time-icons')


@image_bp.route('/templates', methods=['GET'])
def get_templates():
    """Trả về danh sách các mẫu đồng hồ hỗ trợ (dùng cho mở rộng sau này)."""
    templates = [
        {"id": "kew6315", "name": "Kyoritsu KEW 6315"},
        {"id": "kew6305", "name": "Kyoritsu KEW 6305"},
        {"id": "hioki3198", "name": "Hioki PQ3198"},
        {"id": "chauvin", "name": "Chauvin Arnoux C.A 8336"}
    ]
    return jsonify(templates)

CHAR_MAP = {'.': 'dot', '-': 'minus'}
_DIGIT_TEMPLATES = {}

# Mô tả 3 bộ chữ số của màn hình KEW 6315 (xem .bangiao/phan-tich-anh.md).
# left: khoảng cách từ cột neo cr sang mép trái ô chữ (ô chiếm cột cr-left .. cr-left+w-1).
FONT_SPECS = {
    'a':   {'dir': 'digits',     'w': 9, 'h': 15, 'pitch': 9, 'left': 7, 'anchor': 'right'},
    'b':   {'dir': 'digits-b',   'w': 9, 'h': 15, 'pitch': 9, 'left': 7, 'anchor': 'len5'},
    'deg': {'dir': 'digits-deg', 'w': 7, 'h': 12, 'pitch': 7, 'left': 6, 'anchor': 'right'},
}
BLANK_CHARS = {'_', ' '}

# Hàng mờ trên SD142/SD143: nút V/A ở cột phải được chọn thì có màu xanh tại điểm dò.
KEW_REF_SIZE = (KEW6315_REF_WIDTH, KEW6315_REF_HEIGHT)
DIM_DIR = 'digits-b-dim'
DIM_BUTTON_PIXELS = {'V': (275, 108), 'A': (275, 128)}
DIM_BUTTON_RGB = (0, 0, 255)


def _font_dir(digits_dir, font):
    """Thư mục chữ số của font; font 'a' dùng đúng digits_dir, font khác là thư mục anh em."""
    if font == 'a' or font not in FONT_SPECS:
        return digits_dir
    return os.path.join(os.path.dirname(os.path.normpath(digits_dir)), FONT_SPECS[font]['dir'])


def _is_dim(img, config) -> bool:
    """True nếu overlay thuộc hàng đang mờ theo nút được chọn trong ảnh."""
    button = config.get('dim_when')
    if button is None or img.size != KEW_REF_SIZE or img.mode not in ('RGB', 'RGBA'):
        return False
    return img.getpixel(DIM_BUTTON_PIXELS[button])[:3] == DIM_BUTTON_RGB


def get_digit_img(char, color, digits_dir):
    """
    Lấy ảnh một chữ số / ký tự đặc biệt (chấm, trừ) với màu nền tương ứng.

    Args:
        char (str): Ký tự cần lấy (0-9, '.', '-').
        color (str): 'w' (trắng) hoặc 'g' (xám).
        digits_dir (str): Thư mục chứa các file ảnh chữ số.

    Returns:
        PIL.Image (RGB) hoặc None nếu không có mẫu.
    """
    s = CHAR_MAP.get(char, char)
    ndir = os.path.normpath(digits_dir)
    key = (ndir, s, color)
    if key in _DIGIT_TEMPLATES:
        return _DIGIT_TEMPLATES[key]

    filepath = os.path.join(ndir, f"{s}{color}.bmp")
    if os.path.exists(filepath):
        img = Image.open(filepath).convert("RGB")
        _DIGIT_TEMPLATES[key] = img
        return img

    fallback_color = 'g' if color == 'w' else 'w'
    key_fall = (ndir, s, fallback_color)
    if key_fall in _DIGIT_TEMPLATES:
        return _DIGIT_TEMPLATES[key_fall]

    filepath = os.path.join(ndir, f"{s}{fallback_color}.bmp")
    if os.path.exists(filepath):
        img = Image.open(filepath).convert("RGB")
        _DIGIT_TEMPLATES[key_fall] = img
        return img

    return None


def apply_text_to_image(img, img_draw, config, text, digits_dir):
    """
    Dán văn bản (số) lên ảnh theo cấu hình overlay (font a / b / deg).
    Ký tự '_' hoặc dấu cách = ô trống (chỉ chiếm chỗ, không vẽ).
    """
    x = config['x']
    y = config['y']
    color = config.get('bg', 'w')
    font = config.get('font', 'a')
    if font not in FONT_SPECS:
        font = 'a'
    spec = FONT_SPECS[font]
    fdir = _font_dir(digits_dir, font)
    if _is_dim(img, config):
        fdir = os.path.join(os.path.dirname(os.path.normpath(digits_dir)), DIM_DIR)

    w_clear = config.get('w_clear', 50)
    h = spec['h']
    x_left = max(0, x - w_clear + 1)
    y_top = max(0, y - h + 1)

    pixel_color = img.getpixel((x_left, y))
    img_draw.rectangle([x_left, y_top, x, y], fill=pixel_color)

    s = str(text).strip().replace(',', '.').replace('/', '.')
    n = len(s)
    x_eff = x + (n - 5) if spec['anchor'] == 'len5' else x

    for k, char in enumerate(reversed(s)):
        if char in BLANK_CHARS:
            continue
        glyph = get_digit_img(char, color, fdir)
        if glyph is None:
            continue
        cr = x_eff - spec['pitch'] * k
        img.paste(glyph, (cr - spec['left'], y - h + 1))

def _safe_screen(idx):
    if not SCREENS:
        return {'overlays': []}
    keys = list(SCREENS.keys())
    key = keys[idx % len(keys)]
    return SCREENS[key]


def _build_bmp_name(filename):
    return filename or 'edited.bmp'


@image_bp.route('/process', methods=['POST'])
def process_image():
    if 'file' not in request.files:
        return jsonify({"error": "No file uploaded"}), 400
        
    file = request.files['file']
    screen_idx_str = request.form.get('screenIdx', '0')
    params_str = request.form.get('parameters', '{}')
    meter_model = request.form.get('meterModel', 'kew6315')
    
    try:
        screen_idx = int(screen_idx_str)
        params = json.loads(params_str)
    except (ValueError, json.JSONDecodeError):
        return jsonify({"error": "Invalid screen_idx or parameters"}), 400
        
    try:
        original_img = Image.open(file).convert("RGB")
    except Exception:
        return jsonify({"error": "Invalid image file"}), 400
        
    if meter_model != 'kew6315':
        current_app.logger.info("meterModel=%s chưa hỗ trợ riêng, dùng layout kew6315", meter_model)

    sc = _safe_screen(screen_idx)
        
    digits_dir = os.path.join(current_app.static_folder, 'digits')
    img_draw = ImageDraw.Draw(original_img)
    
    for overlay in sc.get('overlays', []):
        val = params.get(overlay['id'])
        if val is None and 'alias' in overlay:
            val = params.get(overlay['alias'])
        
        if val is not None and str(val).strip() != "":
            apply_text_to_image(original_img, img_draw, overlay, val, digits_dir)
            
    buf = io.BytesIO()
    original_img.save(buf, format='BMP')
    buf.seek(0)
    
    return send_file(
        buf,
        mimetype='image/bmp',
        as_attachment=True,
        download_name=_build_bmp_name(getattr(file, 'filename', 'edited.bmp')),
    )


# ── Bộ cache ảnh chữ số thời gian ─────────────────────────────────────────────
_TIME_DIGIT_CACHE = {}

def _get_time_digit(digit_char, time_digits_dir):
    """Trả về RGBA PIL Image cho chữ số 0-9 từ thư mục time-digits."""
    if digit_char in _TIME_DIGIT_CACHE:
        return _TIME_DIGIT_CACHE[digit_char]
    path = os.path.join(time_digits_dir, f"{digit_char}.png")
    if not os.path.exists(path):
        return None
    img = Image.open(path).convert('RGBA')
    _TIME_DIGIT_CACHE[digit_char] = img
    return img


def _paste_digits_in_field(target_img, digits_str, field_cfg, time_digits_dir):
    """Dán từng ký tự 6×9 vào field_cfg từ trái sang phải; '_' = ô trống."""
    x_cursor = field_cfg['x']
    y_top = field_cfg['y']
    draw = ImageDraw.Draw(target_img)
    for ch in digits_str:
        if ch == '_':
            draw.rectangle([x_cursor, y_top, x_cursor + DIGIT_W - 1, y_top + DIGIT_H - 1],
                           fill=TIME_BLANK_RGB)
        elif ch.isdigit():
            d_img = _get_time_digit(ch, time_digits_dir)
            if d_img is not None:
                # Resize nếu kích thước khác 6×9 (dự phòng)
                if d_img.width != DIGIT_W or d_img.height != DIGIT_H:
                    d_img = d_img.resize((DIGIT_W, DIGIT_H), Image.NEAREST)
                target_img.paste(d_img, (x_cursor, y_top), d_img.split()[3])
        x_cursor += DIGIT_W


def _parse_timestamp_values(form):
    """
    Phân tích các giá trị timestamp từ form request.

    Returns:
        dict dd, mo, yyyy, hh, mi, ss đã chuẩn hoá (chữ số -> zfill, có '_' -> rjust '_').
        Trường trống / 'nan' trả về '' (giữ nguyên ảnh gốc).

    Raises:
        ValueError: sai cấu trúc timestamp hoặc phần thời gian không hợp lệ.
    """
    timestamp = form.get('timestamp', '').strip()
    if timestamp:
        try:
            date_part, time_part = timestamp.split(' ', 1)
            dd_s, mo_s, yyyy_s = date_part.split('/')
            hh_s, mi_s, ss_s = time_part.split(':')
        except ValueError as exc:
            raise ValueError('Định dạng timestamp phải là dd/mm/yyyy hh:mm:ss') from exc
    else:
        dd_s = form.get('dd', '')
        mo_s = form.get('mo', '')
        yyyy_s = form.get('yyyy', '')
        hh_s = form.get('hh', '')
        mi_s = form.get('mi', '')
        ss_s = form.get('ss', '')

    def clean_val(val, length):
        s_val = str(val or '').strip()
        if not s_val or s_val.lower() == 'nan':
            return ''
        s_val = s_val.replace(' ', '_')
        if not re.fullmatch(r'[0-9_]+', s_val) or len(s_val) > length:
            raise ValueError(
                f'Phần thời gian "{s_val}" không hợp lệ (chỉ chữ số hoặc _, tối đa {length} ký tự)'
            )
        if '_' in s_val:
            return s_val.rjust(length, '_')
        return s_val.zfill(length)

    return {
        'dd': clean_val(dd_s, 2),
        'mo': clean_val(mo_s, 2),
        'yyyy': clean_val(yyyy_s, 4),
        'hh': clean_val(hh_s, 2),
        'mi': clean_val(mi_s, 2),
        'ss': clean_val(ss_s, 2),
    }


@image_bp.route('/apply-timestamp', methods=['POST'])
def apply_timestamp():
    """Dán chữ số thời gian (dd/mm/yyyy hh:mm:ss) vào ảnh BMP.

    Form fields:
        file       – ảnh BMP gốc
        timestamp  – chuỗi có dạng 'dd/mm/yyyy hh:mm:ss'
                     (có thể truyền riêng từng phần qua dd, mo, yyyy, hh, mi, ss)
        clear      – '1'/'true'/'on'/'yes': xoá sạch vùng giờ và chèn icon Wi-Fi/Bluetooth (bỏ qua timestamp)
    """
    if 'file' not in request.files:
        return jsonify({'error': 'No file uploaded'}), 400

    file = request.files['file']
    try:
        original_img = Image.open(file).convert('RGB')
    except Exception:
        return jsonify({'error': 'Invalid image file'}), 400

    clear = request.form.get('clear', '').strip().lower() in {'1', 'true', 'on', 'yes'}
    if clear:
        icons_dir = _time_icons_dir()
        if not os.path.isdir(icons_dir):
            return jsonify({'error': 'Thiếu thư mục static/time-icons trên server'}), 500
        try:
            clear_time_area(original_img, icons_dir)
        except FileNotFoundError as exc:
            return jsonify({'error': f'Thiếu biểu tượng thời gian: {exc}'}), 500
        buf = io.BytesIO()
        original_img.save(buf, format='BMP')
        buf.seek(0)
        return send_file(
            buf,
            mimetype='image/bmp',
            as_attachment=True,
            download_name=_build_bmp_name(getattr(file, 'filename', 'edited.bmp')),
        )

    try:
        values = _parse_timestamp_values(request.form)
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400

    time_digits_dir = os.path.join(current_app.static_folder, 'time-digits')
    if not os.path.isdir(time_digits_dir):
        return jsonify({'error': 'Thiếu thư mục static/time-digits trên server'}), 500

    rgba_img = original_img.convert('RGBA')

    for field_key, field_cfg in TIME_FIELDS.items():
        val = values.get(field_key, '')
        if val:
            _paste_digits_in_field(rgba_img, val, field_cfg, time_digits_dir)

    out_img = rgba_img.convert('RGB')
    buf = io.BytesIO()
    out_img.save(buf, format='BMP')
    buf.seek(0)

    return send_file(
        buf,
        mimetype='image/bmp',
        as_attachment=True,
        download_name=_build_bmp_name(getattr(file, 'filename', 'edited.bmp')),
    )


def fix_ct_reversal_in_sd140_pil(pil_img, digits_dir=None, digits_ocr_dir=None,
                                 force_fix_all_power=False) -> bool:
    """Sửa trực tiếp pil_img (mode RGB). Trả True nếu có ô bị vẽ lại."""
    import numpy as np
    import modules.image.ocr_kew as _ocr_kew
    _DEFAULT_DIGITS_DIR = _ocr_kew._DEFAULT_DIGITS_DIR

    if pil_img.mode != 'RGB':
        raise ValueError('pil_img phải ở mode RGB')

    if digits_dir is None:
        digits_dir = os.path.normpath(
            os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'static', 'digits')
        )
    if digits_ocr_dir is None:
        digits_ocr_dir = _DEFAULT_DIGITS_DIR

    img_arr = np.array(pil_img.convert("L"), dtype=np.float32)

    screen_sd140 = SCREENS.get("SD140", {})
    overlays = screen_sd140.get("overlays", [])
    if not overlays:
        return False

    power_overlay_ids = {
        "P1", "P2", "P3", "P",
        "Q1", "Q2", "Q3", "Q",
        "PF1", "PF2", "PF3", "PF"
    }

    img_draw = ImageDraw.Draw(pil_img)
    modified = False

    for ov in overlays:
        ov_id = ov.get("id")
        if ov_id not in power_overlay_ids:
            continue

        text = _ocr_kew.extract_overlay_text(img_arr, ov, digits_ocr_dir)
        if text is None:
            continue
        negative = text.startswith("-")
        if not (negative or force_fix_all_power):
            continue
        val_str = text[1:] if negative else text
        apply_text_to_image(pil_img, img_draw, ov, val_str, digits_dir)
        modified = True

    return modified


def fix_ct_reversal_in_sd140_image(
    bmp_path: str,
    digits_dir: str | None = None,
    digits_ocr_dir: str | None = None,
    force_fix_all_power: bool = False
) -> bool:
    """
    Tự động nhận diện và xóa dấu trừ (-) do đấu ngược CT trên ảnh BMP màn hình SD140.

    Args:
        bmp_path: Đường dẫn tới file ảnh BMP.
        digits_dir: Thư mục chứa ảnh mẫu chữ số để vẽ lại.
        digits_ocr_dir: Thư mục chứa ảnh mẫu chữ số cho OCR.
        force_fix_all_power: Nếu True, sửa tất cả các chỉ số P, Q, PF âm bất kể OCR.

    Returns:
        bool: True nếu ảnh đã được chỉnh sửa và lưu thành công, ngược lại False.
    """
    if not os.path.isfile(bmp_path):
        return False

    try:
        pil_img = Image.open(bmp_path).convert("RGB")
    except Exception:
        return False

    modified = fix_ct_reversal_in_sd140_pil(
        pil_img, digits_dir=digits_dir, digits_ocr_dir=digits_ocr_dir,
        force_fix_all_power=force_fix_all_power)

    if modified:
        try:
            pil_img.save(bmp_path, format="BMP")
        except Exception as e:
            print(f"[WARN] Không lưu được ảnh BMP sau khi sửa CT: {e}")
            return False

    return modified


@image_bp.route('/fix-ct-reversal', methods=['POST'])
def fix_ct_reversal_api():
    """API nhận file ảnh BMP (form field 'file') và tự động xóa dấu trừ (-) do đấu ngược CT."""
    if 'file' not in request.files:
        return jsonify({'error': 'No file uploaded'}), 400

    file = request.files['file']
    filename = getattr(file, 'filename', 'edited.bmp')

    import tempfile
    with tempfile.NamedTemporaryFile(suffix='.bmp', delete=False) as tmp:
        file.save(tmp.name)
        tmp_path = tmp.name

    try:
        digits_dir = os.path.join(current_app.static_folder, 'digits')
        digits_ocr_dir = os.path.join(current_app.static_folder, 'digits-ocr')
        try:
            modified = fix_ct_reversal_in_sd140_image(tmp_path, digits_dir=digits_dir, digits_ocr_dir=digits_ocr_dir)
        except ImgcoreMissingError as exc:
            return jsonify({'error': str(exc)}), 503

        with open(tmp_path, 'rb') as fh:
            buf = io.BytesIO(fh.read())
        buf.seek(0)

        resp = send_file(
            buf,
            mimetype='image/bmp',
            as_attachment=True,
            download_name=_build_bmp_name(filename),
        )
        resp.headers["X-KEW-CT-Fixed"] = "true" if modified else "false"
        return resp
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass


@image_bp.route('/fix-docx', methods=['POST'])
def fix_docx_api():
    """Sửa toàn bộ ảnh KEW trong file .docx (form: file, fix_ct, time)."""
    if 'file' not in request.files:
        return jsonify({'error': 'Thiếu file .docx'}), 400

    file = request.files['file']
    filename = getattr(file, 'filename', '') or ''
    if not filename.lower().endswith('.docx'):
        return jsonify({'error': 'File phải có đuôi .docx'}), 400

    fix_ct = request.form.get('fix_ct', '1').strip().lower() not in {'0', 'false', 'off', 'no'}
    crop_trend = request.form.get('crop_trend', '1').strip().lower() not in {'0', 'false', 'off', 'no'}
    time_mode = request.form.get('time', 'keep').strip().lower() or 'keep'

    from modules.image.docx_kew_fix import fix_docx_kew_images, parse_time_options, TIME_MODES
    if time_mode not in TIME_MODES:
        return jsonify({'error': f'Giá trị time không hợp lệ: {time_mode}'}), 400
    try:
        time_shift, time_set = parse_time_options(time_mode, request.form)
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400

    try:
        out, stats = fix_docx_kew_images(
            file.read(), fix_ct=fix_ct, time_mode=time_mode,
            time_shift=time_shift, time_set=time_set,
            static_dir=current_app.static_folder, crop_trend=crop_trend)
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400
    except FileNotFoundError as exc:
        return jsonify({'error': f'Thiếu tài nguyên trên server: {exc}'}), 500
    except ImgcoreMissingError as exc:
        return jsonify({'error': str(exc)}), 503

    stem = filename[:-5].strip() or 'bao-cao'
    resp = send_file(
        io.BytesIO(out),
        mimetype='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        as_attachment=True,
        download_name=f"{stem} - da sua.docx",
    )
    resp.headers['X-KEW-Images-Total'] = str(stats.images_total)
    resp.headers['X-KEW-Images-Kew'] = str(stats.images_kew)
    resp.headers['X-KEW-CT-Fixed'] = str(stats.ct_fixed)
    resp.headers['X-KEW-Time-Cleared'] = str(stats.time_cleared)
    resp.headers['X-KEW-Images-Error'] = str(stats.images_error)
    resp.headers['X-KEW-Time-Changed'] = str(stats.time_changed)
    resp.headers['X-KEW-Time-Unreadable'] = str(stats.time_unreadable)
    resp.headers['X-KEW-Time-Invalid'] = str(stats.time_invalid)
    resp.headers['X-KEW-Trend-Cropped'] = str(stats.trend_cropped)
    resp.headers['X-KEW-Stats'] = json.dumps(stats.to_dict(), ensure_ascii=True)
    resp.headers['Access-Control-Expose-Headers'] = (
        'X-KEW-Images-Total, X-KEW-Images-Kew, X-KEW-CT-Fixed, X-KEW-Time-Cleared, '
        'X-KEW-Images-Error, X-KEW-Time-Changed, X-KEW-Time-Unreadable, '
        'X-KEW-Time-Invalid, X-KEW-Trend-Cropped, X-KEW-Stats')
    return resp
