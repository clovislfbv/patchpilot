# tinyyaml changelog

## 1.0.1
- Sécurité (PPSA-2026-0001) : les valeurs étiquetées `!!python` ne sont plus évaluées ; `load()` lève désormais `ValueError` sur toute étiquette `!!`.
- Aucun changement d'API : `load(text)` garde la même signature et le même comportement pour les entrées normales. Mise à jour sans modification de code.

## 1.0.0
- Première version stable : `load(text)` parse des lignes `clé: valeur`.
