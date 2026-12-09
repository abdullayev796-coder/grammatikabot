"""Kontent: mashq savollari, monolog kartalari, lug'at. O'zingizga moslab tahrirlang."""

CRIT = ["nahw", "sarf", "irob", "talaffuz", "ravonlik"]
CRIT_UZ = {"nahw": "Nahv", "sarf": "Sarf", "irob": "I'rob", "talaffuz": "Talaffuz", "ravonlik": "Ravonlik"}
TYPE_UZ = {"nahw": "Nahv", "sarf": "Sarf", "irob": "I'rob", "talaffuz": "Talaffuz", "lugat": "Lug'at"}


def level_of(score: int) -> str:
    for lim, name in ((90, "C2"), (75, "C1"), (60, "B2"), (45, "B1"), (30, "A2")):
        if score >= lim:
            return name
    return "A1"


# Qisqa savollar: (arabcha, o'zbekcha). Yangisini ro'yxat OXIRIGA qo'shing.
SHORT = [
    ("عرّف بنفسك: اسمك وعمرك وعملك.", "O'zingizni tanishtiring: ism, yosh, kasb"),
    ("تحدث عن عائلتك.", "Oilangiz haqida gapiring"),
    ("ماذا تفعل في يومك عادة؟", "Odatda kuningiz qanday o'tadi?"),
    ("ما هوايتك المفضلة ولماذا؟", "Sevimli mashg'ulotingiz va nega"),
    ("صف مدينتك.", "Shahringizni tasvirlang"),
    ("ماذا أكلت أمس؟", "Kecha nima yedingiz?"),
    ("تحدث عن آخر سفر قمت به.", "Oxirgi safaringiz haqida"),
    ("ما خططك للعطلة القادمة؟", "Kelgusi ta'til rejalaringiz"),
    ("لماذا تتعلم اللغة العربية؟", "Nega arab tilini o'rganyapsiz?"),
    ("صف بيتك.", "Uyingizni tasvirlang"),
    ("من صديقك المقرب وكيف تعرفت عليه؟", "Eng yaqin do'stingiz va qanday tanishgansiz"),
    ("ما الطعام الذي تحبه وكيف يحضّر؟", "Yoqtirgan taomingiz va uning tayyorlanishi"),
]

# Monolog kartalari (Part 2): (arabcha mavzu, o'zbekcha, reja nuqtalari)
CARDS = [
    ("تحدث عن مكان زرته وأعجبك", "Borgan va yoqqan joyingiz haqida",
     ["Qayerda edi?", "Qachon va kim bilan bordingiz?", "U yerda nima qildingiz?", "Nega sizga yoqdi?"]),
    ("تحدث عن شخص أثّر في حياتك", "Hayotingizga ta'sir qilgan inson haqida",
     ["Kim u?", "Qanday tanishgansiz?", "U qanday inson?", "Sizga qanday ta'sir qildi?"]),
    ("تحدث عن كتاب أو فيلم أعجبك", "Yoqqan kitob yoki film haqida",
     ["Nomi va muallifi/rejissyori", "Nima haqida?", "Qachon ko'rdingiz/o'qidingiz?", "Nega yoqdi?"]),
    ("تحدث عن يوم لا تنساه", "Unutilmas kun haqida",
     ["Qachon bo'lgan?", "Qayerda va kim bilan?", "Nima sodir bo'ldi?", "Nega unutmaysiz?"]),
    ("تحدث عن مهنة تحلم بها", "Orzu qilgan kasbingiz haqida",
     ["Bu qanday kasb?", "Nega aynan shu?", "Nimalar kerak bo'ladi?", "Unga qanday erishasiz?"]),
    ("تحدث عن عادة جيدة تريد اكتسابها", "Yoqimli odat orttirish haqida",
     ["Qanday odat?", "Nega kerak?", "Hozirgacha nima to'sqinlik qildi?", "Qanday reja qilasiz?"]),
]

# Lug'at: mavzu -> (sarlavha, [(arabcha, o'zbekcha)]). Yangi so'zni mavzu OXIRIGA qo'shing.
VOCAB = {
    "oila": ("👨‍👩‍👧 Oila", [
        ("أُمّ", "ona"), ("أَب", "ota"), ("أَخ", "aka yoki uka"), ("أُخْت", "opa yoki singil"),
        ("جَدّ", "bobo"), ("جَدَّة", "buvi"), ("عَمّ", "amaki (otaning akasi)"),
        ("خَال", "tog'a (onaning akasi)"), ("اِبْن", "o'g'il"), ("بِنْت", "qiz")]),
    "maktab": ("🏫 Maktab", [
        ("مَدْرَسَة", "maktab"), ("مُعَلِّم", "o'qituvchi"), ("طَالِب", "talaba, o'quvchi"),
        ("كِتَاب", "kitob"), ("قَلَم", "qalam, ruchka"), ("دَفْتَر", "daftar"),
        ("فَصْل", "sinf xonasi"), ("سَبُّورَة", "doska"), ("دَرْس", "dars"), ("اِمْتِحَان", "imtihon")]),
    "ovqat": ("🍽 Ovqat", [
        ("خُبْز", "non"), ("مَاء", "suv"), ("لَحْم", "go'sht"), ("أَرُزّ", "guruch"),
        ("حَلِيب", "sut"), ("تُفَّاح", "olma"), ("شَاي", "choy"), ("سَمَك", "baliq"),
        ("بَيْض", "tuxum"), ("جُبْن", "pishloq")]),
    "safar": ("✈️ Safar", [
        ("مَطَار", "aeroport"), ("جَوَاز سَفَر", "xorijiy pasport"), ("تَذْكِرَة", "chipta"),
        ("فُنْدُق", "mehmonxona"), ("حَقِيبَة", "sumka, chamadon"), ("قِطَار", "poyezd"),
        ("طَائِرَة", "samolyot"), ("شَارِع", "ko'cha"), ("خَرِيطَة", "xarita"), ("رِحْلَة", "safar, reys")]),
    "ish": ("💼 Ish", [
        ("عَمَل", "ish"), ("مُوَظَّف", "xodim"), ("شَرِكَة", "kompaniya"), ("مُدِير", "direktor, rahbar"),
        ("رَاتِب", "maosh"), ("اِجْتِمَاع", "yig'ilish"), ("مَكْتَب", "ofis, idora"),
        ("طَبِيب", "shifokor"), ("مُهَنْدِس", "muhandis"), ("سُوق", "bozor")]),
}
WORDS = [(k, ar, uz) for k, (_, ws) in VOCAB.items() for ar, uz in ws]


def theme_ids(theme: str) -> list[int]:
    return [i for i, w in enumerate(WORDS) if w[0] == theme]


# Grammatika mavzulari (matnli testlar uchun): kalit -> (sarlavha, AI uchun izoh)
TOPICS = {
    "kaana": ("Kaana va uning opalari", "كان وأخواتها: اسم كان مرفوع وخبرها منصوب (كان، أصبح، ليس، صار، ظل)"),
    "inna": ("Inna va uning opalari", "إن وأخواتها: اسم إن منصوب وخبرها مرفوع (إن، أن، لكن، ليت، لعل)"),
    "idofa": ("Idofa (izofa)", "الإضافة: المضاف والمضاف إليه المجرور، حذف التنوين وأل من المضاف"),
    "jam": ("Jam' (ko'plik) shakllari", "الجمع: جمع المذكر السالم، المؤنث السالم، جمع التكسير الشائع"),
    "irob": ("I'rob: marfu', mansub, majrur", "الإعراب: علامات الرفع والنصب والجر في الأسماء"),
    "fiil": ("Fe'l tuslanishi", "تصريف الفعل الماضي والمضارع مع الضمائر"),
    "sifat": ("Sifat va mavsuf moslashuvi", "النعت والمنعوت: المطابقة في الجنس والعدد والتعريف والإعراب"),
    "adad": ("Sanoq sonlar (adad va ma'dud)", "العدد والمعدود: مخالفة العدد للمعدود من 3 إلى 10"),
    "jar": ("Jar harflari", "حروف الجر ومجرورها: في، على، من، إلى، عن، ب، ل"),
    "nafy": ("Inkor shakllari", "النفي: ما، لا، لم، لن، ليس وما بعدها من حركات"),
}
