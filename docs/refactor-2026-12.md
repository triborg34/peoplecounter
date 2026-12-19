# گزارش رفکتور — حذف رابط دسکتاپ Qt و بازسازی لایه‌ها

کامیت: `686771c` — `refactor: drop the Qt desktop shell, make the project API-first`
تاریخ: ۲۰۲۶/۱۲/۱۹ · دامنه: کل پروژه (`app/`, `tests/`, `tools/`, `web-ui/`, ریشه)

---

## ۱. خلاصه

| مورد | قبل | بعد |
| ---- | --- | --- |
| رابط کاربری | دسکتاپ PyQt6 **و** دو نسخه وب (`frontend/` و `web-ui/`) | فقط وب (`web-ui/`) |
| نقطه ورود | `python -m app.main` (GUI) و `python -m app.server` | `python -m app` |
| لایه‌ها | engine / gui / api | engine / api / services / db |
| وابستگی سنگین UI | `PyQt6`, `pyqtgraph` | هیچ |
| تست‌ها | ۵۷ قبول + ۱ رد شده (GUI) | ۹۷ قبول + ۱ skip |
| خطوط پایتون (`app/`) | ۹٬۹۳۸ | ۶٬۸۷۴ |

مجموع کامیت: **۱۱۲ فایل، ۱٬۷۲۶ خط افزوده، ۱۴٬۳۹۷ خط حذف‌شده.**

نکته‌ی مهم: رابط دسکتاپ با **PyQt6** نوشته شده بود (نه PySide)؛ همان حذف شد.

---

## ۲. حذف‌شده‌ها

### ۲.۱ رابط دسکتاپ (Qt)

| فایل | خطوط | توضیح |
| ---- | ---- | ----- |
| `app/main.py` | ۷۵ | نقطه ورود دسکتاپ (QApplication، LoginDialog، MainWindow، signal handling) |
| `app/gui/main_window.py` | ۲۶۹ | پنجره اصلی و ناوبری |
| `app/gui/login_dialog.py` | ۱۳۱ | ورود به اپ دسکتاپ |
| `app/gui/live_view.py` | ۲۲۴ | شبکه‌ی کاشی‌های ویدیوی زنده |
| `app/gui/camera_tile.py` | ۱۱۵ | کاشی تک دوربین |
| `app/gui/camera_dialog.py` | ۲۷۵ | دیالوگ افزودن/ویرایش دوربین |
| `app/gui/cameras_page.py` | ۲۳۵ | صفحه‌ی دوربین‌ها |
| `app/gui/zone_editor.py` | ۷۹۳ | ویرایشگر گرافیکی خط/ناحیه روی QGraphicsView |
| `app/gui/zones_page.py` | ۸۷ | صفحه‌ی خطوط و نواحی |
| `app/gui/reports_page.py` | ۲۶۵ | گزارش‌ها با pyqtgraph |
| `app/gui/users_page.py` | ۲۷۸ | مدیریت کاربران |
| `app/gui/settings_page.py` | ۳۱۹ | تنظیمات + استارت/استاپ API داخلی |
| `app/gui/bridge.py` | ۹۷ | پل سیگنال‌های Qt به موتور |
| `app/gui/theme.py` | ۳۴ | اعمال QSS |
| `app/gui/__init__.py`, `resources/style_dark.qss`, `resources/style_light.qss` | ۷۳ | پکیج و استایل‌ها |
| `tests/test_gui.py` | ۳۱۱ | تست‌های offscreen رابط دسکتاپ |
| `tools/gui_smoke.py` | ۱۰۵ | اسکرین‌شات دودی از صفحات GUI |

### ۲.۲ رابط وب نسخه‌ی اول

`frontend/` (۲۵ فایل، ~۱۲٬۵۰۰ خط شامل `package-lock.json`) حذف شد. `web-ui/README.md`
خودش نوشته بود که `web-ui` نسخه‌ی دوم است، `app/webui.py` هم فقط `web-ui` را سرو
می‌کرد؛ پس `frontend/` کد مرده بود. بازیابی در صورت نیاز:

```bash
git show 5317474 --stat        # آخرین کامیت frontend/
git checkout 686771c^ -- frontend/
```

### ۲.۳ کد و کانفیگ مرده

| مورد | جای حذف | دلیل |
| ---- | ------- | ---- |
| `PCC_API_ENABLED` / `api_enabled` | `app/config.py`, `.env.example` | API دیگر «قابل خاموش‌کردن داخل GUI» نیست؛ خود پروژه API است |
| `scheduled_reports`, `scheduled_report_interval_h` | `app/config.py` | هیچ کدی از آن‌ها استفاده نمی‌کرد |
| `get_database()` / `set_database()` | `app/db/session.py` | singleton سراسری بدون مصرف‌کننده |
| `Direction`, `LineDirection`, `CameraRuntimeInfo` | `app/engine/types.py` | سه value object بدون استفاده (۳۴ خط) |
| `verify_api_key()` | `app/services/auth.py` | احراز API key با مقایسه‌ی هش در کوئری انجام می‌شود |
| `daily_totals()`, `INTERVALS` | `app/services/reports.py` | بدون مصرف‌کننده |
| `SOURCE_MODES` | `app/services/cameras.py` | بدون مصرف‌کننده |
| `split_direct_url()` | `app/services/cameras.py` | پوشش نازک روی `parse_source` |
| `LEGACY_LINE_DIRECTIONS` (re-export) | `app/api/v1/schemas.py` | منبع اصلی به `app/engine/directions.py` منتقل شد |
| importهای بی‌استفاده | ۲۵ مورد در ۱۸ فایل | با `ruff --select F` |

---

## ۳. ساختار جدید

```text
app/
  __main__.py          ← جدید: python -m app
  server.py            ← بازنویسی: تنها نقطه ورود + EmbeddedApiServer
  webui.py             ← بازنویسی: mount استاتیک + dev server
  config.py            ← پاک‌سازی تنظیمات مرده
  bootstrap.py, crypto.py, logging_setup.py
  engine/
    directions.py      ← جدید: تنها منبع حقیقت برای جهت خط
    camera_manager.py, camera_worker.py, rtsp.py, detector.py,
    tracker.py, counter.py, annotator.py, event_queue.py,
    runtime.py, sources.py, shutdown.py, types.py
  api/
    app.py             ← کارخانه‌ی FastAPI (نسخه و system از سرویس‌ها)
    deps.py, ws_manager.py
    v1/schemas.py, v1/routers/{auth,users,cameras,zones,counts,reports,ws}.py
  services/
    stats.py           ← جدید: آمار زنده و Aggregation
    system.py          ← جدید: CPU/RAM/Disk
    cameras.py         ← بازنویسی: payload mapping + stream + MJPEG
    reports.py         ← بازنویسی: تک‌پاس
    auth.py, audit.py, export.py, webhooks.py
  db/                  models, session, migrations (Alembic)
  tools/               sample_data (ویدیوی نمونه)
tests/                 ۱۰ فایل
tools/                 api_smoke, compile_check
web-ui/                React + Vite (تنها UI)
docs/                  همین سند
```

---

## ۴. ماژول‌های جدید

### `app/engine/directions.py` (۸۹ خط)

قبلاً سه جا مستقل از هم «جهت خط» را تفسیر می‌کردند: `CountingEngine._line_direction`
(با `if/elif`)، `schemas._normalise_direction` (با دیکشنری legacy) و
`annotator._parse_line_slots` (با یک دیکشنری سوم). هر سه حذف و به این ماژول منتقل شدند.

```python
CROSS_A_TO_B, CROSS_B_TO_A      # نحوه‌ی عبور
LEGACY_DIRECTIONS               # A_TO_B→IX, BOTH→IO, BOTH_OUT→OI, ...
normalise(value) -> "IO"        # ValueError برای مقدار ناشناخته (برای 422 در API)
slots(value) -> ("IN","OUT")    # هرگز exception نمی‌دهد؛ ناشناخته → BOTH
meaning_for(direction, movement) -> "IN" | "OUT" | None
```

مصرف‌کننده‌ها: `engine/counter.py`, `api/v1/schemas.py`, `engine/annotator.py`.

### `app/services/stats.py` (۱۷۸ خط)

منطق ۲۲۷ خطی `routers/counts.py` به سرویس منتقل شد:

```python
INTERVALS, TODAY_FORMAT, MAX_LAST_EVENTS
window_start(interval, today, now)   # naive-UTC، «امروز» = نیمه‌شب محلی
group_format(interval, today)
count_statistics(session, interval, camera_id, zone_id, today, now) -> dict
last_event_per_camera(session, limit)
live_counts(session, per_camera) -> list[dict]
```

### `app/services/system.py` (۵۲ خط)

بلوک ۳۵ خطی psutil داخل `api/app.py` → `hardware_snapshot()` با fallback مستقل برای
هر متریک (CPU/RAM/Disk) تا خطای یک بخش کل endpoint را ۵۰۰ نکند.

### `app/__main__.py` (۹ خط)

`python -m app` ≡ `python -m app.server`.

---

## ۵. تغییر فایل به فایل

| فایل | +/− | تغییر |
| ---- | --- | ----- |
| `app/server.py` | +۶۳/−۵۲ | `create_server_app()` جدید؛ حذف صحبت‌های GUI؛ `EmbeddedApiServer` با `List[threading.Event]`، `_pending_ws_loops`/`_wake_ws_loops` و توضیح «caller مالک runtime است»؛ `run_server` همیشه `launch_webui` را صدا می‌زند |
| `app/webui.py` | +۳۳/−۳۱ | `web-ui/dist` **همیشه** mount می‌شود؛ `--no-web`/`PCC_WEB_UI=off` فقط dev server و مرورگر را خاموش می‌کند؛ `Path.is_relative_to` جای مقایسه‌ی رشته‌ای برای جلوگیری از path traversal؛ `FALSY` و `DEFAULT` ثابت شدند |
| `app/engine/runtime.py` | +۵۴/−۷۴ | `camera_url()` حالا فقط `services.cameras.camera_stream_url` را صدا می‌زند (حذف ~۴۰ خط کپی)؛ `_zone_specs()` جدا شد؛ importهای `db.models` به بالای فایل؛ `started` property عمومی جای `_started`؛ `camera_ids` روتر جای دسترسی به `counter._totals` |
| `app/engine/counter.py` | +۲۹/−۷۴ | `print("[LINE-CROSSING]…")` روی هر عبور → `log.debug`؛ `_line_direction` واگذار به `directions.meaning_for`؛ property `camera_ids`؛ `__all__`؛ حذف `return None` غیرقابل‌رسید در `classify_sides` |
| `app/engine/annotator.py` | +۳/−۲۱ | `_parse_line_slots` واگذار به `directions.slots` (حذف دیکشنری موازی) |
| `app/engine/camera_manager.py` | +۱۴/−۹ | `CountingEngine` با `cooldown_s` و `min_displacement` از تنظیمات؛ نام دوربین به `draw_frame` و به `CountEvent.camera_name` می‌رسد |
| `app/engine/camera_worker.py` | +۴/−۱ | `CAP_PROP_BUFFERSIZE` از `PCC_CAPTURE_BUFFER_SIZE`؛ پاس دادن `buffer_size` به `FreshestFrame` |
| `app/engine/rtsp.py` | +۵/−۳ | پارامتر `buffer_size` در `FreshestFrame`؛ تایپ `on_status: Callable[[str], None]` |
| `app/engine/types.py` | −۳۴ | حذف سه کلاس بی‌مصرف |
| `app/config.py` | +۴/−۷ | حذف تنظیمات مرده؛ حفظ `capture_buffer_size` و حالا واقعاً استفاده‌شده |
| `app/api/app.py` | +۱۳/−۴۳ | نسخه از `app.__version__`؛ حلقه‌ی `include_router`؛ `hardware_snapshot()` از سرویس؛ `engine_runtime.started` |
| `app/api/deps.py` | +۱۳/−۹ | `utcnow` در سطح ماژول؛ حذف خط مرده‌ی `record.last_used_at = None`؛ docstring برای `_user_from_api_key`؛ `get_db` ساده‌تر |
| `app/api/v1/routers/cameras.py` | +۹۰/−۱۷۵ | همه‌ی mapping پیلود/آپدیت به سرویس منتقل شد؛ `_get_camera_or_404`؛ `Depends(get_runtime)` جای `request.app.state.runtime`؛ `mjpeg_frames` از سرویس؛ ثابت‌های هدر/mediatype |
| `app/api/v1/routers/counts.py` | +۴۳/−۱۸۷ | آمار و live از `services.stats`؛ endpointهای `/stats`, `/live`, `/events`, `/reset` بدون تغییر مسیر/شکل خروجی |
| `app/api/v1/routers/reports.py` | +۱۳/−۱۳ | **import جاافتاده‌ی `HTTPException`**؛ حذف پارامتر بی‌مصرف `request`؛ `filters.start/end` حالا ISO یا `null` (قبلاً رشته‌ی `"None"`) |
| `app/api/v1/routers/ws.py` | +۱۸/−۲۳ | ترتیب import درست (قبلاً `a_wait_event` بالای importها بود)؛ `_wait_stop` + `STOP_POLL_S`؛ حذف importهای بی‌مصرف |
| `app/api/v1/routers/zones.py` | +۳/−۳ | `points_json()` سرویس جای `json.dumps` تکراری |
| `app/api/v1/schemas.py` | +۶/−۳۳ | اعتبارسنجی جهت با `directions.normalise` (پیام خطای یکسان با قبل) |
| `app/services/cameras.py` | +۱۶۳/−۲۶ | `camera_stream_url`, `test_connection`, `mjpeg_frames`, `apply_camera_payload`, `apply_camera_changes`, `points_json`, `CameraPayloadError`, و ثابت‌های `MODE_*`/`SOURCE_*`/`DEFAULT_RTSP_PORT` |
| `app/services/reports.py` | +۱۲۶/−۵۳ | `summarise()` تک‌پاس (totals + timeseries + by_camera + by_target + peak_hours + events با یک کوئری)؛ `_add/_empty_counts/_camera_names/_event_row` |
| `app/services/auth.py` | +۱/−۶ | حذف `verify_api_key` |
| `app/services/export.py` | +۱/−۲ | حذف importهای بی‌مصرف |
| `app/db/session.py` | −۱۴ | حذف singleton‌های بدون مصرف |
| `app/db/migrations/env.py` | +۶/−۷ | استفاده از `_make_engine` برنامه (ساخت پوشه‌ی SQLite + pragma + pool) |
| `app/db/models.py` | +۱/−۱ | فقط اصلاح کامنت مرجع (`engine.directions`) |
| `app/bootstrap.py` | +۲/−۱ | `Optional[Settings]` در امضا |
| `app/crypto.py` | +۱/−۰ | **import جاافتاده‌ی `Optional`** |
| `app/engine/__init__.py`, `shutdown.py`, `detector.py`, `event_queue.py`, `tracker.py`, `ws_manager.py`, `api/v1/routers/users.py`, `tests/*` | ±۱ تا ۴ | حذف import بی‌مصرف و اصلاح docstring |
| `requirements.txt` | +۲/−۴ | −`PyQt6` −`pyqtgraph` +`psutil` +`ruff` |
| `build_exe.spec` | +۸/−۶ | ورودی `app/__main__.py`، `console=True`، `datas=[web-ui/dist]`، exclude برای PyQt/PySide، `psutil` در hiddenimports |
| `pyproject.toml` | +۱۳/−۰ | تنظیمات ruff (line-length ۱۲۰، `F`/`E9`/`I`، per-file-ignores برای tests) |
| `.gitignore` | +۴/−۲ | +`.venv-*/` +`.ruff_cache/` +`web-ui/dist/` −`frontend` |
| `.env.example` | +۹/−۳ | −`PCC_API_ENABLED`، +بخش `camera workers`، توضیح جدید `PCC_WEB_UI` |
| `README.md` | +۲۸۳/−۲۶۲ | بازنویسی کامل برای پروژه‌ی API-first (بدون دسکتاپ) + جدول endpointها با `/counts/stats`, `/counts/live`, `/system/hardware` |
| `web-ui/README.md` | +۳/−۴ | حذف اشاره به نسخه‌ی اول (`../frontend`) |
| `tools/compile_check.py` | +۳۶/−۱۳ | حذف مسیر هاردکد `D:/pro`، ریشه از محل فایل، skip پوشه‌های venv/build، `exit code` |

---

## ۶. باگ‌هایی که در مسیر رفع شد

| # | محل | مشکل | رفع |
| - | --- | ---- | --- |
| ۱ | `routers/reports.py` | `HTTPException` import نشده بود → فرمت نامعتبر = ۵۰۰ به‌جای ۴۰۰ | import + تست `test_export_rejects_an_unknown_format` |
| ۲ | `crypto.py` | `Optional` import نشده بود (با `from __future__` پنهان می‌ماند تا زمان `get_type_hints`) | import شد |
| ۳ | `db/migrations/env.py` | `alembic upgrade head` روی SQLite موجود نبودن پوشه → `unable to open database file` | `_make_engine` برنامه استفاده می‌شود |
| ۴ | `engine/camera_manager.py` | `PCC_COUNTING_COOLDOWN_S` و `PCC_COUNTING_MIN_DISPLACEMENT` نادیده گرفته می‌شدند (default هاردکد) | پاس دادن از `settings` + تست `test_counting_engine_uses_the_configured_cooldown` |
| ۵ | `engine/camera_worker.py`, `rtsp.py` | `PCC_CAPTURE_BUFFER_SIZE` بی‌اثر بود (عدد `1` هاردکد) | از تنظیمات |
| ۶ | `engine/counter.py` | `print("[LINE-CROSSING] …")` روی **هر** عبور (لاگ همیشه روشن، فایل‌های لاگ پر) | `log.debug` |
| ۷ | `engine/camera_manager.py` | `draw_frame(..., camera_name=...)` هرگز پاس نمی‌شد → هدر فریم خالی | نام دوربین پاس می‌شود |
| ۸ | `app/webui.py` | با `--no-web` بیلد آماده هم سرو نمی‌شد | mount استاتیک مستقل از dev-launcher |
| ۹ | `services/cameras.py` ↔ `engine/runtime.py` | دو کپی از منطق ساخت URL استریم (احتمال واگرایی رمزها) | یک تابع مشترک |
| ۱۰ | `counter/annotator/schemas` | سه پیاده‌سازی مستقل تفسیر جهت خط | `engine/directions.py` + تست هم‌ارزی |
| ۱۱ | `tools/compile_check.py` | مسیر هاردکد `D:/pro` | قابل اجرا برای هر کلون |

---

## ۷. تغییرات ناسازگار (breaking)

اگر کدی بیرون از این ریپو به پروژه وصل است:

1. `python -m app.main` حذف شد → `python -m app`.
2. `app.gui` و `app.main` دیگر وجود ندارند؛ `tests/test_gui.py` و `tools/gui_smoke.py` هم.
3. پوشه‌ی `frontend/` حذف شد.
4. `EngineRuntime._started` → `EngineRuntime.started` (property عمومی).
5. حذف‌شده‌ها: `services.auth.verify_api_key`, `services.reports.daily_totals` و
   `services.reports.INTERVALS`, `db.session.get_database/set_database`,
   `engine.types.{Direction,LineDirection,CameraRuntimeInfo}`,
   `services.cameras.split_direct_url`, `schemas.LEGACY_LINE_DIRECTIONS`.
6. اعداد معتبر env: `PCC_API_ENABLED`, `PCC_SCHEDULED_REPORTS*` حذف شدند.
7. معنای `--no-web` / `PCC_WEB_UI=off` محدودتر شد: بیلد استاتیک همچنان سرو می‌شود.
8. `/api/v1/reports/summary` → `filters.start` و `filters.end` حالا `ISO` یا `null`
   هستند (قبلاً رشته‌ی `"None"`). بقیه‌ی کلیدها و شکل خروجی تغییر نکرده‌اند.
9. `FreshestFrame(...)` پارامتر اختیاری `buffer_size` گرفت (سازگار با قبل).

**اسکیمای دیتابیس تغییر نکرده است** — هیچ migration جدیدی لازم نیست.

---

## ۸. تست‌ها

| فایل | وضعیت | پوشش |
| ---- | ----- | ---- |
| `tests/test_directions.py` | جدید (۶۸ خط) | همه‌ی مقادیر legacy، رد مقدار ناشناخته، هم‌ارزی counter/schema/annotator |
| `tests/test_reports.py` | جدید (۱۴۶ خط) | `summarise` تک‌پاس و هم‌خوانی با helperهای تک‌کاره، `max_events`، `count_statistics` و پنجره‌ی زمانی، `window_start` برای «امروز»، ۴۲۲ برای interval نامعتبر، ۴۰۰ برای فرمت خروجی ناشناخته، پیش‌فرض CSV |
| `tests/test_webui.py` | جدید (۵۷ خط) | `web_ui_enabled`، no-op نبودن بیلد، سرو SPA + asset + deep link + اولویت `/health` و `/api` |
| `tests/test_engine_config.py` | جدید (۵۲ خط) | رسیدن تنظیمات شمارش به `CountingEngine` و `EngineRuntime` |
| `tests/test_gui.py` | حذف | — |

اجرا:

```bash
python -m pytest              # 97 passed, 1 skipped
python -m ruff check app tools tests   # All checks passed
python tools/compile_check.py          # checked files, errors: 0
```

`1 skipped` = `tests/test_integration_model.py` که به ویدیوی نمونه و مدل واقعی YOLO
نیاز دارد (`python -m app.tools.sample_data`).

### بررسی‌های دستی که انجام شد

- سرور واقعی: `/health`, `/docs`, `/openapi.json`, `/redoc`, login، ساخت دوربین در
  هر سه حالت (`manual`/`url`/`file`)، PATCH، تداخل نام (۴۰۹)، حالت manual بدون host
  (۴۰۰)، `/counts`, `/counts/live`, `/counts/stats`, `/reports/summary`, export
  PDF، سرو SPA و ۴۰۴ JSON برای مسیر ناشناخته‌ی API.
- `npm install && npm run build` در `web-ui` (۱۸۵۲ ماژول، بدون خطا).
- `alembic upgrade head` روی دیتابیس تازه: ۹ جدول ساخته شد.

### آنچه تست نشد

- تشخیص واقعی YOLO / ByteTrack (در محیط ساخت، `torch` و `ultralytics` نصب نبود) و
  در نتیجه `tools/api_smoke.py` با فریم واقعی.
- استریم MJPEG و WebSocket با کلاینت مرورگر واقعی.
- ساخت exe با PyInstaller، و اجرا روی PostgreSQL.

---

## ۹. بازگشت

```bash
git revert 686771c              # خنثی‌کردن کامل کامیت
git checkout 686771c^ -- app/gui app/main.py   # بازگردانی فقط بخش دسکتاپ
```

---

## ۱۰. کارهای بعدی پیشنهادی

1. نصب کامل `requirements.txt` (با torch) و اجرای `tools/api_smoke.py` برای پوشش
   واقعی MJPEG/WebSocket/شمارش.
2. CI: `pytest` + `ruff` + `compile_check` روی هر push (GitHub Actions).
3. تست بار روی `/counts/stats` و `/reports/summary` با چند صد هزار ردیف
   `count_events` (الان `summarise` یک اسکن کامل دارد؛ در صورت نیاز aggregation در SQL).
