"""Two languages for the interface: English and Arabic.

How this works, and why it is built this way:

* The English text *is* the key. ``t("Dashboard", lang)`` returns the English
  string unchanged for English and looks it up in the Arabic table otherwise. A
  missing translation therefore falls back to readable English instead of
  showing a key like ``nav.dashboard``, which is what usually happens when a
  dictionary-driven UI is half finished.
* Only the interface is translated. The documentation stays in English on
  purpose: a machine-translated academic document is worse than an English one
  the student understands and can defend.
* Technical terms stay recognisable in Arabic: the class codes (D00, D40) and the
  model name are never translated, and Latin digits are kept for scores, dates
  and counts, which is normal practice in Egyptian technical interfaces.

Direction: Arabic reads right to left. ``direction_css`` supplies the small
stylesheet that flips the layout when Arabic is selected; the Streamlit widgets
keep their own internal alignment.
"""

from __future__ import annotations

LANGUAGES = {"en": "English", "ar": "العربية"}
DEFAULT_LANGUAGE = "en"

# English text -> Arabic text. Keys are the exact strings used in the interface.
ARABIC = {
    # navigation
    "Road Inspection": "فحص الطرق",
    "Final-year project demo": "عرض مشروع التخرج",
    "Dashboard": "لوحة التحكم",
    "New inspection": "فحص جديد",
    "Camera snapshot": "لقطة من الكاميرا",
    "Live camera (optional)": "كاميرا مباشرة (اختياري)",
    "Video (optional)": "فيديو (اختياري)",
    "History": "السجل",
    "Reports": "التقارير",
    "About": "حول التطبيق",
    "Risk ranking": "ترتيب المخاطر",
    "Model": "النموذج",
    "Language": "اللغة",
    "Weights path": "مسار ملف الأوزان",
    "Device": "المعالج",
    "Inference image size": "حجم الصورة للتحليل",
    "Confidence threshold": "حد الثقة",
    "NMS IoU threshold": "حد تداخل الصناديق",
    "Model ready": "النموذج جاهز",
    "Weights found": "تم العثور على الأوزان",
    "Inference unavailable": "التحليل غير متاح",
    # page headings and subtitles
    "Every figure on this page is computed from the stored inspection records.":
        "كل رقم في هذه الصفحة محسوب من سجلات الفحص المحفوظة.",
    "Upload a road image, run the detector, and save the result to the inspection history.":
        "ارفع صورة طريق، شغّل الكشف، واحفظ النتيجة في سجل الفحص.",
    "Capture a frame from the camera and inspect it exactly like an uploaded image.":
        "التقط صورة من الكاميرا وافحصها بنفس طريقة الصورة المرفوعة.",
    "Every stored record, searchable and filterable.":
        "كل السجلات المحفوظة، قابلة للبحث والتصفية.",
    "Records persist for the life of this running instance. This hosted deployment's store is "
    "rebuilt when the app restarts or wakes, so an empty history after a quiet night is expected "
    "rather than a fault.":
        "السجلات تبقى طوال عمر هذه النسخة قيد التشغيل. مخزن هذه النسخة المستضافة يُعاد بناؤه عند "
        "إعادة تشغيل التطبيق أو عودته من السكون، لذا فسجل فارغ بعد ليلة هادئة أمر متوقع وليس عطلاً.",
    "Records persist across restarts in the SQLite file on this machine. A hosted deployment "
    "rebuilds its store when the app restarts or wakes.":
        "السجلات تبقى بعد إعادة التشغيل في ملف SQLite على هذا الجهاز. أما النسخة المستضافة فيُعاد "
        "بناء مخزنها عند إعادة التشغيل أو العودة من السكون.",
    "This deployment's store is rebuilt when the app restarts or wakes, so an empty history is expected, not a fault.":
        "مخزن هذه النسخة يُعاد بناؤه عند إعادة تشغيل التطبيق أو عودته من السكون، لذا فالسجل الفارغ متوقع وليس عطلاً.",
    "Records are kept in a SQLite file on this machine and survive a restart.":
        "السجلات محفوظة في ملف SQLite على هذا الجهاز وتبقى بعد إعادة التشغيل.",
    "Download the stored records. Nothing is recalculated at export time.":
        "نزّل السجلات المحفوظة. لا يُعاد حساب أي رقم عند التصدير.",
    "What it does, what it does not do, and how to run it.":
        "ما يفعله التطبيق، وما لا يفعله، وكيف تشغّله.",
    # inspection page
    "Road image": "صورة الطريق",
    "Road location": "موقع الطريق",
    "New location (optional)": "موقع جديد (اختياري)",
    "Type a new location": "اكتب موقعاً جديداً",
    "Road type": "نوع الطريق",
    "Keep this image with the record": "احفظ هذه الصورة مع السجل",
    "Run AI inspection": "ابدأ الفحص بالذكاء الاصطناعي",
    "Local street (x1.00)": "شارع محلي (×1.00)",
    "Arterial road (x1.25)": "طريق رئيسي (×1.25)",
    "Highway (x1.50)": "طريق سريع (×1.50)",
    "Inspect this frame": "افحص هذه اللقطة",
    "Analyse video": "تحليل الفيديو",
    # results
    "Priority score": "درجة الأولوية",
    "Severity": "الخطورة",
    "Detected damage": "الأضرار المكتشفة",
    "Download": "تنزيل",
    "PDF report": "تقرير PDF",
    "CSV of detections": "CSV للنتائج",
    "JSON record": "سجل JSON",
    "Why this level": "سبب هذا التصنيف",
    "Suggested next step": "الخطوة المقترحة التالية",
    "Before and after": "قبل وبعد",
    "Link these two and check whether the defect is still there":
        "اربط السجلين وتحقق هل العيب ما زال موجوداً",
    "Compare with an earlier inspection at this location": "قارن بفحص سابق في نفس الموقع",
    "Earlier inspection": "الفحص السابق",
    "This inspection": "هذا الفحص",
    "No image stored with this record.": "لا توجد صورة محفوظة مع هذا السجل.",
    # dashboard
    "Inspections": "عمليات الفحص",
    "Detected defects": "العيوب المكتشفة",
    "High-severity inspections": "فحوص بخطورة عالية",
    "Average severity score": "متوسط درجة الخطورة",
    "Damage category distribution": "توزيع أنواع الضرر",
    "Severity distribution": "توزيع الخطورة",
    "Inspections over time": "الفحوص عبر الزمن",
    "Recent inspections": "أحدث الفحوص",
    "Locations to prioritise": "مواقع ذات أولوية",
    "Open defects, oldest first": "العيوب المفتوحة، الأقدم أولاً",
    "View this chart as a table": "اعرض الرسم كجدول",
    # history and reports
    "Open a record": "افتح سجلاً",
    "Delete a record": "احذف سجلاً",
    "Delete this record": "احذف هذا السجل",
    "Order": "الترتيب",
    "Newest first": "الأحدث أولاً",
    "Worst first": "الأشد أولاً",
    "Search": "بحث",
    "All": "الكل",
    "Damage category": "نوع الضرر",
    "Single inspection PDF": "تقرير PDF لفحص واحد",
    "Download PDF": "تنزيل PDF",
    "All records (CSV)": "كل السجلات (CSV)",
    "All records (JSON)": "كل السجلات (JSON)",
    # messages
    "Model inference is unavailable.": "التحليل بالنموذج غير متاح.",
    "No damage was detected in this frame above the confidence threshold.":
        "لم يُكتشف أي ضرر في هذه الصورة فوق حد الثقة.",
    "Still present": "ما زال موجوداً",
    "Resolved": "تم إصلاحه",
    "Not given": "غير محدد",
    "not given": "غير محدد",
}


def t(text: str, language: str = DEFAULT_LANGUAGE) -> str:
    """Translate one interface string, falling back to English."""
    if language != "ar":
        return text
    return ARABIC.get(text, text)


def direction_css(language: str) -> str:
    """The stylesheet that flips the layout for Arabic.

    Only direction and alignment are changed: colours, spacing and focus styles
    come from the main stylesheet, so both languages look like the same product.
    """
    if language != "ar":
        return ""
    return """
    <style>
      .block-container, section[data-testid="stSidebar"] { direction: rtl; text-align: right; }
      .block-container h1, .block-container h2, .block-container h3, .block-container h4 { text-align: right; }
      .rip-kv { flex-direction: row-reverse; }
      .rip-kv span:last-child { text-align: left; }
      .rip-hero { text-align: right; }
    </style>
    """
