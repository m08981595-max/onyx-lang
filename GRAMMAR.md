# مرجع Grammar لغة ONYX

ده مرجع النحو اللي الـfrontend الخاص (`frontend.py`: lexer + parser + IR)
بيقرأه فعليًا من إنجاز 1، بلا اعتماد على `ast` بتاع Python. الـgrammar
دي هي المصدر المرجعي لشكل اللغة؛ `SPEC.md` توثق الدلالات والحدود،
و`PLAN.md` ترتيب الإنجازات.

اللغة Python-like عمدًا (سهولة Python ركن)، فالنحو قريب من Python في
المجموعة المدعومة، مع إضافات ONYX الأصلية: عقود `requires/ensures`،
اختبارات `test "name":`، وسيط `mut`، وبلوك `ui`، ومن إنجاز 3:
`struct`/`enum`/`match`/`dict`/`import` وأخطاء قيم `result[T]`
(قسمها في آخر الملف). أي تركيب Python-like
خارج المجموعة المدعومة (lambda، class، try،
comprehensions، slicing...) **يُقرأ إلى عقدة IR باسمها ثم يُرفض
صراحة** من فاحص الأنواع برسالة ورقم سطر — ما بيعديش بصمت ولا ينهار
المترجم. أخطاء النحو نفسها تطلع بسطر وعمود وإصلاح مقترح عربي/إنجليزي.

## بنية الملف

```ebnf
module        := { statement }
statement     := compound_stmt | simple_stmt NEWLINE
simple_stmt   := small_stmt { ";" small_stmt } [";"]
small_stmt    := contract | return_stmt | assert_stmt | pass | break
               | continue | assignment | expression
compound_stmt := function_def | test_block | if_stmt | while_stmt
               | for_stmt | ui_block | struct_def | enum_def | match_stmt
```

المسافة البادئة (indentation) هي بنية البلوكات زي Python: `INDENT`/
`DEDENT` من الـlexer، الأسطر الفارغة والتعليقات (`#`) لا تؤثر،
والاستمرار الضمني جوّه الأقواس أو الصريح بـ`\` في آخر السطر. خلط
التابات والمسافات في محاذاة بلوك واحد يُرفض مثل CPython (`TabError`
بسطر وعمود وإصلاح)؛ التابات الثابتة أو المسافات الثابتة مقبولة.
BOM واحد في أول الملف يُنزع مرة واحدة إجمالًا مثل CPython، فالأعمدة
والنصوص المقتطعة (اسم اختبار، نص شرط عقد) لا تنزاح؛ BOM ثانٍ فأكثر
(`U+FEFF U+FEFF`) يُرفض صراحة بسطر 1 وعمود 1 وإصلاح في الكود وبلوك
`ui` و`test` والعقد، وBOM شارد في مصدر فرعي (جسم `action`، حقل
f-string، قيمة `state`) يُرفض بموضعه ولا يُنزع ثانية. حرف NUL خام
في المصدر مرفوض أينما كان (كود/نص/تعليق)؛ المهرب `\x00` داخل نص
مقبول. ملف المصدر لازم يكون **UTF-8**: ملف بترميز تاني (latin-1
مثلًا) يُرفض صراحة في كل أوامر قراءة المصدر
(`build`/`run`/`test`/`emit-rust`/`emit-ui`) بسطر وعمود أول بايت
غير قابل للفك (العمود بالحروف لا البايتات) وإصلاح عربي/إنجليزي:
احفظ الملف UTF-8.

## دوال وعقود واختبارات

```ebnf
function_def  := "def" NAME "(" [params] ")" ["->" type] ":" suite
params        := param { "," param } [","]
param         := ["mut"] NAME ":" type          (* نوع الوسيط إجباري *)
type          := "int" | "float" | "bool" | "str" | "list" "[" type "]"
               | (* وأنواع إنجاز 3 في آخر الملف *)
contract      := ("requires" | "ensures") expression
                 (* في أول الدالة فقط؛ result اسم قيمة الإرجاع في ensures *)
test_block    := "test" STRING ":" suite        (* أعلى مستوى فقط *)
suite         := simple_stmt NEWLINE | NEWLINE INDENT statement+ DEDENT
```

- `mut` قبل وسيط قائمة فقط: التعديل يبان للمستدعي؛ بلا `mut` القائمة
  للقراءة فقط. `mut` مع `ensures` مرفوض (العقد يقصد القيمة اللي دخلت).
- الشرط بعد `requires`/`ensures` تعبير كامل، فالأقواس في أوله جزء
  منه: `ensures (a) < b` عقد لا استدعاء، و`requires (x > 0)` عقد.
- دلالات العقود وإثباتها وقت الترجمة (مثبت/غير مثبت/مكسور، نطاق
  `int`/`bool` بلا حلقات، overflow الـi64) في `SPEC.md`؛ النحو هنا
  بس: عقد في أول الدالة، سطر لكل عقد.
- نوع الإرجاع يُستنتج أو يُكتب؛ `-> None` يعني لا قيمة راجعة.
- اتفاقية دخول: `def main()` بلا وسائط يُستدعى تلقائيًا، ولا يجتمع مع
  كود أعلى مستوى ولا مع بلوك `ui`.

## جمل

```ebnf
assignment    := NAME [":" type] ["=" expression]
               | NAME aug_op expression        (* += -= *= /= //= %= **= ... *)
return_stmt   := "return" [expression]
assert_stmt   := "assert" expression ["," STRING]
if_stmt       := "if" expression ":" suite
                 {"elif" expression ":" suite} ["else" ":" suite]
while_stmt    := "while" expression ":" suite
for_stmt      := "for" NAME "in" expression ":" suite
                 (* range(...) أو قائمة أو مفاتيح dict أو عرض
                    d.keys()/d.values() في الرأس مباشرة؛ متغير
                    الحلقة لا يُعاد إسناده، ولا يُعدَّل/يُعاد إسناد
                    جذر المكرَّر عليه أثناء التكرار *)
```

## تعبيرات (بترتيب الأسبقية، الأضعف أولًا)

```ebnf
expression    := or_expr ["if" or_expr "else" expression]
or_expr       := and_expr {"or" and_expr}
and_expr      := not_expr {"and" not_expr}
not_expr      := "not" not_expr | comparison
comparison    := bitor {comp_op bitor}   (* المتسلسلة تُرفض صراحة *)
comp_op       := "==" | "!=" | "<" | "<=" | ">" | ">=" | "in" | "not" "in"
bitor         := bitxor {"|" bitxor}
bitxor        := bitand {"^" bitand}
bitand        := shift {"&" shift}
shift         := arith {("<<" | ">>") arith}
arith         := term {("+" | "-") term}
term          := factor {("*" | "/" | "//" | "%") factor}
factor        := ("+" | "-" | "~") factor | power
power         := postfix ["**" factor]   (* يمينية الترابط: -2**2 = -(2**2) *)
postfix       := atom { "(" [args] ")" | "[" expression "]" | "." NAME
                      | "?" }   (* "?" نشر خطأ: انظر أخطاء قيم *)
args          := expression {"," expression} [","]
atom          := NUMBER | STRING | fstring | "True" | "False" | "None"
               | NAME | "(" expression ")" | list_literal
list_literal  := "[" [expression {"," expression} [","]] "]"
fstring       := "f" STRING_WITH_FIELDS   (* {expr} فقط؛ بلا format spec *)
```

- لا truthiness: الشرط لازم `bool` صريح، و`and/or/not` على `bool` فقط.
- `/` قسمة عشرية دايمًا، `//` و`%` بدلالات Python حتى مع السالب،
  `int` هو i64 و`float` هو f64، ولا تحويل صامت int→float خارج
  العمليات الحسابية والمقارنات.
- طرق مدعومة: `xs.append(v)`، `xs.copy()`، `s.upper()/lower()/strip()`.
  مدمجات: `print, len, abs, min, max, int, float, str, bool, range`
  (`range` في `for` فقط، خطوة موجبة حرفية) و
  `checked_add/sub/mul/div(a, b) -> result[int]`.
- `print`/`str(...)`/f-string: list/dict بصيغة `repr` بتاعة
  CPython بترتيب إدراج dict، وstruct بصيغة معلنة
  `Name(field=value, ...)` بقيم repr، وenum باسم الـvariant؛
  الـresult لا يُطبع (عالِجه بـmatch الأول).
- أسماء JavaScript المحجوزة (`top, location, parent, history`
  وأخواتها) محجوزة في سياق UI فقط؛ الكود العادي يقبلها متغيرات
  ودوال ووسائط وحقول/variants.
- نصوص: اقتباس مفرد/مزدوج/ثلاثي، escapes بمعنى Python
  (`\n \x41 \u0042`...)، لصق ضمني للنصوص المتجاورة، f-strings بحقول
  `{expr}` و`{{`/`}}` حرفية. أرقام: عشرية و`0x/0o/0b` وشرطة سفلية
  بين الأرقام، وfloat بأس اختياري.

## واجهة `ui`

```ebnf
ui_block      := "ui" NAME ":" NEWLINE INDENT ui_item+ DEDENT
ui_item       := "window" props | "state" NAME "=" literal
               | element | action
element       := ("column" | "row") props ":" suite_elements
               | "text" (STRING | fstring | NAME) props
               | "button" STRING props        (* on_click إجباري *)
action        := "action" NAME ":" suite     (* جمل ONYX عادية *)
props         := { NAME "=" (STRING | NUMBER | NAME) }
```

قيمة `state` الابتدائية `literal` كامل من نحو النصوص: النص الثلاثي
(`"""..."""` أو `'''...'''`) متعدد الأسطر مقبول فعلًا، وأسطر محتواه
تُحفظ خامًا (فارغة وبمسافاتها، بأي محاذاة) ويستأنف بلوك `ui` من أول
سطر بعد سطر الإقفال فلا تُبتلع عناصر/أفعال لاحقة وأخطاؤها بأسطرها
وأعمدتها الحقيقية؛ النص غير المقفول يُرفض عند موضع القيمة بإصلاح
إقفاله. محتوى `text`/`button` وخصائص `window` نصوص سطر واحد في
v0.1 (الثلاثي هناك مرفوض صراحة)؛ النص متعدد الأسطر يتحط في `state`
ويُعرض بـ`text <name>`.
زر رئيسي واحد لكل شاشة، ومفيش زر ميت (كل زر `on_click` لفعل موجود)،
وخصائص مجهولة تُرفض. أسماء الواجهة (`ui`/`state`/`action`/`on_click`)
أسماء ONYX عادية: عربية أو أي XID — بما فيها الحروف المركبة
(combining marks) مثل «عَدد» و«زَوّد» — وتُلتقط بمسح الـlexer نفسه
وتُطبّع NFKC مثل الكود العادي، والتعليق بعد ترويسة `ui App:` مقبول.
توليد الويب مرحلة انتقالية
موثقة في `SPEC.md`.

## الـIR والمراحل بعد الـparser

الـparser ينتج شجرة IR (`frontend.py`) بعقد مسماة (`FunctionDef`،
`BinOp`، `Compare`...) وكل عقدة بسطر وعمود. بعدها: فاحص الأنواع
والدلالات في `onyx.py` (استنتاج إرجاع، عقود، قرارات القوائم الستة،
تحليل إشارة) ثم توليد Rust آمن (لا `unsafe`) أو JavaScript للواجهة.
التحقق من مكافأة الشجرة لما كان يستهلكه المترجم من Python `ast`:
`tests/test_frontend.py` يقارن الشجرة بشجرة CPython على corpus
وكل حالات المقارنة التفاضلية الصالحة في Python، و`tools/fuzz_frontend.py`
هو بوابة الـfuzz (100 ألف مدخل مشوّه بلا انهيار مترجم).

## إنجاز 3: أخطاء قيم وstruct/enum/match وdict وimport وملفات

```ebnf
type          := "int" | "float" | "bool" | "str" | NAME (* struct/enum *)
               | "list" "[" type "]"
               | "dict" "[" ("int"|"str"|"bool") "," type "]"
               | "result" "[" type "]"
               | NAME "." NAME            (* module.Task بعد import *)
struct_def    := "struct" NAME ":" NEWLINE INDENT
                 { NAME ":" type NEWLINE } DEDENT
enum_def      := "enum" NAME ":" NEWLINE INDENT { NAME NEWLINE } DEDENT
match_stmt    := "match" expression ":" NEWLINE INDENT
                 { "case" pattern {"|" pattern} ":" suite } DEDENT
pattern       := "_" | NAME | NAME "." NAME        (* Enum.variant *)
               | "ok" "(" (NAME|"_") ")" | "err" "(" (NAME|"_") ")"
               | NUMBER | STRING | "True" | "False"
import_stmt   := "import" NAME ["as" NAME]
               | "from" NAME "import" NAME ["as" NAME]
                 { "," NAME ["as" NAME] }
dict_literal  := "{" [expression ":" expression
                 { "," expression ":" expression } [","]] "}"
assignment    := NAME "=" expression
               | target "." NAME "=" expression     (* حقل struct *)
               | target "[" expression "]" "=" expression
                                                    (* list/dict *)
```

- **أخطاء قيم (قرار 5):** `result[T]` في التوقيع يعني `ok(T)` أو
  `err("رسالة")`. المترجم **يرفض تجاهلها بتحليل مسارات**: result
  غير معالج على أي مسار ممكن مرفوض (معالجة في فرع واحد/حلقة قد
  لا تدور/حالة واحدة لا تكفي؛ في كل الفروع أو قبل التفرع تمر).
  المعالجة المُبرئة: `match` بـ`case ok(v)` و`case err(e)` معًا
  فقط (لا `case _:` ولا اسم ربط على result)، أو إرجاعه، أو
  تمريره لوسيط result في دالة تعالجه بنفس القاعدة (وسيط result
  مسؤولية الدالة، ودورة التمرير فقط مرفوضة). لا result داخل
  حاوية في هذه المرحلة: `list[result[T]]` و
  `dict[K, result[T]]` وحقل struct من نوع result وتخزينه بـ
  append/insert/فهرس/مفتاح/حقل كلها مرفوضة صراحة بالبديل
  (match الأول ثم خزّن ok/err). `err(...)` يحتاج نوع result
  معلنًا (توقيع أو متغير) ليعرف نوع ok. مفردات العقود فقط:
  `is_ok(r)`/`is_err(r)`/`ok_or(r, fallback)` في
  `requires`/`ensures`، ومرفوضة في الكود العادي.
  **نشر الخطأ `expr?`** (postfix): داخل دالة ترجع `result[...]`
  فقط، يعطي قيمة ok أو يرجع err فورًا من الدالة الحالية
  (و`ensures` تعمل على مسار err)؛ مرفوض في دالة لا ترجع result
  وtop-level و`main` واختبار مدمج وعقد وملف UI وعلى غير result،
  وresult معلّق آخر عند نقطة النشر مرفوض — بما فيه تمريره
  وسيطًا قبل `?` في نفس الاستدعاء (`g(r, parse_int(s)?)`،
  وسيطًا كان أو محليًا أو في رأس `match`) لأن الاستدعاء لا
  يتنفذ على مسار err. **حساب مُتحقق:**
  `checked_add/sub/mul/div` ترجع `result[int]`، الفيض/القسمة
  على صفر err برسالة معلنة يجب معالجته (`checked_div` قسمة
  أرضية زي `//`)؛ العمليات العادية تفضل فشلًا صريحًا بسطر.
- **struct:** حقول بأنواع إجبارية، إنشاء بكل الحقول
  (`Task(title="x", done=False)` أو بالترتيب)، وصول `t.title`،
  تعديل `t.done = True`. دلالات قيمة: `u = t` مرفوض والنسخ صريح
  `t.copy()` (روح قراري القوائم)، وإرجاع متغير struct/result
  ينقله بلا `.copy()` (`return t`)، وإرجاع list/dict محلية
  نقل آمن بلا `.copy()` (`return xs`؛ وسيط/ربط/قائمة يجري
  التكرار عليها تحتاج `.copy()`، و`ys = xs` مرفوض)، ووسيط
  struct للقراءة فقط إلا
  بـ`mut` فيبان التعديل للمستدعي. قيم الحقول بالإنشاء بالاسم
  تُقيَّم بترتيب الكتابة زي Python لا بترتيب التعريف. struct
  يحتوي نفسه مباشرة مرفوض (حجم لا نهائي)؛ عبر `list[...]`
  مقبول، وسلسلة struct عميقة (13000) تُفحص بلا انهيار مترجم.
- **enum:** variants بلا قيم في هذه المرحلة، `Status.todo`،
  مساواة `==`/`!=`، طباعة باسم الـvariant، و`match` شامل يرفض
  المترجم نقصه ويذكر الحالات الناقصة. `case _:` أخيرًا يكفي
  صراحة، ونمط ربط غير مؤهل (`case todo:`) مرفوض ويوجّه
  لـ`Status.todo` أو `case _:` لأنه يبتلع كل الحالات.
- **match:** على enum/result/قيم بسيطة (int/str/bool بحالات حرفية
  وحالة شاملة أخيرة إجبارية: `_` أو اسم ربط). أنماط `|` بلا ربط
  ولا `_`، ولا guards (`case ... if`) — الشرط جوّه الجسم.
  الحالات الميتة بعد حالة شاملة أو بعد تغطية كاملة مرفوضة
  صراحة، بما فيها اسم ربط بعد `case True`/`case False` أو
  `case True | False`. ربط `ok(v)` يملك نسخته: تعديله لا يغيّر القيمة
  المطابَقة، ولو `v` نفسه result وجب معالجته في حالته.
  متغيرات الحالة تنتهي بنهايتها.
- **dict:** مفاتيح int/str/bool، ترتيب تكرار = ترتيب الإدراج
  (إعادة الإدراج تثبّت الموضع وتستبدل القيمة، زي CPython)،
  `d[k] = v` إدراج، `k in d`، `len(d)`،
  `d.remove(k)` يرجع `result[V]`، و`d[k]` نفسه **`result[V]`**:
  المفتاح الغائب خطأ قيمة يُعالج، لا انهيار ولا قيمة صامتة.
  `e = d` مرفوض والنسخ `d.copy()`. مفاتيح حرفية مكررة في literal
  واحد مرفوضة. **`d.keys()`/`d.values()` عرض تكرار فقط:** في رأس
  `for` مباشرة بس (`for k in d.keys():`)، وأي استعمال كقيمة
  (إسناد/وسيط/`return`/`len(...)`/نسخ العرض) مرفوض صراحة بسطر
  وإصلاح — اجمع بحلقة لو محتاج قائمة، و`len(d)` للعدد،
  و`d.copy().keys()` في رأس الحلقة للقطة صريحة. وتعديل أو إعادة
  إسناد جذر المكرَّر عليه أثناء التكرار (قائمة/dict/مكان زي
  `rows[0]`/`b.items`) مرفوض صراحة بكل صوره ومن حلقة متداخلة.
- **import:** وحدات ONYX محلية فقط: `import tasks` ثم
  `tasks.add(...)` و`tasks.Task` و`tasks.Status.todo`، أو
  `from tasks import add, Task`. البحث: ملف `<name>.onx` جنب
  الملف المستورِد أولًا، ثم مكتبة `stdlib/` القياسية
  (`nums`/`text`/`lists`)، ووجود `<name>.onx` و`<name>.onyx`
  معًا جنب المستورِد غموض مرفوض صراحة. دورات الاستيراد مرفوضة
  بسلسلة الدورة،
  و`import *` والنقطي والنسبي مرفوضة صراحة. تظليل اسم
  مستورد/وحدة مستوردة (أو تعريف في نفس الملف) بوسيط أو متغير
  محلي/حلقة/ربط match مرفوض صراحة بإصلاح (غيّر الاسم أو
  الاستيراد بـ`as`)، فلا يُستدعى المستورد بدل الوسيط بصمت.
  سلسلة استيراد أعمق من 500 وحدة مرفوضة صراحة. الوحدة
  المستوردة
  تعريفات فقط (def/struct/enum/test/import): الاستيراد لا يشغّل
  كودًا. عقود واختبارات الوحدات المستوردة تعمل مع البناء.
- **ملفات وinput ووسائط:** `read_file(path) -> result[str]`،
  `write_file/append_file(path, content) -> result[int]` (بايتات
  مكتوبة)، `file_exists(path) -> bool`، `input()` أو
  `input(prompt) -> result[str]` (نهاية الإدخال err صريح، خلاف
  Python الموثق)، `args() -> result[list[str]]` بلا اسم
  البرنامج (وسيط غير UTF-8 قيمة err تُعالج، لا panic)،
  `parse_int/parse_float -> result[...]`،
  `exit(code)` بمدى معلن 0..=255 (برّه المدى رفض/خطأ صريح
  بسطر، لا لفّ؛ وممنوعة في سياق الاختبار المدمج — رفض ترجمة
  مباشرة أو عبر دالة لا تُستدعى إلا من اختبارات، والمشغّل يعدّ
  الاختبارات المكتملة فأي إنهاء مبكر يفشل البناء). `s.split()`
  بلا وسيط و`s.strip()` بمجموعة
  whitespace بتاعة CPython كاملة (بما فيها U+001C–U+001F)؛
  تحويل `int/float/parse_*` بالمجموعة الأضيق بتاعة CPython
  (بلا U+001C–U+001F). أخطاء `ok()`/`err(...)` بإصلاح
  عربي/إنجليزي.
  الملفات UTF-8: القراءة تطبّع CRLF/CR إلى `\n`، والكتابة تكتب
  البايتات كما هي بلا ترجمة نهايات — نفس الدلالات Windows/Linux.
  `onx run file.onx -- a b` يمرر الوسائط، وstdin موروث لـinput.
- طرق إضافية: list `insert/pop/remove_at/sort/reverse/copy`
  ‏(pop/remove_at يرجعان result)، str
  `split/join/startswith/endswith/replace` (و`starts_with` اسم
  بديل). `del` مرفوض صراحة لصالح remove/remove_at بقيم خطأ.
- ملف فيه `ui` لا يقبل ميزات إنجاز 3 بعد (JavaScript المولّد لا
  ينفذها) — رفض صريح، لا توليد ناقص صامت، بما فيها دالة ui
  بتوقيع dict/result غير مستعملة.
