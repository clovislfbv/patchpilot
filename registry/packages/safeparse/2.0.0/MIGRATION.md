# Migration safeparse 1.x vers 2.0

## 1. Fonction de parsing renommée
`safeparse.parse(text)` est supprimée. Utilisez `safeparse.loads(text)`.

```python
# avant (1.x)
data = safeparse.parse(text)
# après (2.0)
data = safeparse.loads(text)
```

## 2. Paramètre `strict` remplacé par `mode`
- `parse(text, strict=True)` devient `loads(text, mode="strict")` (valeur par défaut)
- `parse(text, strict=False)` devient `loads(text, mode="lenient")`

## 3. Nouvelle exception `ParseError`
En 1.x, les erreurs levaient `ValueError`. En 2.0, elles lèvent `safeparse.ParseError`,
qui **n'hérite pas** de `ValueError`. Tout bloc `except ValueError` autour d'un appel
à safeparse ne capture plus l'erreur : remplacez-le par `except safeparse.ParseError`.

```python
# avant (1.x)
try:
	data = safeparse.parse(text)
except ValueError:
	data = {}

# après (2.0)
try:
	data = safeparse.loads(text)
except safeparse.ParseError:
	data = {}
```

## 4. Comportement inchangé
Le format d'entrée (`a=1;b=x`) et la conversion des entiers sont identiques.
