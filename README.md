# ONYX v0.1 — أول إثبات

<p align="center"><img src="logo.png" alt="ONYX silver falcon logo" width="180"></p>

**ONYX** لغة برمجة اسمها نهائي بقرار عبد الله، مع معرفة إن فيه لغة قائمة اسمها Onyx تترجم إلى WebAssembly (onyxlang.io)؛ التمييز العملي بالرمز **الصقر الفضي بشريط وبرق برتقالي** وملفات بامتداد `.onx` والأمر `onx` (الامتداد القديم `.onyx` لسه مقبول كمدخل متوافق، لكن الرسمي والمعروض `.onx` بس).

الخطة الحاكمة في [`PLAN.md`](PLAN.md): إنجازات 0–6، كل إنجاز يقفل بتشغيل فعلي قبل بدء اللي بعده، وستة قرارات مبكرة. أولوية اللغة: **منع المترجم للغلطة أصلًا** — صحة مثبتة ولا خطأ صامت، خصوصًا في كود يكتبه ذكاء اصطناعي — ثم سهولة Python، ثم سرعة قريبة من Rust، ثم الواجهة الأصلية. بلا ادعاء سبق Rust ما دمنا نترجم إليها.

لغة برمجة بيطوّرها عبد الله مع ONYX، مناسبة للذكاء الاصطناعي بحيث
لا يمر خطأ صامت: عقود `requires/ensures`، اختبارات مدمجة إجبارية
قبل البناء، أخطاء قيم يجب التعامل معها، رسائل بسطر وإصلاح مقترح،
وتشخيصات JSON في إنجاز الأدوات. الهدف كشف الخطأ وإفشال البناء بدل
تمريره، لا ادعاء منع كل خطأ منطقي. المستودع:
https://github.com/m08981595-max/onyx-lang

الحالة الحالية: إنجازات 0 و1 و2 مقفلة `VERIFIED_SUCCESS`،
و**إنجاز 3 «برنامج حقيقي» منفّذ** (`COMPLETED_UNVERIFIED` حتى
مراجعة مستقلة وCI ويندوز أخضر): struct/enum/match/dict/import/
ملفات/input وأخطاء قيم `result[T]` يرفض المترجم تجاهلها
(و`args()` نفسها `result[list[str]]`: وسيط غير UTF-8 قيمة
err تُعالج لا انهيار)،
ومكتبة قياسية صغيرة بـONYX نفسها (22/22 دالة بعقد واختبار)، وبرنامج مدير مهام مذاكرة
912 سطرًا في 4 ملفات (`examples/study_tasks/`). التفاصيل في
[`PLAN.md`](PLAN.md) و[`SPEC.md`](SPEC.md). الترخيص: [MIT](LICENSE)
بحقوق Abdullah Mohamed 2026.

**v0.1 أول نتيجة مثبتة بالتشغيل والقياس، مش لغة كاملة ولا ادعاء
«أسرع لغة».** الحدود والأرقام في [`SPEC.md`](SPEC.md) و
[`BENCHMARK.md`](BENCHMARK.md).

## جرّبها

المتطلبات: Python 3 و`rustc` (في `~/.cargo/bin` أو على PATH).
إثبات Windows على GitHub Actions (`windows-latest` = Windows Server، لا Windows 11 ولا جهاز شخصي) يُوثق في PLAN.md عند تشغيله.

```bash
cd onyx-lang

# تشغيل مثال (الاختبارات المدمجة تشتغل إجباريًا الأول)
./onx run examples/hello.onx
./onx run examples/fib.onx
./onx run examples/contracts.onx
./onx run examples/lists.onx
./onx run examples/milestone3.onx
./onx build examples/study_tasks/main.onx -o /tmp/study_tasks && /tmp/study_tasks help

# بناء ملف تنفيذي (وضع آمن: فحص overflow مفعّل)
./onx build examples/fib.onx -o /tmp/fib && /tmp/fib

# واجهة: ملف واحد فيه المنطق والعقود والاختبارات والواجهة
./onx build examples/counter.onx
# -> counter.html (ملف واحد مكتمل، HTML/CSS/JS مولّدة آليًا
#    كمرحلة انتقالية موثقة؛ المحرك الأصلي بلا متصفح هو الهدف)

# فحص الكود المولّد
./onx emit-rust examples/contracts.onx
./onx emit-ui examples/counter.onx

# الاختبارات المدمجة بس
./onx test examples/contracts.onx
```

## شكل اللغة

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

- نحو Pythonي (مسافات، بلا فاصلة منقوطة)، أنواع تُستنتج أو تُكتب.
- `requires/ensures`: عقود تُثبت وقت الترجمة في نطاق معلن
  (`int`/`bool` بلا حلقات، حساب خطي، وoverflow الـi64 محسوب):
  المثبت يتشال فحصه من الكود المولّد، وغير المثبت يفضل فحصه
  runtime ويتبلّغ في تقرير كل بناء، والمكسور يفشل البناء بمثال
  مضاد فعلي. جرّب `./onx run examples/contracts.onx` وشوف التقرير.
- `test "name":`: اختبارات مدمجة تشتغل إجباريًا قبل كل بناء،
  وفشلها يفشل البناء، ولا تدخل الملف النهائي.
- `ui App:` واجهة إعلانية بحالة وأفعال بلغة ONYX نفسها
  (شوف `examples/counter.onx`).
- أخطاء قيم `result[T]` لا تُتجاهل على أي مسار: معالجة في فرع
  واحد لا تكفي، ووسيط result مسؤولية الدالة، ولا result داخل
  حاوية في هذه المرحلة (match الأول ثم خزّن ok/err) — كلها رفض
  صريح بإصلاح عربي/إنجليزي.
- أي تركيب غير مدعوم يُرفض صراحة برقم السطر — لا كود غلط بصمت.
- المترجم يحوّل إلى Rust آمن (بلا `unsafe` إطلاقًا) ثم `rustc -O`.
  سقف سرعة v0.1 هو Rust نفسه؛ دي مرحلة إثبات.
- إثبات إشارة وقت الترجمة: لو المترجم أثبت من الإسنادات والعقود إن
  المقسوم غير سالب والمقسوم عليه موجب (أو حالات مشابهة)، يحذف تصحيح
  دلالات Python في `%` و`//` في الوضع الآمن — الدلالات نفسها، تكلفة
  أقل. التفاصيل والأرقام في `BENCHMARK.md`.

## الاختبارات والقياس

```bash
python3 tests/test_onyx.py        # اختبارات آلية للمترجم نفسه
python3 tests/test_differential.py # مقارنة مع CPython (إنجاز 0)
python3 tests/test_ui_js.py       # تنفيذ JavaScript الواجهة في Node
python3 tests/test_frontend.py    # frontend خاص: مكافأة شجرة + fuzz مصغر
python3 tests/test_verifier.py    # إثبات العقود: مثبت/غير مثبت/مكسور
python3 tests/test_milestone3.py  # إنجاز 3: result/struct/dict/import/ملفات + برنامج المهام
python3 tools/fuzz_frontend.py    # بوابة fuzz: 100 ألف مدخل مشوّه
python3 tools/fuzz_contracts.py   # fuzz عقود: برامج مولّدة بعقود واستدعاءات وشرطيات
python3 benchmarks/bench.py       # بنشمارك عادل -> BENCHMARK.md
```

البنشمارك: نفس الخوارزمية في Python ولغتنا (آمن + بدون فحص
overflow) وRust يدوي وC++ ‏`-O3`، تسع تشغيلات وmedian وأرقام خام، مع جدول قبل/بعد.

## الملفات

- `onx` / `onx.cmd` — الأمر الرسمي (build/run/test/emit-rust/emit-ui)
- `logo.png` — شعار الصقر الفضي
- `LICENSE` — رخصة MIT
- `onyx.py` — المترجم الداخلي (bootstrap) اللي `onx` بيندهه
- `frontend.py` — lexer/parser/IR خاص بلا Python `ast` (إنجاز 1)
- `verifier.py` — مُثبت العقود وقت الترجمة (إنجاز 2)
- `GRAMMAR.md` — مرجع نحو اللغة
- `examples/` — hello، fib، contracts، lists، counter (واجهة)، milestone3، و`study_tasks/` (برنامج حقيقي 912 سطرًا/4 ملفات)
- `stdlib/` — مكتبة قياسية صغيرة بـONYX: nums، text، lists (22/22 دالة بعقد واختبار، بفحص آلي دائم)
- `tests/` — اختبارات المترجم والمقارنة وJavaScript الواجهة
- `benchmarks/bench.py` — البنشمارك
- `PLAN.md` — خطة الإنجازات الحاكمة والقرارات الستة وتدقيق v0.1
- `tools/differential.py` — مقارنة تفاضلية مع CPython (إنجاز 0)
- `tools/fuzz_frontend.py` — fuzz الـfrontend (إنجاز 1)
- `tools/fuzz_contracts.py` — fuzz مُثبت العقود ببرامج مولّدة (إنجاز 2)
- `SPEC.md` — المواصفة والمقايضات وNOT YET
- `BENCHMARK.md` — القياس بأرقامه الخام وقبل/بعد
