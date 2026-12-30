# ONYX — الكومبايلر يمنع الغلطة

<p align="center"><img src="logo.png" alt="ONYX silver falcon logo" width="180"></p>

**ONYX لغة برمجة بسهولة Python، عقودها مثبتة وقت الترجمة،
وأخطاؤها بالعربي والإنجليزي مع الإصلاح المقترح.**

الفكرة اللي اتبنت عليها: الغلطة تتمنع قبل ما البرنامج يشتغل،
لا تتكشف بعد ما يوصل للمستخدم. الفكرة دي مصدر إلهامها لغة
**Rattle** (https://github.com/anthropics/rattle) — باعتراف
صاحب المشروع، مش اختراع ONYX. اللي
بنبنيه هنا تنفيذها: عقود `requires/ensures` مثبتة فعلًا وقت
الترجمة، اختبارات مدمجة إجبارية قبل كل بناء، صفر فرق صامت عن
Python في حدود المقارنة التفاضلية الحالية (191 حالة، لا ادعاء
مطلقًا لكل برنامج)، وسهولة Python من أول سطر. الهدف كشف الخطأ وإفشال
البناء بدل تمريره بصمت — لا ادعاء منع كل خطأ منطقي، ولا لقب
«الأسرع».

## شكلها

```python
def withdraw(balance: int, amount: int) -> int:
    requires amount > 0
    requires amount <= balance
    ensures result >= 0
    ensures result == balance - amount
    return balance - amount

test "withdraw subtracts the amount":
    assert withdraw(100, 30) == 70

balance = withdraw(250, 70)
print(f"balance = {balance}")
```

العقد هنا مش تعليق ولا فحص بيشتغل كل مرة: المترجم يثبته وقت
الترجمة فيشيل فحصه من الكود المولّد، ولو مقدرش يثبته يفضل
الفحص runtime ويقولك في تقرير البناء إنه غير مثبت وليه، ولو
العقد مكسور أصلًا يفشل البناء ويعرض مثالًا مضادًا بقيم فعلية.
نطاق الإثبات الحالي معلن ومحدود: عقود `int`/`bool` بلا حلقات
وحساب خطي وoverflow الـi64 محسوب؛ برّه النطاق يفضل الفحص
runtime معلنًا في التقرير، لا حذف صامت. والاختبار المدمج
يشتغل إجباريًا قبل كل بناء؛ فشله يفشل البناء، ومفيش خيار
تخطي أصلًا — لا علم ولا وضع يلغي الاختبارات.

- نحو Pythonي بمسافة بادئة، ملفات `.onx` والأمر `onx`.
- أنواع وسائط الدوال إجبارية، والباقي يُستنتج؛ الخلط الصامت
  بين الأنواع مرفوض برسالة تقول الإصلاح.
- أخطاء قيم `result[T]` يجب التعامل معها على كل مسار؛
  تجاهلها صامتًا مرفوض وقت الترجمة.
- أي تركيب غير مدعوم يُرفض صراحة بسطر وعمود وإصلاح مقترح
  عربي/إنجليزي — لا كود غلط بصمت.
- `ui App:` واجهة إعلانية بحالة وأفعال بنفس اللغة ونفس
  الملف (شوف `examples/counter.onx`)؛ توليدها الحالي ويب
  انتقالي موثق، والمحرك الأصلي هدف لاحق في الخطة.

## الحالة بصدق

الخطة إنجازات 0–6، كل إنجاز يقفل بتشغيل فعلي ومراجعة مستقلة
قبل بدء اللي بعده ([`PLAN.md`](PLAN.md)). اللي تحت لقطة
مؤرخة 2026-12-30 وستتقادم؛ المرجع الحي دائمًا `PLAN.md`:

- **إنجازات 0 و1 و2 و3 و4 مقفلة `VERIFIED_SUCCESS`:** صفر فرق
  صامت عن CPython في مقارنة تفاضلية 191 حالة، frontend خاص
  بلا Python `ast` وfuzz ‏100 ألف مدخل بلا انهيار، أول عقد
  مثبت وقت الترجمة، برنامج حقيقي 915 سطرًا في 4 ملفات
  (`examples/study_tasks/`) بمكتبة قياسية صغيرة كل دالة فيها
  بعقد واختبار (22/22)، وسرعة قريبة من Rust (إنجاز 4،
  أرقامه تحت).
- **إنجاز 4 (سرعة قريبة من Rust) مقفل `VERIFIED_SUCCESS`**
  (2026-12-30، مراجعات مستقلة أخيرة نظيفة وCI ويندوز أخضر
  [run 52657949147](https://github.com/m08981595-max/onyx-lang/actions/runs/52657949147)
  على commit `8a71544`). أرقامه الخام (median من 7 تشغيلات،
  آلة واحدة وخمسة أحمال لكل نظام):
  [`benchmarks/RESULTS-linux.md`](benchmarks/RESULTS-linux.md)
  — compute ‏1.02x وlists ‏1.03x وstructs ‏0.99x وstrings
  ‏1.09x مقابل Rust اليدوي، وallocation ‏0.53x في هذا الحمل
  وحده؛ و
  [`benchmarks/RESULTS-windows.md`](benchmarks/RESULTS-windows.md)
  (Windows Server CI، التقرير الخام الكامل في سجل الـrun) —
  compute ‏0.202 مقابل 0.203 (1.00x)، strings ‏0.028 مقابل
  0.029 (0.97x)، lists ‏0.128 مقابل 0.129 (0.99x)،
  allocation ‏0.108 مقابل 0.154 (0.70x في هذا الحمل وحده)،
  structs ‏0.042 مقابل 0.041 (1.01x). يعني كل حمل على
  النظامين داخل هدف «لا أبطأ بأكثر من 20%» بلا تعديل
  الهدف، في حدود الآلتين والأحمال الخمسة وضجيجها.
  strings كانت ‏3.76x قبل تحليل هروب `split` المنفّذ
  دلوقتي: حين يثبت المترجم إن نتيجة `split` لا تهرب ولا
  تُعدَّل ولا يُكتب مصدرها بعدها، يولّد أجزاء مقترضة
  `Vec<&str>` بلا تخصيص لكل جزء ويعلنها في تقرير البناء
  (`borrowed split`)، وأي غموض يرجع للمسار المالك
  `list[str]` كما هو؛ قياسات ما بعد split حوالين
  ‏0.97–1.09x حسب النظام والتشغيل (وزمن بدء العملية جزء
  ظاهر عند ~0.02–0.03s). طريق Windows داخل CI يفضل خطّافًا
  مؤقتًا في آخر `tests/test_ui_js.py`، لأن workflow البعيد
  بلا خطوة قياس ولا خطوة اختبارات إنجاز 4 — هوية الدفع لا
  تستطيع تعديل `.github/workflows/*` ‏(403) — والخطّاف
  يشغّل `tests/test_milestone4.py` أولًا ثم مجموعة القياس
  ويطبع أرقام Windows الخام في سجل CI؛ عند دفع workflow
  بخطوتيه يُحذف الخطّاف و`tests/test_windows_benchmark.py`
  في نفس التغيير حتى لا يعملا مرتين. التفاصيل وحدود
  الأرقام في [`benchmarks/README.md`](benchmarks/README.md).
  قياس الحلقة الأصلي مقابل Rust وC++ وPython في
  [`BENCHMARK.md`](BENCHMARK.md).
- الحدود كما هي: المترجم يحوّل إلى Rust آمن بلا `unsafe` ثم
  `rustc -O`، فسقف السرعة Rust نفسه ولا backend أصلي بعد؛
  الواجهة توليد ويب انتقالي؛ لا مدير حزم ولا LSP ولا شبكة
  بعد (إنجاز 5)؛ والمجتمع صفر تقريبًا. التفاصيل وNOT YET في
  [`SPEC.md`](SPEC.md).

مقارنة موثقة المصادر مع لغة Blood من Anomaly — بنقاط قوتها
الحقيقية وحدودنا بصراحة — في [`COMPARISON.md`](COMPARISON.md).

الاسم **ONYX** نهائي بقرار عبد الله، مع معرفة إن فيه لغة
قائمة اسمها Onyx تترجم إلى WebAssembly (onyxlang.io).
التمييز العملي: الصقر الفضي، امتداد `.onx`، والأمر `onx`.
المستودع: https://github.com/m08981595-max/onyx-lang
والترخيص [MIT](LICENSE) بحقوق Abdullah Mohamed 2026.

## جرّبها

المتطلبات: Python 3 و`rustc` (في `~/.cargo/bin` أو على PATH).

```bash
git clone https://github.com/m08981595-max/onyx-lang
cd onyx-lang
# على Windows استعمل onx.cmd بدل ./onx في كل الأوامر تحت،
# مثال: onx.cmd run examples\hello.onx

# تشغيل مثال (الاختبارات المدمجة تشتغل إجباريًا الأول،
# وتقرير العقود يقول إيه اتثبت وإيه لسه)
./onx run examples/hello.onx
./onx run examples/contracts.onx
./onx run examples/milestone3.onx
./onx build examples/study_tasks/main.onx -o /tmp/study_tasks && /tmp/study_tasks help

# بناء ملف تنفيذي (وضع آمن: فحص overflow مفعّل)
./onx build examples/fib.onx -o /tmp/fib && /tmp/fib

# واجهة: ملف واحد فيه المنطق والعقود والاختبارات والواجهة
./onx build examples/counter.onx
# -> counter.html (مرحلة انتقالية موثقة؛ المحرك الأصلي هو الهدف)

# فحص الكود المولّد، والاختبارات المدمجة بس
./onx emit-rust examples/contracts.onx
./onx test examples/contracts.onx
```

إثبات Windows على GitHub Actions (`windows-latest` =
Windows Server، لا Windows 11 ولا جهاز شخصي) موثق في
`PLAN.md` عند كل إغلاق. حدّ الخطّاف المؤقت المذكور فوق:
بوابته (`win32` + `GITHUB_ACTIONS=true`) تعمل أيضًا على
runner ويندوز ذاتي الاستضافة (self-hosted) لا تستطيع
تمييزه من `windows-latest`، فوسم الـrunner في سجل CI هو
ما يحدد الآلة التي أنتجت الأرقام فعلًا، والتشغيل المحلي
المُجبر (`ONYX_WINDOWS_BENCH=1`) لا يدّعي أنه Windows
Server في سطر ختامه.

## الاختبارات والقياس

```bash
python3 -m unittest discover -s tests  # اختبارات المترجم كاملة (436 اختبارًا مكتشفًا بالعدّ، 2026-12-30)
python3 tools/differential.py          # مقارنة مع CPython: صفر فرق صامت في 191 حالة
python3 tools/fuzz_frontend.py         # fuzz: 100 ألف مدخل مشوّه
python3 tools/fuzz_contracts.py        # fuzz عقود بعقود واستدعاءات
python3 benchmarks/run_suite.py        # مجموعة قياس مقابل Rust يدوي
```

## الملفات

- `onx` / `onx.cmd` — الأمر الرسمي (build/run/test/emit-rust/emit-ui)
- `logo.png` — شعار الصقر الفضي
- `LICENSE` — رخصة MIT
- `onyx.py` — المترجم الداخلي (bootstrap) اللي `onx` بيندهه
- `frontend.py` — lexer/parser/IR خاص بلا Python `ast` (إنجاز 1)
- `verifier.py` — مُثبت العقود وقت الترجمة (إنجاز 2)
- `GRAMMAR.md` — مرجع نحو اللغة
- `examples/` — hello، fib، contracts، lists، counter (واجهة)،
  milestone3، و`study_tasks/` (برنامج حقيقي 915 سطرًا/4 ملفات
  بعدّ `wc -l` لملفات `.onx` الأربعة)
- `stdlib/` — مكتبة قياسية صغيرة بـONYX: nums، text، lists
  (22/22 دالة بعقد واختبار)
- `tests/` — اختبارات المترجم والمقارنة والتفاضلية والواجهة
- `benchmarks/` — مجموعة القياس وأرقامها الخام
- `PLAN.md` — خطة الإنجازات الحاكمة وأدلة إغلاق كل إنجاز
- `SPEC.md` — المواصفة والمقايضات وNOT YET
- `COMPARISON.md` — ONYX مقابل Blood، موثقة المصادر
- `BENCHMARK.md` — قياس الحلقة الأصلي بأرقامه الخام
