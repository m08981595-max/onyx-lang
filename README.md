# ONYX — الكومبايلر يمنع الغلطة

<p align="center"><img src="logo.png" alt="ONYX silver falcon logo" width="180"></p>

**ONYX لغة برمجة بسهولة Python، عقودها مثبتة وقت الترجمة،
وأخطاؤها بالعربي والإنجليزي مع الإصلاح المقترح.**

الفكرة اللي اتبنت عليها: الغلطة تتمنع قبل ما البرنامج يشتغل،
لا تتكشف بعد ما يوصل للمستخدم. الفكرة دي مصدر إلهامها لغة
**Rattle** — باعتراف صاحب المشروع، مش اختراع ONYX. اللي
بنبنيه هنا تنفيذها: عقود `requires/ensures` مثبتة فعلًا وقت
الترجمة، اختبارات مدمجة إجبارية قبل كل بناء، صفر فرق صامت عن
Python، وسهولة Python من أول سطر. الهدف كشف الخطأ وإفشال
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
والاختبار المدمج يشتغل إجباريًا قبل كل بناء؛ فشله يفشل
البناء، ومفيش خيار تخطي.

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
قبل بدء اللي بعده ([`PLAN.md`](PLAN.md)). الحالة في
2026-12-29:

- **إنجازات 0 و1 و2 و3 مقفلة `VERIFIED_SUCCESS`:** صفر فرق
  صامت عن CPython في مقارنة تفاضلية 185 حالة، frontend خاص
  بلا Python `ast` وfuzz ‏100 ألف مدخل بلا انهيار، أول عقد
  مثبت وقت الترجمة، وبرنامج حقيقي 912 سطرًا في 4 ملفات
  (`examples/study_tasks/`) بمكتبة قياسية صغيرة كل دالة فيها
  بعقد واختبار (22/22).
- **إنجاز 4 (سرعة قريبة من Rust) منفّذ ولسه
  `COMPLETED_UNVERIFIED`** حتى مراجعة مستقلة وCI ويندوز
  أخضر. أرقامه الخام في
  [`benchmarks/RESULTS-linux.md`](benchmarks/RESULTS-linux.md):
  compute وlists وstructs بتعادل مع Rust اليدوي، وstrings
  وallocation أبطأ بأسباب موثقة في
  [`benchmarks/README.md`](benchmarks/README.md). قياس الحلقة
  الأصلي مقابل Rust وC++ وPython في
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
cd onyx-lang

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
`PLAN.md` عند كل إغلاق.

## الاختبارات والقياس

```bash
python3 -m unittest discover -s tests  # اختبارات المترجم كاملة
python3 tools/differential.py          # مقارنة مع CPython: صفر فرق صامت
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
  milestone3، و`study_tasks/` (برنامج حقيقي 912 سطرًا/4 ملفات)
- `stdlib/` — مكتبة قياسية صغيرة بـONYX: nums، text، lists
  (22/22 دالة بعقد واختبار)
- `tests/` — اختبارات المترجم والمقارنة والتفاضلية والواجهة
- `benchmarks/` — مجموعة القياس وأرقامها الخام
- `PLAN.md` — خطة الإنجازات الحاكمة وأدلة إغلاق كل إنجاز
- `SPEC.md` — المواصفة والمقايضات وNOT YET
- `COMPARISON.md` — ONYX مقابل Blood، موثقة المصادر
- `BENCHMARK.md` — قياس الحلقة الأصلي بأرقامه الخام
