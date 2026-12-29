"""Délkové tolerance v mm. Odchylka dvou rozdělených oblouků (2·CHORD) musí zůstat pod JOIN."""

CHORD = 0.001   # největší odchylka úsečky od oblouku
JOIN = 0.005    # do této vzdálenosti nebo hloubky průniku jde o dotyk
WELD = 0.003    # rozšíření při spojování; dvojnásobek musí být větší než JOIN
GAP = 0.1       # do této vzdálenosti se hlásí mezera
