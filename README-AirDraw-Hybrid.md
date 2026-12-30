# AirDraw Ultimate Hybrid (Linux)

نسخه ترکیبی استودیوی حرفه‌ای دوبعدی و محیط هولوگرافیک سه‌بعدی با کنترل ژستی دو دست.

## نصب روی Ubuntu / Debian / Linux Mint

Python 3.9 تا 3.12 توصیه می‌شود:

```bash
sudo apt update
sudo apt install python3 python3-venv python3-pip python3-tk libgl1 libglib2.0-0 -y
mkdir -p ~/AirDrawHybrid
cd ~/Downloads
cp air_draw_hybrid.py requirements-hybrid.txt ~/AirDrawHybrid/
cd ~/AirDrawHybrid
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip setuptools wheel
.venv/bin/python -m pip install -r requirements-hybrid.txt
.venv/bin/python air_draw_hybrid.py
```

اگر دوربین اول کار نکرد:

```bash
.venv/bin/python air_draw_hybrid.py --camera 1
```

## کنترل با دست
- فقط انگشت اشاره بالا: نقاشی آزاد.
- کف دست باز: نمایش پالت شناور.
- مشت: پاک‌کن.
- علامت V: رفتن به شکل بعدی.
- شست رو به بالا: ذخیره PNG شفاف.
- دو دست با انگشت اشاره: تعیین اندازه و زاویه شکل؛ مکث حدود ۰٫۸ ثانیه برای ثبت.
- در حالت 3D، دو دست را به حالت pinch ببرید تا آخرین شیء را جابه‌جا، بزرگ/کوچک و چرخش آن را تغییر دهید.

## کلیدها
- `1..7`: رنگ، `D/E`: افزایش/کاهش ضخامت قلم
- `T`: شکل بعدی، `3`: حالت 2D/3D، `Y`: تقارن
- `L`: لایه بعدی، `J`: ذخیره پروژه چندلایه (PNG لایه‌ها + JSON)
- `S`: PNG شفاف، `B`: PNG با پس‌زمینه سفید
- `U/R`: Undo/Redo، `C`: پاک کردن لایه جاری و اشیای سه‌بعدی
- `Space`: پالت شناور، `V`: نمایش/مخفی‌کردن تصویر دوربین
- `P`: مکث، `M`: آینه‌ای‌کردن تصویر، `H`: راهنما، `Q`: خروج

## نکته‌های فنی
- محیط 3D شامل اشیای wireframe (مکعب، هرم و استوانه) با پرسپکتیو و چرخش سه‌محوره است؛ این نرم‌افزار جایگزین Blender یا CAD نیست.
- لایه‌ها و Undo/Redo در حافظه نگهداری می‌شوند؛ `J` فایل‌های لایه‌ها و اطلاعات اشیای 3D را ذخیره می‌کند. بارگذاری مجدد پروژه در این نسخه پیاده‌سازی نشده است.
- تشخیص ژست‌ها تقریبی است و به نور، زاویه دوربین و رو به دوربین بودن کف دست وابسته است.
