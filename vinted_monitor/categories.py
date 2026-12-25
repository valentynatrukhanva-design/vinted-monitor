"""Category checkboxes shown in the app → words matched against an item's title and category path.

Vinted shows titles and categories in the language of each site, so every category has
keywords in the languages of all 25 Vinted sites: English, Italian, French, German, Spanish,
Dutch, Portuguese, Polish, Czech, Slovak, Hungarian, Romanian, Croatian, Slovenian, Greek,
Lithuanian, Latvian, Estonian, Finnish, Swedish and Danish. Matching is "the word occurs in the
text", so word stems are used (e.g. "hættetrøj" for hættetrøje/hættetrøjer).
"""
from __future__ import annotations

PRESETS: dict[str, list[str]] = {
    "Худи": [
        "hoodie", "hoodies", "hooded", "felpa", "felpe", "sweatshirt", "pullover",          # en it
        "sweat à capuche", "capuche",                                                     # fr
        "kapuzenpullover", "kapuzen",                                                      # de
        "sudadera", "capucha",                                                             # es
        "capuchon",                                                                        # nl
        "com capuz", "camisola com capuz", "capuz",                                        # pt
        "bluza", "z kapturem",                                                             # pl
        "mikina", "s kapucí", "s kapucňou",                                                # cs sk
        "kapucnis",                                                                        # hu
        "hanorac",                                                                         # ro
        "hudica", "s kapuljačom", "kapuljač",                                              # hr
        "s kapuco", "kapuco",                                                              # sl
        "φούτερ", "κουκούλα",                                                              # el
        "džemperis", "gobtuv",                                                             # lt lv
        "kapuc",                                                                           # lv
        "pusa", "kapuuts",                                                                 # et
        "huppari", "huppu",                                                                # fi
        "huvtröja", "luvtröja", "hood",                                                    # sv
        "hættetrøj", "hætte",                                                              # da
    ],
    "Свитшоты и свитеры": [
        "sweater", "jumper", "cardigan", "knit", "maglione", "maglioni", "maglia",
        "pull", "gilet", "sweat",                                                          # fr
        "strickjacke", "strickpullover", "pulli",                                          # de
        "jersey", "suéter", "rebeca", "punto",                                             # es
        "trui", "vest", "gebreid",                                                         # nl
        "camisola", "malha",                                                               # pt
        "sweter", "kardigan",                                                              # pl
        "svetr", "sveter", "pletený",                                                      # cs sk
        "pulóver", "kardigán",                                                             # hu
        "pulover",                                                                         # ro hr sl
        "džemper", "vesta", "jopica",                                                      # hr sl
        "πουλόβερ", "ζακέτα",                                                              # el
        "megztinis",                                                                       # lt
        "kampsun",                                                                         # et
        "neule", "villapaita", "neuletakki",                                               # fi
        "tröja", "stickad", "kofta",                                                       # sv
        "strik", "trøje",                                                                  # da
    ],
    "Футболки и топы": [
        "t-shirt", "tee", "tank", "top", "blouse", "canotta", "maglietta", "magliette", "camicetta",
        "débardeur",                                                                       # fr
        "oberteil", "shirt",                                                               # de
        "camiseta",                                                                        # es pt
        "koszulka", "bluzka",                                                              # pl
        "tričko", "halenka", "blúzka",                                                     # cs sk
        "póló", "felső", "blúz",                                                           # hu
        "tricou", "bluză",                                                                 # ro
        "majica", "bluza",                                                                 # hr sl
        "μπλούζα", "τοπ",                                                                  # el
        "marškinėliai", "palaidinė",                                                       # lt
        "t-krekls", "blūze",                                                               # lv
        "t-särk", "pluus", "topp",                                                         # et
        "t-paita", "toppi",                                                                # fi
        "linne", "blus",                                                                   # sv
        "bluse",                                                                           # da
    ],
    "Рубашки": [
        "shirt", "camicia", "camicie", "chemise", "hemd", "camisa", "overhemd", "koszula",
        "košile", "košeľa", "cămașă", "camasa", "košulja", "srajca", "πουκάμισο",
        "marškiniai", "krekls", "särk", "kauluspaita", "skjorta", "skjorte",
    ],
    "Куртки и пальто": [
        "jacket", "coat", "parka", "puffer", "giacca", "giacche", "cappotto", "piumino", "gilet",
        "veste", "manteau", "doudoune", "blouson",                                         # fr
        "jacke", "mantel", "daunenjacke",                                                  # de
        "chaqueta", "abrigo", "cazadora", "plumífero",                                     # es
        "jas", "jack",                                                                     # nl
        "casaco", "blusão", "sobretudo", "kispo",                                          # pt
        "kurtka", "płaszcz",                                                               # pl
        "bunda", "kabát",                                                                  # cs sk hu
        "dzseki",                                                                          # hu
        "geacă", "geaca", "palton",                                                        # ro
        "jakna", "kaput", "plašč",                                                         # hr sl
        "μπουφάν", "παλτό",                                                                # el
        "striukė", "paltas",                                                               # lt
        "jaka", "mētelis",                                                                 # lv
        "jope", "mantel",                                                                  # et
        "takki",                                                                           # fi
        "jacka", "kappa",                                                                  # sv
        "jakke", "frakke",                                                                 # da
    ],
    "Джинсы и брюки": [
        "jeans", "pants", "trousers", "chinos", "joggers", "pantaloni",
        "jean", "pantalon",                                                                # fr
        "hose",                                                                            # de
        "vaqueros", "pantalón",                                                            # es
        "spijkerbroek", "broek",                                                           # nl
        "calças", "calça",                                                                 # pt
        "jeansy", "spodnie", "dżinsy",                                                     # pl
        "džíny", "kalhoty", "nohavice", "rifle", "džínsy",                                 # cs sk
        "farmer", "nadrág",                                                                # hu
        "blugi",                                                                           # ro
        "traperice", "hlače", "kavbojke",                                                  # hr sl
        "τζιν", "παντελόνι",                                                               # el
        "džinsai", "kelnės",                                                               # lt
        "džinsi", "bikses",                                                                # lv
        "teksad", "püksid",                                                                # et
        "farkut", "housut",                                                                # fi
        "byxor",                                                                           # sv
        "bukser",                                                                          # da
    ],
    "Леггинсы": [
        "leggings", "legging", "tights", "mallas", "legginsy", "legíny", "colanți", "colanti",
        "tajice", "pajkice", "κολάν", "tamprės", "legingi", "retuusid", "leggingsit", "trikoot",
    ],
    "Шорты": [
        "shorts", "short", "pantaloncini", "kurze hose", "pantalón corto", "korte broek", "calções",
        "szorty", "spodenki", "šortky", "kraťasy", "rövidnadrág", "pantaloni scurți", "kratke hlače",
        "σορτς", "βερμούδα", "šortai", "šorti", "lühikesed püksid", "šortsid", "shortsit",
    ],
    "Платья": [
        "dress", "abito", "vestito", "vestiti", "robe", "kleid", "vestido", "jurk", "sukienka",
        "šaty", "ruha", "rochie", "haljina", "obleka", "φόρεμα", "suknelė", "kleita", "kleit",
        "mekko", "klänning", "kjole",
    ],
    "Юбки": [
        "skirt", "gonna", "gonne", "jupe", "rock ", "rock,", "falda", "rokje", "saia", "spódnica",
        "sukně", "sukňa", "szoknya", "fustă", "fusta", "suknja", "krilo", "φούστα", "sijonas",
        "svārki", "seelik", "hame", "kjol", "nederdel",
    ],
    "Спортивная одежда": [
        "sport", "activewear", "sports bra", "reggiseno sportivo", "tuta", "fitness", "gym", "yoga",
        "running", "training", "trening", "treningowe", "sportowe", "survêtement", "trainingsanzug",
        "chándal", "trainingspak", "fato de treino", "edző", "trening", "αθλητικ", "treeningu",
        "urheilu", "träning", "træning",
    ],
    "Кроссовки": [
        "sneakers", "sneaker", "trainers", "running shoes", "scarpe da ginnastica",
        "baskets",                                                                         # fr
        "turnschuhe",                                                                      # de
        "zapatillas", "deportivas",                                                        # es
        "gympen",                                                                          # nl
        "sapatilhas", "ténis",                                                             # pt
        "sneakersy", "buty sportowe", "adidasy",                                           # pl
        "tenisky",                                                                         # cs sk
        "sportcipő", "edzőcipő",                                                           # hu
        "adidași", "adidasi", "teniși",                                                    # ro
        "tenisice", "superge",                                                             # hr sl
        "αθλητικά παπούτσια",                                                              # el
        "sportbačiai", "sporta apavi", "kedas",                                            # lt lv
        "tossud",                                                                          # et
        "lenkkarit", "tennarit",                                                           # fi
        "gympaskor",                                                                       # sv
    ],
    "Обувь": [
        "shoes", "boots", "sandals", "heels", "loafers", "scarpe", "stivali", "sandali", "mocassini",
        "chaussures", "bottes", "sandales", "escarpins", "mocassins",                      # fr
        "schuhe", "stiefel", "sandalen",                                                   # de nl
        "zapatos", "botas", "sandalias",                                                   # es
        "schoenen", "laarzen",                                                             # nl
        "sapatos", "sandálias",                                                            # pt
        "buty", "kozaki", "sandały",                                                       # pl
        "boty", "sandály", "topánky", "čižmy",                                             # cs sk
        "cipő", "csizma", "szandál",                                                       # hu
        "pantofi", "cizme", "sandale",                                                     # ro hr
        "cipele", "čizme", "čevlji", "škornji",                                            # hr sl
        "παπούτσια", "μπότες",                                                             # el
        "batai", "basutės",                                                                # lt
        "kurpes", "zābaki",                                                                # lv
        "kingad", "saapad",                                                                # et
        "kengät", "saappaat",                                                              # fi
        "skor", "stövlar",                                                                 # sv
        "sko ", "støvler", "sandaler",                                                     # da
    ],
    "Сумки": [
        "bag", "handbag", "backpack", "tote", "borsa", "borse", "zaino",
        "sac à", "sac ", "sacoche",                                                        # fr
        "tasche", "rucksack",                                                              # de
        "bolso", "mochila",                                                                # es pt
        "handtas", "schoudertas", "rugzak",                                                # nl
        "mala", "bolsa",                                                                   # pt
        "torebka", "torba", "plecak",                                                      # pl hr
        "kabelka", "batoh", "taška",                                                       # cs sk
        "táska",                                                                           # hu
        "geantă", "geanta", "rucsac",                                                      # ro
        "ruksak", "torbica", "nahrbtnik",                                                  # hr sl
        "τσάντα",                                                                          # el
        "rankinė", "kuprinė",                                                              # lt
        "soma",                                                                            # lv
        "seljakott", "kott",                                                               # et
        "laukku", "reppu",                                                                 # fi
        "väska", "ryggsäck",                                                               # sv
        "taske", "rygsæk",                                                                 # da
    ],
    "Аксессуары": [
        "hat", "cap", "scarf", "belt", "wallet", "beanie", "cappello", "sciarpa", "cintura", "portafoglio",
        "chapeau", "casquette", "écharpe", "ceinture", "bonnet", "portefeuille",           # fr
        "mütze", "schal", "gürtel", "kappe",                                               # de
        "gorra", "bufanda", "cinturón", "sombrero",                                        # es
        "muts", "sjaal", "riem",                                                           # nl
        "chapéu", "boné", "cachecol", "cinto",                                             # pt
        "czapka", "szalik", "pasek",                                                       # pl
        "čepice", "šála", "pásek", "čiapka", "opasok",                                     # cs sk
        "sapka", "sál",                                                                    # hu
        "căciulă", "fular", "curea",                                                       # ro
        "kapa", "šal", "remen",                                                            # hr sl
        "καπέλο", "κασκόλ", "ζώνη",                                                        # el
        "kepurė", "šalikas", "diržas",                                                     # lt
        "cepure", "šalle", "josta",                                                        # lv
        "müts", "sall", "vöö",                                                             # et
        "pipo", "huivi", "vyö", "lippis",                                                  # fi
        "mössa", "halsduk", "bälte", "keps",                                               # sv
        "halstørklæde", "bælte", "kasket",                                                 # da
    ],
}


def keywords_for(labels: list[str]) -> list[str]:
    words: list[str] = []
    for label in labels:
        for w in PRESETS.get(label, []):
            w = w.casefold()
            if w not in words:
                words.append(w)
    return words
