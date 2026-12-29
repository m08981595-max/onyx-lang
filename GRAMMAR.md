# مرجع Grammar لغة ONYX

ده مرجع النحو اللي الـfrontend الخاص (`frontend.py`: lexer + parser + IR)
بيقرأه فعليًا من إنجاز 1، بلا اعتماد على `ast` بتاع Python. الـgrammar
دي هي المصدر المرجعي لشكل اللغة؛ `SPEC.md` توثق الدلالات والحدود،
و`PLAN.md` ترتيب الإنجازات.

اللغة Python-like عمدًا (سهولة Python ركن)، فالنحو قريب من Python في
المجموعة المدعومة، مع إضافات ONYX الأصلية: عقود `requires/ensures`،
اختبارات `test "name":`، وسيط `mut`، وبلوك `ui`. أي تركيب Python-like
خارج المجموعة المدعومة (dict، lambda، class، import، try،
comprehensions، slicing، match...) **يُقرأ إلى عقدة IR باسمها ثم يُرفض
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
               | for_stmt | ui_block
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
                 (* range(...) أو قائمة؛ متغير الحلقة لا يُعاد إسناده *)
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
postfix       := atom { "(" [args] ")" | "[" expression "]" | "." NAME }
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
  (`range` في `for` فقط، خطوة موجبة حرفية).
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
