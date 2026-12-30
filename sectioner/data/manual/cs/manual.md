# SECTIONER – manuál

SECTIONER počítá průřezové charakteristiky průřezů složených z profilů, plechů a volně kreslených tvarů.
Osa y míří vodorovně doprava, z svisle nahoru. Rozměry jsou v milimetrech, úhly ve stupních a kladný úhel se točí
proti směru hodinových ručiček.

Výsledky před použitím ověřte nezávislým výpočtem.

## První průřez

![Okno programu](window.png)

Vlevo je lišta tvarů, vedle ní seznam dílů s kartou vybraného dílu a parametry. Uprostřed je plátno, vpravo výsledky.

1. Klikněte na tvar v levé liště. Díl se vloží na plátno a v kartě mu nastavíte rozměry.
2. Vložte druhý díl a přitáhněte ho myší k prvnímu. U hrany nebo bodu se přichytí a zůstane na něm ukotvený.
3. Změňte prvnímu dílu tloušťku. Druhý se posune s ním.
4. Výsledky vpravo se přepočítávají průběžně. Krut se dopočítá o chvíli později.

Hotové průřezy otevře *Soubor → Příklady*: podélník s příložkami, vanu trupu, křivky ze STEP a model pro Nastran.

## Tvary

| Tvar | Rozměry |
|---|---|
| Obdélník, kruh, elipsa | vnější rozměry |
| Trubka | kruhová i čtyřhranná, vnější rozměry a tloušťka stěny |
| Úhelník | ostré rohy, bez rádiusů |
| Ohýbané L, U, Z a klobouk | plech stálé tloušťky, `r` je vnitřní rádius ohybu |
| Tažené L, T, U, Z a I | různé tloušťky stojiny a pásnic, zaoblené kouty |
| Volný tvar | libovolný obrys z úseček, oblouků a plynulých křivek, i s dírami |
| Čára s tloušťkou | plech nebo potah zadaný čárou a tloušťkou |

**Katalog** (`Ctrl+K`) obsahuje tažené profily podle norem AND10133, AND10134, AND10136, AND10137 a AND10138.
Hledá se podle označení nebo rozměru. Vlastní profil uložíte přes *Tvar → Uložit profil do katalogu*.

Každý tvar jde v kartě převést na volný obrys a dál upravovat po uzlech. Čára a síť stěn tím ztratí střednici, krut se
pak může počítat druhou metodou.

## Poloha a kotvení

Každý díl má *vztažný bod* a jeho poloha se měří od počátku, od bodu jiného dílu nebo od jeho hrany. Tažením se kotva
nastaví sama, v kartě jde všechno zadat přesně.

- U **hrany** se zadává vzdálenost *podél* a *ven*. Podél jde měřit od začátku, středu nebo konce hrany.
- **Natočení měřit od hrany** otáčí díl s hranou, na které leží.
- Tlačítko se zaměřovačem ukáže vztažný bod nebo cíl přímo na plátně.
- **Vlastní body** přidávají dílu další místa, za která jde chytit nebo ke kterým jde kotvit, třeba osu nýtu.
- **Volný pohyb** díl odváže od ostatních a ostatní od něj a při tažení ho nepřichytává k dílům.

Během tažení můžete napsat číslo a tím zadat přesnou vzdálenost, `Tab` přepíná mezi poli. `Alt` přichytávání na chvíli
vypne, `Shift` drží směr.

## Parametry a výrazy

Rozměry, polohy a souřadnice přijmou výraz: `2*t+1`, `h/2-r`, `sqrt(2)*10`. K dispozici jsou `+ - * / ^`, závorky, `sqrt`, `abs`,
`sin`, `cos`, `tan` (ve stupních) a `pi`. Desetinná čárka i tečka fungují stejně.

Parametry se zakládají dole pod kartou dílu a mohou záviset jeden na druhém. Přejmenování parametru se promítne do všech
výrazů průřezu, ne však do polí vlastní osy. Polohu zadanou výrazem tažení nezmění.

## Volný tvar a čára s tloušťkou

`Ctrl+L` kreslí obrys, `Ctrl+Shift+L` čáru s tloušťkou. Klik přidá uzel, `A` zapne oblouk (bod na oblouku, potom jeho
konec), `S` plynulou křivku procházející uzly. Napsané číslo zadá posun od posledního uzlu. `Backspace` vrátí uzel,
`Enter` kreslení ukončí. Díru přidá *Tvar → Kreslit díru do obrysu*.

Dvojklik na hotový obrys nebo čáru otevře **úpravu uzlů** (jiný tvar napřed převeďte na obrys): tažením se uzel posune, dvojklik na hranu vloží nový, `A` a `S` změní
hranu na oblouk nebo plynulou křivku, `Delete` uzel smaže. `Esc` úpravy ukončí.

U čáry se zadává tloušťka a na které straně materiál leží. Velmi ostré rohy se zkosí.

Obrys je v kartě i jako **text**, jeden uzel na řádek. Dá se vložit ze schránky a potvrzuje se `Ctrl+Enter`.

```
0 0                        # uzel
50 0
arc 60 10 r 10             # oblouk do bodu 60 10, rádius 10, kladný zatáčí doleva
arc 40 50 via 60 40        # oblouk, který prochází bodem 60 40
arc 20 50 bez 35 52 25 52  # plynulá křivka s řídicími body 35 52 a 25 52
arc 0 35 ell 20 15 0       # oblouk elipsy s poloosami 20 a 15 natočené o 0°
hole                       # dál následuje díra
20 10
20 20
30 20
30 10
```

## Kóty a vazby

![Obrys řízený kótami](sketch.png)

Volný tvar i čáru jde řídit kótami. Při úpravě uzlů klik vybere uzel, hranu nebo střed oblouku (křížek), další se
přidají s `Ctrl`.

| Výběr | `D` přidá |
|---|---|
| úsečka, dva uzly, uzel a střed oblouku | délku nebo vzdálenost |
| uzel nebo oblouk a úsečka, dvě nenavazující rovnoběžky | kolmou vzdálenost |
| dvě úsečky | úhel |
| oblouk | rádius |

Hodnota se píše rovnou na plátně a může to být výraz. Dvojklik na kótu ji otevře znovu, `Delete` smaže vybranou kótu
nebo vazbu. Vodorovná a svislá kóta mají v kartě vlastní tlačítka.

| Vazba | Značka | Na čem |
|---|---|---|
| vodorovně, svisle | H, V | úsečka nebo dva body |
| rovnoběžně, kolmo | ∥, ⊥ | dvě úsečky |
| tečně | T | dvě navazující hrany, aspoň jedna zakřivená |
| stejně | = | délka dvou úseček nebo rádius dvou oblouků |
| soustředně | ◎ | dva oblouky |
| leží na | • | uzel a hrana |
| pevný uzel | ■ | uzel |

*Najít vazby v kresbě* doplní vodorovné, svislé, tečné a soustředné hrany, rovnoběžné a kolmé šikmé hrany
a stejné rádiusy, které obrys už má. **Po importu z CADu** je to nejrychlejší cesta:
najděte vazby, přidejte kótu tloušťky a šířky a profil měňte čísly.

- Dokud obrys nic nedrží, ani pevný uzel, ani souřadnice zadaná výrazem, stojí na místě jeho první uzel.
- Souřadnice zadaná výrazem je pevná a kóty ji nemění.
- Kóta, která odporuje ostatním nebo z nich už plyne, se nepřidá a program napíše proč.
- *Zbývá stupňů volnosti* říká, kolik nezávislých rozměrů ještě není určených.
- Rozdělením, smazáním nebo změnou druhu hrany zmizí i vazby, které na ní ležely.

## Řada

*Rozmístit v řadě* opakuje díl podél hrany, na které je ukotvený, podél celé strany čáry nebo v přímém směru. Zadává se
počet, rozteč nebo obojí. Samotný počet díly rozmístí rovnoměrně, samotná rozteč jich vloží, kolik se vejde.
Mimo hranu je potřeba obojí. Nejvíc jde vložit 1000 kusů.

Klik vybere jeden kus. Každý kromě prvního jde posunout, vynechat nebo osamostatnit. Tažení posouvá celou řadu.

## Sjednocení, odečtení a průnik

Vyberte díly s `Ctrl` a zvolte operaci. Od prvního vybraného se ostatní odečtou. Výsledek se chová jako jeden díl:
jde posouvat, otáčet, polohovat i dál kombinovat. Dvojklik vybere díl uvnitř, *Rozpadnout operaci* vrátí původní díly.

Díly, které se jen dotýkají, sjednocovat nemusíte. Do plochy a momentů se započtou stejně a krut program ukazuje pro
spojené i volné díly.

## Import z CADu

*Soubor → Importovat STEP nebo IGES* (`Ctrl+I`), nebo soubor přetáhněte do okna.

- Program najde roviny, ve kterých křivky leží. Kolmo k ose X je v průřezu vodorovně Y a svisle Z, kolmo k Y vodorovně
  X, kolmo k Z svisle Y. Souřadnice zůstanou z CADu, jde je i přesunout do počátku.
- Uzavřené smyčky se vloží jako volné tvary i s dírami, otevřené jako čáry s tloušťkou.
- Konce do 0,002 mm od sebe jsou jeden bod. Větší mezera se spojí až na pokyn; její velikost se ukáže, když
  je kratší než desetina obrysu. Mezera do 0,1 mm se zavře posunutím konce, větší
  přemostí úsečka.
- Úsečky, kružnice a elipsy se převedou přesně, spliny se nahradí s přesností 0,001 mm.
- Těleso se neřeže. Použije se rovina, ve které leží jeho hrany, třeba čelní plocha.

**CATIA V5:** *Soubor → Uložit makro pro CATIA V5* uloží `SECTIONER.CATScript`. V CATII vyberte křivky řezu, skicu nebo
geometrický set a makro spusťte přes *Tools › Macro › Macros*. Otevřený SECTIONER si křivky převezme sám. Makro potřebuje
licenci na export IGES nebo STEP a původní díl nemění. Přímo v CATII zatím nebylo vyzkoušené.

## Řez modelem z Nastranu nebo Abaqusu

![Řez modelem](cut.png)

*Soubor → Řez modelem z Nastranu nebo Abaqusu* (`Ctrl+Shift+I`), nebo do okna přetáhněte `.bdf`, `.nas`, `.dat` či
`.inp`. Model z Femapu nejdřív vyexportujte do Nastranu.

- Zadejte rovinu, její polohu a jednotky souboru. Seznam ukazuje proříznuté vlastnosti, každou jde vypnout, i klikem
  v náhledu.
- Ze skořepin vznikne **síť stěn**. Tloušťka každé vlastnosti je parametr, třeba `t101`, a jde ji dál měnit.
- Plocha a momenty sítě jsou součet stěn délka × tloušťka bez slučování překryvů, stejně jako v řešiči. Přepínač
  *skutečné plochy* v kartě překryvy sjednotí. Do BEAMERu jdou vždy skutečné plochy.
- Pruty se převezmou, když soubor popisuje rozměry průřezu: PBARL, PBEAML, PTUBE a knihovní průřezy Abaqusu.
- Co převzít nejde, dialog vypíše s počtem prvků a důvodem. Pružiny, spoje, tuhé a hmotné prvky vynechá bez hlášení.
- Rovina procházející uzly sítě bere prvky ze strany menších souřadnic, žádnou skořepinu tedy dvakrát.
  Skořepiny ležící přímo v rovině se neřežou.
- Prvek šikmý k rovině má v řezu svou skutečnou tloušťku, ne větší. Dialog na šikmý řez upozorní.
- Tloušťka laminátu je součet vrstev; různou tuhost vrstev průřez nezohledňuje.

## Výsledky

| Značka | Význam |
|---|---|
| A, o | plocha a obvod |
| yT, zT | těžiště |
| Iy, Iz | momenty setrvačnosti k těžišti, Iy = ∫z² dA |
| Iyz | deviační moment, ∫yz dA |
| Ip | polární moment, Iy + Iz |
| I1, I2, α | hlavní momenty; osa 1 patří k většímu a svírá s osou y úhel α |
| iy, iz, i1, i2 | poloměry setrvačnosti |
| IT | moment tuhosti v krutu, dotýkající se díly spojené v celek |
| ΣIT | totéž, díly se jen dotýkají a kroutí se samostatně |
| Iω | výsečový moment ke středu smyku |
| yS, zS | střed smyku |
| Asy, Asz | smykové plochy |
| Wy, Wz, W1, W2 | pružné moduly pro krajní vlákna |
| zh, zd, yl, yp | krajní vlákna měřená od těžiště, dolní a levé záporně |
| Wpl | plastické moduly |
| Sy, Sz | největší statické momenty |

Dole v panelu jde zadat **vlastní osu** a získat momenty k ní. *Kopírovat* vloží tabulku do schránky pro Excel.

**Spojené a volné díly.** Dva plechy 60 × 2 na sobě mají IT 313 mm⁴ jako volné a 1226 mm⁴ jako jeden kus. Jsou to
dvě idealizované meze, tuhost nýtů program nezná.

**Metoda.** Plocha a momenty se integrují z přesných křivek. U operací a překrývajících se dílů z jemného
mnohoúhelníku. Krut a smyk se počítají konečnými prvky pro ν = 0. Dlouhé tenké průřezy se známou střednicí
a sítě z řezu modelem se počítají po střednicích, pokud to jde; nadpis v panelu to uvádí pro spojený průřez. Střednicový výpočet nezahrnuje materiál navíc v koutech.

Co spočítat nejde, je označené *nespočteno* a důvod je v bublině. Střed smyku, Iω a smykové plochy mají smysl jen pro
průřez spojený v jeden celek.

## Upozornění

Pod výsledky se vypisují místa, která stojí za kontrolu. Vyznačená jsou i na plátně.

| Hlášení | Co znamená |
|---|---|
| mezera | díly jsou od sebe do 0,1 mm, ale nedotýkají se; za dotyk se bere do 0,005 mm |
| překryv | díly se pronikají, společná plocha se počítá jednou, kromě sítě se součtem stěn |
| dotyk jen v bodě | díly se dotýkají jen v rohu, spojené nejsou |

Tlačítkem *Je to záměr* se takové místo přijme a mezi těmito dvěma díly se dál nic nehlásí. Porovnávají se jen různé
díly, ne dva konce téže čáry.

## Soubory

- **`.sect`** je čitelný JSON s celým zadáním a, pokud průřez nemá chybu, i výsledným obrysem. Starší verze souborů se načtou, novější
  verze formátu se odmítne.
- **BEAMER** načte `.sect` přímo. *Soubor → Uložit pro BEAMER* uloží jen výsledný obrys; volba pod tím
  rozhoduje, zda se dotýkající se díly uloží jako jedno těleso.
- Díly jde kopírovat mezi okny přes schránku.

## Klávesy a myš

| | |
|---|---|
| tažení dílu | posune ho; u hrany nebo bodu jiného dílu ho přichytí a ukotví |
| číslo při tažení | zadá přesnou vzdálenost, `Tab` přepíná pole |
| `Alt`, `Shift` při tažení | vypne přichytávání, drží směr |
| šipky | posun o krok mřížky, se `Shift` o desetinu |
| `R`, `M` | otočí o 90°, zrcadlí |
| `Ctrl`+klik | přidá díl do výběru |
| dvojklik | na díl úprava uzlů, na výsledek operace výběr dílu uvnitř |
| `D`, `A`, `S` při úpravě uzlů | kóta, oblouk, plynulá křivka |
| `Ctrl+L`, `Ctrl+Shift+L` | kreslení obrysu, čáry s tloušťkou |
| `Ctrl+K`, `Ctrl+I`, `Ctrl+Shift+I` | katalog, import z CADu, řez modelem |
| `Ctrl+C`, `Ctrl+V`, `Ctrl+D` | kopírovat, vložit, zdvojit |
| `Ctrl+Z`, `Ctrl+Y` | zpět, znovu |
| `Ctrl+G`, `F9` | mřížka, přichytávání k dílům |
| `F`, kolečko, prostřední tlačítko | zobrazí vše, přiblíží, posune |
| `F1` | tento manuál |

## Když něco nejde

- **Místo výsledků jsou pomlčky.** Některý díl má chybu v zadání. V seznamu dílů je označený a jeho karta říká důvod.
- **Střed smyku je „nespočteno“.** Najeďte na hodnotu myší. Obvykle díly netvoří jeden celek, zkontrolujte mezery.
- **Díl nejde posunout myší.** Jeho poloha je zadaná výrazem, nebo je ukotvený k dílu, který se táhne s ním.
- **Uzel se při tažení vrací.** Drží ho kóty a vazby. Smažte tu, která překáží.
- **CATIA nic nepředala.** SECTIONER musí být spuštěný pod stejným uživatelem. Bez licence na export makro ohlásí chybu.
