# راهنمای اجرای پروژه — قدم به قدم

این سند از صفر تا «تعداد افراد روی داشبورد بالا می‌رود» را پوشش می‌دهد: نصب، تنظیم،
اجرای سرور، ساخت کاربر/دوربین/خط شمارش و بررسی نتیجه.

پیش‌نیازها: **Python 3.11+** (تست‌شده روی 3.12) و برای رابط وب **Node.js 18+**
(فقط اگر می‌خواهی از سورس بیلد کنی؛ برای اجرای بیلد آماده لازم نیست).

> دستورها برای **Linux / macOS / Git Bash** نوشته شده‌اند. معادل ویندوزی (CMD) هر جا
> لازم بود در پرانتز آمده است.

---

## ۰. خلاصه‌ی سریع (برای وقتی عجله داری)

```bash
cd peoplecounter
python -m venv .venv
source .venv/bin/activate          # ویندوز: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env               # ویندوز: copy .env.example .env
# در .env مقدار PCC_SECRET_KEY را به یک رشته‌ی تصادفی بلند تغییر بده

# وزن مدل را یک‌بار دانلود کن (برنامه خودش دانلود نمی‌کند)
mkdir -p data/models && cd data/models && \
  python -c "from ultralytics import YOLO; YOLO('yolov8n.pt')" && cd ../..

python -m app                     # API + رابط وب روی http://127.0.0.1:8000
```

ورود اولیه: `admin` / `admin123` → رمز را عوض کن.

---

## ۱. گرفتن کد

```bash
git clone https://github.com/triborg34/peoplecounter
cd peoplecounter
```

## ۲. محیط مجازی و نصب وابستگی‌ها

```bash
python -m venv .venv

# فعال‌سازی
source .venv/bin/activate            # Linux / macOS
.venv\Scripts\activate               # Windows CMD
source .venv/Scripts/activate        # Git Bash روی ویندوز
```

```bash
pip install --upgrade pip
pip install -r requirements.txt
```

**اگر کارت گرافیک NVIDIA داری** (اختیاری، سرعت چند برابر):

```bash
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu121
pip install -r requirements.txt
```

بررسی نصب:

```bash
python -c "import fastapi, cv2, sqlalchemy, numpy; print('deps ok')"
python -c "import torch; print('cuda:', torch.cuda.is_available())"   # اختیاری
```

> اگر نمی‌خواهی فعلاً تشخیص را راه بیندازی، همین‌جا هم می‌توانی سرور را بالا بیاوری؛
> `/health` مقدار `detector_available: false` می‌دهد و شمارشی اتفاق نمی‌افتد.

## ۳. فایل تنظیمات

```bash
cp .env.example .env      # ویندوز CMD: copy .env.example .env
```

حداقل این یکی را عوض کن:

```env
PCC_SECRET_KEY=یک-رشته-تصادفی-بلند-و-فقط-برای-خودت
```

ساخت رشته‌ی تصادفی:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

> ⚠️ `PCC_SECRET_KEY` هم امضای JWT و هم کلید رمزنگاری رمز دوربین‌هاست. اگر بعداً آن را
> عوض کنی، رمزهای ذخیره‌شده‌ی دوربین‌ها قابل رمزگشایی نیستند و باید دوباره وارد شوند.

بقیه‌ی مقادیر پیش‌فرض کار می‌کنند. برای بستن پورت روی شبکه:

```env
PCC_API_HOST=0.0.0.0
PCC_API_PORT=8000
```

پوشه‌های `data/`, `logs/`, `reports/` خودکار ساخته می‌شوند.

## ۴. وزن مدل تشخیص (یک‌بار)

برنامه **وزن‌ها را دانلود نمی‌کند**؛ فقط از مسیر `data/models` می‌خواند. یک‌بار:

```bash
mkdir -p data/models
cd data/models
python -c "from ultralytics import YOLO; YOLO('yolov8n.pt')"
cd ../..
```

نتیجه: `data/models/yolov8n.pt` (حدود ۶ مگابایت). اگر نام دیگری می‌خواهی، در `.env`
مقدار `PCC_MODEL_NAME` را برابر همان نام بگذار.

> این تنها مرحله‌ای است که به اینترنت نیاز دارد (دانلود وزن‌ها). بعد از آن همه‌چیز
> آفلاین اجرا می‌شود؛ خود برنامه در زمان اجرا هیچ دانلودی انجام نمی‌دهد
> (`PCC_OFFLINE_MODE=true`).

### ۴-۱. انتخاب موتور اجرا: pt / onnx / openvino / engine

همه‌ی این‌ها از فایل‌های محلی خوانده می‌شوند و کد تغییری نمی‌خواهد:

| `PCC_BACKEND` | فایل موردنیاز | روی چه چیزی اجرا می‌شود |
| ------------- | ------------- | ------------------------ |
| `pt` | `data/models/yolov8n.pt` | CPU یا CUDA |
| `onnx` | `data/models/yolov8n.onnx` | CPU یا CUDA (`onnxruntime-gpu`) |
| `openvino` | `data/models/yolov8n_openvino_model/` | CPU / iGPU / NPU اینتل |
| `engine` | `data/models/yolov8n.engine` | فقط GPU انویدیا (TensorRT) |
| `auto` | اولین فایلی که موجود باشد | با GPU → TensorRT، وگرنه OpenVINO، وگرنه ONNX، وگرنه `.pt` |

**یک‌بار تبدیل کن** (اسکریپت خودش تشخیص می‌دهد GPU هست یا نه و بقیه را با پیام
روشن رد می‌کند):

```bash
python tools/export_model.py --formats openvino,onnx          # مناسب CPU
python tools/export_model.py --formats openvino --half        # FP16
python tools/export_model.py --formats engine --device 0      # GPU انویدیا
python tools/export_model.py --dry-run                        # فقط نمایش برنامه
```

**وابستگی موتور انتخابی را نصب کن** (فقط همان یکی):

```bash
pip install onnxruntime            # برای onnx  (GPU: onnxruntime-gpu)
pip install openvino               # برای openvino
pip install tensorrt onnx onnxsim  # برای engine
```

**در `.env` انتخاب کن** (خروجی اسکریپت همین خط‌ها را چاپ می‌کند):

```env
PCC_BACKEND=openvino
PCC_BACKEND_MODEL=            # خالی = از روی PCC_MODEL_NAME در data/models پیدا می‌شود
PCC_OPENVINO_DEVICE=cpu       # cpu | intel:gpu | intel:npu | auto
PCC_OFFLINE_MODE=true         # بدون دانلود وزن و بدون pip نصب‌کردن در زمان اجرا
```

انتخاب درست را از `GET /health` ببین (`detector_backend`، `detector_device`،
`detector_model`، `offline_mode`) یا از صفحه‌ی **تنظیمات** در رابط وب.
اگر فایل موتور انتخابی نباشد، به `.pt` برمی‌گردد (یا با پیام گویا غیرفعال
می‌ماند) و برنامه کرش نمی‌کند.

## ۵. (اختیاری) ویدیوی نمونه برای تست بدون دوربین

```bash
python -m app.tools.sample_data
```

خروجی: `data/sample/sample_walk.mp4` — یک نفر که از وسط قاب رد می‌شود و برمی‌گردد.
این فایل بعداً به‌عنوان «دوربین فایلی» استفاده می‌شود.

## ۶. (اختیاری) ساخت رابط وب

اگر می‌خواهی رابط وب توسط خود API سرو شود (بدون Node.js در زمان اجرا):

```bash
cd web-ui
npm install          # اولین بار
npm run build        # خروجی: web-ui/dist
cd ..
```

اگر این کار را نکنی و Node.js موجود باشد، سرور خودش Vite dev server را روی پورت
`3100` بالا می‌آورد (مرحله‌ی بعد توضیح داده شده).

## ۶-۱. اجرای گرافیکی (ویندوز)

روی ویندوز کافی است `run_windows.bat` را دوبار کلیک کنید: پنجره‌ای باز می‌شود که
پورت، میزبان (`127.0.0.1` یا `0.0.0.0`) و موتور اجرا (`auto`/`pt`/`onnx`/`openvino`/
`engine`) را می‌گیرد، سرور را بالا می‌آورد، لاگ زنده را نشان می‌دهد و در صورت
آماده بودن مرورگر را باز می‌کند. راهنمای کامل اجرای آفلاین:
[offline-windows.md](offline-windows.md).

## ۷. اجرای سرور

```bash
python -m app
```

چه اتفاقی می‌افتد:

1. جداول دیتابیس با `create_all` ساخته می‌شوند (SQLite پیش‌فرض:
   `data/people_counter.db`). برای ارتقای اسکیمای یک دیتابیس قدیمی، `alembic upgrade head`
   را جدا اجرا کن (بخش ۱۵).
2. کاربر پیش‌فرض `admin` ساخته می‌شود (فقط بار اول).
3. موتور (دوربین‌ها + تشخیص) بالا می‌آید و دوربین‌های فعال از دیتابیس لود می‌شوند.
4. API روی `http://127.0.0.1:8000` سرو می‌شود؛ `/docs` هم باز است.
5. رابط کاربری:
   - اگر `web-ui/dist` وجود داشته باشد → همان آدرس `http://127.0.0.1:8000/` و
     مرورگر خودکار باز می‌شود.
   - وگرنه → Vite dev server روی `http://localhost:3100` بالا می‌آید و مرورگر باز می‌شود.

حالت‌های اجرا:

```bash
python -m app                            # پیش‌فرض: 127.0.0.1:8000 + مرورگر
python -m app --host 0.0.0.0 --port 8080 # در دسترس شبکه
python -m app --no-web                   # بدون dev server و بدون باز کردن مرورگر
                                         # (اگر بیلد dist باشد، همان سرو می‌شود)
python -m app --help
```

`python -m app.server` دقیقاً همان دستور است؛ `python -m app.main` (نسخه‌ی دسکتاپ قدیمی)
دیگر وجود ندارد.

توقف: `Ctrl+C` — خاموش‌شدن تمیز است (دوربین‌ها موازی و با تایم‌اوت بسته می‌شوند).

## ۸. اولین ورود

| کاربر | رمز |
| ----- | --- |
| `admin` | `admin123` |

مسیر: `http://127.0.0.1:8000/` → صفحه‌ی ورود.

بعد از ورود، از **Settings** رمز را عوض کن (رمز جدید حداقل ۸ کاراکتر). اگر رمز را
فراموش کردی، در دیتابیس کاربر را پاک کن یا رمز را مستقیم با همین کد بازنشانی کن:

```bash
# اول سرور را متوقف کن (Ctrl+C)، بعد:
python - <<'EOF'
from app.db.session import Database
from app.db.models import User
from app.services.auth import hash_password
with Database().session_scope() as s:
    u = s.query(User).filter(User.username == "admin").first()
    u.password_hash = hash_password("new-password-123")
    u.must_change_password = False
print("password reset")
EOF
```

## ۹. افزودن دوربین

### از رابط وب
**Cameras → Add camera** و یکی از سه حالت:

| حالت | فیلدها |
| ---- | ------ |
| Manual (IP/user/pass) | host، port (۵۵۴)، username، password، rtsp_path مثل `/stream1` |
| Direct URL | کل آدرس، مثل `rtsp://admin:pass@192.168.1.64:554/Streaming/Channels/101` |
| Video file | مسیر فایل، مثل `data/sample/sample_walk.mp4` |

دکمه‌ی **Test connection** یک فریم می‌گیرد و رزولوشن/FPS را نشان می‌دهد.

### از API

```bash
BASE=http://127.0.0.1:8000

TOKEN=$(curl -s -X POST $BASE/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"admin123"}' | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")

# ۱) دوربین RTSP با فیلدهای جدا
curl -s -X POST $BASE/api/v1/cameras \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"name":"Front door","mode":"manual","host":"192.168.1.64","port":554,
       "username":"admin","password":"secret","rtsp_path":"/stream1"}'

# ۲) دوربین RTSP با آدرس کامل
curl -s -X POST $BASE/api/v1/cameras \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"name":"Loading bay","mode":"url",
       "url":"rtsp://admin:secret@192.168.1.65:554/stream2"}'

# ۳) ویدیوی نمونه (بدون دوربین واقعی)
curl -s -X POST $BASE/api/v1/cameras \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"name":"Sample","mode":"file","file_path":"data/sample/sample_walk.mp4","fps_limit":8}'

# تست اتصال و وضعیت
curl -s -X POST $BASE/api/v1/cameras/1/test   -H "Authorization: Bearer $TOKEN"
curl -s $BASE/api/v1/cameras/1/status         -H "Authorization: Bearer $TOKEN"
```

> رمز دوربین رمزنگاری‌شده ذخیره می‌شود و هرگز در پاسخ‌ها برنمی‌گردد؛ فقط `has_password`.

## ۱۰. رسم خط/ناحیه‌ی شمارش

**از رابط وب:** **Zones → انتخاب دوربین**، سپس:

1. روی پیش‌نمایش (snapshot) دکمه‌ی «خط» را بزن و نقطه‌ی A و B را کلیک/بکش.
2. برای ناحیه، چند نقطه بزن و ببند (polygon).
3. جهت هر خط را انتخاب کن: هر سمت یا `IN` است، یا `OUT`، یا `X` (نادیده).

**از API:**

```bash
# خط عمودی وسط قاب: عبور A→B ورود (IN)، عبور B→A نادیده
curl -s -X POST $BASE/api/v1/cameras/1/lines \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"name":"Main door","x1":0.5,"y1":0.1,"x2":0.5,"y2":0.9,"direction":"IX"}'

# ناحیه (polygon) برای شمارش ورود/خروج و اشغال زنده
curl -s -X POST $BASE/api/v1/cameras/1/areas \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"name":"Lobby","points":[[0.2,0.3],[0.8,0.3],[0.8,0.8],[0.2,0.8]]}'
```

مختصات‌ها **نرمال‌شده (۰ تا ۱)** هستند، پس با هر رزولوشنی کار می‌کنند.
مقادیر مجاز جهت: `IX`, `IO`, `XI`, `OI`, `II`, `OO`, `XO`, `OX`, `XX` و مقادیر قدیمی
`A_TO_B`, `B_TO_A`, `BOTH` (خودکار تبدیل می‌شوند).

## ۱۱. بررسی اینکه شمارش کار می‌کند

```bash
# خروجی زنده
curl -s $BASE/api/v1/counts -H "Authorization: Bearer $TOKEN"
# { "summary": {"in":1,"out":1,"total":2,"occupancy":0}, "per_camera": [...] }

# شمارنده‌ی یک دوربین
curl -s $BASE/api/v1/counts/camera/1 -H "Authorization: Bearer $TOKEN"

# آخرین رویدادها
curl -s "$BASE/api/v1/counts/events?limit=10" -H "Authorization: Bearer $TOKEN"

# آمار امروز
curl -s "$BASE/api/v1/counts/stats?today=true" -H "Authorization: Bearer $TOKEN"

# تکی‌فریم / ویدیوی زنده (توکن می‌تواند در query باشد)
curl -s "$BASE/api/v1/cameras/1/snapshot?token=$TOKEN" -o frame.jpg
# در مرورگر: http://127.0.0.1:8000/api/v1/cameras/1/stream?token=<TOKEN>
```

WebSocket (شمارش زنده):

```javascript
const socket = new WebSocket("ws://127.0.0.1:8000/api/v1/ws/counts?token=<TOKEN>");
socket.onmessage = (e) => console.log(JSON.parse(e.data));
```

اگر شمارشی ثبت نمی‌شود: `/health` را چک کن (`detector_available: true`؟)، سپس مطمئن شو
خط واقعاً روی مسیر عبور افراد است و جهت آن `XX` نیست.

## ۱۲. گزارش و خروجی

در رابط وب: **Reports** (فیلتر تاریخ شمسی/دوربین/جهت، تجمیع ساعتی…ماهانه).

```bash
curl -s "$BASE/api/v1/reports/summary?interval=day" -H "Authorization: Bearer $TOKEN"
curl -s "$BASE/api/v1/reports/export?format=csv"   -H "Authorization: Bearer $TOKEN" -o report.csv
curl -s "$BASE/api/v1/reports/export?format=excel" -H "Authorization: Bearer $TOKEN" -o report.xlsx
curl -s "$BASE/api/v1/reports/export?format=pdf"   -H "Authorization: Bearer $TOKEN" -o report.pdf
```

## ۱۳. کاربران و نقش‌ها

- `admin` — همه‌چیز + مدیریت کاربران و API key.
- `operator` — مدیریت دوربین/زون و گزارش‌ها.
- `viewer` — فقط مشاهده.

**Users** در رابط وب (یا `POST /api/v1/users`) و برای کلاینت ماشینی:

```bash
curl -s -X POST $BASE/api/v1/users/api-keys \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"name":"integration"}'
# کلید فقط یک‌بار در پاسخ برمی‌گردد: pcc_...

curl -s $BASE/api/v1/cameras -H "X-API-Key: pcc_..."
```

## ۱۴. مستندات تعاملی API

- `http://127.0.0.1:8000/docs` — Swagger UI
- `http://127.0.0.1:8000/redoc`
- `http://127.0.0.1:8000/openapi.json`
- `http://127.0.0.1:8000/health`

برای احراز در Swagger: `POST /api/v1/auth/login` را اجرا کن، سپس دکمه‌ی **Authorize** و
`Bearer <access_token>`.

## ۱۵. دیتابیس: SQLite یا PostgreSQL

پیش‌فرض SQLite است (`data/people_counter.db`) و هیچ کاری لازم ندارد.

برای PostgreSQL:

```bash
pip install "psycopg[binary]"
createdb people_counter
```

```env
PCC_DATABASE_URL=postgresql+psycopg://people:secret@localhost:5432/people_counter
```

```bash
alembic upgrade head
```

> مسیر `sqlite:///...` را با مسیر مطلق ویندوزی بنویس (مثل `sqlite:///C:/.../db.sqlite`)،
> فرم `/c/...` در Git Bash به مسیر معتبر تبدیل نمی‌شود.

## ۱۶. عیب‌یابی سریع

| نشانه | علت رایج | کار |
| ----- | -------- | --- |
| `/health` → `detector_available: false` | وزن مدل نیست یا `torch/ultralytics` نصب نیست | مرحله‌ی ۴ و ۲ |
| هیچ شمارشی ثبت نمی‌شود | خط روی مسیر افراد نیست، جهت `XX`، یا `PCC_CONFIDENCE` بالا | خط/جهت را چک کن، `PCC_CONFIDENCE=0.25` |
| دوربین `reconnecting` | رمز/مسیر RTSP غلط یا پورت بسته | `POST /cameras/{id}/test` |
| `Address already in use` | پورت ۸۰۰۰ اشغال است | `--port 8080` یا `PCC_API_PORT` |
| صفحه‌ی وب باز نمی‌شود ولی API کار می‌کند | نه `web-ui/dist` هست نه Node.js | مرحله‌ی ۶ یا نصب Node.js |
| UI dev بالا می‌آید اما داده نمی‌آید | dev proxy روی `127.0.0.1:8000` تنظیم است | API را همان پورت ۸۰۰۰ اجرا کن، یا `VITE_API_URL`/`vite.config.ts` را عوض کن |
| `429 Too many login attempts` | محدودیت ۱۰ ورود در دقیقه | یک دقیقه صبر یا `PCC_RATE_LIMIT_LOGIN_PER_MINUTE` |
| `401 Invalid or expired token` | توکن منقضی شده (۶۰ دقیقه) | دوباره لاگین یا `PCC_ACCESS_TOKEN_MINUTES` |
| دوربین‌ها بعد از تغییر `PCC_SECRET_KEY` خطا می‌دهند | رمزهای ذخیره‌شده با کلید قبلی رمز شده‌اند | رمز دوربین‌ها را دوباره وارد کن |

لاگ‌ها: `logs/people_counter.log` (JSON، چرخشی) و خروجی کنسول.

## ۱۷. اجرای تست‌ها و کیفیت کد

```bash
python -m pytest                  # کل مجموعه
python -m pytest -q tests/test_counter.py -v
python -m ruff check app tools tests
python tools/compile_check.py     # بررسی سینتکس همه‌ی فایل‌ها
```

تست واقعی مدل (اختیاری، بعد از مرحله‌ی ۴ و ۵):

```bash
python -m app.tools.sample_data
python -m pytest tests/test_integration_model.py -v
```

دود تست کامل سرور واقعی (REST + MJPEG + WebSocket + شمارش):

```bash
python tools/api_smoke.py
```

## ۱۸. اجرای دائمی (اختیاری)

### Linux — systemd

```ini
# /etc/systemd/system/peoplecounter.service
[Unit]
Description=People Counter API
After=network-online.target

[Service]
WorkingDirectory=/opt/peoplecounter
Environment=PCC_API_HOST=0.0.0.0
Environment=PCC_API_PORT=8000
ExecStart=/opt/peoplecounter/.venv/bin/python -m app --no-web
Restart=always
User=peoplecounter

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now peoplecounter
sudo journalctl -u peoplecounter -f
```

### Windows — در پس‌زمینه (NSSM)

```cmd
nssm install PeopleCounter "C:\path\to\.venv\Scripts\python.exe" "-m app --no-web"
nssm start PeopleCounter
```

بعد از هر بار ری‌استارت، دیتابیس و تنظیمات حفظ می‌شوند؛ دوربین‌های `enabled` خودکار
دوباره وصل می‌شوند.

## ۱۹. ساخت فایل اجرایی (اختیاری)

روی ویندوز ساده‌ترین راه، دوبار کلیک روی یکی از این دو فایل است:

- `build_windows.bat` → `dist\PeopleCounter\` (پوشه، اجرای سریع‌تر)
- `build_windows_onefile.bat` → `dist\PeopleCounter.exe` (یک فایل قابل حمل)

یا دستی:

```bash
cd web-ui && npm install && npm run build && cd ..
pip install pyinstaller
pyinstaller build_exe.spec            # یا build_exe_onefile.spec
dist\PeopleCounter\PeopleCounter.exe                    # ویندوز: پنجره‌ی گرافیکی
dist\PeopleCounter\PeopleCounter.exe --no-web            # ویندوز: بدون پنجره
./dist/PeopleCounter/PeopleCounter --no-web              # Linux / macOS
```

خروجی، همان **لانچر گرافیکی + سرور** است: با دوبار کلیک پنجره باز می‌شود، پورت
می‌گیرد و سرور را داخل همان فرآیند بالا می‌آورد (روی ماشین هدف نه پایتون لازم است
نه `.venv`). `data/`، `logs/`، `reports/` و `.env` کنار خودِ فایل اجرایی ساخته
می‌شوند و بیلد رابط وب + فونت داخل بسته است.

اگر وزن مدل هنگام بیلد در `data/models/yolov8n.pt` باشد، داخل بسته هم می‌رود؛
وگرنه بعد از بیلد آن را در `dist\PeopleCounter\data\models\` بگذار.

---

## چک‌لیست نهایی

- [ ] `python -c "import fastapi, cv2"` بدون خطا
- [ ] `.env` ساخته و `PCC_SECRET_KEY` عوض شده
- [ ] `data/models/yolov8n.pt` موجود است
- [ ] `python -m app` بالا می‌آید و `http://127.0.0.1:8000/health` → `status: ok` و `detector_available: true`
- [ ] ورود `admin` انجام و رمز عوض شد
- [ ] دوربین ساخته و «Test connection» سبز است
- [ ] خط/ناحیه رسم شد و `GET /api/v1/counts` عدد می‌دهد
