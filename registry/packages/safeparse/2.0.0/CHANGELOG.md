# safeparse changelog

## 2.0.0
- Sécurité (PPSA-2026-0002) : le mode tolérant n'évalue plus jamais les valeurs.
- CASSANT : `parse()` est supprimée et remplacée par `loads()`.
- CASSANT : le paramètre booléen `strict` est remplacé par `mode` (`"strict"` ou `"lenient"`).
- CASSANT : les erreurs lèvent `safeparse.ParseError`, qui n'hérite plus de `ValueError`.
- Voir MIGRATION.md pour le guide de migration 1.x vers 2.0.

## 1.2.0
- Ajout du mode tolérant `parse(text, strict=False)`.
