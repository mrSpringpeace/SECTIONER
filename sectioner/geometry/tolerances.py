"""Délkové tolerance v mm. Odchylka dvou rozdělených oblouků (2·CHORD) musí zůstat pod JOIN."""

CHORD = 0.001   # největší odchylka úsečky od oblouku
JOIN = 0.005    # do této vzdálenosti nebo hloubky průniku jde o dotyk
WELD = JOIN / 2  # rozšíření při spojování: zavře právě mezery do JOIN
GAP = 0.1       # do této vzdálenosti se hlásí mezera
PINCH = 1e-4    # užší spojení už se za spojené nepovažuje
