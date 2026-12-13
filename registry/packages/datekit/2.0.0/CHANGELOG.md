# datekit changelog

## 2.0.0
- Sécurité (PPSA-2026-0003) : expression régulière corrigée (plus de ReDoS).
- CASSANT : `parse_date(s)` est renommée `parse(s)` (même comportement, lève toujours `ValueError`).
- Nouveau : `parse_many(text)` basé sur safeparse.
- DÉPENDANCE : nécessite désormais `safeparse>=2.0.0`. Mettez à jour safeparse AVANT datekit.
- `format_date` est inchangée.
