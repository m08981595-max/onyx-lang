# study_tasks — برنامج حقيقي بلغة ONYX

مدير مهام مذاكرة بسطر أوامر، مكتوب كله بـONYX (إنجاز 3):
915 سطرًا في 4 ملفات (العدّ: مجموع `wc -l` لملفات `.onx` الأربعة) —
`main.onx` ‏257 سطرًا (الأوامر و`args` و`input`)،
`tasks.onx` ‏307 (struct/enum/match وتحقق)، `store.onx` ‏247 (ملفات وdict
وتعديل `mut`)، `report.onx` ‏104 (عرض ومكتبة قياسية). كل ملف فيه
اختبارات مدمجة تشتغل إجباريًا قبل البناء (23 اختبارًا مع المكتبة).

```bash
./onx build examples/study_tasks/main.onx -o /tmp/study_tasks
/tmp/study_tasks add Arabic 5 90 2026-12-30 Arabic mission 3
/tmp/study_tasks add English 3 60 2026-12-31 English lecture 2
/tmp/study_tasks list
/tmp/study_tasks start 2
/tmp/study_tasks done 1
/tmp/study_tasks stats
/tmp/study_tasks search english
/tmp/study_tasks overdue 2026-12-29
/tmp/study_tasks interactive
/tmp/study_tasks --file other.txt list
```

البيانات في `study_tasks.txt` في مجلد التشغيل (سطر لكل مهمة،
حقول مفصولة بـtab، UTF-8). ملف تالف يُبلَّغ برقم سطره (بما فيه
id مكرر)، وعنوان فيه tab/newline/carriage return يُرفض عند
الإضافة، وتاريخ الاستحقاق لازم يكون تاريخًا تقويميًا حقيقيًا
(`2026-02-31` مرفوض)، وكل خطأ قيمة `result` تُعالج برسالة
وكود خروج غير صفري — لا فشل صامت.
السيناريوهات دي نفسها آلية في `tests/test_milestone3.py`.
