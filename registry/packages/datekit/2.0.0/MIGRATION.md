# Migration datekit 1.x vers 2.0

## Ordre de mise à jour
datekit 2.0 dépend de `safeparse>=2.0.0`. Mettez d'abord à jour safeparse (et migrez
votre code vers l'API safeparse 2.0), puis datekit.

## Fonction renommée
`datekit.parse_date(s)` devient `datekit.parse(s)`. Le comportement est identique :
la fonction renvoie un `datetime.date` et lève `ValueError` sur une date invalide.

    # avant (1.x)
    d = datekit.parse_date("2026-12-13")
    # après (2.0)
    d = datekit.parse("2026-12-13")

## Inchangé
`datekit.format_date(d, fmt)` est inchangée.
