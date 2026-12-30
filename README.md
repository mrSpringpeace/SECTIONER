# SECTIONER

Průřezové charakteristiky složených průřezů: podélníky s příložkami, pásnice, výřezy trupu a cokoli,
co jde poskládat z profilů, plechů a volně kreslených tvarů. *(English summary below.)*

![Okno programu](docs/images/window.png)

## Co umí

- **Tvary:** obdélník, kruh, trubka, elipsa, úhelník s ostrými rohy, ohýbané L, U, Z a klobouk, tažené L, T, U, Z a I se zaoblenými kouty,
  volný obrys s oblouky, spliny a dírami. Katalog 330 tažených profilů podle norem AND10133 až AND10138, do kterého
  jde přidat vlastní.
- **Čára s tloušťkou:** potah nebo plech se nakreslí jako čára z úseček, oblouků a splinů a dostane tloušťku.
- **Import z CADu:** křivky řezu ze STEP a IGES, z CATIE V5 i přímo z otevřeného dílu. Zůstanou upravitelné.
- **Řada:** výztuhy rozmístěné podél hrany nebo celé strany potahu podle počtu nebo rozteče. Jednotlivý kus jde
  posunout, vynechat nebo osamostatnit.
- **Skládání:** díl se myší přitáhne na hranu nebo bod jiného dílu a zůstane na něm ukotvený. Změna tloušťky
  příložky posune všechno, co na ní leží. Měřit jde od počátku, od bodu, od hrany i od těžiště.
- **Výrazy a parametry:** každé číselné pole přijme výraz, třeba `2*t+1`.
- **Operace:** sjednocení, odečtení a průnik, kdykoli rozložitelné zpět na díly. Výsledek jde posouvat a otáčet jako celek.
- **Výsledky:** plocha, těžiště, momenty, hlavní osy, pružné a plastické moduly, moment tuhosti v krutu pro
  spojené i volné díly, výsečový moment, střed smyku a smykové plochy, momenty k libovolné ose. Krut se počítá
  konečnými prvky, tenkostěnné průřezy po střednicích stěn; panel výsledků to uvádí.
- **Kontrola:** program hlásí mezery, překryvy a dotyky jen v bodě.
- **Soubory:** `.sect` je čitelný JSON. Přímo ho načte [BEAMER](https://github.com/mrSpringpeace/BEAMER).

Osa y míří vodorovně doprava, z svisle nahoru, rozměry jsou v milimetrech.

## Spuštění

Je potřeba Python 3.11 nebo novější.

```
py -3 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
SECTIONER.bat
```

Příklady: podélník se třemi příložkami `examples/stringer.sect`, vana trupu s podlahou a výztuhami
`examples/fuselage_tub.sect` a řez profilem křídla k importu `examples/wing_section.stp`.

## Import z CADu

*Soubor → Importovat STEP nebo IGES* (`Ctrl+I`), nebo přetáhnout soubor do okna.

- Program najde roviny, ve kterých křivky leží, a nabídne je k výběru. Kolmo k ose X je v průřezu vodorovně Y
  a svisle Z, kolmo k Y vodorovně X a kolmo k Z svisle Y. Souřadnice zůstanou z CADu.
- Uzavřené smyčky se vloží jako volné tvary i s dírami, otevřené jako čáry s tloušťkou.
- Neuzavřený obrys se ukáže s velikostí mezery. Spojí se až na pokyn; mezera do 0,1 mm se zavře posunutím konce,
  větší přemostí úsečka.
- Úsečky, kružnice a elipsy se převedou přesně, spliny s odchylkou do 0,001 mm.
- Těleso se neřeže. Použije se rovina, ve které leží jeho hrany, třeba čelní plocha.

**CATIA V5:** *Soubor → Uložit makro pro CATIA V5* uloží soubor `SECTIONER.CATScript`. V CATII vyberte křivky řezu,
skicu nebo geometrický set a makro spusťte přes *Tools › Macro › Macros*. Otevřený SECTIONER si křivky převezme sám.
Makro potřebuje licenci na export IGES nebo STEP a původní díl nemění. Přímo v CATII zatím nebylo vyzkoušené.

## Ovládání

| | |
|---|---|
| tažení dílu | posune ho; u hrany nebo bodu jiného dílu ho přichytí a ukotví |
| číslo při tažení | zadá přesnou vzdálenost, `Tab` přepíná pole |
| `Alt`, `Shift` při tažení | vypne přichytávání, drží směr |
| šipky | posun o krok mřížky, se `Shift` o desetinu |
| `R`, `M` | otočí o 90°, zrcadlí |
| `Ctrl`+klik | přidá díl do výběru; první vybraný je cíl operace |
| `Ctrl+L` | kreslení obrysu, `A` oblouk, `S` plynulá křivka, `Enter` uzavře |
| `Ctrl+Shift+L` | kreslení čáry s tloušťkou, `Enter` ji ukončí, klik na první uzel uzavře |
| klik na kus řady | vybere ho pro posun, vynechání nebo osamostatnění; tažení posune celou řadu |
| dvojklik na výsledek operace | vybere díl uvnitř, na obrys úprava uzlů |
| `Ctrl+D` | zdvojí vybrané objekty |
| pravé tlačítko | nabídka úprav, i *Volný pohyb*: objekt se odváže od ostatních a nepřichytává se |
| `Ctrl+K` | katalog |
| `F`, kolečko, prostřední tlačítko | zobrazí vše, přiblíží, posune |

## Ověření

Výsledky před použitím ověřte nezávislým výpočtem. Program je zdarma a bez záruky.

Testy: `python -m pip install -r requirements-dev.txt` a `python -m pytest`.

## English

Section properties of built-up cross-sections, aimed at aircraft structures. Parts are dragged onto each
other and stay anchored to the edge or point they were dropped on; every dimension accepts an expression.
Includes bent and extruded profiles, the AND10133–AND10138 extrusion catalogue, free outlines, lines
with thickness, STEP and IGES import, a CATIA V5 macro, arrays of stiffeners along a skin, boolean operations, torsion and shear-centre analysis by finite
elements or wall midlines, and export to BEAMER. The interface
switches to English in *Zobrazení → Jazyk / Language*. Verify all results independently before use.

## Licence

Viz [LICENSE](LICENSE).
