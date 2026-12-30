# SECTIONER

Průřezové charakteristiky složených průřezů: podélníky s příložkami, pásnice, výřezy trupu a cokoli,
co jde poskládat z profilů, plechů a volně kreslených tvarů. *(English summary below.)*

![Okno programu](docs/images/window.png)

## Co umí

- **Tvary:** obdélník, kruh, trubka kruhová i čtyřhranná, elipsa, úhelník s ostrými rohy, ohýbané L, U, Z
  a klobouk, tažené L, T, U, Z a I se zaoblenými kouty, volný obrys s oblouky, spliny a dírami. Katalog
  330 tažených profilů podle norem AND10133 až AND10138, do kterého jde přidat vlastní.
- **Čára s tloušťkou:** potah nebo plech se nakreslí jako čára z úseček, oblouků a splinů a dostane tloušťku.
- **Import z CADu:** křivky řezu ze STEP a IGES, z CATIE V5 i přímo z otevřeného dílu. Zůstanou upravitelné.
- **Kóty a vazby:** volný obrys i naimportovaný profil jde řídit kótami. Program si v něm sám najde svislé,
  rovnoběžné nebo tečné hrany, pak stačí přepsat číslo.
- **Řez konečněprvkovým modelem:** ze vstupního souboru Nastranu nebo Abaqusu, skořepiny i pruty.
- **Řada:** výztuhy rozmístěné podél hrany nebo celé strany potahu podle počtu nebo rozteče. Jednotlivý kus jde
  posunout, vynechat nebo osamostatnit.
- **Skládání:** díl se myší přitáhne na hranu nebo bod jiného dílu a zůstane na něm ukotvený. Změna tloušťky
  příložky posune všechno, co na ní leží. Měřit jde od počátku, od bodu, od hrany i od těžiště.
- **Výrazy a parametry:** každé číselné pole přijme výraz, třeba `2*t+1`.
- **Operace:** sjednocení, odečtení a průnik, kdykoli rozložitelné zpět na díly. Výsledek jde posouvat a otáčet
  jako celek.
- **Výsledky:** plocha, těžiště, momenty, hlavní osy, pružné a plastické moduly, moment tuhosti v krutu pro
  spojené i volné díly, výsečový moment, střed smyku a smykové plochy, momenty k libovolné ose. Krut se počítá
  konečnými prvky, tenkostěnné průřezy po střednicích stěn; panel výsledků to uvádí.
- **Kontrola:** program hlásí mezery, překryvy a dotyky jen v bodě.
- **Soubory:** `.sect` je čitelný JSON. Přímo ho načte [BEAMER](https://github.com/mrSpringpeace/BEAMER).

Osa y míří vodorovně doprava, z svisle nahoru, rozměry jsou v milimetrech.

## Spuštění

**EXE:** `SECTIONER_vX.Y.Z.exe` nic neinstaluje a nepotřebuje Python, stačí ho zkopírovat a spustit. Jak ho sestavit,
popisuje [BUILD_EXECUTABLE.md](BUILD_EXECUTABLE.md).

**Ze zdrojového kódu** je potřeba Python 3.11 nebo novější:

```
py -3 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
SECTIONER.bat
```

Příklady jsou i v nabídce *Soubor → Příklady*: podélník se třemi příložkami `examples/stringer.sect`, vana trupu s podlahou a výztuhami
`examples/fuselage_tub.sect`, řez profilem křídla k importu `examples/wing_section.stp` a úsek trupu pro Nastran
`examples/fuselage_section.bdf`.

## Manuál

Celý popis ovládání, výpočtu a formátů je v [manuálu](sectioner/data/manual/cs/manual.md). V programu ho otevře `F1`.

Makro pro CATII V5 zatím nebylo vyzkoušené přímo v CATII.

## Ověření

Výsledky před použitím ověřte nezávislým výpočtem. Program je zdarma a bez záruky.

Testy: `python -m pip install -r requirements-dev.txt` a `python -m pytest`.

## English

Section properties of built-up cross-sections, aimed at aircraft structures. Parts are dragged onto each
other and stay anchored to the edge or point they were dropped on; every dimension accepts an expression.
Includes bent and extruded profiles, the AND10133–AND10138 extrusion catalogue, free outlines, lines
with thickness, dimensions and geometric constraints on outlines, STEP and IGES import, a CATIA V5 macro,
plane cuts through Nastran and Abaqus shell and beam models, arrays of stiffeners along a skin, boolean
operations, torsion and shear-centre analysis by finite elements or wall midlines, and export to BEAMER.
The interface switches to English in *Zobrazení → Jazyk / Language*. See the
[manual](sectioner/data/manual/en/manual.md) and [how to build the executable](BUILD_EXECUTABLE.md).
Verify all results independently before use.

## Licence

Viz [LICENSE](LICENSE). Knihovny v EXE mají vlastní licence, viz [THIRD_PARTY_LICENSES.txt](THIRD_PARTY_LICENSES.txt).
