"""Brand names for autocomplete: a built-in list of popular brands plus brands seen on Vinted."""
from __future__ import annotations

import re
import unicodedata

POPULAR = """
Levi's|Lee|Lemaire|Lacoste|Lululemon|Nike|Adidas|Puma|Reebok|New Balance|Asics|Vans|Converse|Fila|Champion|
Under Armour|The North Face|Patagonia|Arc'teryx|Columbia|Salomon|Mammut|Fjällräven|Helly Hansen|Canada Goose|
Moncler|Stone Island|C.P. Company|Carhartt|Carhartt WIP|Dickies|Stüssy|Supreme|Palace|Kith|Off-White|
Ralph Lauren|Polo Ralph Lauren|Tommy Hilfiger|Tommy Jeans|Calvin Klein|Calvin Klein Jeans|Hugo Boss|BOSS|Hugo|
Gant|Barbour|Burberry|Fred Perry|Ben Sherman|Lyle & Scott|Farah|Superdry|Jack & Jones|Selected Homme|
Vineyard Vines|J.Crew|Banana Republic|Gap|Old Navy|Abercrombie & Fitch|Hollister|American Eagle|Aéropostale|
Brandy Melville|Urban Outfitters|BDG|Free People|Anthropologie|Madewell|Everlane|Reformation|Aritzia|Wilfred|
Babaton|Tna|Zara|Mango|H&M|COS|& Other Stories|Arket|Weekday|Monki|Massimo Dutti|Pull&Bear|Bershka|Stradivarius|
Uniqlo|Primark|New Look|River Island|Topshop|Topman|ASOS|Boohoo|PrettyLittleThing|Missguided|Nasty Gal|Shein|
Reserved|Mohito|Sinsay|Orsay|Promod|Naf Naf|Kiabi|Jennyfer|Pimkie|Camaïeu|Etam|Morgan|Kookaï|Sandro|Maje|
Claudie Pierlot|The Kooples|Ba&sh|Sézane|Rouje|A.P.C.|Ami Paris|Isabel Marant|Isabel Marant Étoile|Zadig & Voltaire|
Comptoir des Cotonniers|Petit Bateau|Saint James|Armor-Lux|Agnès b.|Le Coq Sportif|Kappa|Ellesse|
Sergio Tacchini|Diadora|Lotto|Umbro|Hummel|Kangol|Napapijri|Woolrich|Peuterey|Herno|Save the Duck|K-Way|Colmar|
Diesel|Replay|Pepe Jeans|G-Star Raw|Mustang|Wrangler|Lee Cooper|Guess|Liu Jo|Pinko|Patrizia Pepe|Twinset|
Max Mara|Weekend Max Mara|Marella|Sportmax|Emporio Armani|Armani Exchange|Giorgio Armani|Armani Jeans|
Michael Kors|Michael Michael Kors|Coach|Kate Spade|Tory Burch|Marc Jacobs|DKNY|Donna Karan|Tommy Bahama|
Gucci|Prada|Miu Miu|Louis Vuitton|Chanel|Dior|Christian Dior|Fendi|Versace|Versace Jeans Couture|Balenciaga|
Saint Laurent|Yves Saint Laurent|Givenchy|Valentino|Bottega Veneta|Celine|Loewe|Chloé|See by Chloé|Moschino|
Love Moschino|Dolce & Gabbana|Dsquared2|Philipp Plein|Alexander McQueen|Vivienne Westwood|Kenzo|Maison Margiela|
MM6 Maison Margiela|Acne Studios|Ganni|Samsøe Samsøe|Norse Projects|Wood Wood|Holzweiler|Rotate Birger Christensen|
Stine Goya|Baum und Pferdgarten|Munthe|Mads Nørgaard|Hay|Vero Moda|Only|Pieces|Object|Vila|Noisy May|JDY|
Selected Femme|Envii|Gestuz|Second Female|InWear|Part Two|Kaffe|Saint Tropez|b.young|Ichi|Fransa|Soaked in Luxury|
Minimum|Filippa K|Tiger of Sweden|J.Lindeberg|Nudie Jeans|Cheap Monday|Dr. Denim|Lindex|KappAhl|
Gina Tricot|NA-KD|Bik Bok|Cubus|Marc O'Polo|s.Oliver|Esprit|Street One|Cecil|Tom Tailor|Gerry Weber|Betty Barclay|
Olsen|Opus|Someday|Comma|Drykorn|Closed|Strenesse|Windsor|Jil Sander|Joop!|Bogner|Escada|
Rosner|Brax|Cambio|Mac|Liebeskind Berlin|Tamaris|Rieker|Gabor|Ecco|Clarks|Geox|Birkenstock|Dr. Martens|Timberland|
UGG|Hunter|Crocs|Skechers|Hoka|On Running|Saucony|Brooks|Mizuno|Merrell|Keen|Teva|Veja|Golden Goose|
Common Projects|Axel Arigato|Autry|Onitsuka Tiger|Jordan|Air Jordan|Yeezy|Steve Madden|Aldo|Nine West|Sam Edelman|
Stuart Weitzman|Jimmy Choo|Manolo Blahnik|Christian Louboutin|Salvatore Ferragamo|Tod's|Hogan|Furla|Longchamp|
Mulberry|Radley|Fossil|Lancel|Le Tanneur|Kipling|Eastpak|Herschel|JanSport|Samsonite|
Alo Yoga|Gymshark|Sweaty Betty|Varley|Beyond Yoga|Outdoor Voices|Girlfriend Collective|Vuori|Rhone|Ten Thousand|
Athleta|Fabletics|Spanx|Skims|Victoria's Secret|Pink|Calzedonia|Intimissimi|Tezenis|Yamamay|Hunkemöller|
Triumph|Wolford|Falke|Lands' End|L.L.Bean|Eddie Bauer|Orvis|Filson|Pendleton|Brooks Brothers|
J.Press|Faherty|Johnnie-O|Southern Tide|Peter Millar|Chubbies|Rails|Vince|Theory|Equipment|Joie|Rag & Bone|
AG Jeans|Citizens of Humanity|Mother|Frame|Paige|7 For All Mankind|True Religion|Hudson|J Brand|Agolde|Re/Done|
Good American|Grlfrnd|Lucky Brand|Silver Jeans|Kut from the Kloth|Democracy|NYDJ|Chico's|White House Black Market|
Ann Taylor|Loft|Talbots|Express|Lane Bryant|Torrid|Eloquii|Universal Standard|Lilly Pulitzer|Tuckernuck|
Loeffler Randall|Ulla Johnson|Doen|Zimmermann|Alice + Olivia|Cinq à Sept|Diane von Furstenberg|Self-Portrait|
Ted Baker|Reiss|Whistles|Hobbs|Jigsaw|Joules|Boden|White Stuff|Seasalt|FatFace|Phase Eight|Karen Millen|
AllSaints|Scotch & Soda|Paul Smith|PS Paul Smith|Pretty Green|Belstaff|Hackett|Crew Clothing|
Musto|Henri Lloyd|Sebago|Sperry|Rains|Stutterheim|Ilse Jacobsen|Didriksons|
Bergans|Norrøna|Haglöfs|Peak Performance|Houdini|Icebreaker|Smartwool|Rab|Montane|Berghaus|Jack Wolfskin|
Vaude|Schöffel|Ortovox|Dynafit|La Sportiva|Scarpa|Black Diamond|Marmot|Mountain Hardwear|Outdoor Research|
Kathmandu|Quiksilver|Roxy|Billabong|Rip Curl|O'Neill|Volcom|Hurley|DC Shoes|Element|Santa Cruz|Thrasher|
Obey|HUF|Dime|Missoni|Etro|
Marni|Sacai|Comme des Garçons|Comme des Garçons Play|Issey Miyake|Pleats Please|Yohji Yamamoto|Y-3|Bape|A Bathing Ape|
Evisu|Neighborhood|Visvim|Kapital|Needles|Engineered Garments|Beams|Nanamica|Snow Peak|And Wander|Goldwin|
Represent|Fear of God|Essentials|Fear of God Essentials|Rhude|Amiri|Palm Angels|Heron Preston|Marcelo Burlon|
Casablanca|Jacquemus|Nanushka|The Frankie Shop|Toteme|By Malene Birger|Day Birger et Mikkelsen|
Malene Birger|Hope|Our Legacy|Acne|Uniqlo U|Mint Velvet|Monsoon|Accessorize|
Desigual|Benetton|United Colors of Benetton|Sisley|Ovs|Motivi|Terranova|Calliope|Alcott|Gaudì|Fracomina|
Elisabetta Franchi|Blumarine|Ermanno Scervino|Alberta Ferretti|Philosophy di Lorenzo Serafini|Brunello Cucinelli|
Loro Piana|Fabiana Filippi|Peserico|Woolrich Italia|Fay|Paul & Shark|North Sails|Sun68|Refrigiwear|Blauer|
Ciesse Piumini|Invicta|Sundek|MC2 Saint Barth|Vilebrequin|Orlebar Brown
"""

_SEP = re.compile(r"[^0-9a-z]+")


def norm(text: str) -> str:
    """'Levi’s' / 'LEVIS' / 'levi s' → 'levis'; accents removed."""
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii")
    return _SEP.sub("", text.casefold())


def _words(name: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii").casefold()
    return [w for w in re.split(r"[^0-9a-z]+", plain) if w]


def popular() -> list[str]:
    seen, out = set(), []
    for name in (x.strip() for x in POPULAR.replace("\n", "").split("|")):
        if name and norm(name) not in seen:
            seen.add(norm(name))
            out.append(name)
    return out


def all_brands(seen: list[str] | None = None) -> list[str]:
    """Built-in brands first (by popularity), then catalog and seen-on-Vinted brands the list lacks."""
    from .brand_catalog import catalog_brands
    out = popular()
    known = {norm(b) for b in out}
    for b in catalog_brands() + list(seen or []):
        b = " ".join(str(b).split())
        if b and norm(b) not in known:
            known.add(norm(b))
            out.append(b)
    return out


def suggest(query: str, brands: list[str], limit: int = 8) -> list[str]:
    """Brands whose name — or one of its words — starts with what was typed."""
    q = norm(query)
    if not q:
        return []
    starts, word_starts = [], []
    for b in brands:
        if norm(b).startswith(q):
            starts.append(b)
        elif any(w.startswith(q) for w in _words(b)):
            word_starts.append(b)
    starts.sort(key=lambda b: (norm(b) != q, len(b)))   # exact match first, then shorter names
    return (starts + word_starts)[:limit]


def canonical(name: str, brands: list[str]) -> str:
    """The known spelling of a typed brand ('levis' → "Levi's"), or the text as typed."""
    key = norm(name)
    for b in brands:
        if norm(b) == key:
            return b
    return " ".join(name.split())
