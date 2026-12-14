"""CEFR Speaking savollar banki: Part 1.1, 1.2, 2, 3 (har birida 15 tadan). Arabcha + o'zbekcha izoh."""

# Part 1.1: oddiy shaxsiy savol (ar, uz)
P11 = [
    ("ما اسمك وما هي هوايتك المفضلة؟", "Ismingiz nima va sevimli mashg'ulotingiz nima?"),
    ("كيف تقضي وقت فراغك؟", "Bo'sh vaqtingizni qanday o'tkazasiz?"),
    ("ماذا تفعل في عطلة نهاية الأسبوع؟", "Dam olish kunlari nima qilasiz?"),
    ("هل تفضل الدراسة في الصباح أم في المساء؟ لماذا؟", "Ertalab o'qishni yoqtirasizmi yoki kechqurunmi? Nega?"),
    ("كم فردًا في أسرتك؟ حدثني عنهم.", "Oilangizda necha kishi bor? Ular haqida gapirib bering."),
    ("ما هو طعامك المفضل ولماذا؟", "Sevimli taomingiz nima va nega?"),
    ("ماذا تحب أن تشرب في الصباح؟", "Ertalab nima ichishni yoqtirasiz?"),
    ("كيف تذهب إلى الدراسة أو العمل كل يوم؟", "Har kuni o'qishga yoki ishga qanday borasiz?"),
    ("في أي مدينة تسكن وهل تحبها؟", "Qaysi shaharda yashaysiz va uni yoqtirasizmi?"),
    ("ما هو فصلك المفضل في السنة ولماذا؟", "Yilning sevimli faslingiz qaysi va nega?"),
    ("هل تحب السفر؟ إلى أين سافرت من قبل؟", "Sayohatni yoqtirasizmi? Oldin qayerga borgansiz?"),
    ("ما نوع الأفلام أو الموسيقى التي تفضلها؟", "Qanday filmlar yoki musiqani yoqtirasiz?"),
    ("ماذا فعلت أمس بعد الدراسة؟", "Kecha o'qishdan keyin nima qildingiz?"),
    ("هل تستخدم الهاتف كثيرًا؟ ولأي غرض؟", "Telefondan ko'p foydalanasizmi? Nima maqsadda?"),
    ("ما هي خططك لهذا الأسبوع؟", "Shu haftaga rejalaringiz qanday?"),
]

# Part 1.2: ikki rasm (matnli tavsif) + savol: (A ar, A uz, B ar, B uz, savol ar, savol uz)
P12 = [
    ("طالب يذاكر في المكتبة", "Kutubxonada dars qilayotgan talaba", "طالب يلعب كرة القدم مع أصدقائه", "Do'stlari bilan futbol o'ynayotgan talaba",
     "أي نشاط تفضل ولماذا؟", "Qaysi mashg'ulotni afzal ko'rasiz va nega?"),
    ("عائلة تتناول العشاء في البيت", "Uyda kechki ovqat yeyotgan oila", "أصدقاء يأكلون في مطعم", "Restoranda ovqatlanayotgan do'stlar",
     "أين تفضل أن تتناول الطعام؟", "Qayerda ovqatlanishni afzal ko'rasiz?"),
    ("رجل يسافر بالقطار", "Poyezdda sayohat qilayotgan erkak", "امرأة تسافر بالطائرة", "Samolyotda sayohat qilayotgan ayol",
     "ما هي أفضل وسيلة للسفر برأيك؟", "Sizningcha, eng yaxshi sayohat vositasi qaysi?"),
    ("شاب يقرأ كتابًا ورقيًا", "Qog'oz kitob o'qiyotgan yigit", "شاب يقرأ على الهاتف", "Telefondan o'qiyotgan yigit",
     "ماذا تفضل: الكتاب الورقي أم الإلكتروني؟", "Nimani afzal ko'rasiz: qog'oz kitobnimi yoki elektronnimi?"),
    ("بيت جميل في القرية", "Qishloqdagi chiroyli uy", "شقة حديثة في المدينة", "Shahardagi zamonaviy kvartira",
     "أين تفضل أن تعيش ولماذا؟", "Qayerda yashashni afzal ko'rasiz va nega?"),
    ("طبيب في المستشفى", "Kasalxonadagi shifokor", "معلم في الفصل", "Sinfdagi o'qituvchi",
     "أي مهنة تفضل ولماذا؟", "Qaysi kasbni afzal ko'rasiz va nega?"),
    ("أطفال يلعبون في الحديقة", "Bog'da o'ynayotgan bolalar", "أطفال يلعبون ألعابًا إلكترونية", "Elektron o'yin o'ynayotgan bolalar",
     "ما رأيك في هذين النشاطين؟", "Bu ikki mashg'ulot haqida fikringiz qanday?"),
    ("رجل يتسوق في سوق شعبي", "An'anaviy bozorda xarid qilayotgan erkak", "امرأة تتسوق عبر الإنترنت", "Internetdan xarid qilayotgan ayol",
     "كيف تفضل أن تتسوق؟", "Qanday xarid qilishni afzal ko'rasiz?"),
    ("يوم مشمس على الشاطئ", "Sohildagi quyoshli kun", "يوم ثلجي في الجبال", "Tog'dagi qorli kun",
     "أين تفضل أن تقضي عطلتك؟", "Ta'tilni qayerda o'tkazishni afzal ko'rasiz?"),
    ("طلاب يدرسون في مجموعة", "Guruhda o'qiyotgan talabalar", "طالب يدرس وحده", "Yolg'iz o'qiyotgan talaba",
     "ما هي الطريقة الأفضل للدراسة؟", "O'qishning eng yaxshi usuli qaysi?"),
    ("شخص يركب الدراجة في المدينة", "Shaharda velosiped haydayotgan odam", "شخص يقود سيارة", "Mashina haydayotgan odam",
     "ما أفضل وسيلة للتنقل داخل المدينة؟", "Shahar ichida yurishning eng yaxshi vositasi qaysi?"),
    ("حفل زفاف تقليدي", "An'anaviy to'y", "حفل زفاف حديث", "Zamonaviy to'y",
     "أيهما تفضل ولماذا؟", "Qaysinisini afzal ko'rasiz va nega?"),
    ("شخص يطبخ في البيت", "Uyda ovqat pishirayotgan odam", "شخص يشتري وجبة سريعة", "Tez tayyorlanadigan taom sotib olayotgan odam",
     "ماذا تفضل ولماذا؟", "Nimani afzal ko'rasiz va nega?"),
    ("رياضي يتدرب في النادي", "Sport zalida mashq qilayotgan sportchi", "شخص يمشي في الحديقة", "Bog'da sayr qilayotgan odam",
     "كيف تحافظ على صحتك؟", "Sog'lig'ingizni qanday saqlaysiz?"),
    ("معلم يشرح على السبورة", "Doskada tushuntirayotgan o'qituvchi", "معلم يشرح عبر الإنترنت", "Onlayn tushuntirayotgan o'qituvchi",
     "أي طريقة للتعلم تفضل؟", "O'rganishning qaysi usulini afzal ko'rasiz?"),
]

# Part 2: monolog (2 daqiqa): (ar, uz, reja nuqtalari)
P2 = [
    ("تحدث عن رحلة لا تنساها", "Unutilmas sayohat haqida gapiring",
     ["Qayerga va qachon borgansiz?", "Kim bilan?", "Nimalarni ko'rdingiz?", "Nega unutilmas?"]),
    ("تحدث عن مدينتك أو قريتك", "Shahringiz yoki qishlog'ingiz haqida gapiring",
     ["Qayerda joylashgan?", "Nimasi bilan mashhur?", "Yaxshi tomonlari", "Qanday o'zgarishlar kerak?"]),
    ("تحدث عن معلم أو معلمة أثّر فيك", "Sizga ta'sir qilgan o'qituvchi haqida gapiring",
     ["Kim va qaysi fan?", "Qanday inson?", "Sizga nimani o'rgatdi?", "Nega eslab qolasiz?"]),
    ("تحدث عن هواية تحبها", "Yoqtirgan sevimli mashg'ulotingiz haqida gapiring",
     ["Bu qanday mashg'ulot?", "Qachon boshlagansiz?", "Qanchalik tez-tez shug'ullanasiz?", "Foydasi nima?"]),
    ("تحدث عن عيد أو مناسبة في بلدك", "Yurtingizdagi bayram haqida gapiring",
     ["Qaysi bayram?", "Qachon nishonlanadi?", "An'analari", "Sizga nega yoqadi?"]),
    ("تحدث عن وجبتك المفضلة وكيف تُحضَّر", "Sevimli taomingiz va uning tayyorlanishi haqida",
     ["Taom nomi", "Masalliqlar", "Qanday tayyorlanadi?", "Qachon yeysiz?"]),
    ("تحدث عن أفضل صديق لك", "Eng yaqin do'stingiz haqida gapiring",
     ["Kim va qanday tanishgansiz?", "Tashqi ko'rinishi va fe'li", "Birga nima qilasiz?", "Nega yaqinsiz?"]),
    ("تحدث عن مهنة تحلم بها", "Orzu qilgan kasbingiz haqida gapiring",
     ["Qaysi kasb?", "Nega aynan shu?", "Nimalar kerak?", "Kelajakdagi rejalaringiz"]),
    ("تحدث عن كتاب قرأته مؤخرًا", "Yaqinda o'qigan kitobingiz haqida gapiring",
     ["Nomi va muallifi", "Qisqacha mazmuni", "Sizga yoqqan joyi", "Boshqalarga tavsiya qilasizmi?"]),
    ("تحدث عن يوم مدرسي أو جامعي مميز", "Esda qolarli o'qish kuni haqida gapiring",
     ["Qachon bo'lgan?", "Nima sodir bo'ldi?", "Kim bilan edi?", "Nega esda qoldi?"]),
    ("تحدث عن بيتك المثالي", "Orzu qilgan uyingiz haqida gapiring",
     ["Qayerda bo'lardi?", "Nechta xona?", "Ichida nimalar bo'lardi?", "Nega aynan shunday?"]),
    ("تحدث عن تجربة تعلمت منها درسًا", "Sizga saboq bo'lgan tajriba haqida gapiring",
     ["Nima bo'lgan?", "Qachon va qayerda?", "Qanday xulosa chiqardingiz?", "Hozir nimani o'zgartirdingiz?"]),
    ("تحدث عن تأثير التكنولوجيا في حياتك", "Texnologiyaning hayotingizga ta'siri haqida gapiring",
     ["Qanday qurilmalardan foydalanasiz?", "Foydali tomonlari", "Zararli tomonlari", "Kelajakda qanday bo'ladi?"]),
    ("تحدث عن رياضة تحبها", "Yoqtirgan sport turingiz haqida gapiring",
     ["Qaysi sport?", "Qoidalari qisqacha", "Siz o'ynaysizmi yoki tomosha qilasizmi?", "Sog'liqqa foydasi"]),
    ("تحدث عن بلد تتمنى أن تزوره", "Borishni orzu qilgan davlatingiz haqida gapiring",
     ["Qaysi davlat?", "Nega aynan u?", "U yerda nimalarni ko'rmoqchisiz?", "Qachon borishni rejalashtirgansiz?"]),
]

# Part 3: bahs (2 daqiqa): (fikr ar, uz, foyda tomoni (uz), zarar tomoni (uz))
P3 = [
    ("الدراسة عبر الإنترنت أفضل من الدراسة في الفصل.", "Onlayn ta'lim sinfda o'qishdan yaxshiroq.",
     ["Qulay va vaqtni tejaydi", "Istalgan joydan o'qish mumkin"], ["Muloqot kam bo'ladi", "Diqqatni jamlash qiyin"]),
    ("يجب أن يتعلم كل طالب لغة أجنبية واحدة على الأقل.", "Har bir o'quvchi kamida bitta chet tilini o'rganishi kerak.",
     ["Ish imkoniyatlari ko'payadi", "Madaniyatlarni tushunish oson bo'ladi"], ["Vaqt va kuch talab qiladi", "Hamma uchun qiziq emas"]),
    ("الهاتف المحمول مفيد للأطفال.", "Mobil telefon bolalar uchun foydali.",
     ["Ota-ona bilan aloqa", "O'rganish ilovalari"], ["Ko'rish va sog'liqqa zarar", "O'yinga berilib ketish"]),
    ("العمل من البيت أفضل من العمل في المكتب.", "Uydan ishlash ofisda ishlashdan yaxshiroq.",
     ["Yo'lga vaqt ketmaydi", "Oila bilan ko'proq vaqt"], ["Jamoadan ajralib qolish", "Ish va dam olish chegarasi yo'qoladi"]),
    ("السفر إلى الخارج يجعل الإنسان أكثر ثقافة.", "Chet elga sayohat insonni madaniyatliroq qiladi.",
     ["Yangi odatlar bilan tanishish", "Dunyoqarash kengayadi"], ["Qimmat", "Vaqt va xavfsizlik muammolari"]),
    ("يجب أن تكون الرياضة مادة إجبارية في المدارس.", "Sport maktabda majburiy fan bo'lishi kerak.",
     ["Sog'liq uchun foydali", "Intizomni o'rgatadi"], ["Hamma sportni yoqtirmaydi", "Boshqa fanlarga vaqt kamayadi"]),
    ("وسائل التواصل الاجتماعي تؤثر سلبًا في الشباب.", "Ijtimoiy tarmoqlar yoshlarga salbiy ta'sir qiladi.",
     ["Vaqtni behuda ketkazadi", "Yolg'izlik va stress"], ["Yangiliklar va bilim manbai", "Do'stlar bilan aloqa"]),
    ("العيش في المدينة أفضل من العيش في القرية.", "Shaharda yashash qishloqda yashashdan yaxshiroq.",
     ["Ish va ta'lim imkoniyatlari", "Xizmatlar ko'p"], ["Havo ifloslanishi va shovqin", "Hayot qimmat"]),
    ("الكتب الورقية ستختفي في المستقبل.", "Qog'oz kitoblar kelajakda yo'qoladi.",
     ["Elektron kitoblar qulay va arzon", "Joy egallamaydi"], ["Qog'oz kitobning o'z ta'mi bor", "Ko'zga kamroq zarar"]),
    ("يجب على الشباب أن يعملوا أثناء الدراسة.", "Yoshlar o'qish davomida ishlashi kerak.",
     ["Tajriba va mustaqillik", "Pul topish"], ["O'qishga vaqt kamayadi", "Charchoq"]),
    ("الواجبات المنزلية ضرورية للطلاب.", "Uy vazifasi o'quvchilar uchun zarur.",
     ["Bilimni mustahkamlaydi", "Mas'uliyatni o'rgatadi"], ["Dam olishga vaqt qolmaydi", "Stressni oshiradi"]),
    ("الألعاب الإلكترونية مضيعة للوقت.", "Elektron o'yinlar vaqtni yo'qotishdir.",
     ["Sog'liq va o'qishga zarar", "Bog'lanib qolish"], ["Fikrlashni rivojlantiradi", "Ingliz va boshqa tillarni o'rgatadi"]),
    ("التسوق عبر الإنترنت أفضل من التسوق في المحلات.", "Internetdan xarid do'konga borishdan yaxshiroq.",
     ["Vaqt va pul tejaydi", "Tanlov ko'p"], ["Mahsulotni ko'rib bo'lmaydi", "Aldanish xavfi"]),
    ("يجب أن يعيش الأبناء مع والديهم بعد الزواج.", "Farzandlar turmush qurgach ham ota-onasi bilan yashashi kerak.",
     ["Ota-onaga yordam va hurmat", "Xarajat kam"], ["Mustaqillik kamayadi", "Oilaviy kelishmovchiliklar"]),
    ("الذكاء الاصطناعي سيحل محل المعلمين.", "Sun'iy intellekt o'qituvchilarning o'rnini egallaydi.",
     ["Har kim uchun 24/7 yordam", "Tez va shaxsiy tushuntirish"], ["Insoniy munosabat yo'q", "Xatolar va tarbiya masalasi"]),
]

PARTS = {
    "11": ("Part 1.1", "Shaxsiy savollar", P11, 5, 30),
    "12": ("Part 1.2", "Ikki rasmni solishtirish", P12, 10, 45),
    "2": ("Part 2", "Monolog", P2, 60, 120),
    "3": ("Part 3", "Fikr bildirish: bahs", P3, 60, 120),
}


def show(part, idx):
    """-> (bot xabari, AI uchun vazifa matni)"""
    name, desc, bank, _, _ = PARTS[part]
    x = bank[idx]
    if part == "11":
        body = f"{x[0]}\n({x[1]})"
        task = f"CEFR Speaking {name}: savol: {x[0]} ({x[1]}). Qisqa (30 soniya) javob kutiladi."
    elif part == "12":
        body = (f"🖼 A: {x[0]}\n({x[1]})\n🖼 B: {x[2]}\n({x[3]})\n\n❓ {x[4]}\n({x[5]})")
        task = (f"CEFR Speaking {name}: ikki rasm: A) {x[0]}; B) {x[2]}. Savol: {x[4]} ({x[5]}). "
                "Rasmlarni tasvirlash, solishtirish va fikr bildirish kutiladi.")
    elif part == "2":
        body = f"📝 {x[0]}\n({x[1]})\n\nNimalar haqida gapirish mumkin:\n" + "\n".join(f"• {p}" for p in x[2])
        task = f"CEFR Speaking {name} (monolog, 2 daqiqa): {x[0]} ({x[1]}). Reja: {'; '.join(x[2])}"
    else:
        body = (f"💬 {x[0]}\n({x[1]})\n\n✅ Foydasi:\n" + "\n".join(f"• {p}" for p in x[2]) +
                "\n\n❌ Zarari / qarshi:\n" + "\n".join(f"• {p}" for p in x[3]))
        task = (f"CEFR Speaking {name} (bahs, 2 daqiqa): fikr: {x[0]} ({x[1]}). Har ikki tomonni ko'rsatib, "
                "o'z fikrini asoslab gapirish kutiladi.")
    return f"{name} · {desc}\n\n{body}", task
